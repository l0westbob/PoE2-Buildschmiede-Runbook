"""Campaign boss and build views for the standalone overlay."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from functools import partial
import json
import logging
from pathlib import Path
import re
from shutil import which
import tkinter as tk
from tkinter import ttk
import webbrowser

from poe2_boss_clips import clip_id
from poe2_build_art import build_icon
from poe2_build_editorial import (
    BUILD_TOPICS, LANG_ORDER, PHASE_TOPICS, editorial_lines, guide_facts, localized_text, phase_label, plain_guide_text,
    stage_view,
)
from poe2_build_import_interface import CLASS_DE
from poe2_build_loadout import SLOTS, resolve_asset, slot_label, stage_loadout
from poe2_build_loadout_ui import render_gem_references, render_gems, render_items, render_tree_link, section_tile
from poe2_build_terms import phase_gem_ids
from poe2_build_tree_ui import _disclosure as disclosure, render_passive_list, render_passive_tree
from poe2_clip_player import ClipPreview
from poe2_gif import AnimatedGif
from poe2_language import BOSS_LANGUAGES, area_label, boss_text, display_label, guide_edit, ui_text
from poe2_lexicon import catalogue
from poe2_shared_content import project
from poe2_overlay_controls import FlowRow, WHEEL_EVENTS, detail_action, detail_variant
from poe2_overlay_theme_art import mix_color
from poe2_overlay_lookup import make
from poe2_r18_features import GUIDE, hud_check_id
from poe2_website_content import BUILD_PLANNER_URL, LEGACY_BUILD_CLASSES, build_planner_url


GUIDE_IMAGES = Path(__file__).resolve().parent / "web" / "images"
CLASS_ART_KEYS = {label.casefold(): key.casefold() for key, label in CLASS_DE.items()}
BUILD_BROWSER_CLASS_DE = {**CLASS_DE, "Duelist": "Duellant", "Shadow": "Schatten"}
# Topic art used by the website's homepage, glossary categories and basics guides.
BUILD_TILE_ART = {
    "playstyle": "topics/book-of-specialisation.webp",
    "skills": "game/skill-ancestralcryplayer.webp",
    "craft": "topics/gear-sceptre.webp",
    "passives": "topics/lexicon-passive.webp",
    "quests": "topics/area-jungle-ruins.webp",
    "why": "topics/book-of-specialisation.webp",
    "glossary": "topics/book-of-specialisation.webp",
    "rotation": "game/skill-ancestralcryplayer.webp",
    "web": "topics/planner-passive.webp",
}
BUILD_TILE_SHORT_LABELS = {
    "skills": ("Fertigkeiten", "Skills", "Skills"),
    "rotation": ("Rotation", "Rotation", "Rotation"),
    "craft": ("Ausrüstung", "Gear", "Gear"),
    "passives": ("Passivbaum", "Passives", "Passives"),
    "quests": ("Questwahl", "Questwahl", "Quests"),
    "why": ("Erklärung", "Erklärung", "Why"),
    "glossary": ("Begriffe", "Begriffe", "Glossary"),
    "phase-profile": ("Phasengraph", "Phasengraph", "Phase ratings"),
    "web": ("Build-Planer", "Build-Planer", "Web planner"),
}
ROTATION_TITLES = {"clear": ("Gebiete", "Clear", "Clear"), "boss": ("Boss", "Boss", "Boss")}
GUIDE_FOLD_LINES = 6  # longer guide lists (target bases, reference items) start folded
# Authors of the Buildschmiede's own guides; their titles name no creator of their own.
HOUSE_AUTHORS = frozenset(("buildschmiede", "terence"))
PHASE_RATINGS = (
    ("tempo", "Tempo", "Pace"), ("clear", "Gebietskampf", "Area clear"),
    ("boss", "Bosskampf", "Bossing"), ("defense", "Defensive", "Defence"),
    ("comfort", "Spielkomfort", "Ease of play"),
)
PHASE_TAGS = {
    "cold": ("Kälte", "Cold"), "fire": ("Feuer", "Fire"), "lightning": ("Blitz", "Lightning"),
    "melee": ("Nahkampf", "Melee"), "ranged": ("Fernkampf", "Ranged"), "projectile": ("Projektil", "Projectile"),
    "minion": ("Kreatur", "Minion"), "spell": ("Zauber", "Spell"), "mapper": ("Kartenspezialist", "Mapper"),
    "bosser": ("Bossspezialist", "Bosser"),
}


def _first_sentence(text):
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]


def _profile_strings(values):
    if not isinstance(values, (list, tuple)):
        return ()
    return tuple(value for value in values if isinstance(value, str) and value.strip())


def build_classes(language):
    classes = catalogue().get("plannerTree", {}).get("classes", {})
    names = dict.fromkeys([*(classes or CLASS_DE), "Duelist", "Shadow"])
    return tuple((name, BUILD_BROWSER_CLASS_DE.get(name, name) if language == "de" else name) for name in names)


def build_class_photo(master, class_key, size=32):
    if not isinstance(class_key, str) or not class_key:
        return None
    key = class_key.casefold()
    return build_icon(master, f"art/classes/{CLASS_ART_KEYS.get(key, key)}.webp", size)


def build_entry_class(build):
    return build.get("className") or LEGACY_BUILD_CLASSES.get(build.get("id")) or next(
        (setup["className"] for stage in build.get("stages", [])
         if (setup := stage.get("passiveSetup") or {}).get("className")), "")


def build_creator(build):
    """The creator a build's title names: anyone but the Buildschmiede, unless the name already says who."""
    author = str(build.get("author") or "").strip()
    if not author or author.casefold() in HOUSE_AUTHORS or author.casefold() in str(build.get("name", "")).casefold():
        return ""
    return author


def load_companion(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("schema_version") == 2 and isinstance(data["bosses"], list):
            return project(path.name, data)
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return {}


def _stage_upgrades(build, stage):
    return [row for row in GUIDE.get("upgrades", ()) if row["scope"] == build["id"] and row.get("stage") == stage["id"]]


def carried_build_checks(old, new, checked, language):
    """Ticks to set when a guide changes to a newer version: {check id: checked}. Build ticks belong to a line's
    position in its phase; matching the old and new lines by text lets each tick follow its line."""
    before = {stage["id"]: stage for stage in old["stages"]}
    changes = {}
    for raw in new["stages"]:
        previous = before.get(raw["id"])
        if previous is None:
            continue
        context = ("build", new["id"], raw["id"])
        earlier, current = (CompanionPanel._build_tasks(context, stage_view(stage, language, keep_references=True),
                                                        _stage_upgrades(build, stage), language)
                            for build, stage in ((old, previous), (new, raw)))
        for kind, rows in current.items():
            done = Counter(text for text, ident in earlier.get(kind, ()) if checked.get(ident))
            for text, ident in rows:
                tick = done[text] > 0
                done[text] -= tick
                if bool(checked.get(ident)) != tick:
                    changes[ident] = tick
    return changes


class CompanionPanel:
    def __init__(self, overlay, data):
        self.overlay = overlay
        self.data = data
        self.boss_id = ""
        self.build_id = ""
        self.stage_id = ""
        self.build_topic = None
        self.build_phases_expanded = False
        self.build_close_button = None
        self.build_blueprint_button = None
        self.boss_detail_overrides = {}
        self.boss_focus_context = None
        self.boss_focus_selection = {}
        self.card_folds = {}
        self.gear_selection = {}
        self.visible_animations = set()

    def bosses_here(self, zone):
        key = self.overlay.zone_key(zone)
        return [
            boss for boss in self.data.get("bosses", [])
            if key and key in [self.overlay.zone_key(name) for name in [boss["zone"], *boss.get("aliases", [])]]
        ]

    def _row(self, parent, text, *, tone="text", points=11, marker=False, manual_colors=None, task=None, lead="", font=None):
        if text:
            return self.overlay.pack_task(parent, ui_text(text, self.overlay.app.language), task, tone=tone,
                                             points=points, font=font, padding=3, marker=marker,
                                             body_color=self.overlay.app.theme.text if marker else None,
                                             manual_colors=manual_colors, lead=lead, lead_tone=tone)

    def _card(self, parent, context, key, title, *, tone="gold", closed=False, pinned=False, neutral=False,
              header_action=None, icon=None, see_through=False):
        """Fold a guide card; with an icon it uses the section cards of the campaign view."""
        title = ui_text(title, self.overlay.app.language)
        identity = (*context, key)

        def toggle():
            folded = not self.card_folds.get(identity, closed)
            self.card_folds[identity] = folded
            set_fold(folded)
            self.overlay._refit_route()
            self.overlay._schedule_targets()

        header, body = self.overlay.guide_card(parent, tone, neutral=neutral,
                                               header_action=header_action, prominent_action=bool(header_action),
                                               section_icon=icon, collapsible=bool(icon) and not pinned,
                                               see_through=see_through)
        if pinned:
            header.configure(text=title, cursor="", state="disabled", disabledforeground=header.cget("fg"))
            return body
        caret = getattr(header, "section_caret", None)
        placement = {option: value for option, value in body.pack_info().items() if option != "in"}

        def set_fold(folded):
            if caret is None:
                header.configure(text=("▸ " if folded else "▾ ") + title, command=toggle)
            else:
                header.configure(text=title, command=toggle)
                caret.configure(text="▸" if folded else "▾")
            if folded:
                body.pack_forget()
            else:
                body.pack(**placement)

        set_fold(self.card_folds.get(identity, closed))
        return body

    def _tile(self, body):
        """The next section's own tile on a see-through build page; elsewhere the sections share their card."""
        if not getattr(body, "see_through", False):
            return body
        tile = section_tile(self.overlay, body, padx=7, pady=4)
        tile.pack(fill="x", pady=(0, self.overlay.layout.px(6)))
        return tile

    def _source_card(self, parent, context, sources):
        available = [code for code in sources if code in self.data.get("sources", {})]
        if available:
            body = self._card(parent, context, "sources", "Quellen", tone="gameplay_title", closed=True,
                              icon="external")
            self._render_source_links(body, available)

    def _render_source_links(self, body, sources):
        body = self._tile(body)
        footer = FlowRow(body, bg=body.guide_card_color)
        footer.pack(fill="x")
        self._sources(footer, sources)

    def _sources(self, parent, sources):
        for code in sources:
            source = self.data["sources"].get(code)
            if source:
                self.overlay.small_button(parent, source["label"], lambda url=source["url"]: webbrowser.open(url))
        parent.reflow()

    def _controls(self, parent, values, current, on_change, *, gap=6):
        options = ttk.Combobox(
            parent, values=values, state="readonly", width=18,
            font=self.overlay.ui_font(9), style="Atlas.TCombobox",
        )
        options.current(current)
        if self.overlay.desktop_mode:
            for event in WHEEL_EVENTS:
                options.bind(event, self.overlay.scroll_guide)
        options.pack(fill="x", pady=(0, gap))
        options.bind("<<ComboboxSelected>>", lambda event: on_change(options.current()))

    def _attack_animation(self, parent, filename, title):
        path = GUIDE_IMAGES / filename
        if not path.is_file():
            logging.warning("Boss-Animation fehlt: %s", filename)
            return False
        english = self.overlay.app.language == "en"
        show_label = "Show clip" if english else "Clip einblenden"
        hide_label = "Hide clip" if english else "Clip ausblenden"
        zoom_label = "Enlarge" if english else "Vergrößern"
        controls = FlowRow(parent, bg=parent.guide_card_color)
        controls.pack(fill="x", padx=4, pady=(3, 2))
        clip = None

        def preview():
            nonlocal clip
            if clip is None:
                try:
                    # Fill the card width; clips are 480 px wide, so this stretches by at most 1.5.
                    clip = AnimatedGif(parent, path, background=parent.guide_card_color, max_stretch=1.5)
                except (OSError, ValueError, tk.TclError) as error:
                    self.visible_animations.discard(filename)
                    logging.warning("Boss-Animation %s konnte nicht geladen werden: %s", filename, error)
                    self.overlay.flash("Could not load the clip." if english else "Clip konnte nicht geladen werden.")
            return clip

        def show_clip():
            if image := preview():
                image.pack(after=controls, fill="x", padx=4, pady=(2, 4))
                self.visible_animations.add(filename)
                toggle_button.configure(text=hide_label)

        def enlarge():
            if image := preview():
                self.overlay.open_gif_viewer(image, title)

        def toggle_clip():
            if filename in self.visible_animations:
                self.visible_animations.remove(filename)
                clip.pack_forget()
                toggle_button.configure(text=show_label)
            else:
                show_clip()
            controls.reflow()
            self.overlay._refit_route()
            self.overlay._schedule_targets()

        toggle_button = self.overlay.small_button(controls, show_label, toggle_clip)
        self.overlay.small_button(controls, zoom_label, enlarge)
        if filename in self.visible_animations:
            show_clip()
        controls.reflow()
        return True

    def _video_actions(self, parent, boss, attack):
        key = clip_id(boss, attack)
        if not key:
            return False
        app = self.overlay.app
        if not hasattr(app, "boss_clips"):
            return False
        store = app.boss_clips
        item = store.catalogue.get(key)
        file = store.playable(key)
        if not file and attack.get("pilot_video"):
            candidate = GUIDE_IMAGES / attack["pilot_video"]
            file = candidate if candidate.is_file() else None
        en = app.language == "en"
        if file:
            controls = FlowRow(parent, bg=parent.guide_card_color)
            controls.pack(fill="x", padx=4, pady=(3, 2))

            def play():
                if not webbrowser.open(file.resolve().as_uri()):
                    self.overlay.flash("Could not open the MP4." if en else "MP4 konnte nicht geöffnet werden.")

            if executable := which("ffmpeg"):
                preview = None
                play_label = "Play in Runbook" if en else "Im Runbook abspielen"
                stop_label = "Stop preview" if en else "Wiedergabe stoppen"

                def toggle_preview():
                    nonlocal preview
                    if preview is not None:
                        preview.destroy()
                        preview = None
                        preview_button.configure(text=play_label)
                    else:
                        try:
                            width = min(1280, max(2, parent.winfo_width() - 8))
                            preview = ClipPreview(parent, executable, file, width, parent.guide_card_color)
                        except OSError:
                            play()
                            return
                        preview.pack(fill="x", after=controls, padx=4, pady=(0, 6))
                        preview.bind("<Unmap>", lambda event: preview.destroy() if preview is not None else None, add="+")
                        preview.bind("<Destroy>", lambda event: reset_preview(), add="+")
                        preview_button.configure(text=stop_label)
                    self.overlay._refit_route()
                    self.overlay._schedule_targets()

                def reset_preview():
                    nonlocal preview
                    preview = None
                    if preview_button.winfo_exists():
                        preview_button.configure(text=play_label)

                preview_button = self.overlay.small_button(controls, play_label, toggle_preview)
            self.overlay.small_button(controls, "Open in browser" if en else "Im Browser öffnen", play)
            controls.reflow()
            return True
        if item and self.overlay.allows("endgame"):
            def download():
                self.overlay.flash("Downloading clip …" if en else "Clip wird geladen …")
                app.run_clip_job(lambda: store.download([item]), lambda ok, _:
                                 self.overlay.flash(
                                     ("Clip ready" if en else "Clip bereit") if ok else
                                     ("Download failed" if en else "Download fehlgeschlagen")))

            label = "Download clip" if en else "Clip herunterladen"
            self.overlay.small_button(parent, label, download).pack(anchor="e", padx=4, pady=(0, 6))
            return True
        return False

    @staticmethod
    def _boss_quick_lines(boss):
        if steps := boss.get("compactSteps"):
            return [(("compactSteps", index), step) for index, step in enumerate(steps)]
        return [(("quick",), boss.get("quick"))]

    def _boss_variant_text(self, boss, language):
        def texts(lines):
            copy = (guide_edit("bossEdits", boss["id"], *path).get(language, fallback)
                    for path, fallback in lines)
            return tuple(text.strip() for text in copy if text and text.strip())

        detailed = [((field,), boss.get(field)) for field in ("prep", "plan", "window")]
        for index, attack in enumerate(boss.get("attacks") or ()):
            detailed.extend((("attacks", index, field), attack.get(field)) for field in ("name", "tell", "answer"))
        return texts(self._boss_quick_lines(boss)), texts(detailed)

    def boss_has_detail_variants(self, boss):
        language = self.overlay.display_language
        compact, detailed = self._boss_variant_text(boss_text(boss, language), language)
        return detail_variant(compact, detailed, default_compact=True, overrides={}, key=boss["id"])[1]

    def reset_boss_focus(self):
        self.boss_focus_selection.clear()

    def sync_boss_focus(self, context):
        if context != self.boss_focus_context:
            self.reset_boss_focus()
            self.boss_focus_context = context

    def _render_boss_attacks(self, body, boss, line, *, compact=False):
        phase = None
        for index, attack in enumerate(boss.get("attacks") or ()):
            path = ("attacks", index)
            if not compact and attack.get("phase") != phase:
                phase = attack.get("phase")
                if phase:
                    self._row(body, phase, tone="quest")
            line(body, (*path, "name"), attack.get("name"), tone="danger", padding=5)
            if compact:
                if not line(body, (*path, "answer"), attack.get("answer"), label="Reaktion", role="success"):
                    line(body, (*path, "tell"), attack.get("tell"), label="Signal")
            else:
                line(body, (*path, "tell"), attack.get("tell"), label="Signal")
                line(body, (*path, "answer"), attack.get("answer"), label="Reaktion", role="success")
            filename = attack.get("animation")
            if filename and self._attack_animation(body, filename, attack.get("name") or boss["name"]):
                continue
            if not self._video_actions(body, boss, attack):
                label = "Show clip" if self.overlay.display_language == "en" else "Clip einblenden"
                placeholder = self.overlay.small_button(body, label, None)
                placeholder.configure(state="disabled", takefocus=False, cursor="arrow")
                placeholder.pack(anchor="w", padx=4, pady=(3, 5))

    @staticmethod
    def _boss_reward_title(boss):
        return {"none": "Fundort", "progress": "Fundort & Fortschritt", "nearby": "Fundort"}.get(
            boss.get("rewardKind"), "Fundort & Belohnung")

    def _render_boss_reward(self, body, boss, line, *, compact=False):
        language = self.overlay.display_language
        location = area_label(boss["zone"], language)
        if self.overlay.section_available("lookup"):
            link = self.overlay.small_button(body, location + "  →", lambda: self.overlay.show_boss_area(boss))
            link.configure(anchor="w")
            link.pack(anchor="w", padx=4, pady=(3, 4))
        else:
            self._row(body, location)
        kind = boss.get("rewardKind", "reward")
        labels = {"drop": "Beute", "quest": "Questbelohnung", "progress": "Fortschritt", "nearby": "In der Nähe"}
        reward = boss.get("rewardText") or boss.get("reward")
        visible_reward = kind != "none" and line(body, ("rewardText",), reward, label=labels.get(kind, "Belohnung"))
        if not compact or not visible_reward:
            line(body, ("afterFight",), boss.get("afterFight"), label="Nach dem Sieg")

    def _render_boss_tldr(self, parent, boss, title, kind, show_translation, value, line):
        window = self.overlay
        card, _ = window.guide_now_card(parent, "TLDR")
        self._row(card, title, tone="danger", points=13, font=window.ui_font(13, "bold"))
        self._row(card, kind, tone="muted", points=10)
        if show_translation:
            self._row(card, "Hybridtext · Übersetzung ausstehend", tone="muted", points=9)
        quick = tuple((path, text) for path, text in self._boss_quick_lines(boss) if value(path, text))
        prep, plan, counter = (value((key,), boss.get(key)) for key in ("prep", "plan", "window"))
        if quick:
            path, text = quick[0]
            line(card, path, text, points=13, font=window.ui_font(13, "bold"))
        else:
            for index, attack in enumerate(boss.get("attacks") or ()):
                path = ("attacks", index)
                if not (value((*path, "tell"), attack.get("tell")) or value((*path, "answer"), attack.get("answer"))):
                    continue
                line(card, (*path, "tell"), attack.get("tell"), label="Signal")
                line(card, (*path, "answer"), attack.get("answer"), label="Reaktion", role="success")
                break
            else:
                if counter:
                    line(card, ("window",), boss.get("window"), label="Konter", role="success")
                elif plan:
                    line(card, ("plan",), boss.get("plan"))
                elif prep:
                    line(card, ("prep",), boss.get("prep"), first_sentence=True)

    def _render_boss_focus(self, parent, boss, title, kind, show_translation, value, line):
        window = self.overlay
        language = window.display_language
        english = language == "en"
        tr = lambda label: ui_text(label, language)
        boss_id = boss["id"]
        current_topic, compact_override = self.boss_focus_selection.get(boss_id, ("", None))
        compact = window.default_focus_compact if compact_override is None else compact_override
        attacks = boss.get("attacks") or ()
        prep, plan, counter, after_fight = (value((key,), boss.get(key)) for key in ("prep", "plan", "window", "afterFight"))
        self._render_boss_tldr(parent, boss, title, kind, show_translation, value, line)
        topics = []
        if prep:
            def preparation(body, compact):
                line(body, ("prep",), boss.get("prep"), first_sentence=compact)

            topics.append(("prep", "Vor dem Kampf", "Preparation" if english else "Vorbereitung", "inventory", "gameplay_title",
                           ". " in prep, preparation))

        if plan or counter:
            def tactics(body, compact):
                line(body, ("plan",), boss.get("plan"), first_sentence=compact)
                if not compact or not plan:
                    line(body, ("window",), boss.get("window"), label="Konter", role="success")

            topics.append(("plan", "Kampftaktik", "Tactics" if english else "Taktik", "detailed", "info",
                           bool(plan and (". " in plan or counter)), tactics))

        if attacks:
            variants = any(
                attack.get("phase") or (value(("attacks", index, "tell"), attack.get("tell"))
                                        and value(("attacks", index, "answer"), attack.get("answer")))
                for index, attack in enumerate(attacks)
            )
            topics.append(("attacks", "Angriffe & Phasen", "Attacks" if english else "Angriffe", "boss", "danger",
                           variants, partial(self._render_boss_attacks, boss=boss, line=line)))

        reward = value(("rewardText",), boss.get("rewardText") or boss.get("reward"))
        topics.append(("reward", self._boss_reward_title(boss), "Location" if english else "Fundort", "quest", "gold",
                       bool(after_fight and reward and boss.get("rewardKind") != "none"),
                       partial(self._render_boss_reward, boss=boss, line=line)))
        def select(topic, compact_override=None):
            self.boss_focus_selection[boss_id] = (topic, compact_override)
            window.update(window.app.state, force=True)

        grid = window.guide_topic_grid(parent)
        for index, (topic, label, short, icon, tone, variants, render) in enumerate(topics):
            selected = topic == current_topic
            window.guide_topic_button(grid, tr(label), icon, tone,
                                      partial(select, "" if selected else topic), index=index, selected=selected,
                                      short_label=short)
            if selected:
                action = detail_action(compact, language, partial(select, topic, not compact)) if variants else None
                header, body = window.guide_card(parent, tone, header_action=action, prominent_action=bool(action))
                header.configure(text=tr(label), state="disabled", takefocus=False, cursor="arrow",
                                 disabledforeground=header.cget("fg"))
                render(body, compact=compact)

    def render(self, parent, section, mode, level, *, campaign_section=""):
        if section == "boss" and not self.data:
            self._row(parent, "Guide-Daten konnten nicht geladen werden.")
            return
        if section == "boss":
            self.render_boss(parent, mode)
        else:
            self._render_build(parent, level, campaign_section=campaign_section)

    def render_boss(self, parent, mode, boss=None):
        language = self.overlay.display_language
        tr = lambda text: ui_text(text, language)
        if boss is None:
            boss = next((row for row in self.data["bosses"] if row["id"] == self.boss_id), None)
        if boss is None:
            self._row(parent, "This boss guide is unavailable." if language == "en" else
                      "Dieser Boss-Guide ist nicht verfügbar.", tone="muted")
            return
        boss = boss_text(boss, language)
        kind = tr("Pflichtboss") if boss.get("required") else tr("Optionaler Boss")
        boss_id = boss["id"]
        title = "⚔ BOSS · " + boss["name"]
        show_translation = language != "hybrid" and language not in BOSS_LANGUAGES.get(boss_id, {})
        terms = self.overlay.route_term_colors([boss])

        def value(path, original):
            return guide_edit("bossEdits", boss_id, *path).get(language, original)

        def line(parent, path, original, *, label="", role="quest", first_sentence=False, **options):
            edit = guide_edit("bossEdits", boss_id, *path)
            text = edit.get(language, original)
            if not text:
                return False
            if first_sentence and ". " in text:
                text = text.partition(". ")[0] + "."
            self.overlay.pack_message(parent, text, lead=tr(label) if label else "", lead_tone=role,
                                      term_colors=terms, manual_colors=self.overlay.editor_colors(edit),
                                      **options)
            return True

        if self.overlay.view_mode == "focus":
            self._render_boss_focus(parent, boss, title, kind, show_translation, value, line)
            return

        context = ("boss", boss_id)
        compact_text, detailed_text = self._boss_variant_text(boss, language)
        compact, switchable = detail_variant(
            compact_text, detailed_text, default_compact=mode != "basis",
            overrides=self.boss_detail_overrides, key=boss_id,
        )
        action = None
        if switchable:
            def toggle_detail():
                self.boss_detail_overrides[boss_id] = not compact
                self.overlay.refresh_guide()

            action = detail_action(compact, language, toggle_detail)
        # The main tile uses the same solid section card as the campaign view, with or without the detail switch.
        header, intro = self.overlay.guide_card(parent, "danger", section_icon="boss", header_action=action,
                                                prominent_action=bool(action))
        header.configure(text="BOSS · " + boss["name"], state="disabled", takefocus=False,
                         cursor="arrow", disabledforeground=header.cget("fg"))
        self._row(intro, kind, tone="muted", points=10)
        if show_translation:
            self._row(intro, tr("Hybridtext · Übersetzung ausstehend"), tone="muted", points=9)

        if not compact:
            if value(("prep",), boss.get("prep")):
                body = self._card(parent, context, "prep", "Vor dem Kampf", tone="gameplay_title", icon="inventory")
                line(body, ("prep",), boss.get("prep"))
            if value(("plan",), boss.get("plan")) or value(("window",), boss.get("window")):
                body = self._card(parent, context, "plan", "Kampftaktik", tone="info", icon="detailed")
                line(body, ("plan",), boss.get("plan"))
                line(body, ("window",), boss.get("window"), label="Konter", role="success")
            if boss.get("attacks"):
                body = self._card(parent, context, "attacks", "Angriffe & Phasen", tone="danger", icon="boss")
                self._render_boss_attacks(body, boss, line)
        elif compact_text:
            body = self._card(parent, context, "quick", "Kampf auf einen Blick", tone="info", icon="compact")
            for path, text in self._boss_quick_lines(boss):
                line(body, path, text, marker=True)
        body = self._card(parent, context, "reward", self._boss_reward_title(boss), tone="quest", icon="quest")
        self._render_boss_reward(body, boss, line)
        if not compact:
            self._source_card(parent, context, boss.get("sources") or ())

    def available_builds(self):
        return self.data.get("builds", [])

    def current_build(self, builds=None):
        if builds is None:
            builds = self.available_builds()
        return next((build for build in builds if build["id"] == self.overlay.app.build_id), None)

    @staticmethod
    def auto_stage(build, level):
        stages = build["stages"]
        eligible = (row for row in reversed(stages) if row["min_level"] <= min(level, 100))
        return max(eligible, key=lambda row: row["min_level"], default=min(stages, key=lambda row: row["min_level"]))

    def stage_for_level(self, build, level, campaign_section=""):
        stages = build["stages"]
        if self.build_id == build["id"] and self.stage_id:
            selected = next((row for row in stages if row["id"] == self.stage_id), None)
            if selected is not None:
                return selected
        return self.automatic_stage(build, level, campaign_section)[0]

    @classmethod
    def automatic_stage(cls, build, level, campaign_section):
        if campaign_section:
            stages = [stage for stage in build["stages"] if stage.get("guide_section") == campaign_section]
            if stages:
                return cls.auto_stage({"stages": stages}, level), "auto"
        stage = cls.auto_stage(build, level)
        if stage.get("manual_phase") or stage["min_level"] > 100:
            return stage, "manual"
        return stage, "preview" if stage["min_level"] > min(level, 100) else "auto"

    def _build_overview(self, body, build, language):
        english = language == "en"
        window = self.overlay
        switch = window.build_guide_button(body, "Switch build" if english else "Build wechseln",
                                           self._choose_another_build)
        switch.pack(anchor="w", padx=window.layout.px(4), pady=(0, window.layout.px(4)))
        if getattr(body, "see_through", False):
            switch.card_backdrop_color = window.theme.control
        parts = {key: editorial_lines(build, key, language) for key in BUILD_TOPICS}
        facts = guide_facts(build, language)
        author = build.get("author")
        recommendations = build.get("toolRecommendations")
        recommendations = ([tip for tip in recommendations if isinstance(tip, dict)]
                           if isinstance(recommendations, list) else [])
        title = build.get("guideTitle", "")
        tags = _profile_strings(build.get("buildTags"))
        class_notes = build.get("classNotes", "")
        fact_labels = {"playstyle": ("Spielstil", "Playstyle"), "budget": ("Budget", "Budget"),
                       "difficulty": ("Schwierigkeit", "Difficulty")}
        intro = []
        if title and title != build.get("name"):
            intro.append((title, {"tone": "gold", "points": 12}))
        if author:
            intro.append((author, {"points": 10, "lead": "Author" if english else "Autor"}))
        if tags:
            intro.append((" · ".join(tags), {"points": 10, "tone": "muted"}))
        if not (author or facts or any(parts.values()) or recommendations or class_notes):
            intro.append(("No build description saved." if english else "Keine Build-Beschreibung hinterlegt.",
                          {"tone": "muted"}))
        intro.extend((line, {}) for line in parts["overview"])
        intro.extend((value, {"points": 10, "lead": fact_labels[key][english]}) for key, value in facts.items())
        if intro:
            tile = self._tile(body)
            for text, options in intro:
                self._row(tile, text, **options)
        if class_notes:
            tile = self._tile(body)
            self._row(tile, display_label(("Klassen-Notizen", "Klassen-Notizen", "Class notes"), language), tone="gold")
            for line in class_notes.splitlines():
                self._row(tile, line)
        for key, glyph in (("strengths", "+"), ("weaknesses", "−")):
            if not parts[key]:
                continue
            tile = self._tile(body)
            group = tk.Frame(tile, bg=tile.guide_card_color)
            group.pack(fill="x", padx=self.overlay.layout.px(4),
                       pady=(0 if tile is not body else self.overlay.layout.px(5), 0))
            tk.Frame(group, bg=self.overlay.divider_color, width=self.overlay.layout.px(2)).pack(side="left", fill="y")
            content = tk.Frame(group, bg=tile.guide_card_color)
            content.guide_card_color = tile.guide_card_color
            content.pack(side="left", fill="x", expand=True, padx=self.overlay.layout.px(3))
            tk.Label(content, text=f"{glyph}  {BUILD_TOPICS[key][english]}", anchor="w",
                     bg=tile.guide_card_color, fg=self.overlay.theme.text,
                     font=self.overlay.ui_font(11, "bold"), padx=0).pack(fill="x")
            for line in parts[key]:
                self._row(content, line)
        if recommendations:
            self._build_recommendations(body, build["id"], recommendations, language)

    def open_planner_website(self, url=BUILD_PLANNER_URL):
        window = self.overlay
        try:
            if webbrowser.open(url):
                return
        except webbrowser.Error:
            pass
        window.flash("Could not open the browser." if window.app.language == "en"
                     else "Der Browser konnte nicht geöffnet werden.")

    def _build_recommendations(self, body, build_id, recommendations, language):
        from poe2_build_editorial import LANG_ORDER
        from poe2_regex import LIMIT, available, fresh, query_length, search_query, type_names
        from poe2_regex_ui import copy_regex
        from poe2_shared_content import CAMPAIGN, SHARED

        english = language == "en"
        client = "de" if language == "de" else "en"
        campaign = SHARED.current(CAMPAIGN)
        locations = {row["id"]: area_label(row["zones"][0], language) for row in campaign["pages"] if row["zones"]}
        locations.update({"atlas-entry": "First maps" if english else "Erste Karten",
                          "atlas": "Tablet farming" if english else "Tablet-Farming"})
        visits = {"first": ("Beim ersten Besuch", "On your first visit"),
                  "return": ("Beim nächsten Händlerbesuch", "On a return visit"),
                  "any": ("Bei jedem Besuch", "On any visit")}
        label = "Gear recommendations" if english else "Ausrüstungsempfehlungen"
        content = self._card(body, ("build", build_id), "recommendations", label, tone="build")
        bases = type_names("Vendor", client)
        for tip in recommendations:
            where = plain_guide_text(tip.get("where"))
            title = locations.get(where, "")
            when = visits.get(plain_guide_text(tip.get("when")))
            if when and where not in {"atlas", "atlas-entry"}:
                title = " · ".join(filter(None, (title, when[english])))
            texts = tip.get("text")
            if isinstance(texts, dict):
                text = next((line for lang in LANG_ORDER[language] if (line := plain_guide_text(texts.get(lang)))), "")
            else:
                text = plain_guide_text(texts)
            self._row(content, text, lead=title)

            base, mods = tip.get("base"), tip.get("mods")
            if not isinstance(base, str) or base not in bases or not isinstance(mods, list) or not mods:
                continue
            profile = fresh()
            profile["types"] = [base]
            known = {mod["id"]: mod for mod in available(profile).values()}
            selected = [known[mod] for mod in mods if isinstance(mod, str) and mod in known]
            if len(selected) != len(mods):
                continue
            self._row(content, " · ".join([bases[base], *(mod[client] for mod in selected)]), points=10, tone="muted")
            if not all(mod.get(client + "Pattern") for mod in selected):
                continue
            profile["rules"] = [{"key": mod["en"], "use": "want", "min": 0} for mod in selected]
            query = search_query(profile, client)
            if query_length(query) <= LIMIT:
                button = self.overlay.small_button(content, "Copy regex" if english else "Regex kopieren",
                                                   partial(copy_regex, self.overlay, query, language))
                button.pack(anchor="w", padx=self.overlay.layout.px(4), pady=(0, self.overlay.layout.px(4)))

    @staticmethod
    def _wrap_build_button(button, inset, *, fonts=()):
        def fit(event):
            width = max(1, event.width - inset)
            if fonts:
                caption = button.cget("text")
                font = next((font for font in fonts if font.measure(caption) <= width), fonts[-1])
                if str(button.cget("font")) != str(font):
                    button.configure(font=font)
            if button.winfo_pixels(button.cget("wraplength")) != width:
                button.configure(wraplength=width)

        button.bind("<Configure>", fit, add="+")

    def _build_button(self, parent, label, icon, command, *, class_name=""):
        window = self.overlay
        theme = window.theme
        button = window.small_button(parent, label, command)
        fill = window._card_surface(theme.control)
        button.card_backdrop_color = theme.control
        button.configure(bg=fill, activebackground=window._card_surface(theme.active),
                         highlightbackground=window._card_border(theme.edge) or fill)
        if window.card_background != "opaque":
            button.configure(relief="flat", overrelief="flat")
        if icon is None:
            return button
        size = window.layout.content_px(18 if class_name else 15)
        photo = build_class_photo(button, class_name, size)
        if photo is None:
            window._set_hud_icon(button, icon, size, theme.accent)
        else:
            button.configure(image=photo)
            button.hud_icon = photo
        button.configure(compound="left", anchor="w")
        return button

    def _build_heading(self, parent, build):
        window, app = self.overlay, self.overlay.app
        en = app.language == "en"
        key = build["id"]
        local = key in app.build_import_store.plans
        source = ("Local" if en else "Lokal") if local else ""
        px = window.layout.px
        tk.Frame(parent, bg=window.divider_color, height=px(1)).pack(fill="x", pady=(px(7), 0))
        title_row = window._favorite_heading(parent, ("builds", key), build["name"], with_content=True)
        overview = self.build_topic == "overview"
        caption = " · ".join(filter(None, (build["name"], build_creator(build), source)))
        heading = window.build_guide_button(title_row, f"{caption}  {'▴' if overview else '▾'}",
                                            lambda: self._open_build_page(None if overview else "overview"),
                                            selected=overview)
        heading.configure(font=window.build_guide_font(14, "bold", heading=True), compound="left",
                          anchor="center" if window.desktop_mode else "w",
                          justify="center" if window.desktop_mode else "left", width=1, padx=px(6), pady=px(5))
        icon_size = window._icon_pixels(28)
        photo = build_class_photo(heading, build_entry_class(build), icon_size)
        if photo:
            heading.configure(image=photo)
            heading.hud_icon = photo
        # Close and, for planner players, "open in Blueprint" share one group beside the heading.
        actions = tk.Frame(title_row, bg=title_row.cget("bg")) if window.desktop_mode else title_row
        label = "Close build" if en else "Build schließen"
        close = self.build_close_button = window.build_guide_button(actions, label, app.close_build_guide)
        size = window._icon_pixels(18)
        window._set_hud_icon(close, "close", size, window.theme.text)
        close.configure(compound="none", width=size + 2 * px(6), padx=0, pady=0)
        blueprint = None
        if window.allows("experimental"):
            label = "Open in Blueprint planner" if en else "Im Blueprint-Planer öffnen"
            blueprint = self.build_blueprint_button = window.build_guide_button(
                actions, label, lambda: app.open_build_in_blueprint(*window.build_reference_context))
            window._set_hud_icon(blueprint, "blueprint", size, window.theme.text)
            blueprint.configure(compound="none", width=size + 2 * px(6), padx=0, pady=0)
        if window.desktop_mode:
            title_row.configure(bg=heading.cget("bg"))
            for favorite in title_row.pack_slaves():
                favorite.pack_forget()
                favorite.grid(row=0, column=4, sticky="e")
            title_row.columnconfigure((0, 4), uniform="build_favorite")
            title_row.columnconfigure((1, 3), uniform="build_close")
            title_row.columnconfigure(2, weight=1)
            heading.grid(row=0, column=2, sticky="ew")
            actions.configure(bg=heading.cget("bg"))
            actions.grid(row=0, column=3, sticky="nsew")
        close.pack(side="right", fill="y", padx=(px(2), 0))
        if blueprint is not None:
            blueprint.pack(side="right", fill="y", padx=(px(2), 0))
        if not window.desktop_mode:
            heading.pack(side="left", fill="x", expand=True)
        self._wrap_build_button(heading, window.layout.px(18) + (icon_size if photo else 0))
        self._build_stamp(parent, build)
        rule = tk.Frame(parent, bg=window.divider_color, height=px(1))
        rule.pack(fill="x", pady=(0, px(8)))

    def _build_stamp(self, parent, build):
        """A small line under the title, styled like the market's price stand: when the open build last changed
        and, for a website guide, when the Runbook last asked the website for a newer version."""
        window = self.overlay
        texts = self._build_stamp_texts(build["id"])
        if texts is None:
            return
        px = window.layout.px
        label = self.build_stamp = tk.Label(parent, bg=window.hud_bg, fg=mix_color(window.theme.text, window.hud_bg, .18),
                                            font=window.ui_font(8), bd=0, padx=px(2), pady=px(1), anchor="e",
                                            justify="right", text=texts[0][0])
        label.build_id, label.texts = build["id"], texts
        label.bind("<Configure>", lambda event: self._fit_build_stamp(label, event.width))
        label.pack(fill="x", pady=(px(1), px(2)))

    def _build_stamp_texts(self, key):
        """[(text, width)] from the full line to the shortest, None without a time."""
        window, app = self.overlay, self.overlay.app
        stamp, checked = app.build_updated(key)
        if stamp is None:
            return None
        en = app.language == "en"
        changed = (f"{'Updated' if en else 'Geändert'} "
                   + datetime.fromtimestamp(stamp).strftime("%Y-%m-%d · %H:%M" if en else "%d.%m.%Y · %H:%M"))
        lines = [changed]
        if checked is not None:
            lines.insert(0, f"{changed} · {'Checked' if en else 'Geprüft'} {datetime.fromtimestamp(checked):%H:%M}")
        font = window.ui_font(8)
        return [(text, font.measure(text)) for text in lines]

    def _fit_build_stamp(self, label, width):
        available = max(1, width - 2 * self.overlay.layout.px(2))
        text = next((text for text, length in label.texts if length <= available), label.texts[-1][0])
        if label.cget("text") != text or label.cget("wraplength") != available:
            label.configure(text=text, wraplength=available)

    def update_build_stamp(self):
        """Show the time of the latest website check on the open build's line."""
        label = getattr(self, "build_stamp", None)
        if label is None or not label.winfo_exists():
            return
        texts = self._build_stamp_texts(label.build_id)
        if texts:
            label.texts = texts
            self._fit_build_stamp(label, label.winfo_width() if label.winfo_ismapped() else 10 ** 6)

    def _build_choices(self, parent, builds, *, manage_local=False):
        window, app = self.overlay, self.overlay.app
        en = app.language == "en"
        origins = {"own": ("Eigener Build", "Own build"), "imported": ("Importiert", "Imported"),
                   "local": ("Lokal", "Local")}
        for build in builds:
            key = build["id"]
            local = key in app.build_import_store.plans and key not in app.bundled_plans
            prefix = origins[app.build_import_store.origins.get(key, "local")][en] if local else ""
            label = " · ".join(filter(None, (prefix, build["name"], build.get("author"))))
            row = window._favorite_heading(parent, ("builds", key), build["name"], with_content=True)
            if local and manage_local:
                delete = self._build_button(row, "Delete" if en else "Löschen", None,
                                            lambda key=key: app.confirm_delete_imported_build(key, window.window))
                delete.pack(side="right", padx=(window.layout.px(4), 0))
            button = self._build_button(row, label, "build", lambda key=key: app.show_build_guide(key),
                                        class_name=build_entry_class(build))
            button.configure(justify="left")
            button.pack(side="left", fill="x", expand=True, pady=(0, window.layout.px(3)))
            self._wrap_build_button(button, window.layout.px(36))

    def render_build_browser(self, parent, class_name=None):
        app = self.overlay.app
        language = app.language
        en = language == "en"
        builds = self.available_builds()
        if class_name:
            names = {class_name.casefold(), BUILD_BROWSER_CLASS_DE.get(class_name, class_name).casefold()}
            builds = [build for build in builds if build_entry_class(build).casefold() in names]
        if builds:
            self._build_choices(parent, builds, manage_local=class_name is None)
        elif class_name:
            label = "No builds for this class yet." if en else "Für diese Klasse gibt es noch keine Builds."
            self._row(parent, label, tone="muted")
        else:
            label = "No builds saved." if en else "Keine Builds gespeichert."
            self._row(parent, label, tone="muted")

    def _render_build(self, parent, level, *, campaign_section=""):
        window = self.overlay
        language = window.app.language
        english = language == "en"
        self.build_close_button = self.build_blueprint_button = None
        build = self.current_build()
        if not build:
            self.build_id = self.stage_id = ""
            self.build_topic = None
            self.build_phases_expanded = False
            window.build_reference_context = ()
            window.build_gem_ids = ()
            window._favorite_heading(parent, ("menu", "build"), "Build guide" if english else "Build-Guide")
            choose = "Choose build" if english else "Build auswählen"
            # The same ways in as the Builds menu, so nobody has to switch menus to start a build.
            tiles = [(choose, "build", None, lambda: window.app.open_lookup("builds", subcategory="all"))]
            if window.experience_level != "first_steps":
                tiles.append(("Web planner" if english else "Web-Planer", "external", None,
                              self.open_planner_website))
            if window.allows("experimental"):
                tiles.append(("Blueprint planner" if english else "Blueprint-Planer", "blueprint", None,
                              lambda: window.app.open_build_import_interface()))
            tiles.append(("Import build" if english else "Build importieren", "import", None,
                          lambda: window.app.import_build()))
            if window.allows("campaign_tools"):
                tiles.append(("PoB2 converter" if english else "PoB2-Konverter", "switch", None,
                              lambda: window._open_lookup_tool("pob-converter")))
            window._lookup_tiles(parent, tuple(tiles))
            return
        if self.build_id != build["id"]:
            self.build_id = build["id"]
            self.stage_id = ""
            self.build_topic = None
            self.build_phases_expanded = False
        stages = build["stages"]
        if self.stage_id and not any(row["id"] == self.stage_id for row in stages):
            self.stage_id = ""
        selected = self.stage_for_level(build, level, campaign_section)
        stage = stage_view(selected, language, keep_references=True)
        self.overlay.build_reference_context = (build["id"], stage["id"])
        self.overlay.build_gem_ids = phase_gem_ids(stage)
        context = ("build", build["id"], stage["id"])
        upgrades = _stage_upgrades(build, stage)
        tasks = self._build_tasks(context, stage, upgrades, language)
        tiles = self._build_tiles_for_stage(build, context, stage, upgrades, tasks, language)
        if self.build_topic != "overview" and self.build_topic not in tiles:
            self.build_topic = None
        self._build_heading(parent, build)
        automatic, selection_mode = self.automatic_stage(build, level, campaign_section)
        self._build_phase_picker(parent, stages, selected, automatic, selection_mode, language)
        if self.build_phases_expanded:
            return
        if self.build_topic:
            if self.build_topic == "overview":
                title = "Build overview" if english else "Build-Überblick"
                render = partial(self._build_overview, build=build, language=language)
            else:
                title, _, render, _, _ = tiles[self.build_topic]
            action = self._open_build_page
            if self.build_topic != "overview" and getattr(window, "build_from_lookup", False):
                action = partial(window.select_guide_section, "lookup")
            back = ("← Back" if english else "← Zurück", action)
            # The page itself has no surface: every section below the header is a tile of its own.
            render(self._card(parent, context, self.build_topic, title, tone="build", pinned=True,
                              header_action=back, see_through=True))
            return
        self._build_now(parent, tasks, english, note=stage.get("nowNote", ""))
        self._render_build_tiles(parent, tiles, build_planner_url(build, language))

    def _phase_caption(self, stage, language):
        """Phase names come from imported guides; German mode shows the German game names there too."""
        label = phase_label(stage, language)
        tips = getattr(self.overlay.app, "term_tips", None)
        return tips.build_markup(label, phase_gem_ids(stage))[0] if tips and language == "de" else label

    def _build_phase_picker(self, parent, stages, selected, automatic, selection_mode, language):
        window = self.overlay
        px = window.layout.px
        modes = {"auto": ("Auto", "Auto"), "preview": ("Vorschau", "Preview"), "manual": ("Phase wählen", "Select phase")}
        auto_caption = f"{modes[selection_mode][language == 'en']} · {self._phase_caption(automatic, language)}"
        active = stages.index(selected)
        # The vertical HUD shows the picker in its header, beside the area name, to keep the page low.
        holder = getattr(window, "page_controls", None)
        in_header = holder is not None and window.showing_vertical_reader_close
        row = tk.Frame(holder if in_header else parent, name="build_phase_picker", bg=window.hud_bg, width=1)
        row.pack(fill="x", pady=(0, 0 if in_header else px(9)))
        row.columnconfigure(1, weight=1)
        caption = self._phase_caption(selected, language) if self.stage_id else auto_caption
        selector = window.build_guide_button(row, f"{caption}  {'▴' if self.build_phases_expanded else '▾'}",
                                             self._toggle_build_phases, selected=True, outlined=True)
        fonts = tuple(window.build_guide_font(points, "bold") for points in (11, 10, 9))
        selector.configure(font=fonts[0], width=1, justify="center",
                           padx=px(4), pady=px(3))
        selector.guide_surface.grid(row=0, column=1, sticky="nsew")
        self._phase_focus_target = selector
        for event in ("<Return>", "<KP_Enter>", "<space>"):
            selector.bind(event, self._phase_key)
        if not self.build_phases_expanded:
            selector.bind("<Down>", self._phase_key)
        self._wrap_build_button(selector, px(12), fonts=fonts)
        if window.desktop_mode:
            for event in WHEEL_EVENTS:
                selector.bind(event, window.scroll_guide)
                selector.guide_surface.bind(event, window.scroll_guide)

        if len(stages) > 1:
            row.columnconfigure((0, 2), minsize=window._icon_pixels(34), uniform="phase_arrows")
            arrows = (("‹", "back", 0, active - 1, (0, px(6))), ("›", "forward", 2, active + 1, (px(6), 0)))
            for glyph, icon, column, index, gap in arrows:
                available = 0 <= index < len(stages)
                button = window.build_phase_arrow(row, glyph, icon, available,
                                                  lambda index=index: self._pick_stage(stages[index]["id"]))
                button.guide_surface.grid(row=0, column=column, sticky="nsew", padx=gap)
                for event in ("<Return>", "<KP_Enter>", "<space>"):
                    button.bind(event, self._phase_key)
                if window.desktop_mode:
                    for event in WHEEL_EVENTS:
                        button.bind(event, window.scroll_guide)
                        button.guide_surface.bind(event, window.scroll_guide)
        if in_header:
            window._dock_header_bar(holder)

        if self.build_phases_expanded:
            choices = tk.Frame(parent, name="build_phase_choices", bg=window.hud_bg, width=1)
            choices.pack(fill="x")
            entries = [("", auto_caption), *((stage["id"], self._phase_caption(stage, language)) for stage in stages)]
            for index, (stage_id, label) in enumerate(entries):
                current = stage_id == self.stage_id
                button = window.build_guide_button(choices, f"✓  {label}" if current else label,
                                                   lambda stage_id=stage_id: self._pick_stage(stage_id), selected=current)
                button.configure(width=1, anchor="w", justify="left", padx=px(4), pady=px(1))
                button.pack(fill="x", pady=(0, px(2)))
                self._wrap_build_button(button, px(12))
                if current:
                    self._phase_focus_target = button
                if index:
                    button.bind("<Up>", lambda event: event.widget.tk_focusPrev().focus_set() or "break")
                if index + 1 < len(entries):
                    button.bind("<Down>", lambda event: event.widget.tk_focusNext().focus_set() or "break")
                for event in ("<Return>", "<KP_Enter>", "<space>", "<Escape>"):
                    button.bind(event, self._phase_key)
            selector.bind("<Escape>", self._phase_key)

    def _phase_key(self, event):
        if event.keysym == "Escape":
            self._toggle_build_phases()
        else:
            event.widget.invoke()
        # A phase change rebuilds the reader, including the focused button.
        self._phase_focus_target.focus_set()
        return "break"

    def _toggle_build_phases(self, _event=None):
        self.build_phases_expanded = not self.build_phases_expanded
        self.overlay.refresh_guide()

    def _open_build_page(self, topic=None):
        self.build_phases_expanded = False
        self.build_topic = topic
        self.overlay.refresh_guide()

    def _choose_another_build(self):
        self.build_topic = None
        self.overlay._lookup_home()

    @staticmethod
    def _build_tasks(context, stage, upgrades, language):
        # Keep the same keys existing profiles have saved. A loadout or gear note alone is not a task.
        role = "quick" if stage["next"] == stage["quick"] else "next"
        first = hud_check_id(*context, role)
        return {
            "next": [(line, hud_check_id(*context, role, index) if index else first)
                     for index, line in enumerate(stage["nextSteps"]) if line != stage.get("reference_next")],
            "quests": [(line, hud_check_id(*context, "quests", index)) for index, line in enumerate(stage["quests"])],
            "craft": [(row["body"].get(language, row["body"]["de"]), hud_check_id(*context, "upgrade", index))
                      for index, row in enumerate(upgrades)],
        }

    def _build_now(self, parent, groups, english, *, note=""):
        window = self.overlay
        checks = window.app.checklist["checked"] if window.app.checklist_enabled else {}
        tasks = [task for group in groups.values() for task in group]
        remaining = [(text, task) for text, task in tasks if not checks.get(task)]
        progress = ""
        if tasks and window.app.checklist_enabled:
            count = f"{len(tasks) - len(remaining)} / {len(tasks)}"
            progress = f"{count} phase tasks done" if english else f"{count} Aufgaben dieser Phase erledigt"
        body, _ = window.guide_now_card(parent, "Now" if english else "Jetzt", tone="build", progress=progress)
        if not tasks:
            if note:
                self._row(body, note, points=13, font=window.build_guide_font(13, "bold"))
            else:
                label = "This phase has no written tasks." if english else "Für diese Phase sind keine Aufgaben hinterlegt."
                self._row(body, label, tone="muted")
            return
        if not remaining:
            label = "All phase tasks checked off." if english else "Alle Aufgaben dieser Phase sind abgehakt."
            self._row(body, label, tone="success")
            return
        current, check_id = remaining[0]
        self._row(body, current, points=13, font=window.build_guide_font(13, "bold"))
        if len(remaining) > 1:
            self._row(body, remaining[1][0], tone="muted", points=10, lead="Next" if english else "Danach")
        if window.app.checklist_enabled:
            def confirm():
                if window.app.check_item(check_id, True):
                    window.refresh_guide()

            window.guide_now_actions(body, english, confirm)

    def _build_phase_profile(self, build, stage_id, language, body):
        window = self.overlay
        theme = window.theme
        px = window.layout.px
        english = language == "en"
        phases = build["stages"]
        unrated = "Not rated" if english else "Nicht bewertet"

        def score_text(score):
            number = f"{score:.1f}"
            return (number if english else number.replace(".", ",")) + "/5"

        def select_with_keyboard(event):
            event.widget.invoke()
            self._phase_graph_focus.focus_set()
            return "break"

        page = body
        body = self._tile(page)
        self._row(body, "Strength across phases" if english else "Stärke im Phasenverlauf", tone="gold")
        chart = FlowRow(body, bg=body.guide_card_color, gap=px(3), distribute=True)
        chart.pack(fill="x", pady=(px(3), px(6)))
        track, filled = window._card_surface(theme.field_color), theme.accent
        width, height = px(10), px(34)
        for index, phase in enumerate(phases, 1):
            assessment = phase.get("assessment")
            if not isinstance(assessment, dict):
                assessment = {}
            scores = []
            for key, _, _ in PHASE_RATINGS:
                value = assessment.get(key)
                scores.append(value if type(value) is int and 1 <= value <= 5 else None)
            total = sum(scores) / len(scores) if None not in scores else None
            rating = score_text(total) if total is not None else unrated
            selected = phase["id"] == stage_id
            button = window.small_button(chart, str(index), partial(self._pick_stage, phase["id"]))
            bar = tk.PhotoImage(master=button, width=width, height=height)
            bar.put(track, to=(0, 0, width, height))
            if total is not None:
                bar.put(filled, to=(0, height - round(height * total / 5), width, height))
            button.phase_graph_bar = bar
            button.configure(image=bar, compound="top", padx=px(2), pady=px(2), bd=0, relief="flat",
                             bg=body.guide_card_color, fg=filled if selected else theme.text,
                             highlightthickness=px(1), highlightcolor=theme.text,
                             highlightbackground=filled if selected else track)
            button.bind("<Return>", select_with_keyboard)
            button.bind("<KP_Enter>", select_with_keyboard)
            button.bind("<space>", select_with_keyboard)
            label = self._phase_caption(phase, language)
            if tips := getattr(window.app, "term_tips", None):
                button.detail_at_point = lambda _x, _y, key=phase["id"], label=label, rating=rating: (
                    key, (label, rating))
                tips.register(button)
            if selected:
                self._phase_graph_focus = button
                active = assessment, scores, rating, f"{index} / {len(phases)} · {label}"

        assessment, scores, rating, caption = active
        body = self._tile(page)
        self._row(body, caption, lead="Phase", points=10)
        self._row(body, rating, lead="Overall" if english else "Gesamt", points=11)
        meters = tk.Frame(body, bg=body.guide_card_color)
        meters.pack(fill="x", pady=(px(2), px(4)))
        meters.columnconfigure(1, weight=1)
        for index, ((_, german, english_label), score) in enumerate(zip(PHASE_RATINGS, scores)):
            label = tk.Label(meters, text=english_label if english else german, anchor="w", padx=0,
                             bg=body.guide_card_color, fg=theme.text, font=window.ui_font(10))
            label.grid(row=index, column=0, sticky="w", padx=(0, px(6)))
            meter = tk.Frame(meters, bg=track, height=px(5))
            meter.grid(row=index, column=1, sticky="ew")
            if score is not None:
                tk.Frame(meter, bg=filled).place(relwidth=score / 5, relheight=1)
            tk.Label(meters, text=f"{score}/5" if score is not None else "–", padx=0, fg=theme.text,
                     bg=body.guide_card_color, font=window.ui_font(10)).grid(row=index, column=2, padx=(px(6), 0))

        for values, labels in ((build.get("buildTags"), ("Merkmale des Builds", "Build tags")),
                               (assessment.get("tags"), ("Merkmale dieser Phase", "Phase tags"))):
            if tags := _profile_strings(values):
                tags = [PHASE_TAGS.get(tag, (tag, tag))[language != "de"] for tag in tags]
                self._row(body, ", ".join(tags), lead=labels[english], points=10)
        for key, labels in (("strengths", ("Stärken", "Strengths")), ("weaknesses", ("Schwächen", "Weaknesses"))):
            notes = assessment.get(key)
            if not isinstance(notes, dict):
                continue
            options = (_profile_strings(notes.get(lang)) for lang in LANG_ORDER[language])
            lines = next(filter(None, options), ())
            if lines:
                tile = self._tile(page)
                self._row(tile, labels[english], tone="gold", points=10)
                for line in lines:
                    self._row(tile, line)

    def searchable_build_sections(self, language):
        builds = tuple(self.available_builds())
        cached = getattr(self, "_build_search_index", None)
        if cached and cached[0] == language and len(builds) == len(cached[1]) and all(
                current is previous for current, previous in zip(builds, cached[1])):
            return cached[2]
        entries = []
        for build in builds:
            for raw_stage in build["stages"]:
                stage = stage_view(raw_stage, language, keep_references=True)
                context = ("build", build["id"], stage["id"])
                upgrades = _stage_upgrades(build, stage)
                tasks = self._build_tasks(context, stage, upgrades, language)
                tiles = self._build_tiles_for_stage(build, context, stage, upgrades, tasks, language, search_terms=True)
                for topic, (title, _, _, terms, _) in tiles.items():
                    phase = self._phase_caption(raw_stage, language)
                    subtitle = " · ".join(filter(None, (build["name"], phase)))
                    entries.append(make("build-section", title, (build["id"], stage["id"], topic),
                                        details=(subtitle,), aliases=(plain_guide_text(term) for term in terms)))
        self._build_search_index = language, builds, entries
        return entries

    def _build_tiles_for_stage(self, build, context, stage, upgrades, tasks, language, *, search_terms=False):
        english = language == "en"
        tiles = {}

        def add(key, title, icon, render, terms, *, artwork=""):
            tiles[key] = (title, icon, render, terms, artwork or BUILD_TILE_ART.get(key, ""))

        if tasks["next"]:
            title = "Tasks" if english else "Aufgaben"
            add("next", title, "checklist", partial(self._build_task_rows, tasks["next"]),
                [line for line, _ in tasks["next"]])

        loadout = stage_loadout(stage, language)
        assigned_gems = tuple(gem for group in loadout.gems for gem in (group.skill, *group.sockets))
        equipped = {(gem.kind, gem.id or gem.name.casefold()) for gem in assigned_gems}
        references = {}
        for ref in stage.get("gemReferences") or ():
            if not isinstance(ref, dict):
                continue
            kind = "support" if ref.get("kind") == "support" else "skill"
            gem = resolve_asset(kind, ref, language)
            if gem is None:
                continue
            key = gem.kind, gem.id or gem.name.casefold()
            if gem.note or key not in equipped:
                references.setdefault((*key, gem.note), gem)
        references = tuple(references.values())
        blocks = [block for block in stage.get("guideBlocks", ()) if isinstance(block, dict) and block.get("text")]
        block_texts = {block["text"] for block in blocks}

        def topic_blocks(topic):
            return [block for block in blocks if block.get("topic") == topic]

        def block_terms(topic):
            return [text for block in topic_blocks(topic) for text in (block.get("title", ""), block["text"]) if text]

        playstyle = [line for line in stage["playstyle"] if line != stage["next"]]
        if note := stage.get("reference_next"):
            playstyle.append(note)
        playstyle = [line for line in playstyle if plain_guide_text(line) not in block_texts]
        if playstyle or topic_blocks("playstyle"):
            title = "How to play" if english else "Spielweise"
            skill_icon = next((group.skill.icon for group in loadout.gems if group.skill.icon), "")
            add("playstyle", title, "build", partial(self._build_topic, topic_blocks("playstyle"), playstyle),
                [*playstyle, *block_terms("playstyle")], artwork=skill_icon)

        def asset_names(asset):
            record = asset.record or {}
            return (asset.name, record.get("name", ""), record.get("de", ""), asset.note)

        loadout_terms = {
            "skills": [text for gem in (*assigned_gems, *references) for text in asset_names(gem)],
            "craft": [text for item in loadout.items for text in (
                slot_label(item.slot, language), *(asset_names(item.item) if item.item else ()),
                item.goal, item.base, item.mod)],
            "passives": [text for path in loadout.passives for node in path.nodes for text in asset_names(node)],
        } if search_terms else {}
        sections = (
            ("skills", ("Fertigkeiten & Supports", "Skills & Supports", "Skills & supports"), "gem", loadout.gems),
            ("craft", ("Ausrüstung & Crafting", "Gear & Crafting", "Gear & crafting"), "inventory", loadout.items),
            ("passives", ("Passivbaum & Aszendenz", "Passives & Ascendancy", "Passives & ascendancy"), "passive",
             loadout.passives),
        )
        for key, labels, icon, structured in sections:
            lines = [line for line in dict.fromkeys(stage.get(key, [])) if plain_guide_text(line) not in block_texts]
            tree_url = loadout.tree_url if key == "passives" else ""
            if key == "craft":
                lines = [line for line in lines if line != stage["next"]]
            gem_references = references if key == "skills" else ()
            if lines or structured or tree_url or gem_references or topic_blocks(key) or (key == "craft" and upgrades):
                render = partial(self._build_loadout_body, context, key, structured, tree_url, stage.get("passiveSetup"),
                                 lines, upgrades, tasks["craft"], language, gem_references=gem_references,
                                 blocks=topic_blocks(key), stage=stage)
                terms = [*labels, *lines, *loadout_terms.get(key, ()), *block_terms(key)]
                if key == "craft":
                    terms.extend(line for line, _ in tasks["craft"])
                add(key, display_label(labels, language), icon, render, terms)
            if key == "skills" and (rotation := self._rotation_rows(stage, block_texts, language)):
                title = display_label(("Fertigkeitsrotation", "Skillrotation", "Skill rotation"), language)
                first = next((ident for steps in stage.get("rotations", {}).values() for step in steps
                              for ident in step.get("skills", ())), "")
                art = resolve_asset("skill", {"id": first}, language) if first else None
                add("rotation", title, "gem", partial(self._build_rotation, rotation),
                    [title, *(text for heading, rows in rotation
                              for text in (heading, *(" ".join(row) for row in rows)))],
                    artwork=art.icon if art and art.icon else "")

        if tasks["quests"]:
            add("quests", PHASE_TOPICS["quests"][english], "quest",
                partial(self._build_task_rows, tasks["quests"]), [line for line, _ in tasks["quests"]])
        if stage["why"]:
            add("why", PHASE_TOPICS["why"][english], "detailed", partial(self._build_lines, stage["why"]), stage["why"])
        if _profile_strings(build.get("buildTags")) or any(
                isinstance(assessment := phase.get("assessment"), dict) and assessment for phase in build["stages"]):
            title = "Build strength by phase" if english else "Build-Stärke je Phase"
            add("phase-profile", title, "detailed", partial(self._build_phase_profile, build, stage["id"], language),
                [title, "Phasengraph", "Phase ratings", *(row[2 if english else 1] for row in PHASE_RATINGS)])
        if build.get("glossary"):
            title = ui_text("Begriffe erklären", language)
            add("glossary", title, "learn", partial(self._build_glossary, build["glossary"]),
                [text for pair in build["glossary"].items() for text in pair])
        sources = self.data.get("sources", {})
        cited = tuple(dict.fromkeys(code for code in (*stage.get("sources", ()), *build.get("sources", ()))
                                    if code in sources))
        if cited and (build.get("website_guide") or stage.get("assessment")):
            add("sources", "Sources" if english else "Quellen", "external",
                partial(self._render_source_links, sources=cited), [sources[code]["label"] for code in cited])
        return tiles

    def _render_build_tiles(self, parent, tiles, planner_url):
        window = self.overlay
        matches = [(key, title, icon, artwork, partial(self._open_build_page, key))
                   for key, (title, icon, _, _, artwork) in tiles.items()]
        if planner_url:
            title = "Open in web planner" if window.app.language == "en" else "Im Build-Planer öffnen"
            matches.append(("web", title, "external", BUILD_TILE_ART["web"], partial(self.open_planner_website, planner_url)))
        if not matches:
            return

        px = window.layout.px
        tk.Frame(parent, bg=window.divider_color, height=px(1)).pack(fill="x", pady=(0, px(8)))
        topics = window.guide_topic_grid(parent, responsive=True, inset=0)
        for index, (key, title, icon, artwork, action) in enumerate(matches):
            short_label = display_label(BUILD_TILE_SHORT_LABELS.get(key, ("", "", "")), window.app.language)
            window.guide_topic_button(topics, title, icon, "build", action,
                                      index=index, short_label=short_label, artwork=artwork)

    def _build_rows(self, lines, body):
        for line in lines:
            self._row(body, line)

    def _build_lines(self, lines, body):
        """Guide lines without a section title: together in one tile."""
        if lines:
            self._build_rows(lines, self._tile(body))

    def _build_topic(self, blocks, lines, body):
        self._build_blocks(body, blocks)
        self._build_lines(lines, body)

    def _build_blocks(self, body, blocks):
        """The guide's titled sections; prioritised lists first, long lists folded."""
        for block in sorted(blocks, key=lambda block: not block.get("ordered")):
            rows = [line.strip() for line in block["text"].splitlines() if line.strip()]
            if block.get("ordered") and len(rows) > 1:
                rows = [f"{number}. {row}" for number, row in enumerate(rows, 1)]
            title = block.get("title", "")
            tile = self._tile(body)
            if title and len(rows) > GUIDE_FOLD_LINES:
                self._fold(tile, f"{title} · {len(rows)}", partial(self._build_rows, rows))
                continue
            if title:
                self._row(tile, title, tone="gold")
            self._build_rows(rows, tile)

    def _fold(self, body, label, populate):
        card = getattr(body, "guide_card_color", body.cget("bg"))

        def fill(parent):
            parent.guide_card_color = card
            populate(parent)

        disclosure(self.overlay, body, ui_text(label, self.overlay.app.language), fill)

    @staticmethod
    def _gem_name(ident, language):
        for kind in ("skill", "support"):
            asset = resolve_asset(kind, {"id": ident}, language)
            if asset and asset.record:
                return asset.name
        return ident

    def _rotation_rows(self, stage, block_texts, language):
        """(heading, [(lead, text), ...]) for clear and boss steps and weapon-set roles the guide text lacks."""
        sections = []
        for situation, steps in stage.get("rotations", {}).items():
            rows = []
            for number, step in enumerate(steps, 1):
                skills = " + ".join(self._gem_name(ident, language) for ident in step.get("skills", ()))
                note = localized_text(step, "note", language)
                rows.append((f"{number}. {skills}" if note and skills else f"{number}.", note or skills))
            if rows:
                sections.append((display_label(ROTATION_TITLES.get(situation, (situation,) * 3), language), rows))
        covered = {_first_sentence(text) for text in block_texts}
        advice = stage.get("setAdvice", {})
        sets = [(f"Set {weapon_set}", text) for weapon_set in ("I", "II")
                if (text := localized_text(advice, weapon_set, language)) and _first_sentence(text) not in covered]
        if sets:
            sections.append((display_label(("Waffensets", "Weapon Sets", "Weapon sets"), language), sets))
        return sections

    def _build_rotation(self, sections, body):
        for heading, rows in sections:
            tile = self._tile(body)
            self._row(tile, heading, tone="gold")
            for lead, text in rows:
                self._row(tile, text, lead=lead)

    def _build_key_gems(self, body, stage, language):
        if names := [self._gem_name(ident, language) for ident in stage.get("keyGems", ())]:
            self._row(self._tile(body), " · ".join(names), points=10,
                      lead=display_label(("Schlüssel-Gems", "Key Gems", "Key gems"), language))

    def _build_stat_priorities(self, body, stage, language):
        priorities = stage.get("statPriorities", {})
        if not priorities:
            return
        purposes = stage.get("gearPriority", {})
        order = (*SLOTS, "lifeFlask", "manaFlask")
        rows = []
        for slot in sorted(priorities, key=lambda slot: order.index(slot) if slot in order else len(order)):
            texts = [text for row in priorities[slot] if (text := localized_text(row, "text", language))]
            label = slot_label(slot, language)
            if purposes.get(slot) == "upgrade":
                label += " · " + display_label(("Aufwertung", "Upgrade", "Upgrade"), language)
            if texts:
                rows.append((label, " · ".join(f"{number}. {text}" for number, text in enumerate(texts, 1))))
        title = display_label(("Stat-Prioritäten je Platz", "Stat-Prioritäten je Slot", "Stat priorities per slot"),
                              language)

        def populate(parent):
            for label, text in rows:
                self._row(parent, text, points=10, lead=label)

        if rows:
            self._fold(self._tile(body), f"{title} · {len(rows)}", populate)

    def _build_setup_notes(self, body, stage, prefix, block_texts, language):
        notes = [(key.removeprefix(prefix), text) for key, text in stage.get("setupNotes", {}).items()
                 if key.startswith(prefix) and text not in block_texts]
        if not notes:
            return
        tile = self._tile(body)
        self._row(tile, display_label(("Hinweise zum Setup", "Hinweise zum Setup", "Setup notes"), language),
                  tone="gold")
        for ident, text in notes:
            lead = self._gem_name(ident, language) if prefix == "gem:" else slot_label(ident, language)
            self._row(tile, text, lead=lead)

    def _build_task_rows(self, rows, body):
        tile = self._tile(body) if rows else body
        for line, task in rows:
            self._row(tile, line, marker=True, task=task)

    def _build_glossary(self, glossary, body):
        for term, meaning in glossary.items():
            tile = self._tile(body)
            self._row(tile, term, tone="gold")
            self._row(tile, meaning)

    def _build_passive_body(self, structured, tree_url, passive_setup, body, context=None):
        """The passive tree with its version switch: 0.5, or the 1.0 preview where app/preview holds it."""
        window = self.overlay
        language = window.app.language
        px = window.layout.px
        body = self._tile(body)
        bg = body.cget("bg")
        holder = tk.Frame(body, bg=bg)
        holder.guide_card_color = getattr(body, "guide_card_color", bg)
        holder.pack(fill="x")

        def render():
            for child in holder.winfo_children():
                child.destroy()
            blueprint = None
            if context and window.allows("experimental"):
                _, build_id, stage_id = context

                def blueprint(scope, node):
                    window.app.open_build_in_blueprint(build_id, stage_id, "passives", target=node, tree_scope=scope)
            view = (render_passive_tree(window, holder, structured, passive_setup, blueprint=blueprint)
                    if structured else None)
            render_passive_list(window, holder, structured, view, passive_setup)
            if tree_url and not view:
                render_tree_link(window, holder, tree_url)

        render()

    def _build_loadout_body(self, context, key, structured, tree_url, passive_setup, lines, upgrades, upgrade_tasks,
                            language, body, *, gem_references=(), blocks=(), stage=None):
        window = self.overlay
        stage = stage or {}
        if key == "skills":
            self._build_key_gems(body, stage, language)
            render_gems(window, body, structured)
            render_gem_references(window, body, gem_references)
        elif key == "craft":
            def select(slot):
                self.gear_selection[context] = slot

            tile = self._tile(body)
            if render_items(window, tile, structured, self.gear_selection.get(context, ""), select) is None \
                    and tile is not body:
                tile.destroy()
        else:
            self._build_passive_body(structured, tree_url, passive_setup, body, context)
        self._build_blocks(body, blocks)
        if key == "craft":
            self._build_stat_priorities(body, stage, language)
        if prefix := {"skills": "gem:", "craft": "item:"}.get(key):
            self._build_setup_notes(body, stage, prefix, {block["text"] for block in stage.get("guideBlocks", ())
                                                          if isinstance(block, dict) and block.get("text")}, language)
        self._build_lines(lines, body)
        if key == "craft":
            for upgrade, (line, task) in zip(upgrades, upgrade_tasks):
                title = upgrade["title"].get(language, upgrade["title"]["de"])
                tile = self._tile(body)
                self._row(tile, title, tone="gold", points=10)
                self._row(tile, line, task=task)

    def _pick_stage(self, stage_id):
        self.stage_id = stage_id
        self.build_phases_expanded = False
        self.overlay.refresh_guide()
