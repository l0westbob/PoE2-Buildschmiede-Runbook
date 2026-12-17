"""Buildschmiede Runbook for campaign, builds, Atlas, and search."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import queue
import re
import sys
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk
import webbrowser
from threading import Lock, Thread
from weakref import WeakSet

import poe2_hud_stream as hud_stream
import server
from poe2_affix_ui import AffixBrowser
from poe2_crafting_helper import CraftingHelperState
from poe2_build_import_interface import (BuildImportStore, bundled_plans, guide_build, guide_sources, import_plans,
                                        import_text, plan_from_guide)
from poe2_companion_ui import CompanionPanel, carried_build_checks, load_companion
from poe2_boss_clips import BossClipStore
from poe2_endgame_atlas_ui import ATLAS_TABS, EndgamePanel
from poe2_experience import (DEFAULT_GUIDE_MODE, EXPERIENCE_LEVELS, experience_allows,
                             focus_detail_mode, saved_experience)
from poe2_feedback import feedback_url
from poe2_focus_route import GEONOR, act_one_focus_area, focus_view, focus_zone_key
from poe2_game_panels import BOSS_FIGHT, CONTROLLER_PANEL, GamePanelDetection, PANEL_NAMES, PASSIVE_VIEW, SKILL_VIEW
from poe2_gif import AnimatedGif, preview_size
from poe2_hud_icons import hud_icon
from poe2_market import MarketStore
from poe2_notes import ImageViewer, NoteContent, NoteImages, NotesStore
from poe2_overlay_controls import (
    BackgroundMirror, ClickTargets, FlowRow, GuideAreaTitle, GuideNotesText, InputRegion, RoundedSurface,
    ScrollArrows, WHEEL_EVENTS, patch_badge, rounded_rect_points, split_patch,
)
from poe2_overlay_layout import HUD_MIN_SIZE, HUD_SIZE, OverlayLayout
from poe2_overlay_lookup import (
    AFFIX_TIPS, CATEGORIES, editorial_entries, faq_entry, favorite_key, lineage_support_entries, make, published_terms,
)
from poe2_overlay_theme_art import (
    BUILD_TOPIC_ACCENTS, CLASSIC, CHRISTMAS_MOTIF, mix_color, paint_christmas_ornaments, paint_header, paint_rule,
    status_color,
)
from poe2_regex_ui import RegexState
from poe2_second_character import with_account_unlocks
from poe2_speedrun import area_segment, elapsed as timer_elapsed
from poe2_speedrun_hud import SpeedrunHUD
from poe2_lexicon import league_guides, lineage_sources, merge_published_lexicon
from poe2_lexicon_ui import LEAGUE_VISUALS, LexiconBrowser
from poe2_build_art import build_icon
from poe2_overlay_version import APP_NAME, BUILD, BUILD_LABEL, INSTALLED_BUILD, PACKAGE_CHANNEL
from poe2_companion_update import UpdateError, check_for_update, release_label, stage_setup, verified_setup
from poe2_r18_features import PALETTE, hud_check_id, hub_kind
from poe2_r18_features import ITEM_COLORS, TERM_CATALOG, term_aliases, term_key, term_matches
from poe2_language import LANGUAGES, CATALOG, ui_text, boss_text, display_label, guide_edit, guide_edit_roles
from poe2_r18_panel import show_checklist
from poe2_hotkeys import (HIDEOUT_ACTION, HUD_HOTKEYS, ITEM_CHECK_ACTION, ITEM_CHECK_OLD_DEFAULT, ITEM_COPY_ACTION,
                          ITEM_COPY_WAIT, PRICE_CLOSE_ACTION, SEARCH_FOCUS_ACTION, hotkey_binding, is_pad_binding,
                         HotkeyRegistrationError, display_hotkey, timer_bindings)
from poe2_website_content import WebsiteContent, merge_builds
from poe2_term_tooltip import TermTooltips
from poe2_term_links import link_index, link_spans
from plattform import (IS_WINDOWS, create_native_overlay, frame_offset, frame_origin, place_window,
                       register_bundled_fonts, send_command, set_app_id, window_origin)
from poe2_files import replace_file


from poe2_settings_dialog import SettingsDialogMixin
from poe2_onboarding_ui import OnboardingMixin
from poe2_market_view import MarketViewMixin
from poe2_lookup_view import LookupViewMixin
from poe2_campaign_bonuses import CAMPAIGN_BONUS_PAGE
from poe2_campaign_view import CampaignViewMixin
from poe2_overlay_base import (
    ACTIVE_BG, ATLAS_FILE, ATLAS_TABLET_TONE, ATLAS_WAYSTONE_TONE, BASE_DIR, BOSS_MARKER, BRAND_IMAGES, BRAND_URL,
    BUILD_LAYOUT_SETTLE_MS, CARD_ACCENTS, CARD_BACKGROUNDS, CARD_TRANSLUCENT_OPACITY, COLOR_INTENSITY,
    COMPANION_FILE, DANGER, DATA_DIR, DEFAULT_FONT_STYLE, DEFAULT_THEME, DESKTOP_RESIZE_SETTLE_MS,
    DETAILED_DEFAULT_ZOOM, ENDGAME_READER_PAGES, ENDGAME_TOOL_ALIASES, ERROR_LOG, ERROR_LOG_LIMIT, FONT_STYLES,
    GAMEPLAY_TITLE, GOLD, GUIDE_BLUE, GUIDE_CHECK_SECONDS, GUIDE_SECTIONS, HUD_COLLAPSED_RED, HUD_HEIGHT_LIMIT, HUD_ICON_ART, HUD_LAYOUTS,
    HUD_QUICK, HUD_TABS, HUD_UNLOCK_REMINDER_SECONDS, INFO, LEGACY_RED_GREEN_THEME, LEXICON_ROLE_COLORS,
    LEXICON_TERM_COLORS, LIVE_TRACKER_FEEDBACK_MS, LOOKUP_TOOL_TITLES, MENU_BACKGROUNDS, MENU_LAYOUT_SETTLE_MS,
    MENU_TRANSLUCENT_OPACITY, MODE_LABELS, MUTED, OBJECTIVE_INSET, OPTIONAL, PANEL_POLL_MS, PANEL_VISIBILITY_MODES,
    PREVIEW_BG, PageTab, QUEST, ROLE_COLORS, ROUTE_RETIRE_MS, ROUTE_STAGE_LIMIT_MS, ROUTE_STAGE_POLL_MS,
    ROUTE_WHEEL_LATCH_S, SEARCH_BAR_SECTIONS, SEARCH_FOCUS_CHECK_MS, SEARCH_FOCUS_GRACE_S, SEARCH_WARMUP_DELAY_MS,
    SECTION_PALETTES, SUCCESS, TEXT, THEMES, THEME_APPEARANCE, TITLE, TOP_BAR_EDGES, TRACKER_TOPICS, TRANSPARENT,
    UPDATE_CHECK_SECONDS,
    VERTICAL_ICON_ROW, VERTICAL_ICON_WIDTH, VERTICAL_NAV_COLUMNS, VERTICAL_NAV_ROW, VERTICAL_NAV_TILE,
    VERTICAL_PAGE_HEIGHTS, VERTICAL_SHELL_PADDING, WHEEL_SETTLE_MS, area_clues, campaign_focus_xp_tip, campaign_index, campaign_layout_id,
    format_time, next_objective, without_late_acts, zone_key,
)


class GuideWindow(CampaignViewMixin, LookupViewMixin, MarketViewMixin):
    @property
    def favorites_visible(self):
        # Opt-in under Options › HUD & controls (StandaloneOverlay.favorites_enabled)
        return getattr(self.app, "favorites_enabled", False) is True

    def __init__(self, app, *, welcome_sample=None):
        self.welcome_sample = welcome_sample
        self.objective_details = False
        self.objective_check = None
        self.objective_previous_check = None
        self.objective_topics_key = None
        self.objective_topics = {}
        self.objective_fit_job = None
        self.live_tracker_context = None
        self.live_tracker_section = ""
        self.live_tracker_alternate = None
        self.live_tracker_compact_override = None
        self.focus_confirmation_context = None
        self.focus_confirmations = []
        self.focus_run_history = {}
        self.live_tracker_feedback_check = None
        self.live_tracker_feedback_job = None
        self.preview_moved = False
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.live_tracker_feedback = tk.StringVar(self.window)
        self.window.withdraw()
        self.layout = OverlayLayout(self.window, app.directory, app.native,
                                    second_monitor=welcome_sample is None and app.second_monitor_mode,
                                    top_bar_edge=app.top_bar_edge)
        self.layout.edge_follower = self._follow_bottom_edge
        self.shell_spacer = None
        self._configure_window_frame()
        self.window.protocol("WM_DELETE_WINDOW", app.close)
        if welcome_sample is None:
            for letter, action in (("B", app._open_build_import_interface), ("K", app._open_data_exchange)):
                for key in (letter, letter.lower()):
                    self.window.bind(f"<Control-Shift-Alt-KeyPress-{key}>", action)
        self.backdrop_states = {}
        self.backdrops = {}
        self.backdrop_job = None
        self.hud_bg = self._window_background()
        self.window.configure(bg=self.hud_bg)
        self.guide_section = "quest"
        self.endgame_mode = False
        self.endgame_page = "home"
        self.endgame_history = []
        self.boss_return_section = self.guide_section
        self.last_content = None
        self.lookup_home_view = None
        self.missing_layout_images = set()
        self.measuring = None
        self.route_layout_delay = 0
        self.staged_rows = None
        self.staged_scroll = 0
        self.staging_job = None
        self.staging_deadline = 0
        self.frame_stage = None
        self.frame_stage_job = None
        self.market_render_job = None
        self.retired_frames = []
        self.retire_job = None
        self.desktop_resize_job = None
        self.desktop_size = None
        self.desktop_shell_pack = None
        self.desktop_cover = None
        self.desktop_cover_job = None
        self.desktop_cover_deadline = 0
        self.resize_job = None
        self.desktop_save_job = None
        self.restoring_window = False
        self.feedback_job = None
        self.lock_reminder_visible = False
        self.wheel_job = None
        self.wheel_remainder = 0
        self.wheel_settle_job = None
        # Views in the route that zoom with the wheel instead of scrolling it (the passive tree).
        self.wheel_zoom_views = WeakSet()
        self.route_wheel_at = 0.0
        self.area_name = ""
        self.notes_open = False
        self.notes_save_job = None
        self.notes_path = app.directory / "poe2_private_notes.txt"
        self.notes_store = NotesStore(self.notes_path)
        self.saved_notes = None
        self.note_viewer = None
        self.notes_loaded = False
        self.notes_previous_body = ()
        self.notes_previous_height = None
        self.notes_previous_collapse = False
        self.notes_previous_scroll = 0.0
        self.content_hidden = False
        self.expanded_height = None
        # Vertical HUD pages: shown at full height, cut by the compact limit, and the bar in the header.
        self.reader_expanded = app.vertical_page_height == "expanded"
        self.reader_clipped = False
        self.header_bar = None
        self.lookup_choice = None
        self.lookup_category = "all"
        self.lookup_subcategory = ""
        self.lookup_faq_overview = False
        self.lookup_history = []
        self.lookup_search_context = None
        self.search_origin = None
        self.lookup_launch = None
        self.build_from_lookup = False
        self.game_settings_filter = "", ""
        self.game_settings_expanded = set()
        self.lexicon = LexiconBrowser()
        self.affix_browser = AffixBrowser()
        self.lookup_query = ""
        self.lookup_draft = tk.StringVar(self.window)
        self.lookup_preview_job = None
        # The first search builds a catalogue of over 10,000 entries. Build it early in the background.
        self.search_warmup = None
        self.search_warmup_job = self.window.after(SEARCH_WARMUP_DELAY_MS, self._warm_search_on_start)
        self.lookup_filter_controls = None
        self.lookup_filters_open = False
        self.lookup_filter_operator = "#"
        self.lookup_entry = None
        self.lookup_campaign_result = False
        self.lookup_page = 0
        self.market_type, self.market_unit = "", "Divine Orb"
        self.market_league = ""
        self.market_league_auto = False
        self.market_query = ""
        self.market_show_all = False
        self.market_poll_job = None
        self.lookup_dialog = None
        self.keep_hud_for_item_check = False
        self.item_check_visibility_job = None
        self.favorite_buttons = WeakSet()
        self.companion = CompanionPanel(self, app.companion)
        self.click_targets = None
        self._build()
        if app.native and welcome_sample is None and not self.desktop_mode:
            self._create_click_targets()
        self.background_shape = BackgroundMirror(self) if app.mirrored_background and not self.desktop_mode else None
        self.window.bind("<Configure>", self._configured, add="+")
        self.window.bind("<Map>", self._mapped, add="+")
        self.window.bind("<Unmap>", self._schedule_targets, add="+")
        self.window.bind("<ButtonRelease-1>", self._finish_gesture, add="+")
        for event in WHEEL_EVENTS:
            self.window.bind(event, self.scroll_guide, add="+")

    zone_key = staticmethod(zone_key)

    @property
    def desktop_mode(self):
        return self.layout.second_monitor

    def _configure_window_frame(self):
        desktop = self.desktop_mode
        self.window.title(APP_NAME if desktop else f"{TITLE} – Kampagne")
        self.window.overrideredirect(not desktop)
        self.window.attributes("-topmost", not desktop)
        if desktop:
            # Windows changes opacity together with its native input styles.
            if not self.app.color_key:
                self.window.attributes("-alpha", 1)
            self.window.minsize(*(self.layout.px(dimension) for dimension in HUD_MIN_SIZE))
        else:
            self.window.minsize(1, 1)

    def _create_click_targets(self):
        targets = ClickTargets if self.app.color_key else InputRegion
        self.click_targets = targets(self, locked_controls=(self.lock_button, self.options_button, self.eye_button,
                                                             self.vertical_reader_close,
                                                             self.vertical_reader_expand, self.guide_update_bar))

    def _window_background(self):
        if self.desktop_mode:
            return self.theme.desktop_panel or self.theme.panel
        return TRANSPARENT if self.app.color_key or self.app.mirrored_background else self.theme.panel

    def _refresh_window_background(self):
        previous = self.hud_bg
        self.hud_bg = self._window_background()
        if self.hud_bg == previous:
            return
        self.window.configure(bg=self.hud_bg)
        widgets = [self.shell]
        while widgets:
            widget = widgets.pop()
            widgets.extend(widget.winfo_children())
            options = widget.keys()
            colors = {key: self.hud_bg for key in ("background", "activebackground", "highlightbackground")
                      if key in options and widget.cget(key) == previous}
            if colors:
                widget.configure(**colors)

    @property
    def view_mode(self):
        return self.welcome_sample.mode if self.welcome_sample else self.app.mode

    @property
    def guide_mode(self):
        return "veteran" if self.view_mode == "focus" else self.view_mode

    @property
    def default_focus_compact(self):
        sample = self.welcome_sample
        level = sample.experience_level if sample else self.app.experience_level
        preferred = sample.focus_detail if sample else self.app.prefs.get("focus_detail_mode")
        return focus_detail_mode(level, preferred) == "veteran"

    @property
    def campaign_book_enabled(self):
        return self.welcome_sample is None and self.app.prefs.get("campaign_book") is True

    @property
    def campaign_book_open(self):
        return self.guide_section == "lookup" and self.lookup_category == "campaign" and self.lookup_subcategory == "book"

    @property
    def campaign_bonuses_open(self):
        """The list of permanent bonuses shows; an area opened from it keeps the subcategory for Back."""
        return (self.guide_section == "lookup" and self.lookup_category == "campaign" and not self.lookup_campaign_result
                and self.lookup_subcategory == CAMPAIGN_BONUS_PAGE)

    @property
    def display_language(self):
        return self.welcome_sample.language if self.welcome_sample else self.app.language

    @property
    def experience_level(self):
        return self.welcome_sample.experience_level if self.welcome_sample else self.app.experience_level

    def allows(self, feature):
        if self.welcome_sample:
            return experience_allows(self.welcome_sample.experience_level, feature)
        return self.app.allows(feature)

    def section_available(self, section):
        if section == "quest":
            return True
        if section == "build":
            return self.allows("campaign_tools") or (self.welcome_sample is None
                                                    and self.companion.current_build() is not None)
        if section == "boss":
            return bool(self.companion.boss_id)
        if section == "endgame":
            return self.allows("atlas")
        return section == "lookup"

    def lookup_entry_available(self, entry):
        if not self.section_available("lookup") or not self.lookup_category_available(entry.category):
            return False
        if entry.category == "atlas" and entry.target.get("experimental"):
            return self.allows("experimental")
        if entry.category == "overlay-menu":
            route, *where = entry.target
            if route == "tab":
                return self.section_available(where[0])
            if route == "endgame":
                return self.section_available("endgame") and (
                    where[0] != "boss" or (self.app.state.get("bossEncounter") or {}).get("phase") == "endgame")
            if route == "lookup":
                return self.lookup_category_available(where[0])
            if route == "settings" and where == ["website"]:
                return self.allows("campaign_tools")
            if route == "campaign-boss":
                return bool(self._lookup_campaign_boss())
            if route == "league-lexicon":
                return self.allows("campaign_tools")
        if entry.category == "tools":
            if entry.target in {"affixes", "crafting-helper"}:
                return self.allows("crafting")
            if entry.target in ("build-planner-web", "pob-converter"):
                return self.allows("campaign_tools")
            return self.allows("endgame") or entry.target in ("respec", "regex")
        if entry.category == "tips" and isinstance(entry.target, str) and entry.target in AFFIX_TIPS:
            return self.allows("crafting")
        if entry.category == "faq" and not self.allows("campaign_tools"):
            return entry.target["topic"] in {"basics", "campaign"}
        return True

    def lookup_category_available(self, category):
        if category == "wayfinder":
            return self.experience_level == "first_steps"
        if category == "build-section":
            return self.allows("campaign_tools")
        if category == "atlas":
            return self.allows("atlas")
        if category == "market":
            return self.experience_level != "first_steps"
        return True

    @property
    def showing_atlas(self):
        return self.guide_section == "endgame" and self.endgame_page in ENDGAME_READER_PAGES

    @property
    def active_guide_tab(self):
        return self.boss_return_section if self.guide_section == "boss" else self.guide_section

    @property
    def vertical_hud(self):
        return self.welcome_sample is None and not self.desktop_mode and self.app.hud_layout == "top_bar"

    @property
    def vertical_hud_at_bottom(self):
        return self.vertical_hud and self.layout.top_bar_edge == "bottom"

    @property
    def showing_objective_bar(self):
        return self.vertical_hud and self.guide_section == "quest"

    @property
    def showing_vertical_reader_close(self):
        return (self.vertical_hud and not self.content_hidden
                and (self.notes_open or self.guide_section != "quest"))

    @property
    def theme(self):
        return self.app._theme_for(self.welcome_sample.theme_name) if self.welcome_sample else self.app.theme

    def ui_font(self, points, weight="normal", *, underline=False):
        return self.layout.font(self.app.theme_font(theme=self.theme), points, weight, underline)

    def title_font(self, points, weight="normal"):
        return self.layout.font(self.app.theme_font(theme=self.theme, heading=True), points, weight)

    def patch_badge(self, parent, patch, *, pady=(6, 0), status=None, pack=True):
        """Show the game version of a text as a badge, with any build or tool context beside it.
        pack=False leaves the placement to the parent, such as a FlowRow."""
        version, context = split_patch(patch)
        if not version:
            return None
        px = self.layout.px
        surface = getattr(parent, "guide_card_color", None) or parent.cget("bg")
        row = tk.Frame(parent, bg=surface)
        if pack:
            row.pack(anchor="w", pady=tuple(px(value) for value in pady))
        patch_badge(row, patch, self.display_language, base=self.theme.control, text=self.theme.text,
                    font=self.ui_font(8, "bold"), px=px, status=status).pack(side="left")
        if context:
            tk.Label(row, text=context, bg=surface, fg=mix_color(self.theme.text, self.theme.control, .35),
                     font=self.ui_font(9)).pack(side="left", padx=(px(6), 0))
        return row

    def small_button(self, parent, label, action):
        return tk.Button(parent, text=label, command=action, font=self.ui_font(9, "bold"),
                         cursor="hand2", padx=6, pady=3, **self._button_colors())

    def favorite_button(self, parent, path, label):
        button = self.small_button(parent, "", lambda: self._toggle_favorite_button(button))
        self.favorite_buttons.add(button)
        self.update_favorite_button(button, path, label)
        return button

    def update_favorite_button(self, button, path, label):
        key = favorite_key(path)
        button.favorite_key, button.favorite_label = key, label
        theme = self.theme
        pinned = key in self.app.favorites
        symbol = "★" if pinned else "☆"
        appearance = (symbol, theme, self.hud_bg)
        if getattr(button, "favorite_appearance", None) == appearance:
            return
        button.favorite_appearance = appearance
        button.configure(text=symbol, font=self.layout.font("Segoe UI Symbol", 12),
                         bg=self.hud_bg, fg=theme.accent if pinned else theme.text,
                         activebackground=theme.control, activeforeground=theme.accent,
                         bd=0, relief="flat", overrelief="flat", padx=self.layout.px(4), pady=0,
                         highlightthickness=1, highlightbackground=self.hud_bg, highlightcolor=theme.accent)

    def _toggle_favorite_button(self, button):
        key = button.favorite_key
        pinned = self.app.toggle_favorite(key, button.favorite_label)
        symbol = "★" if pinned else "☆"
        for other in self.favorite_buttons:
            if other.winfo_exists() and other.favorite_key == key:
                other.favorite_appearance = None
                other.configure(text=symbol, fg=self.theme.accent if pinned else self.theme.text)
        if self.display_language == "en":
            self.flash("Added to favorites" if pinned else "Removed from favorites")
        else:
            self.flash("Als Favorit gespeichert" if pinned else "Favorit entfernt")

    def sync_favorite_controls(self):
        """Add or remove the stars of the fixed controls after the favorites option changed."""
        visible = self.favorites_visible
        for name, parent, path, label in (("lookup_favorite", self.lookup_bar, ("menu", "lookup"), "Nachschlagen"),
                                          ("notes_favorite", self.header, ("menu", "notes"), "Notizen"),
                                          ("atlas_favorite", self.atlas_controls, ("menu", "endgame"), "Endgame")):
            button = getattr(self, name)
            if visible and button is None:
                button = self.favorite_button(parent, path, label)
                if name == "lookup_favorite":
                    button.grid(row=0, column=4, sticky="e")
                setattr(self, name, button)
            elif not visible and button is not None:
                button.destroy()
                setattr(self, name, None)
        self.lookup_bar_style = None
        self.atlas_controls.reflow()
        self._draw_header()
        self.refresh_guide()

    def _favorite_heading(self, parent, path, label, *, with_content=False):
        if not (with_content or self.favorites_visible):
            return None
        row = tk.Frame(parent, bg=self.hud_bg)
        row.pack(fill="x")
        if self.favorites_visible:
            self.favorite_button(row, path, label).pack(side="right")
        return row

    def _button_colors(self):
        theme = self.theme
        if self.desktop_mode:
            # Flat buttons with a soft edge as in the Blueprint planner, without the 3D frame of the game HUD.
            fill, edge, ink, lit = self.plan_colors.tones["plain"]
            return dict(bg=fill, fg=ink, activebackground=lit, activeforeground=theme.accent, bd=0,
                        highlightthickness=1, highlightbackground=edge, highlightcolor=theme.accent,
                        relief="flat", overrelief="flat")
        return dict(bg=theme.control, fg=theme.text, activebackground=theme.active, activeforeground=theme.accent,
                    bd=1, highlightthickness=1, highlightbackground=theme.edge, highlightcolor=theme.accent,
                    relief=theme.treatment.button_relief, overrelief="groove")

    def _theme_rule(self, parent, *, surface):
        canvas = tk.Canvas(parent, bg=surface, bd=0, highlightthickness=0, width=1, height=self.layout.px(7))
        theme = self.theme

        def draw(event):
            canvas.delete("all")
            paint_rule(canvas, theme._replace(edge=self.divider_color), event.width, event.height, self.layout.px)

        canvas.bind("<Configure>", draw)
        return canvas

    @property
    def divider_color(self):
        theme = self.theme
        return mix_color(theme.edge, theme.accent, 0.42)

    @property
    def color_intensity(self):
        return self.welcome_sample.intensity if self.welcome_sample else self.app.color_intensity

    def section_color(self, color):
        accessible = status_color(self.theme, color)
        return accessible if accessible != color else SECTION_PALETTES[self.color_intensity].get(color, color)

    def guide_section_accent(self, tone):
        if tone == "build":
            return self.theme.text
        accent = {"quest": QUEST, "info": INFO, "optional": OPTIONAL, "success": SUCCESS,
                  "gameplay_title": GAMEPLAY_TITLE, "danger": BOSS_MARKER,
                  "gold": GOLD if self.color_intensity == "soft" else self.theme.accent,
                  "gem": "#86d6ca" if self.color_intensity == "soft" else "#57e0c9"}.get(tone, GOLD)
        return self.section_color(accent)

    def guide_card(self, parent, tone="gold", *, header_action=None, prominent_action=False,
                   header_status=False, neutral=False, close_action=None, section_icon=None, collapsible=False,
                   see_through=False):
        """A guide card. A see-through card has no surface of its own behind the body: only its header and the
        tiles its sections build carry one, like the Endgame reader."""
        theme = self.theme
        accent = self.guide_section_accent(tone)
        build = tone == "build"
        effects = self.welcome_sample.accents if self.welcome_sample else self.app.card_accents
        heading_color = accent if build or effects in {"headings", "both"} else theme.text
        tinted = not (neutral or build) and effects in {"cards", "both"} and self.card_background != "off"
        strong = self.color_intensity == "strong"
        backdrop_color = mix_color(theme.control, accent, 0.43 if strong else 0.25) if tinted else theme.control
        surface = theme.control if neutral else self.card_surface
        if tinted:
            if self.card_background == "opaque":
                surface = mix_color(theme.control, accent, 0.28 if strong else 0.16)
            elif not self.app.color_key:
                surface = self._translucent(backdrop_color, CARD_TRANSLUCENT_OPACITY)
        treatment = theme.treatment
        inset = self.layout.px(treatment.card_inset)
        page = surface
        if see_through:
            surface = self.hud_bg
        card = tk.Frame(parent, bg=surface, padx=0 if build or section_icon or see_through else inset)
        card.guide_card = not neutral and not see_through
        card.guide_backdrop_color = backdrop_color
        if getattr(parent, "see_through", False) and card.guide_card:
            # A card inside a see-through page is not one of the reader's top-level cards: it shades itself.
            card.card_backdrop_color = backdrop_color
        gap = self.layout.px(6) if section_icon else 0
        # The first section card keeps the same distance to the search bar as the cards below it.
        top = (max(0, gap - self.layout.px(3)) if section_icon and not parent.pack_slaves()
               and self.lookup_bar.winfo_manager() else 0)
        card.pack(fill="x", pady=(top, gap))
        if tinted and strong and not section_icon:
            tk.Frame(card, bg=accent).place(x=0, y=0, relheight=1, width=self.layout.px(2), bordermode="ignore")
        header_surface = page
        header_tinted = section_icon and effects in {"headings", "both"} and self.card_background != "off"
        if header_tinted:
            header_color = mix_color(theme.control, accent, .30 if strong else .19)
            header_surface = self._card_surface(header_color)
        heading_parent = (tk.Frame(card, bg=header_surface)
                          if section_icon or header_action or header_status or close_action or see_through else card)
        top_pad = 0 if section_icon else max(0, self.layout.px(treatment.card_padding - 4))
        if see_through:
            # The header is a tile of its own, edged like the section tiles below it.
            heading_parent.configure(highlightthickness=self.layout.px(1),
                                     highlightbackground=self._card_border(theme.edge) or header_surface)
            heading_parent.pack(fill="x")
            tk.Frame(heading_parent, bg=header_surface, width=inset).pack(side="left", fill="y")
            card.guide_backdrop_tiles = ((heading_parent, backdrop_color),)
        elif heading_parent is not card:
            heading_parent.pack(fill="x", padx=(inset, 0) if build else 0, pady=(top_pad, 0))
        if header_tinted:
            card.guide_backdrop_tiles = ((heading_parent, header_color),)
        button = self.small_button(heading_parent, "", lambda: None)
        button.configure(anchor="w", fg=heading_color, bg=header_surface, font=self.title_font(13, "bold"),
                         highlightthickness=0, bd=0, relief="flat", overrelief="flat", activebackground=header_surface,
                         activeforeground=heading_color)
        action = close = None
        caret = None
        icon_size = 0
        if section_icon:
            px = self.layout.px
            icon_size = self._icon_pixels(16)
            self._set_hud_icon(button, section_icon, icon_size, heading_color)
            button.configure(compound="left", padx=px(7), pady=px(4))
            if collapsible:
                caret = self.small_button(heading_parent, "▾", button.invoke)
                caret.configure(bg=header_surface, fg=theme.text, activebackground=header_surface,
                                activeforeground=theme.text, font=self.ui_font(10, "bold"), padx=px(7), pady=0,
                                takefocus=False, highlightthickness=0, bd=0, relief="flat", overrelief="flat")
                caret.pack(side="right", fill="y")
                button.section_caret = caret

        def bind_return(control):
            def invoke(_event):
                control.invoke()
                return "break"

            control.bind("<Return>", invoke)
            control.bind("<KP_Enter>", invoke)

        if section_icon:
            bind_return(button)
        if close_action:
            px = self.layout.px
            close_label = "Close details" if self.display_language == "en" else "Details schließen"
            close_font = self.ui_font(9, "bold")
            close = self.small_button(heading_parent, close_label, close_action)
            close.configure(bg=header_surface, fg=theme.text, activebackground=self._card_surface(theme.field_color),
                            font=close_font, bd=0, highlightthickness=0, padx=px(5), pady=px(2))
            close.pack(side="right", padx=(px(4), 0))
            bind_return(close)
            parent.hover_actions = (*getattr(parent, "hover_actions", ()), (close, close_label))
            button.section_close = close
        if header_action:
            label, callback = header_action
            action = self.small_button(heading_parent, label if isinstance(label, str) else "", callback)
            bind_return(action)
            if not isinstance(label, str):
                action.configure(textvariable=label)
            if prominent_action:
                px = self.layout.px
                action.configure(bg=mix_color(theme.control, accent, .22), fg=theme.text,
                                 activebackground=mix_color(theme.control, accent, .34),
                                 activeforeground=theme.text, font=self.ui_font(10, "bold"), bd=0,
                                 padx=px(8), pady=px(3),
                                 highlightthickness=px(1), highlightbackground=mix_color(theme.edge, accent, .43),
                                 highlightcolor=accent,
                                 relief="flat", overrelief="flat")
                action.pack(side="right", padx=(px(4), 0), pady=(0, px(3)))
            else:
                action.configure(bg=header_surface, fg=theme.accent, activebackground=header_surface, bd=0,
                                 padx=self.layout.px(4), highlightthickness=0, font=self.ui_font(9),
                                 relief="flat", overrelief="flat")
                action.pack(side="right")
        if header_status:
            button.section_status = tk.Label(heading_parent, bg=header_surface, fg=self.section_color(SUCCESS),
                                             font=self.ui_font(10, "bold"), padx=0, pady=0)
        if action or close or section_icon:
            button.pack(side="left", fill="x", expand=True)

            def fit_header(event):
                extra = action.winfo_reqwidth() if action else 0
                if caret:
                    extra += caret.winfo_reqwidth()
                if header_status and button.section_status.winfo_manager():
                    extra += button.section_status.winfo_reqwidth() + self.layout.px(7)
                if close:
                    title = self.title_font(13, "bold").measure(str(button.cget("text")))
                    fits = title + extra + close_font.measure(close_label) + self.layout.px(34) <= event.width
                    label = close_label if fits else "×"
                    if close.cget("text") != label:
                        close.configure(text=label)
                    extra += close.winfo_reqwidth()
                wrap = max(self.layout.px(32), event.width - extra - icon_size - self.layout.px(16))
                if button.winfo_pixels(button.cget("wraplength")) != wrap:
                    button.configure(wraplength=wrap)

            heading_parent.bind("<Configure>", fit_header)
        elif header_status:
            button.pack(side="left", fill="x", expand=True)

            def fit_title(event):
                padding = button.winfo_pixels(button.cget("padx"))
                wrap = max(self.layout.px(32), event.width - 2 * padding)
                if button.winfo_pixels(button.cget("wraplength")) != wrap:
                    button.configure(wraplength=wrap)

            button.bind("<Configure>", fit_title)
        else:
            button.pack(fill="x", pady=(top_pad, 0))
        if see_through:
            body = tk.Frame(card, bg=surface)
            body.guide_card_color = surface
            body.see_through = True
            body.pack(fill="x", pady=(self.layout.px(6), 0))
            return button, body
        if not section_icon:
            if build:
                rule = tk.Frame(card, bg=theme.edge, height=self.layout.px(1))
            elif treatment == CLASSIC:
                rule = tk.Frame(card, bg=self.divider_color, height=self.layout.px(2))
            else:
                rule = self._theme_rule(card, surface=surface)
            rule.pack(fill="x", padx=0 if build else 4, pady=(0, 4))
        body = tk.Frame(card, bg=surface)
        body.guide_card_color = surface
        if section_icon:
            body.guide_checkbox_color = mix_color(theme.text, theme.edge, .20)
            body.pack(fill="x", padx=inset, pady=self.layout.px(3))
        else:
            body.pack(fill="x")
            tk.Frame(card, bg=surface, height=self.layout.px(treatment.card_padding)).pack(side="bottom", fill="x")
        return button, body

    def _drag_target(self, widget, operation):
        widget.bind("<Button-1>", lambda event: self._begin_gesture(operation, event))
        widget.bind("<B1-Motion>", self._move_gesture)

    def _build(self):
        self.shell = tk.Frame(self.window, bg=self.hud_bg)
        self.shell.pack(fill="both", expand=True, padx=self.layout.px(6), pady=self.layout.px(5))
        # Without the tab row, the remaining widgets can request a width of one pixel.
        # Tk then skips the follow-up grid layout after a geometry request.
        self.shell.grid_columnconfigure(0, weight=1, minsize=2)
        self.shell.grid_rowconfigure(self._hud_row(6), weight=1)

        self.header = tk.Canvas(self.shell, bg=self.theme.control, bd=0, highlightthickness=0, width=1, height=39)
        self.header.grid(row=self._hud_row(0), column=0, sticky="ew")
        self.header.bind("<Configure>", self._draw_header)
        self._drag_target(self.header, "move")
        self.header_menu = tk.Canvas(self.header, bd=0, highlightthickness=0, width=1, height=1)
        self._drag_target(self.header_menu, "move")
        self.header_menu.bind("<Configure>", self._draw_vertical_ornaments)
        self.area_title = GuideAreaTitle(self.header, command=self.toggle_notes,
                                         cursor="hand2", relief="flat", bd=0, highlightthickness=0, padx=0, pady=0)
        self.area_title.bind("<ButtonPress-1>", self._press_area_title)
        self.area_title.bind("<B1-Motion>", self._move_gesture)
        self.area_title.bind("<ButtonRelease-1>", self._release_area_title)
        self.area_title.bind("<Configure>", self._fit_objective_bar)
        self.area_title.bind("<Configure>", self._draw_vertical_ornaments, add="+")
        self.notes_favorite = None
        if self.favorites_visible:
            self.notes_favorite = self.favorite_button(self.header, ("menu", "notes"), "Notizen")
        self.quick_settings = quick = tk.Frame(self.header, bg=self.theme.control)
        self.brand_label = GuideAreaTitle(quick, command=self._open_runbook_window, bd=0,
                                         highlightthickness=0, padx=0, pady=0, relief="flat")
        self.brand_label.bind("<ButtonPress-1>", self._press_area_title)
        self.brand_label.bind("<B1-Motion>", self._move_gesture)
        self.brand_label.bind("<ButtonRelease-1>", self._release_brand)
        self.options_button = self.small_button(quick, "Optionen", self.app.open_settings)
        self.quick_visibility = visibility = tk.Frame(self.header, bg=self.theme.control)
        self.lock_button = self.small_button(visibility, "In-game view position", self.app.toggle_click_mode)
        self.eye_button = self.small_button(visibility, "Runbook einklappen", self.toggle_content)
        self.quick_buttons = (self.options_button, self.eye_button, self.lock_button)
        self.vertical_reader_close = self.small_button(self.header, "", self._collapse_vertical_reader)
        self.vertical_reader_expand = self.small_button(self.header, "", self._toggle_reader_height)

        self.navigation = tk.Frame(self.shell, bg=self.theme.edge)
        self.navigation.grid(row=2, column=0, sticky="ew", pady=(0, self.layout.px(5)))
        self.tabs = {}
        self.nav_surfaces = {}
        for view in HUD_TABS:
            surface = RoundedSurface(self.navigation, bg=self.menu_surface, fill=self.menu_surface, border=self.theme.edge,
                                     radius=self.layout.px(4), inset=self.layout.px(2))
            button = self.small_button(surface.body, HUD_TABS[view][0], lambda view=view: self._activate_hud_tab(view))
            button.pack(fill="x")
            surface.activate(button)
            self.tabs[view] = button
            self.nav_surfaces[view] = surface
        self.navigation.bind("<Configure>", self._style_nav_icons)
        self.page_tab_bar = tk.Frame(self.shell, bg=self.hud_bg)
        self.page_tab_bar.bind("<Configure>", lambda _event: self._sync_page_tabs())
        self.page_tabs = [PageTab(None, None, None, "")]
        self.page_tab_index = 0
        self.page_tab_signature = None
        self.page_tab_hints = ()
        self.restore_route_scroll = None
        self._style_chrome()

        self.telemetry = tk.Frame(self.shell, bg=self.hud_bg)
        self.telemetry.columnconfigure(0, weight=1)
        self.speedrun_clock = tk.Button(
            self.shell, bg=self.hud_bg, activebackground=self.hud_bg,
            fg=self.theme.accent, activeforeground=self.theme.accent, anchor="e",
            font=self.ui_font(9, "bold"), padx=4, pady=2, bd=0, highlightthickness=0,
            relief="flat", cursor="hand2", command=self.app.toggle_speedrun_details,
        )
        self.boss_metric = tk.Label(self.telemetry, bg=self.hud_bg, fg=self.theme.accent, anchor="e",
                                    font=self.ui_font(9, "bold"), padx=4, pady=2)
        self.level_status = tk.Label(self.telemetry, bg=self.hud_bg, anchor="w", width=1,
                                     font=self.ui_font(9, "bold"), padx=4, pady=2)
        self.feedback = tk.Label(self.shell, bg=self.theme.control, fg=self.theme.accent, font=self.ui_font(9), padx=5, pady=2)
        self.feedback.bind("<Configure>", self._fit_lock_reminder)
        # A newer version of the guide being played waits here until the player takes it over.
        self.guide_update_bar = tk.Frame(self.shell, bg=self.theme.control)
        self.guide_update_bar.columnconfigure(0, weight=1)
        self.guide_update_text = tk.Label(self.guide_update_bar, bg=self.theme.control, fg=self.theme.accent,
                                          font=self.ui_font(9), padx=5, pady=2, width=1, anchor="w", justify="left")
        self.guide_update_text.grid(row=0, column=0, sticky="ew")
        self.guide_update_text.bind("<Configure>", self._fit_guide_update)
        self.guide_update_button = self.small_button(self.guide_update_bar, "", self._take_guide_update)
        self.guide_update_button.grid(row=0, column=1, sticky="e", padx=(0, 2), pady=2)
        self.guide_later_button = self.small_button(self.guide_update_bar, "", self._put_off_guide_update)
        self.guide_later_button.grid(row=0, column=2, sticky="e", padx=(0, 2), pady=2)
        self.guide_update_shown = self.guide_update_key = None

        self.body = tk.Frame(self.shell, bg=self.hud_bg)
        self.body.grid(row=self._hud_row(6), column=0, sticky="nsew")
        self._fit_shell_spacer(self.layout.height)
        self.route_footer = tk.Frame(self.body, bg=self.hud_bg)
        self.campaign_book_button = self.small_button(self.route_footer, "", self._open_campaign_book)
        self.route_footer.bind("<Configure>", self._refit_route)
        self.route_footer.bind("<Configure>", self._fit_objective_bar, add="+")
        self.objective_bar = tk.Frame(self.header, bg=self.hud_bg)
        self.objective_bar.columnconfigure(0, weight=1)
        self.objective_bar.rowconfigure(1, weight=1)
        self.objective_text = tk.Label(self.objective_bar, anchor="w", justify="left", width=1,
                                       bd=0, highlightthickness=0)
        self.objective_text.grid(row=1, column=0, sticky="ew")
        self.objective_xp_tip = tk.Label(self.objective_bar, anchor="w", justify="left", width=1,
                                         bd=0, highlightthickness=0)
        self.objective_focus_detail = tk.Frame(self.objective_bar, bg=self.hud_bg)
        self.objective_focus_detail.bind("<Configure>", self._fit_objective_bar)
        self.objective_focus_detail_key = None
        self.objective_alternate_token = None
        self.objective_town_view = False
        self.objective_level = tk.Label(self.objective_bar, anchor="w", bd=0, highlightthickness=0)
        self._drag_target(self.objective_level, "move")
        self._drag_target(self.objective_bar, "move")
        self._drag_target(self.objective_text, "move")
        self._drag_target(self.objective_xp_tip, "move")
        self.objective_actions = tk.Frame(self.header, bg=self.hud_bg)
        self.objective_done = self.small_button(self.objective_actions, "", self._confirm_objective)
        self.objective_undo = self.small_button(self.objective_actions, "", self._undo_objective)
        self.objective_alternate = self.small_button(
            self.objective_actions, "", lambda: self._choose_focus_alternate(self.objective_alternate_token))
        self.objective_topic_buttons = {
            heading: self.small_button(self.objective_actions, "", lambda heading=heading: self._show_objective_topic(heading))
            for heading in TRACKER_TOPICS
        }
        self.objective_route = self.objective_topic_buttons["Layout"]
        self.objective_tips = self.objective_topic_buttons["Tipps"]
        self.objective_return = None
        self.objective_bar.bind("<Configure>", self._fit_objective_bar)
        self.objective_text.bind("<Configure>", self._fit_objective_bar)
        self.objective_actions.bind("<Configure>", self._fit_objective_bar)
        self._build_lookup_bar()
        self.route = tk.Frame(self.body, bg=self.hud_bg)
        self.route.pack(fill="x")
        self.route_links = tk.Frame(self.route_footer, bg=self.hud_bg)
        self.route_canvas = tk.Canvas(self.route, bg=self.hud_bg, bd=0, highlightthickness=0, width=1, height=1)
        self.route_scroll = ScrollArrows(self.body, self.route_canvas, self.theme.control, self.theme.accent, inset=0)
        self.route_canvas.pack(side="left", fill="both", expand=True)
        self.route_rows = tk.Frame(self.route_canvas, bg=self.hud_bg)
        self.route_window = self.route_canvas.create_window(0, 0, anchor="nw", window=self.route_rows)
        self.shown_rows = self.route_rows
        self.route_canvas.configure(yscrollcommand=self._route_scroll_extent)
        self.body.bind("<Configure>", self._refit_route)
        self.route_canvas.bind("<Configure>", self._refit_route)
        self.route_links.bind("<Configure>", self._refit_route)
        self.route_rows.bind("<Configure>", self._refit_route)
        # A child of the shell, so that the vertical header can hold it as well as the body.
        self.atlas_controls = FlowRow(self.shell, bg=self.hud_bg)
        # Controls a page hands to the vertical header, such as the build guide's phase picker.
        self.page_controls = tk.Frame(self.shell, bg=self.hud_bg)
        self.atlas_back = self.small_button(self.atlas_controls, "", self._back_from_endgame)
        self.atlas_home = self.small_button(self.atlas_controls, "", self._open_endgame_home)
        self.atlas_favorite = None
        if self.favorites_visible:
            self.atlas_favorite = self.favorite_button(self.atlas_controls, ("menu", "endgame"), "Endgame")
        self.endgame_from_lookup = False
        self.endgame = EndgamePanel(
            self.body, ATLAS_FILE,
            {"bg": self.hud_bg, "edge": self.theme.edge, "text": self.theme.text, "muted": MUTED,
             "control": self.theme.control, "active": self.theme.active, "gold": self.theme.accent,
             "info": INFO, "success": SUCCESS, "danger": DANGER},
            self.app.ui_family, self.app.title_family, self.layout.font, self._schedule_targets,
            fit_height=self._fit_atlas_height,
            layout_delay=self._menu_layout_delay,
            get_language=lambda: self.app.language, on_check=self.check_atlas_item, term_tips=self.app.term_tips,
            scale_pixels=self.layout.px, on_tab_select=self.open_atlas_tab,
            allow_experimental=lambda: self.allows("experimental"),
            make_card=self.card_shell, card_fill=self._card_surface, set_card_colors=self.set_card_shell,
        )
        self.endgame.flat_tiles = lambda: self.vertical_hud
        self._style_endgame()
        self.notes_text = GuideNotesText(self.body, wrap="word", undo=True, width=1, height=1, relief="flat", bd=0)
        self.note_images = NoteImages(self.notes_text, self.notes_store, on_open=self._open_note_image)
        self.notes_text.bind("<<Modified>>", self._notes_modified)
        self.notes_text.bind("<<Paste>>", self._paste_notes_image)
        self.notes_text.bind("<FocusOut>", self._save_notes)
        for event in WHEEL_EVENTS:
            self.notes_text.bind(event, self._notes_wheel)
        self._style_notes()

    def _style_chrome(self):
        px = self.layout.px
        self._sync_shell_anchor()
        for widget in (self.header, self.quick_settings, self.quick_visibility, self.navigation):
            widget.configure(bg=self.menu_surface)
        self.navigation.configure(pady=px(2))
        if self.navigation.winfo_manager() == "grid":
            self.navigation.grid_configure(pady=(0, px(5)))
        for button in (*self.quick_buttons, *self.tabs.values()):
            button.configure(**self._button_colors())
            button.configure(width=1, padx=0, pady=0, bd=0, highlightthickness=0, anchor="center",
                             relief="flat", overrelief="flat")
        self._layout_controls()
        self._style_tabs()

    def _hud_row(self, row):
        return 6 - row if self.vertical_hud_at_bottom else row

    def _place_hud_rows(self):
        # Navigation (2) and the lookup bar (3) keep their rows; row 1 is the guide update line's own.
        for widget, row in ((self.header, 0), (self.guide_update_bar, 1), (self.telemetry, 4), (self.feedback, 5),
                            (self.body, 6)):
            if widget.winfo_manager() == "grid":
                widget.grid_configure(row=self._hud_row(row))
        for row in (0, 6):
            self.shell.grid_rowconfigure(row, weight=int(not self.content_hidden and row == self._hud_row(6)))
        self._sync_shell_anchor()

    def _sync_shell_anchor(self):
        """Rest the shell on the lower window edge while the vertical HUD sits at the bottom.

        The shell then keeps a fixed height reaching above the window, and the free space sits above the
        body. Growing or shrinking the HUD moves the window edge above the header instead of every row.
        """
        px = self.layout.px
        padx, pady = px(6), px(VERTICAL_SHELL_PADDING if self.vertical_hud else 5)
        shell = self.shell
        if self.vertical_hud_at_bottom:
            if shell.winfo_manager() == "pack":
                shell.pack_forget()
            height = max(self.window.winfo_screenheight(), self.layout.top_bar_available_height(), self.layout.height)
            shell.place(x=padx, y=-pady, relx=0, rely=1, anchor="sw", relwidth=1, width=-2 * padx, height=height)
            shell.grid_anchor("s")
            self._fit_shell_spacer(self.layout.height)
            return
        if shell.winfo_manager() == "place":
            shell.place_forget()
        shell.pack_configure(fill="both", expand=True, padx=padx, pady=pady)
        shell.grid_anchor("nw")
        self._fit_shell_spacer(self.layout.height)

    def _fit_shell_spacer(self, height):
        """Fill the anchored shell above the body, so that the body ends at the window's top edge."""
        body = getattr(self, "body", None)
        if body is None or body.winfo_manager() != "grid":
            return
        spacer = 0
        if self.shell.winfo_manager() == "place":
            info = self.shell.place_info()
            spacer = max(0, int(float(info["height"])) - height - 2 * int(float(info["y"])))
        if spacer != self.shell_spacer:
            self.shell_spacer = spacer
            body.grid_configure(pady=(spacer, 0))

    def _follow_bottom_edge(self, height):
        """Move the bottom-anchored shell along with the window edge, ahead of Tk's next layout pass."""
        shell = getattr(self, "shell", None)
        if shell is None or shell.winfo_manager() != "place":
            return
        info = shell.place_info()
        offset = int(float(info["y"]))
        if int(float(info["height"])) < height + 2 * offset:
            shell.place_configure(height=height)  # The HUD moved to a taller monitor.
        self._fit_shell_spacer(height)
        move = getattr(self.app.native, "move_child", None)
        if move is not None and shell.winfo_ismapped() and shell.winfo_height() > 1:
            move(shell, shell.winfo_x(), height + offset - shell.winfo_height())

    def _bottom_chrome_height(self):
        height = self.layout.px(VERTICAL_SHELL_PADDING if self.vertical_hud else 5)
        if self.vertical_hud_at_bottom:
            for widget in (self.header, self.lookup_bar, self.guide_update_bar, self.telemetry, self.feedback):
                if widget.winfo_manager() == "grid":
                    padding = widget.grid_info()["pady"]
                    pixels = widget.winfo_pixels
                    height += widget.winfo_reqheight()
                    height += sum(map(pixels, padding)) if isinstance(padding, tuple) else 2 * pixels(padding)
        return height

    def _nav_buttons(self):
        hidden = () if self.experience_level == "first_steps" else self.app.prefs.get("hidden_hud_tabs", ())
        return [(name, button) for name, button in self.tabs.items()
                if self.section_available(name) and (self.welcome_sample or name not in hidden)]

    def _visible_quick_buttons(self):
        if self.desktop_mode:
            return (self.options_button,)
        hidden = () if self.welcome_sample else self.app.prefs.get("hidden_hud_quick", ())
        if not self.welcome_sample and not self.app.prefs.get("hud_quick_visible", True):
            return (self.options_button,)
        return (self.options_button,) + tuple(button for name, button in (
            ("eye", self.eye_button), ("lock", self.lock_button),
        ) if name not in hidden)

    def hud_hover_actions(self):
        if self.welcome_sample is not None or self.app.click_through or self.layout.gesture:
            return ()
        english = self.display_language == "en"
        extra_actions = tuple((button, button.cget("text")) for button in
                              (self.companion.build_close_button, self.companion.build_blueprint_button)
                              if button is not None and button.winfo_exists())
        visibility = (("Runbook ausklappen", "Expand Runbook") if self.content_hidden else
                      ("Runbook einklappen", "Collapse Runbook"))
        return (
            (self.brand_label, ("Runbook-Fenster: anzeigen, Optionen, beenden",
                                "Runbook window: show, settings, quit")[english]),
            (self.options_button, ("Runbook-Optionen öffnen", "Open Runbook settings")[english]),
            (self.eye_button, visibility[english]),
            (self.lock_button, ("Spielansicht sperren", "Lock in-game view")[english]),
            (self.vertical_reader_close, ("Ansicht schließen", "Close view")[english]),
            (self.vertical_reader_expand, self._reader_height_hint()[english]),
            (self.speedrun_clock, ("Timer-Details ein- oder ausblenden", "Toggle timer details")[english]),
            *((button, button.cget("text")) for button in
              (self.lookup_search, self.lookup_hide, self.lookup_home, self.lookup_back)),
            (self.campaign_book_button,
             "Browse all campaign areas" if english else "Alle Kampagnengebiete ansehen"),
            *extra_actions,
            *getattr(self.route_rows, "hover_actions", ()),
            *self.page_tab_hints,
            *((button, HUD_TABS[name][english]) for name, button in self.tabs.items()),
        )

    def _layout_controls(self):
        buttons = self._nav_buttons()
        self.navigation.place_forget()
        if self.content_hidden or not buttons:
            self.navigation.grid_remove()
            return
        vertical = self.vertical_hud
        names = {name for name, _ in buttons}
        for name, surface in self.nav_surfaces.items():
            if name not in names:
                surface.grid_remove()
        for column in range(len(self.nav_surfaces)):
            self.navigation.columnconfigure(column, weight=0, uniform="", minsize=0)
            self.navigation.rowconfigure(column, minsize=0, weight=0, uniform="")
        if vertical:
            self.navigation.grid_remove()
            tile = self.layout.px(VERTICAL_NAV_TILE)
            columns = min(VERTICAL_NAV_COLUMNS, len(buttons))
            self.navigation.configure(bg=self.menu_surface, pady=0)
            self.navigation.place(in_=self.header, relx=1, x=0, y=0, anchor="ne", width=tile * columns)
            for column in range(columns):
                self.navigation.columnconfigure(column, weight=1, uniform="hud_tools", minsize=tile)
            for index, (name, _) in enumerate(buttons):
                row, column = divmod(index, columns)
                self.navigation.rowconfigure(row, minsize=self.layout.px(VERTICAL_NAV_ROW), weight=1,
                                             uniform="vertical_navigation")
                self.nav_surfaces[name].grid(row=row, column=column, sticky="nsew", padx=0)
            return
        self.navigation.configure(bg=self.menu_surface, pady=self.layout.px(2))
        self.navigation.grid()
        for column, (name, _) in enumerate(buttons):
            self.navigation.columnconfigure(column, weight=1, uniform="hud_tools")
            gap = self.layout.px(3) if column < len(buttons) - 1 else 0
            self.nav_surfaces[name].grid(row=0, column=column, sticky="nsew", padx=(0, gap))

    def refresh_experience(self):
        if not self.section_available("endgame"):
            self.endgame_mode = False
            self.endgame_history.clear()
        if not self.section_available(self.guide_section):
            self.guide_section = "quest"
        if not self.section_available("lookup") or not self.lookup_category_available(self.lookup_category):
            if self.lookup_dialog:
                self.lookup_dialog.destroy()
            self.reset_lookup()
        elif self.lookup_entry and not self.lookup_entry_available(self.lookup_entry):
            self.lookup_entry, self.lookup_page = None, 0
        self._layout_controls()
        self._style_tabs()
        self._draw_header()
        self.refresh_guide()

    def _icon_pixels(self, size):
        return self.layout.content_px(size * self.layout.scale / 100)

    def _set_hud_icon(self, button, name, size, color, *, artwork=""):
        key = artwork or name, size, color
        if getattr(button, "hud_icon_key", None) != key:
            if name == "brand":
                image = self.app.brand_mark(size)
            else:
                ref, fallback = HUD_ICON_ART.get(name, ("", name))
                image = build_icon(button, artwork or ref, size) or hud_icon(button, fallback, size, color)
            button.configure(image=image)
            button.hud_icon_key = key
            button.hud_icon = image

    def _style_nav_icons(self, event=None):
        theme = self.theme
        px = self.layout.px
        size = self._icon_pixels(26 if self.desktop_mode else 23)
        buttons = self._nav_buttons()
        width = self.navigation.winfo_width()
        english = self.display_language == "en"
        vertical = self.vertical_hud
        labels = {name: HUD_TABS[name][english] for name, _ in buttons
                  if (self.app.hud_icon_labels or (name == "quest" and not self.allows("campaign_tools")))}
        if vertical:
            labels = {}
            size = px(VERTICAL_NAV_ROW - 4)
        font = self.ui_font(8, "bold")
        if width > 1 and buttons and not vertical:
            tile_width = (width - (len(buttons) - 1) * px(3)) // len(buttons)
            size = max(1, min(size, tile_width - px(6)))
            for points in (7, 6):
                if all(font.measure(label) <= tile_width - px(4) for label in labels.values()):
                    break
                font = self.ui_font(points, "bold")
        tab_padding = theme.treatment.tab_padding + (3 if self.desktop_mode else 0)
        height = px(VERTICAL_NAV_ROW) if vertical else max(px(25), size) + 2 * px(tab_padding)
        if labels:
            height += font.metrics("linespace") + px(2)
        self.navigation.rowconfigure(0, minsize=height)
        current = self.active_guide_tab
        for name, button in buttons:
            endgame_tab = name == "endgame" and self.endgame_mode
            campaign_tab = name == "quest" and not self.endgame_mode
            active = name == current
            color = theme.accent if active else theme.text
            background = theme.active if active and self.menu_background == "opaque" else self.menu_surface
            hover = theme.active
            border = theme.accent if active else mix_color(theme.edge, self.menu_surface, .24)
            hover_color = theme.accent
            if endgame_tab:
                background = mix_color(theme.control, "#744346", .58 if active else .38)
                hover, border = mix_color(theme.control, "#744346", .78), "#ab7474"
                color = hover_color = status_color(theme, DANGER)
            elif campaign_tab:
                color = hover_color = self.section_color(GUIDE_BLUE)
                border = mix_color(theme.edge, color, .46 if active else .29)
                hover = mix_color(theme.control, color, .27)
                if self.menu_background == "opaque":
                    background = mix_color(theme.control, color, .17 if active else .10)
            surface = self.nav_surfaces[name]
            surface.set_inset(px(1 if vertical else 2))
            surface.set_colors(bg=self.menu_surface, fill=background, border=self.menu_surface if vertical else border)
            button.configure(bg=background, fg=color, activebackground=hover,
                             activeforeground=hover_color,
                             highlightthickness=0, highlightbackground=border,
                             highlightcolor=theme.text, takefocus=True)
            self._set_hud_icon(button, name, size, color)
            button.configure(text=labels.get(name, ""), compound="top", width=1,
                             height=max(1, height - 2 * surface.inset), padx=0, font=font)
            if self.welcome_sample:
                button.configure(state="disabled", disabledforeground=color, cursor="arrow")

    def _style_quick_icons(self, available):
        theme, px = self.theme, self.layout.px
        english = self.display_language == "en"
        locked = self.welcome_sample is not None or self.app.click_through
        visible = self._visible_quick_buttons()
        vertical = self.vertical_hud
        content_px = self.layout.content_px
        logo_width = content_px(VERTICAL_ICON_WIDTH if vertical else 24)
        size = px(VERTICAL_ICON_ROW - 4) if vertical else min(self._icon_pixels(18), content_px(23))
        space = max(1, available - logo_width)
        tile_width = px(VERTICAL_ICON_WIDTH) if vertical else max(1, min(size + px(8), space // len(visible)))
        size = max(1, min(size, tile_width - px(4)))
        eye_label = ("Einblenden", "Show") if self.content_hidden else ("Ausblenden", "Hide")
        controls = (
            (self.options_button, "settings", "Settings" if english else "Optionen", "#ffffff"),
            (self.eye_button, "eye_off" if self.content_hidden else "eye", eye_label[english],
             status_color(theme, HUD_COLLAPSED_RED) if self.content_hidden else theme.text),
            (self.lock_button, "locked" if locked else "unlocked", "Lock" if english else "Schloss",
             GOLD if locked else status_color(theme, HUD_COLLAPSED_RED)),
        )
        font = self.ui_font(8, "bold")
        show_labels = self.app.hud_icon_labels and not vertical
        if show_labels:
            for points in (8, 7, 6):
                font = self.ui_font(points, "bold")
                if sum(max(tile_width, font.measure(label) + px(6))
                       for button, _, label, _ in controls if button in visible) <= space:
                    break
            else:
                show_labels = False
        height = px(VERTICAL_ICON_ROW) if vertical else max(content_px(25), size + px(6))
        if show_labels:
            height += font.metrics("linespace") + px(1)
        for rail in (self.quick_settings, self.quick_visibility):
            for index in range(2):
                rail.rowconfigure(index, minsize=0, weight=0, uniform="")
                rail.columnconfigure(index, minsize=0)
        self._set_hud_icon(self.brand_label, "brand", size if vertical else content_px(18), GOLD)
        clickable = self._brand_clickable
        # Tk stipples the logo in the disabled state. The command gates interaction.
        self.brand_label.configure(bg=self.menu_surface, activebackground=self.menu_surface,
                                   takefocus=clickable,
                                   cursor="hand2" if clickable else "arrow")
        self.brand_label.grid(row=0, column=0, sticky="nsew")
        self.quick_settings.columnconfigure(0, minsize=logo_width)
        self.quick_settings.rowconfigure(0, minsize=height)
        left_width, right_width = logo_width, 0
        right_index = 0
        for column, (button, icon, label, color) in enumerate(controls):
            if button not in visible:
                button.grid_remove()
                continue
            button_width = max(tile_width, font.measure(label) + px(6)) if show_labels else tile_width
            if column == 0:
                self.quick_settings.columnconfigure(1, minsize=button_width)
                button.grid(row=0, column=1, sticky="nsew")
                left_width += button_width
            else:
                self.quick_visibility.columnconfigure(right_index, minsize=button_width)
                self.quick_visibility.rowconfigure(0, minsize=height, weight=int(vertical))
                button.grid(row=0, column=right_index, sticky="nsew")
                right_width += button_width
                right_index += 1
            self._set_hud_icon(button, icon, size, color)
            if button is self.eye_button and not show_labels:
                actions = (("Runbook ausklappen", "Expand Runbook") if self.content_hidden else
                           ("Runbook einklappen", "Collapse Runbook"))
                label = actions[english]
            button.configure(text=label, compound="top" if show_labels else "none", fg=color,
                             disabledforeground=color, activeforeground=color, bg=self.menu_surface, font=font,
                             state="disabled" if self.welcome_sample else "normal")
        if vertical:
            self.quick_settings.rowconfigure(0, weight=1)
        return left_width, right_width, height

    def _style_tabs(self):
        self._style_nav_icons()

    def apply_theme(self):
        theme = self.theme
        self._refresh_window_background()
        if self.desktop_mode and self.window.winfo_viewable():
            self._style_desktop_frame()
        self._style_chrome()
        self._style_notes()
        self.speedrun_clock.configure(fg=theme.accent, activeforeground=theme.accent, disabledforeground=theme.accent,
                                      font=self.ui_font(9, "bold"))
        self.boss_metric.configure(fg=theme.accent, font=self.ui_font(9, "bold"))
        self.level_status.configure(font=self.ui_font(9, "bold"))
        self.feedback.configure(bg=theme.control, fg=theme.accent, font=self.ui_font(9))
        self.guide_update_bar.configure(bg=theme.control)
        self.guide_update_text.configure(bg=theme.control, fg=theme.accent, font=self.ui_font(9))
        for button in (self.guide_update_button, self.guide_later_button):
            button.configure(font=self.ui_font(9, "bold"), **self._button_colors())
        self.route_scroll.colors(theme.control, theme.accent)
        self._style_endgame()
        self._draw_header()
        self.refresh_guide()

    def _style_endgame(self):
        effects = self.welcome_sample.accents if self.welcome_sample else self.app.card_accents
        colors = {"progression": ATLAS_WAYSTONE_TONE, "quests": QUEST, "crafting": "#eaaf79", "affixes": OPTIONAL,
                  "tablets": ATLAS_TABLET_TONE, "device": self.theme.accent, "advanced": OPTIONAL, "boss": DANGER}
        self.endgame.palette["bg"] = self.hud_bg
        self.endgame.apply_theme(self.theme, surface=self.card_surface,
                                 body_family=self.app.theme_font(theme=self.theme), heading_family=self.app.theme_font(theme=self.theme, heading=True),
                                 control_family=self.app.theme_font(theme=self.theme),
                                 info=self.section_color(INFO), success=self.section_color(SUCCESS),
                                 danger=self.section_color(DANGER),
                                 tab_colors={tab: self.section_color(color) for tab, color in colors.items()},
                                 accents=effects in {"headings", "both"},
                                 term_colors={role: self.section_color(color) for role, color in
                                              {**ROLE_COLORS, "success": SUCCESS}.items()},
                                 tint_sections=effects in {"cards", "both"} and self.card_background != "off",
                                 roomy=self.desktop_mode)

    def check_atlas_item(self, task, checked):
        if self.app.check_item(task, checked):
            self.update(self.app.state)

    @property
    def card_background(self):
        return self.welcome_sample.background if self.welcome_sample else self.app.card_background

    def _translucent(self, color, opacity):
        """Half-transparent surface without colour key: a key colour for the Linux mirror, else a mix."""
        if self.app.mirrored_background:
            return self.app.translucent_key(color, opacity)
        return mix_color(self.hud_bg, color, opacity)

    @property
    def menu_background(self):
        return "opaque" if self.desktop_mode else self.app.menu_background

    @property
    def plan_colors(self):
        """The Blueprint planner's palette of this theme: the look of the 2nd-screen window."""
        cached = getattr(self, "_plan_colors", None)
        if cached is None or cached[0] is not self.theme:
            from poe2_build_import_interface_workspace import plan_palette

            cached = self._plan_colors = (self.theme, plan_palette(self.theme))
        return cached[1]

    @property
    def menu_surface(self):
        if self.menu_background == "opaque":
            return self.theme.menu_color
        if self.menu_background == "translucent" and not self.app.color_key:
            return self._translucent(self.theme.menu_color, MENU_TRANSLUCENT_OPACITY)
        return self.hud_bg

    @property
    def card_surface(self):
        return self._card_surface(self.theme.control)

    def _card_surface(self, color):
        if self.card_background == "opaque":
            return color
        if self.card_background == "translucent" and self.desktop_mode:
            return mix_color(self.hud_bg, color, CARD_TRANSLUCENT_OPACITY)
        if self.card_background == "translucent" and not self.app.color_key:
            # Without a colour key the Tk surface is opaque: the preview mixes the colour,
            # the Linux mirror turns a key colour into real partial transparency.
            return self._translucent(color, CARD_TRANSLUCENT_OPACITY)
        return self.hud_bg

    def card_shell(self, parent, *, bg=None, fill=None, border=None, radius=5, inset=3, border_inset=1):
        """Keep the logical color separate from the key used by the native HUD."""
        bg = parent.cget("bg") if bg is None else bg
        fill = self.theme.control if fill is None else fill
        border = self.theme.edge if border is None else border
        if self.desktop_mode:
            # The planner's cards: rounder corners and a soft edge.
            radius, border = max(radius, self.layout.px(8)), self._soft_card_edge(border, fill)
        surface = RoundedSurface(parent, bg=bg, fill=self._card_surface(fill),
                                 border=self._card_border(border), radius=radius,
                                 inset=inset, border_inset=border_inset)
        surface.card_backdrop_color = fill
        return surface

    def _soft_card_edge(self, border, fill):
        return mix_color(border, fill, .35) if self.desktop_mode else border

    def set_card_shell(self, surface, *, bg=None, fill=None, border=None):
        if fill is not None:
            surface.card_backdrop_color = fill
        if border is not None:
            # A card keeps the soft edge it was drawn with when its border changes, as for a chosen topic.
            border = self._soft_card_edge(border, getattr(surface, "card_backdrop_color", self.theme.control))
        surface.set_colors(bg=bg, fill=self._card_surface(fill) if fill is not None else None,
                           border=self._card_border(border) if border is not None else None)

    def _card_border(self, color):
        return "" if self.card_background == "off" else color

    def enter(self):
        if self.app.welcome is not None and not self.welcome_sample:
            return
        if not self.app.color_key:
            if self.desktop_mode:
                self.window.attributes("-alpha", 1)
            elif self.background_shape and not self.background_shape.stopped:
                # Linux mirror: the ARGB mirror draws the guide, while the Tk window takes input.
                self.window.attributes("-alpha", 1/255)
            else:
                self.window.attributes("-alpha", self.app.overlay_alpha()/255)
        self.restoring_window = True
        try:
            if self.vertical_hud and not self.layout.has_geometry:
                # Let the first vertical layout settle at a real width before mapping it.
                self.window.geometry(f"{self.layout.width}x{self.layout.height}")
            self.window.deiconify()
            self.window.update_idletasks()
            dpi = self.layout.dpi
            self.layout.restore()
        finally:
            self.restoring_window = False
        if self.layout.dpi != dpi:
            self._style_chrome()
            self._draw_header()
        self._apply_entry_click_mode()
        self._schedule_targets()
        self.update(self.app.state)

    def switch_window_mode(self, enabled):
        was_shown = self.window.state() != "withdrawn"
        if enabled and self.objective_details:
            self.objective_details = False
            self.live_tracker_compact_override = None
        if self.desktop_mode:
            self._flush_desktop_geometry()
        if self.content_hidden:
            self.toggle_content(automatic=True)
        self._clear_wheel_target()
        if self.click_targets:
            self.click_targets.hide()
            if self.app.color_key:
                # Tk rebuilds the native owner when changing window decorations.
                # The old owned hit window cannot be mapped again after that.
                self.click_targets.window.destroy()
                self.click_targets = None
        if self.background_shape:
            self.background_shape.close()
            self.background_shape = None
        self._hide_backdrops()
        self.window.withdraw()
        self.layout.set_second_monitor(enabled)
        self._configure_window_frame()
        self._place_hud_rows()
        if not enabled and self.app.native and self.click_targets is None:
            self._create_click_targets()
        if not enabled and self.app.mirrored_background:
            self.background_shape = BackgroundMirror(self)
        self.apply_theme()
        if was_shown:
            self.enter()

    def _apply_entry_click_mode(self):
        try:
            self.set_click_mode(self.app.click_through)
        except (OSError, tk.TclError):
            if not self.app.click_through:
                raise
            logging.exception("Spielmodus konnte nicht aktiviert werden.")
            self.app.click_through = False
            self.set_click_mode(False)
            self.flash("Bearbeiten · F9 zum Spielen")

    def leave(self):
        self._save_notes()
        self._flush_desktop_geometry()
        self._clear_wheel_target()
        self.layout.finish()
        if self.click_targets:
            self.click_targets.hide()
        if self.background_shape:
            self.background_shape.hide()
        if self.lookup_dialog:
            self.lookup_dialog.destroy()
        self.window.withdraw()
        self._hide_backdrops()

    def _hide_backdrops(self):
        for background, _ in self.backdrops.values():
            background.withdraw()
        self.backdrop_states.clear()

    def close(self):
        self._clear_live_tracker_feedback()
        self._save_notes()
        self._flush_desktop_geometry()
        if self.lookup_dialog:
            self.lookup_dialog.destroy()
        self._clear_wheel_target()
        self._finish_gesture()
        if self.click_targets:
            self.click_targets.hide()
        if self.background_shape:
            self.background_shape.close()
        for job in (self.resize_job, self.feedback_job, self.measuring, self.wheel_job, self.wheel_settle_job,
                    self.backdrop_job, self.lookup_preview_job, self.search_warmup_job,
                    self.objective_fit_job, self.market_poll_job, self.item_check_visibility_job,
                    self.staging_job, self.frame_stage_job, self.retire_job, self.market_render_job,
                    self.desktop_resize_job, self.desktop_cover_job):
            if job:
                self.window.after_cancel(job)
        for background, _ in self.backdrops.values():
            background.destroy()
        self.window.destroy()

    def _style_desktop_frame(self, settle=True):
        # The 2nd-screen window wears the Blueprint planner's title bar: its toolbar colour and soft edge.
        if self.app.native:
            if settle:
                self.window.update_idletasks()  # a changed decoration gets a new frame window once Tk maps it
            colors = self.plan_colors
            self.app.native.style_dialog(self.window, palette=(colors.line, colors.bar, colors.text))

    def set_click_mode(self, enabled):
        if self.desktop_mode:
            desktop_mode = getattr(self.app.native, "set_desktop_mode", None)
            if desktop_mode:
                desktop_mode(self.window)
                self._style_desktop_frame()
            self.header.configure(cursor="arrow")
            self._draw_header()
            return
        if self.app.native:
            self.app.native.set_click_mode(self.window, enabled, alpha=self.app.overlay_alpha(), capture=True)
        if not enabled or self.app.locked_mouse_passthrough:
            self._clear_wheel_target()
        self.header.configure(cursor="arrow" if enabled else "fleur")
        try:
            self._sync_click_mode()
        except (OSError, tk.TclError):
            self.click_targets.hide()
            self.app.native.set_click_mode(self.window, False, capture=True)
            self.header.configure(cursor="fleur")
            raise
        if self.app.locked_mouse_passthrough and self.notes_open:
            self.close_notes(clear_title_focus=True)
        self._draw_header()
        self._schedule_targets()
        if self.app.settings_visible():
            self.app.settings.lift()

    def _sync_click_mode(self):
        if self.click_targets and self.window.winfo_viewable():
            # Even with an opaque toolbar, guide controls may have a colour-key
            # background. Keep their hit areas available while moving the HUD.
            if not self.desktop_mode and (self.app.color_key or self.app.click_through or self.menu_background != "opaque"):
                self.click_targets.show()
            else:
                self.click_targets.hide()

    def _mapped(self, event):
        # On Windows Tk can replace the native wrapper when first mapping a
        # toplevel. Styles applied by enter() to the old handle do not survive.
        if (event.widget is self.window and (self.app.color_key or self.desktop_mode) and not self.welcome_sample
                and self.app.current is self and self.app.visible and self.app.welcome is None):
            self._apply_entry_click_mode()
        elif event.widget is self.window and self.desktop_mode and not self.welcome_sample:
            self._style_desktop_frame(settle=False)
        self._schedule_targets()

    def flash(self, message):
        if self.content_hidden:
            return
        if self.feedback_job:
            self.window.after_cancel(self.feedback_job)
        self.lock_reminder_visible = False
        self.feedback.configure(text=message, width=0, wraplength=0)
        self.feedback.grid(row=self._hud_row(5), column=0, sticky="w", pady=(0, 3))
        if self.layout.top_bar:
            self._fit_objective_bar()
        self.feedback_job = self.window.after(1800, self._clear_feedback)

    def _clear_feedback(self):
        self.feedback.grid_remove()
        self.feedback_job = None
        if self.layout.top_bar:
            self._fit_objective_bar()

    def _fit_lock_reminder(self, event):
        if self.lock_reminder_visible:
            width = max(1, event.width - 2 * self.feedback.winfo_pixels(self.feedback.cget("padx")))
            if self.feedback.winfo_pixels(self.feedback.cget("wraplength")) != width:
                self.feedback.configure(wraplength=width)

    def sync_lock_reminder(self):
        if self.feedback_job:
            return
        unlocked_at = self.app.hud_unlocked_at
        due = (unlocked_at is not None and time.monotonic() - unlocked_at >= HUD_UNLOCK_REMINDER_SECONDS
               and self.app.hud_visible and not self.desktop_mode and not self.content_hidden)
        if due:
            message = ("Please lock the in-game view again. Some Runbook features may be limited while it is unlocked."
                       if self.display_language == "en" else
                       "Bitte sperre die Spielansicht wieder. Sonst können Runbook-Funktionen eingeschränkt sein.")
            if self.lock_reminder_visible and self.feedback.winfo_manager() and self.feedback.cget("text") == message:
                return
            self.lock_reminder_visible = True
            self.feedback.configure(text=message, width=1, anchor="w", justify="left")
            self.feedback.grid(row=self._hud_row(5), column=0, sticky="ew", pady=(0, 3))
        elif self.lock_reminder_visible:
            self.lock_reminder_visible = False
            self.feedback.grid_remove()
        else:
            return
        if self.layout.top_bar:
            self._fit_objective_bar()

    def _fit_guide_update(self, event):
        width = max(1, event.width - 2 * self.guide_update_text.winfo_pixels(self.guide_update_text.cget("padx")))
        if self.guide_update_text.winfo_pixels(self.guide_update_text.cget("wraplength")) != width:
            self.guide_update_text.configure(wraplength=width)

    def sync_guide_update(self):
        """Offer a newer Runbook, else the newer version of the guide being played, while the Runbook is
        expanded. One line serves both; the guide's offer follows once the Runbook's is taken or put off."""
        offer = None
        if not (self.content_hidden or self.welcome_sample):
            waiting = self.app.waiting_guide()  # also hands waiting versions to guides no longer in use
            update = self.app.waiting_runbook_update()
            offer = ("runbook", *update) if update else ("guide", *waiting) if waiting else None
        shown = (*offer, self.display_language) if offer else None
        if shown == self.guide_update_shown and bool(shown) == (self.guide_update_bar.winfo_manager() == "grid"):
            return
        self.guide_update_shown = shown
        if shown:
            kind, key, detail, language = shown
            english = language == "en"
            self.guide_update_key = kind, key
            if kind == "runbook":
                label, action = detail
                text = (f"Update available for the Runbook ({label})." if english else
                        f"Update für das Runbook verfügbar ({label}).")
                if action == "install":
                    text += " The Runbook restarts for it." if english else " Das Runbook startet dabei neu."
                button = (("Download" if english else "Herunterladen") if action == "download" else
                          "Update" if english else "Aktualisieren")
            else:
                text = (f"Update available for the build guide “{detail}”." if english else
                        f"Update für den Build-Guide „{detail}“ verfügbar.")
                button = "Update" if english else "Aktualisieren"
            self.guide_update_text.configure(text=text)
            self.guide_update_button.configure(text=button)
            self.guide_later_button.configure(text="Later" if english else "Später")
            self.guide_update_bar.grid(row=self._hud_row(1), column=0, sticky="ew", pady=(0, 3))
        else:
            self.guide_update_key = None
            self.guide_update_bar.grid_remove()
        if self.layout.top_bar:
            self._fit_objective_bar()
        self._schedule_targets()

    def _take_guide_update(self):
        kind, key = self.guide_update_key or (None, None)
        if kind == "runbook":
            self.app.take_runbook_update()
            self.sync_guide_update()
        elif key and self.app.take_website_guide(key):
            self.sync_guide_update()
            self.flash("Build guide updated." if self.display_language == "en" else "Build-Guide aktualisiert.")

    def _put_off_guide_update(self):
        kind, key = self.guide_update_key or (None, None)
        english = self.display_language == "en"
        if kind == "runbook":
            self.app.put_off_runbook_update()
            self.sync_guide_update()
            self.flash("The update is offered again at the next start." if english else
                       "Das Update wird beim nächsten Start wieder angeboten.")
        elif key:
            self.app.put_off_website_guide(key)
            self.sync_guide_update()
            self.flash("The new version applies from the next start." if english else
                       "Die neue Fassung gilt ab dem nächsten Start.")

    def _configured(self, event):
        self._schedule_targets()
        if event.widget is self.window and self.desktop_mode and self.app.native:
            size = event.width, event.height
            if size != self.desktop_size:
                first = self.desktop_size is None
                self.desktop_size = size
                if not first:
                    # Tk relayouts and repaints every card on each drag step (about half a second on a
                    # filled page). The content stays out of the window until the edge comes to rest.
                    held = getattr(self.app.native, "mouse_button_held", None)
                    if self.desktop_resize_job is not None:
                        self.window.after_cancel(self.desktop_resize_job)
                    elif self.shell.winfo_manager() == "pack" and held is not None and held():
                        self.desktop_shell_pack = self.shell.pack_info()
                        self.shell.pack_forget()
                    self.desktop_resize_job = self.window.after(DESKTOP_RESIZE_SETTLE_MS, self._desktop_resize_settled)
                    return
        if event.widget is self.window and not self.resize_job:
            self.resize_job = self.window.after_idle(self._update_dpi)
            if self.desktop_mode or self.lookup_bar.winfo_manager():
                self._refit_route()

    def _desktop_resize_settled(self):
        self.desktop_resize_job = None
        if self.app.closed or not self.window.winfo_exists():
            return
        packing, self.desktop_shell_pack = self.desktop_shell_pack, None
        if packing is not None and not self.shell.winfo_manager():
            packing.pop("in", None)
            self._cover_desktop_content()
            self.shell.pack(**packing)
        if self.resize_job is None:
            self.resize_job = self.window.after_idle(self._update_dpi)
        self._refit_route()

    def _cover_desktop_content(self):
        """Keep the returning content out of sight until Tk has wrapped it at the new size."""
        if self.desktop_cover is None:
            self.desktop_cover = tk.Frame(self.window, bd=0, highlightthickness=0)
        self.desktop_cover.configure(bg=self.hud_bg)
        self.desktop_cover.place(x=0, y=0, relwidth=1, relheight=1)
        self.desktop_cover.lift()
        self.desktop_cover_deadline = time.monotonic() + ROUTE_STAGE_LIMIT_MS / 1000
        if self.desktop_cover_job is not None:
            self.window.after_cancel(self.desktop_cover_job)
        self.desktop_cover_job = self.window.after(MENU_LAYOUT_SETTLE_MS, self._uncover_desktop_content)

    def _uncover_desktop_content(self):
        self.desktop_cover_job = None
        if self.app.closed or not self.window.winfo_exists():
            return
        arranging = (self.desktop_resize_job is not None or self.resize_job is not None or self.measuring is not None
                     or self.staged_rows is not None or self._layout_pending(self.shell)
                     or self._layout_pending(self.route_rows))
        if arranging and time.monotonic() < self.desktop_cover_deadline:
            self.desktop_cover_job = self.window.after(ROUTE_STAGE_POLL_MS, self._uncover_desktop_content)
            return
        self.desktop_cover.place_forget()

    def _queue_desktop_geometry(self):
        if self.restoring_window or not self.layout.capture_desktop_geometry():
            return
        if self.desktop_save_job is not None:
            self.window.after_cancel(self.desktop_save_job)
        self.desktop_save_job = self.window.after(250, self._save_desktop_geometry)

    def _save_desktop_geometry(self):
        self.desktop_save_job = None
        self.layout.save()

    def _flush_desktop_geometry(self):
        changed = self.layout.capture_desktop_geometry()
        if self.desktop_save_job is not None:
            self.window.after_cancel(self.desktop_save_job)
            changed = True
        if changed:
            self._save_desktop_geometry()

    def sync_backdrop(self):
        try:
            self._draw_backdrop()
        finally:
            self.backdrop_job = None

    def _draw_backdrop(self):
        native = self.app.native
        if self.desktop_mode or not self.app.color_key or not self.window.winfo_viewable():
            if self.backdrop_states:
                self._hide_backdrops()
            return

        origin_x, origin_y = self.window.winfo_rootx(), self.window.winfo_rooty()
        menu_rectangles = []
        card_rectangles = []
        settling = ((self.endgame.layout_pending or self.endgame.covering) if self.showing_atlas else
                    self.route_layout_delay and self.route.winfo_manager())
        keep_cards = settling and self.card_background == "translucent" and not (self.notes_open or self.content_hidden)

        def clipped(widget, clip):
            if not widget.winfo_viewable():
                return None
            left, top, right, bottom = clip
            x1, y1, x2, y2 = ClickTargets._size(widget)
            box = max(left, x1), max(top, y1), min(right, x2), min(bottom, y2)
            return box if box[0] < box[2] and box[1] < box[3] else None

        def shade(widget, clip, rectangles, color, *, rounded=False):
            box = clipped(widget, clip)
            if box is None:
                return
            x1, y1, x2, y2 = box
            round_edge = rounded and isinstance(widget, RoundedSurface) and box == ClickTargets._size(widget)
            if round_edge:
                edge = widget.border_inset
                x1, y1, x2, y2 = x1 + edge, y1 + edge, x2 - edge - 1, y2 - edge - 1
            region = (x1-origin_x, y1-origin_y, x2-origin_x, y2-origin_y, color)
            rectangles.append((*region, widget.radius) if round_edge else region)

        def shade_card_tree(widget, clip):
            visible = clipped(widget, clip)
            if visible is None:
                return
            color = getattr(widget, "card_backdrop_color", None)
            if color is not None:
                shade(widget, visible, card_rectangles, color, rounded=True)
            for child in widget.winfo_children():
                shade_card_tree(child, visible)

        if self.menu_background == "translucent":
            clip = ClickTargets._size(self.window)
            menu = self.header_menu if self.vertical_hud else self.header
            shade(menu, clip, menu_rectangles, self.theme.menu_color)
            shade(self.navigation, clip, menu_rectangles, self.theme.menu_color)
        if self.card_background == "translucent" and not self.content_hidden and not keep_cards:
            if self.showing_objective_bar:
                clip = ClickTargets._size(self.window)
                shade(self.objective_bar, clip, card_rectangles, self.theme.control)
                for button in self.objective_actions.winfo_children():
                    if button.winfo_viewable():
                        shade(button, clip, card_rectangles, button.guide_backdrop_color)
            viewport = self._scroll_widget()
            if viewport.winfo_viewable():
                clip = ClickTargets._size(viewport)
                if self.notes_open:
                    shade(viewport, clip, card_rectangles, self.theme.control)
                elif self.showing_atlas:
                    # Like the Linux mirror, the reader itself stays see-through. Detail blocks come first,
                    # so the cards and buttons inside them keep their own colour.
                    left, top = viewport.winfo_rootx(), viewport.winfo_rooty()
                    for x1, y1, x2, y2, color in self.endgame.backdrop_surfaces():
                        box = (max(clip[0], left + x1), max(clip[1], top + y1),
                               min(clip[2], left + x2), min(clip[3], top + y2))
                        if box[0] < box[2] and box[1] < box[3]:
                            card_rectangles.append((box[0] - origin_x, box[1] - origin_y,
                                                    box[2] - origin_x, box[3] - origin_y, color))
                    shade_card_tree(self.endgame, ClickTargets._size(self.endgame))
                else:
                    for card in self.route_rows.winfo_children():
                        if getattr(card, "guide_card", False):
                            shade(card, clip, card_rectangles, card.guide_backdrop_color)
                        for tile, color in getattr(card, "guide_backdrop_tiles", ()):
                            shade(tile, clip, card_rectangles, color)
                    shade_card_tree(self.route_rows, clip)

        target = native.hwnd(self.window)
        rect = native.positioned_at(target)
        if not rect:
            return
        self._paint_backdrop("menu", target, rect, menu_rectangles, MENU_TRANSLUCENT_OPACITY)
        if not keep_cards:
            self._paint_backdrop("cards", target, rect, card_rectangles, CARD_TRANSLUCENT_OPACITY)

    def _paint_backdrop(self, layer, target, rect, rectangles, opacity):
        backdrop = self.backdrops.get(layer)
        previous = self.backdrop_states.get(layer)
        if not rectangles:
            if backdrop is not None and backdrop[0].state() != "withdrawn":
                backdrop[0].withdraw()
            self.backdrop_states.pop(layer, None)
            return

        native = self.app.native
        alpha = max(1, round(self.app.overlay_alpha() * opacity))
        state = (rect, alpha, rectangles)
        if previous == state and backdrop[0].winfo_viewable():
            return
        if backdrop is None:
            bg = tk.Toplevel(self.app.root, bg=TRANSPARENT)
            bg.withdraw()
            bg.overrideredirect(True)
            bg.attributes("-topmost", True)
            bg.attributes("-alpha", 0.0)
            bg.bind("<Map>", lambda event: self._schedule_targets()
                    if event.widget is bg and not self.app.closed else None, add="+")
            canvas = tk.Canvas(bg, bg=TRANSPARENT, bd=0, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            self.backdrops[layer] = backdrop = (bg, canvas)
        bg, canvas = backdrop
        if previous is None or previous[2] != rectangles:
            canvas.delete("all")
            for x1, y1, x2, y2, color, *curve in rectangles:
                if curve:
                    points = rounded_rect_points(x1, y1, x2, y2, curve[0])
                    canvas.create_polygon(*points, fill=color, outline="", smooth=True, splinesteps=16)
                else:
                    canvas.create_rectangle(x1, y1, x2, y2, fill=color, outline="")
        mapped = bg.winfo_viewable()
        if not mapped:
            self.backdrop_states.pop(layer, None)
            bg.geometry(f"{rect[2]}x{rect[3]}+{rect[0]}+{rect[1]}")
            bg.deiconify()
            # The Map event retries once Tk has created the native wrapper.
            # A nested idle drain here can get stuck while the HUD is laying out.
            if not bg.winfo_viewable():
                return
        if not mapped or previous is None:
            native.set_click_mode(bg, True, no_activate=True, alpha=alpha)
        elif previous[1] != alpha:
            native.set_opacity(bg, alpha)
        if not mapped or previous is None or previous[0] != rect:
            native.stack_below(bg, target, rect)
        self.backdrop_states[layer] = state

    def _schedule_targets(self, event=None):
        if self.app.native and self.wheel_job is None:
            self.wheel_job = self.window.after_idle(self._sync_wheel_target)
        if self.desktop_mode:
            return
        translucent = self.card_background == "translucent" or self.menu_background == "translucent"
        if self.app.color_key and (translucent or self.backdrop_states) and self.backdrop_job is None:
            self.backdrop_job = self.window.after_idle(self.sync_backdrop)
        # While the wheel turns, the click areas follow once it rests.
        if self.click_targets and self.wheel_settle_job is None:
            self.click_targets.schedule()
        if self.background_shape:
            self.background_shape.schedule()

    def _wheel_settled(self):
        self.wheel_settle_job = None
        self._schedule_targets()

    def _scroll_widget(self):
        if self.notes_open:
            return self.notes_text
        return self.endgame.text if self.showing_atlas else self.route_canvas

    def track_lookup_dialog(self, dialog, *, keep_hud_for_item_check=False):
        self.lookup_dialog = dialog
        self.keep_hud_for_item_check = keep_hud_for_item_check

        def restore_panel_visibility():
            self.item_check_visibility_job = None
            self.app._sync_automatic_collapse()

        def closed(event):
            if event.widget is dialog and self.lookup_dialog is dialog:
                self.lookup_dialog = None
                self.keep_hud_for_item_check = False
                self._schedule_targets()
                if keep_hud_for_item_check and not self.app.closed and self.item_check_visibility_job is None:
                    self.item_check_visibility_job = self.window.after_idle(restore_panel_visibility)

        def moved(event):
            if event.widget is dialog:
                self._schedule_targets()

        dialog.bind("<Destroy>", closed, add="+")
        dialog.bind("<Configure>", moved, add="+")
        self._schedule_targets()
        if keep_hud_for_item_check:
            self.app._sync_automatic_collapse()

    def _clear_wheel_target(self):
        self.wheel_remainder = 0
        if self.app.native:
            self.app.native.set_wheel_target(self, None)

    def _sync_wheel_target(self):
        self.wheel_job = None
        widget = self._scroll_widget()
        dialog = self.lookup_dialog or self.app.welcome or self.app.settings
        rect = None
        if (self.app.current is self and self.app.hud_visible
                and (self.desktop_mode or (self.app.click_through and not self.app.locked_mouse_passthrough))
                and widget.winfo_ismapped() and not self.window.tk.call("grab", "current", str(self.window))):
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            rect = (x, y, x + widget.winfo_width(), y + widget.winfo_height())
            if widget.yview() == (0.0, 1.0):
                # Nothing to scroll: only a zoomable view takes the wheel, elsewhere it stays with the game.
                rect = self._wheel_zoom_rect(rect) if widget is self.route_canvas else None
        if rect is not None:
            exclude = ClickTargets._size(dialog) if dialog and dialog.winfo_ismapped() else None
            if self.desktop_mode:
                self.app.native.set_wheel_target(self, rect, exclude, hover_window=self.window)
            else:
                self.app.native.set_wheel_target(self, rect, exclude)
        else:
            self._clear_wheel_target()

    def _update_dpi(self):
        self.resize_job = None
        if self.desktop_mode:
            self._queue_desktop_geometry()
        if self.window.winfo_ismapped() and self.layout.sync_dpi():
            if self.desktop_mode:
                self.window.minsize(*(self.layout.px(dimension) for dimension in HUD_MIN_SIZE))
            self._style_chrome()
            self._draw_header()
            self.refresh_guide()
            if self.layout.top_bar:
                layout = self.layout
                layout.place(layout.x, layout.y, layout.width, layout.height)
                if self.app.settings_open():
                    self.app.settings.sync_hud_dimensions()
        elif self.desktop_mode and self.window.winfo_ismapped() and not self.notes_open:
            self._update_metrics(self.app.state, self.app.state.get("levelCheck", {}))

    def _header_inset(self):
        decorated = self.theme.treatment.motif in {"precision", "temple", "terminal", "ledger"}
        return self.layout.px(18 if decorated else 7)

    def _header_min_points(self):
        # Keep a readable floor even when a large HUD zoom meets a narrow monitor.
        return min(10, int(1000 / (self.layout.scale * self.layout.content_scale)))

    def _header_text(self):
        language = self.display_language
        fallback = display_label(CATEGORIES["campaign"], language)
        title = self.area_name or fallback
        return "> " + title if self.theme.treatment.motif == "terminal" else title

    def _draw_header(self, event=None):
        size = self.layout.px
        font = self.title_font(13, "bold")
        title = self._header_text()
        theme = self.theme
        left = theme.treatment.motif in ("terminal", "ledger")
        width = self.header.winfo_width()
        if width <= 1:
            return
        inset = self._header_inset()
        if self.vertical_hud:
            controls_width, right_width, _ = self._style_quick_icons(width)
            show_objective = not self.content_hidden and self.showing_objective_bar
            reader = self.showing_vertical_reader_close
            # Like the campaign's objective, a page's own control row uses the free middle of the header.
            page_bar = self.header_bar if reader else None
            if page_bar is None and self.header_bar is not None and self.header_bar.winfo_manager() == "place":
                self.header_bar.place_forget()
            compact_title = show_objective or page_bar is not None
            gap = size(5)
            start = controls_width + gap
            nav_width = int(self.navigation.place_info()["width"]) if self.navigation.winfo_manager() == "place" else 0
            menu_span = end = width - nav_width
            if reader:
                button_font = self.ui_font(9, "bold")
                english = self.display_language == "en"
                buttons = [(self.vertical_reader_close, ("Close view", "Close") if english
                            else ("Ansicht schließen", "Schließen"))]
                if self.reader_clipped:
                    buttons.append((self.vertical_reader_expand, self._reader_height_labels(english)))
                else:
                    self.vertical_reader_expand.place_forget()
                available = max(1, (end - start) // 2)
                labels = [full for _, (full, _) in buttons]
                if sum(button_font.measure(label) + size(12) + gap for label in labels) > available:
                    labels = [short for _, (_, short) in buttons]
                button_height = max(size(VERTICAL_ICON_ROW), button_font.metrics("linespace") + size(4))
                for (button, _), label in zip(buttons, labels):
                    button_width = min(available, button_font.measure(label) + size(12))
                    button.configure(text=label, font=button_font, padx=size(3), pady=0, **self._button_colors())
                    end -= button_width + gap
                    button.place(x=end, rely=.5, anchor="w", width=button_width, height=button_height)
                end -= gap
            else:
                self.vertical_reader_close.place_forget()
                self.vertical_reader_expand.place_forget()
            points = 12 if width >= size(600) else min(10, round(1100 / self.layout.scale))
            font = self.title_font(points, "bold")
            title_limit = min(font.measure("MMMMMMMM"), (end - start) // 4) if compact_title else end - start
            if page_bar is not None and not show_objective:
                # Next to a page's controls the area name may wrap between words, never inside one.
                title_limit = max(title_limit, max(map(font.measure, title.split() or [""])))
            clock = self.speedrun_clock
            show_clock = (not self.content_hidden and self.app.timer_visible and self.allows("timers")
                          and bool(clock.cget("text")))
            title_width = max(1, min(font.measure(title) + gap, title_limit + gap))
            if show_clock:
                # Reserve the same width for the running and paused markers and changing digits.
                clock_font = self.ui_font(min(9, round(900 / self.layout.scale)), "bold")
                clock.configure(bg=self.menu_surface, activebackground=self.menu_surface, font=clock_font,
                                anchor="w" if compact_title else "center", padx=size(2), pady=0)
                clock_width = max(clock_font.measure("▶ 88:88:88") + size(5), clock.winfo_reqwidth())
                title_width = max(1, min(end - start, max(title_width, clock_width)))
            menu_end = start + title_width if compact_title else menu_span
            self.header.configure(bg=self.hud_bg)
            self.header.delete("all")
            self.header_menu.configure(bg=self.menu_surface)
            self.header_menu.place(x=0, y=0, width=menu_end, relheight=0)
            self.quick_settings.place(x=0, y=0, rely=0, anchor="nw", width=controls_width, relheight=0)
            if right_width:
                self.quick_visibility.place(relx=0, x=0, rely=0, anchor="nw", width=right_width,
                                            relheight=0)
            else:
                self.quick_visibility.place_forget()
            self.area_title.configure(text=title, font=font, fg=theme.accent, bg=self.menu_surface,
                                      wraplength=max(1, title_width - gap), justify="left", anchor="w",
                                      activeforeground=theme.text, activebackground=self.menu_surface)
            title_x = start if compact_title else start + max(0, end - start - title_width) // 2
            self.area_title.place(x=title_x, rely=0, anchor="w", width=title_width, height="")
            if show_clock:
                if clock.winfo_manager() == "grid":
                    clock.grid_forget()
                clock.place(in_=self.header, x=title_x, anchor="nw", width=title_width)
            else:
                clock.place_forget()
            if show_objective:
                objective_start = menu_end
                objective_width = max(1, end - objective_start)
                # At the bottom edge the actions sit above the bar. Keep the offset from _size_objective_header,
                # otherwise every state refresh moves the bar up for a frame.
                bar_y = self.objective_actions.winfo_reqheight() if self.vertical_hud_at_bottom else 0
                self.objective_bar.place(x=objective_start, y=bar_y, rely=0, anchor="nw", width=objective_width)
                self.objective_actions.place(x=objective_start, anchor="nw", width=objective_width)
            if page_bar is not None:
                bar_x = menu_end + gap
                page_bar.place(in_=self.header, x=bar_x, rely=.5, anchor="w", width=max(1, end - bar_x))
            self._draw_vertical_ornaments()
            self._fit_objective_bar()
            return
        self.vertical_reader_close.place_forget()
        self.vertical_reader_expand.place_forget()
        if self.header_bar is not None and self.header_bar.winfo_manager() == "place":
            self.header_bar.place_forget()
        if self.speedrun_clock.winfo_manager() == "place":
            self.speedrun_clock.place_forget()
        self.header_menu.place_forget()
        self.header.configure(bg=self.menu_surface)
        has_favorite = self.notes_open and self.notes_favorite is not None
        star_width = size(25) if has_favorite else 0
        favorite_space = star_width + size(3) if has_favorite else 0
        controls_width, right_width, controls_height = self._style_quick_icons(
            width - 2 * inset - favorite_space - size(45))
        height = max(size(34), font.metrics("linespace") + size(10), controls_height + size(4))
        self.quick_settings.place(x=inset, y=0, rely=.5, anchor="w", width=controls_width, height=controls_height,
                                  relheight=0)
        start = inset + controls_width + size(4)
        right = inset + right_width + favorite_space + size(4)
        if right_width:
            self.quick_visibility.place(relx=1, x=-inset, y=0, rely=.5, anchor="e", width=right_width,
                                        height=controls_height, relheight=0)
        else:
            self.quick_visibility.place_forget()
        if has_favorite:
            self.update_favorite_button(self.notes_favorite, ("menu", "notes"),
                                        "Notes" if self.display_language == "en" else "Notizen")
            self.notes_favorite.configure(bg=self.menu_surface, highlightbackground=self.menu_surface)
            self.notes_favorite.place(relx=1, x=-(inset + right_width + size(2)), rely=.5, anchor="e",
                                      width=star_width, height=height-size(4))
        elif self.notes_favorite is not None:
            self.notes_favorite.place_forget()
        title_x = start if left else width / 2
        usable = width - start - right
        centered_space = width - 2 * max(start, right)
        if not left:
            if font.measure(title) + size(8) <= centered_space:
                usable = centered_space
            else:
                title_x = (start + width - right) / 2
        if int(self.header.cget("height")) != height:
            self.header.configure(height=height)
        for points in range(12, self._header_min_points() - 1, -1):
            if font.measure(title) + size(8) <= usable:
                break
            font = self.title_font(points, "bold")
        text_width = usable - size(8)
        if font.measure(title) > text_width:
            ending = "…"
            while title and font.measure(title.rstrip() + ending) > text_width:
                title = title[:-1]
            title = title.rstrip() + ending if font.measure(ending) <= text_width else ""
        self.header.delete("all")
        if theme.treatment != CLASSIC:
            paint_header(self.header, theme._replace(control=self.menu_surface), width, height, size)
        foreground = theme.selection_color if self.notes_open else theme.accent
        self.area_title.configure(text=title, font=font, fg=foreground, bg=self.menu_surface, anchor="center",
                                  wraplength=0,
                                  activeforeground=theme.text, activebackground=self.menu_surface,
                                  disabledforeground=foreground, state="disabled" if self.welcome_sample else "normal")
        # Clear the absolute offset from the vertical HUD before centering.
        title_width = max(1, min(usable, font.measure(title) + size(8)))
        self.area_title.place(x=title_x, y=0, rely=0.5, width=title_width,
                              height=font.metrics("linespace") + size(4), anchor="w" if left else "center")
        if theme.treatment.motif == CHRISTMAS_MOTIF:
            title_left = title_x if left else title_x - title_width / 2
            paint_christmas_ornaments(self.header, theme, (start, 0, title_left, height), size)
            paint_christmas_ornaments(self.header, theme, (title_left + title_width, 0, width - right, height), size)

    def _draw_vertical_ornaments(self, event=None):
        canvas, theme, px = self.header_menu, self.theme, self.layout.px
        canvas.delete("christmas_ornament")
        if not (self.vertical_hud and theme.treatment.motif == CHRISTMAS_MOTIF):
            return
        left, top = self.area_title.winfo_x(), self.area_title.winfo_y() + self.area_title.winfo_height()
        # Leave the strip under the wrapped area name clear when the clock uses it.
        if self.speedrun_clock.winfo_manager() == "place":
            left += self.area_title.winfo_width() + px(3)
        paint_christmas_ornaments(canvas, theme, (left, top, canvas.winfo_width() - px(3),
                                                  canvas.winfo_height()), px, limit=5)

    def _style_notes(self):
        px, theme = self.layout.px, self.theme
        self.notes_text.configure(bg=self.card_surface, fg=theme.text, insertbackground=theme.text,
                                  selectbackground=theme.selection_color, selectforeground=theme.selection_text,
                                  font=self.ui_font(11), padx=px(9), pady=px(7), spacing1=px(2),
                                  highlightthickness=1, highlightbackground=theme.edge, highlightcolor=theme.accent)

    def _press_area_title(self, event):
        if not self.welcome_sample:
            self._begin_gesture("move", event)
        return "break"

    @property
    def _brand_clickable(self):
        return self.welcome_sample is None and not self.app.click_through

    def _open_runbook_window(self):
        if self._brand_clickable:
            self.app.show_runbook_window()

    def _release_brand(self, event):
        gesture = self.layout.gesture
        if gesture:
            _, (start_x, start_y), _ = gesture
            x, y = self.layout.pointer(event)
            self._finish_gesture()
            if max(abs(x - start_x), abs(y - start_y)) > self.layout.px(4):
                return "break"
        if 0 <= event.x < self.brand_label.winfo_width() and 0 <= event.y < self.brand_label.winfo_height():
            self._open_runbook_window()
        return "break"

    def _release_area_title(self, event):
        gesture = self.layout.gesture
        if gesture:
            origin = gesture[2][:2]
            self._finish_gesture()
            if (self.layout.x, self.layout.y) != origin:
                return "break"
        title = self.area_title
        if (title.cget("state") != "disabled" and
                0 <= event.x < title.winfo_width() and 0 <= event.y < title.winfo_height()):
            self.toggle_notes(from_pointer=True)
        return "break"

    def _read_saved_notes(self):
        if self.saved_notes is not None:
            return self.saved_notes
        try:
            self.saved_notes = self.notes_store.load()
        except (OSError, ValueError):
            logging.exception("Eigene Notizen konnten nicht gelesen werden.")
            self.flash("Could not read local notes." if self.display_language == "en"
                       else "Eigene Notizen konnten nicht gelesen werden.")
            self.saved_notes = NoteContent()
        return self.saved_notes

    def _paste_notes_image(self, _event):
        if not self.notes_open or not self.app.native:
            return None
        try:
            payloads = self.app.native.clipboard_images(self.window)
            if not payloads:
                return None  # Tk handles text paste normally.
            if self.note_images.insert(payloads):
                return "break"
        except (OSError, ValueError, tk.TclError):
            pass
        self.flash("Could not paste the image." if self.display_language == "en"
                   else "Bild konnte nicht eingefügt werden.")
        return "break"

    def _open_note_image(self, digest):
        """Show a pasted note image larger in its own window, with zoom."""
        english = self.display_language == "en"
        if self.note_viewer is not None:
            self.note_viewer.close()
        layout, theme = self.layout, self.theme
        try:
            data = self.notes_store.read_image(digest)
            self.note_viewer = ImageViewer(
                self.window, data, bounds=layout._work_area(layout.x, layout.y, layout.width, layout.height),
                colors={"bg": theme.panel, "muted": MUTED}, font=self.ui_font(9),
                labels={"title": "Note image" if english else "Notizbild", "fit": "Fit" if english else "Einpassen",
                        "hint": ("Wheel: zoom · Drag: move · Click: 100 % / fit" if english
                                 else "Mausrad: Zoom · Ziehen: verschieben · Klick: 100 % / Einpassen")},
                make_button=self.small_button, on_close=self._note_viewer_closed)
        except (OSError, tk.TclError):
            self.note_viewer = None
            self.flash("Could not open the image." if english else "Bild konnte nicht geöffnet werden.")

    def _note_viewer_closed(self, viewer):
        if self.note_viewer is viewer:
            self.note_viewer = None

    def _notes_modified(self, _event):
        if not self.notes_text.edit_modified():
            return
        self.notes_text.edit_modified(False)
        self.note_images.record_edit()
        if self.notes_save_job is not None:
            self.window.after_cancel(self.notes_save_job)
        self.notes_save_job = self.window.after(450, self._save_notes)

    def _notes_wheel(self, event):
        self.scroll_guide(event)
        return "break"

    def _save_notes(self, _event=None):
        if self.notes_save_job is not None:
            self.window.after_cancel(self.notes_save_job)
            self.notes_save_job = None
        if not self.notes_loaded:
            return
        value = self.note_images.read()
        if value == self.saved_notes:
            return
        try:
            self.notes_store.save(value)
        except OSError:
            logging.exception("Eigene Notizen konnten nicht gespeichert werden.")
            self.flash("Could not save local notes." if self.display_language == "en"
                       else "Eigene Notizen konnten nicht gespeichert werden.")
            return
        self.saved_notes = value

    def toggle_notes(self, *, from_pointer=False, search_result=False):
        if self.welcome_sample is not None:
            return
        if self.notes_open:
            self.close_notes(clear_title_focus=from_pointer)
            return
        if self.app.locked_mouse_passthrough:
            return
        if not search_result:
            self.search_origin = None
            self.lookup_launch = None
        if self.lookup_dialog:
            self.lookup_dialog.destroy()
        self.notes_previous_collapse = self.content_hidden
        if self.content_hidden:
            self.toggle_content(automatic=True)
        if not self.notes_loaded:
            self.note_images.load(self._read_saved_notes())
            self.notes_loaded = True
        self.notes_previous_scroll = self._scroll_widget().yview()[0]
        self.notes_open = True
        self._sync_objective_bar()
        self._lookup_controls()
        self.notes_previous_height = self.layout.height
        self.route_scroll.pack_forget()
        self.notes_previous_body = tuple((child, child.pack_info()) for child in self.body.pack_slaves())
        for child, _ in self.notes_previous_body:
            child.pack_forget()
        self.telemetry.grid_remove()
        self.notes_text.pack(fill="both", expand=True)
        self._draw_header()
        self.window.update_idletasks()
        chrome = self.body.winfo_rooty() - self.window.winfo_rooty()
        if self.layout.top_bar:
            self._fit_objective_bar()
        else:
            self.fit_height(max(self.layout.height, chrome + self.layout.px(170)))
        self.notes_text.focus_force()
        self._schedule_targets()

    def close_notes(self, *, restore_collapse=True, clear_title_focus=False):
        self._save_notes()
        focused = self.window.focus_get()
        if focused is self.notes_text or (clear_title_focus and focused is self.area_title):
            self.window.focus_set()
        self.notes_open = False
        self.notes_text.pack_forget()
        for child, info in self.notes_previous_body:
            child.pack(**info)
        self.notes_previous_body = ()
        if restore_collapse and self.content_hidden != self.notes_previous_collapse:
            self.toggle_content(automatic=True)
        if not self.desktop_mode and not self.content_hidden and self.notes_previous_height is not None:
            layout = self.layout
            layout.place(layout.x, layout.y, layout.width, self.notes_previous_height)
        self.notes_previous_height = None
        self._draw_header()
        self.update(self.app.state)
        self._scroll_widget().yview_moveto(self.notes_previous_scroll)
        self._refit_route()
        self._schedule_targets()

    @staticmethod
    def _ink(canvas, x, y, value, font, fg, *, anchor="nw", width=0, outline=False):
        shadow = ((-1, 0), (1, 0), (0, -1), (0, 1)) if outline else ((0, 1),)
        for dx, dy in shadow:
            canvas.create_text(x + dx, y + dy, text=value, font=font, fill="#100e0b", anchor=anchor,
                               width=width, tags="ink")
        canvas.create_text(x, y, text=value, font=font, fill=fg, anchor=anchor, width=width, tags="ink")

    def pack_message(self, parent, value, *, tone="text", points=11, padding=3, marker=False, highlight=None,
                     font=None, body_color=None, term_colors=None, manual_colors=None, check_state=None,
                     lead="", lead_tone="info", term_refs=None, glossary_colors=False, faq_link=None,
                     plain=False):
        palette = {"text": self.theme.text, "gold": self.theme.accent, "muted": MUTED, "info": INFO, "quest": QUEST, "optional": OPTIONAL,
                   "danger": DANGER, "success": SUCCESS, "gameplay": self.theme.text,
                   "gameplay_title": GAMEPLAY_TITLE, "build": self.theme.accent}
        color = palette[tone]
        canvas = tk.Canvas(parent, bg=getattr(parent, "guide_card_color", self.hud_bg), bd=0, highlightthickness=0, width=1, height=1)
        if font is None:
            font = self.ui_font(points, "bold" if tone in {"gold", "danger", "info", "quest", "success", "build"}
                                else "normal")
            if tone in {"gold", "quest"}:
                font = self.title_font(points, "bold")
        prefix = lead + " · " if lead else ""
        lead_font = self.ui_font(points, "bold") if lead else font
        value = prefix + str(value)
        build_spans = []
        is_build = (self.guide_section == "build" or (self.guide_section == "lookup"
                    and getattr(self.lookup_entry, "category", None) == "builds"))
        outline_text = is_build and self.card_background != "opaque"
        if is_build:
            value, build_spans = self.app.term_tips.build_markup(value, getattr(self, "build_gem_ids", ()),
                                                                 getattr(self, "build_reference_context", ()))
        canvas.term_refs = {term_key(phrase): ident for phrase, ident in (term_refs or {}).items()}
        colors = {} if glossary_colors else ITEM_COLORS.copy()
        colors.update({term_key(term): shade for term, shade in (term_colors or {}).items()})
        colors.update({term_key(phrase): shade for phrase, shade in (manual_colors or {}).items()})
        accents = list(term_matches(value, colors))
        if glossary_colors:
            hover_terms = []
            for start, end, record in self.app.term_tips.term_entries(value, canvas.term_refs):
                hover_terms.append((start, end))
                guide = league_guides().get(record["id"], {})
                visual = LEAGUE_VISUALS.get(guide.get("slug"))
                accent = visual[0] if visual else LEXICON_ROLE_COLORS.get(record.get("role"))
                if accent and all(end <= left or start >= right for left, right, _ in accents):
                    accents.append((start, end, accent))
            aliases = LEXICON_TERM_COLORS[self.app.language]
            accents.extend((start, end, color) for start, end, color in term_matches(value, aliases)
                           if all(end <= left or start >= right for left, right, _ in accents))
        else:
            hover_terms = [] if is_build else self.app.term_tips.spans(value, canvas.term_refs)
        if lead:
            accents.insert(0, (0, len(prefix), palette[lead_tone]))
        links = self.link_spans(value)
        if build_spans:
            # Authored gem labels can also be ordinary words in the campaign glossary.
            links = [(a, b, dest) for a, b, dest in links
                     if all(b <= start or a >= end for start, end, _, _ in build_spans)]
            links.extend((a, b, target) for a, b, target, _ in build_spans)
            link_inks = {PALETTE["gem"]: BUILD_TOPIC_ACCENTS["gem"], PALETTE["support"]: BUILD_TOPIC_ACCENTS["gem"],
                         PALETTE["mod"]: BUILD_TOPIC_ACCENTS["passive"], PALETTE["normal"]: self.theme.text}
            accents = [(a, b, link_inks.get(shade, shade)) for a, b, _, shade in build_spans if shade] + accents
            accents.extend((a, b, self.theme.accent) for a, b, _, shade in build_spans if not shade)
        if not self.allows("campaign_tools"):
            links = [(a, b, target) for a, b, target in links if target[0] in ("item", "boss")]
        if faq_link:
            label, ident = faq_link
            faq_spans = list(term_matches(value, {term_key(label): ("faq", ident)}))
            links = faq_spans + links
            accents = [(a, b, self.theme.accent) for a, b, _ in faq_spans] + accents
        if plain:
            # Headings keep one ink, without glossary underlines or term colors.
            accents, hover_terms, links = [], [], []
        highlights = highlight if isinstance(highlight, (list, tuple)) else [highlight]
        highlights = [word for word in highlights if word and word in value]
        for word in highlights:
            start = value.index(word)
            end = start + len(word)
            if not any(start < stop and end > begin for begin, stop, _ in accents):
                accents.append((start, end, color))

        default_ink = body_color or (self.theme.text if highlights else color)
        words = []
        if accents or hover_terms or links:
            for word in re.finditer(r"\S+", value):
                start, end = word.span()
                shades = [(max(a, start), min(b, end), shade) for a, b, shade in accents if a < end and b > start]
                cuts = {start, end}
                if is_build:
                    for a, b, _ in shades:
                        cuts.update((a, b))
                edges = sorted(cuts)
                parts = [(a, b, next((shade for left, right, shade in shades if left < b and right > a), default_ink))
                         for a, b in zip(edges, edges[1:])]
                destinations = [(a, b, destination) for a, b, destination in links if a < end and b > start]
                hover = next(((a, b) for a, b in hover_terms if a < end and b > start), None)
                words.append((start, end, parts, destinations, hover))

        drawn_width = 0

        def draw(event):
            nonlocal drawn_width
            width = event.width
            if width <= 1 or width == drawn_width:
                return
            drawn_width = width
            size = self.layout.px
            line_x = size(30 if check_state is not None and marker else
                          26 if check_state is not None else 20 if marker else 4)
            line_y = size(padding)
            canvas.delete("ink")
            if check_state is not None:
                theme = self.theme
                x, side = size(5), size(14)
                y = line_y + max(0, (font.metrics("linespace") - side) // 2)
                neutral = getattr(parent, "guide_checkbox_color", None)
                outline = neutral or mix_color(theme.edge, theme.accent, 0.58)
                canvas.create_rectangle(x, y, x + side, y + side, width=max(1, size(1)),
                                        outline=outline, fill="" if neutral else theme.control,
                                        tags=("ink", "check_box"))
                if check_state:
                    canvas.create_line(x + size(3), y + size(7), x + size(6), y + size(10),
                                       x + size(11), y + size(4), width=max(1, size(1)),
                                       fill=outline if neutral else theme.accent, capstyle="round", joinstyle="round",
                                       tags=("ink", "check_mark"))
            if marker:
                x = size(25 if check_state is not None else 8)
                y = line_y + font.metrics("linespace") / 2
                theme = self.theme
                bullet = GOLD if theme.treatment == CLASSIC else theme.accent
                marker_color = {"text": bullet, "gameplay": GAMEPLAY_TITLE}.get(tone, color)
                canvas.create_polygon(x-size(4), y, x, y-size(2), x+size(4), y, x, y+size(2),
                                      fill=self.section_color(marker_color), tags="ink")
            right = width - size(4)
            if accents or hover_terms or links:
                x, y = line_x, line_y
                boxes = []  # screen areas of highlighted terms for the glossary tooltips
                link_boxes = []
                for word_start, word_end, parts, destinations, hover in words:
                    span = value[word_start:word_end]
                    ink_font = lead_font if word_start < len(prefix) else font
                    advance = ink_font.measure(span)
                    if x > line_x and x + advance > right:
                        x = line_x
                        y += font.metrics("linespace")
                    for a, b, accent in parts:
                        left = x if a == word_start else x + ink_font.measure(value[word_start:a])
                        self._ink(canvas, left, y, value[a:b], ink_font, self.section_color(accent), outline=outline_text)
                    for start, end, target in destinations:
                        left = x + ink_font.measure(value[word_start:max(word_start, start)])
                        right_edge = x + ink_font.measure(value[word_start:min(word_end, end)])
                        bottom = y + font.metrics("linespace")
                        # extend over the space to the next word of the same name
                        if end > word_end:
                            right_edge += font.measure(" ")
                        link_boxes.append((left, y, right_edge, bottom, target))
                        if self.app.tooltips_enabled:
                            canvas.create_line(left, bottom - 1, right_edge, bottom - 1,
                                               fill=self.section_color(self.theme.accent),
                                               dash=(1, max(2, size(3))), tags=("ink", "link_underline"))
                        hover = None  # the link replaces the glossary tooltip on the same words
                    if hover:
                        start, end = hover
                        left = x + ink_font.measure(value[word_start:max(word_start, start)])
                        right_edge = x + ink_font.measure(value[word_start:min(word_end, end)])
                        bottom = y + font.metrics("linespace")
                        boxes.append((left, y, right_edge, bottom, value[start:end]))
                        if self.app.tooltips_enabled:
                            canvas.create_line(left, bottom - 1, right_edge, bottom - 1,
                                               fill=self.section_color(self.theme.accent),
                                               dash=(1, max(2, size(3))), tags=("ink", "term_underline"))
                    x += advance + font.measure(" ")
                canvas.term_boxes = boxes
                changed = (build_spans or faq_link) and getattr(canvas, "link_boxes", ()) != link_boxes
                canvas.link_boxes = link_boxes
                if changed:
                    self._schedule_targets()
                if boxes or link_boxes:
                    self.app.term_tips.register(canvas)
            else:
                self._ink(canvas, line_x, line_y, value, font, self.section_color(body_color or color),
                          width=max(20, right - line_x), outline=outline_text)
            bounds = canvas.bbox("ink")
            if bounds:
                height = max(1, bounds[3] + size(padding))
                if height != canvas.winfo_pixels(canvas.cget("height")):
                    canvas.configure(height=height)

        canvas.bind("<Configure>", draw)
        if links:
            canvas.inline_links = bool(build_spans or faq_link)
            canvas.bind("<ButtonRelease-1>", lambda event: self.open_link_at(canvas, event))
            canvas.bind("<Motion>", lambda event: canvas.configure(
                cursor="hand2" if self.link_at(canvas, event) or getattr(canvas, "invoke", None) else ""))
        canvas.pack(fill="x")
        return canvas

    # Boss and area names in guide texts link to their page -----------------------------------

    def _link_data(self):
        clues = self.app.state.get("routeClues", ())
        bosses = self.companion.data.get("bosses", ()) if self.companion else ()
        campaign = campaign_index(clues)
        areas = {area: act for act, places in campaign.items() for area in places}
        # The state poll creates a new list even if only the live character data has changed.
        # Keep area and boss order because it resolves conflicting aliases.
        key = tuple(areas.items()), tuple((boss["id"], boss["name"]) for boss in bosses)
        if getattr(self, "_link_cache", (None,))[0] != key:
            self._link_cache = (key, link_index(bosses, areas), areas)
        return self._link_cache[1], self._link_cache[2]

    def link_spans(self, value):
        try:
            index, _ = self._link_data()
        except (AttributeError, KeyError, TypeError):
            return []
        return link_spans(value, index, getattr(self, "link_skip", ()))

    @staticmethod
    def link_at(canvas, event):
        for left, top, right, bottom, target in getattr(canvas, "link_boxes", ()):
            if left <= event.x < right and top <= event.y < bottom:
                return target
        return None

    def link_title(self, target):
        kind, ident = target
        language = self.app.language
        if kind == "boss":
            boss = next((boss for boss in self.companion.data.get("bosses", ()) if boss["id"] == ident), None)
            return boss_text(boss, language)["name"] if boss else ident
        names = CATALOG.get("areas", {}).get(ident, {})
        return names.get(language) or (names.get("en") if language == "hybrid" else None) or ident.title()

    def open_link_at(self, canvas, event):
        target = self.link_at(canvas, event)
        if target is None or self.welcome_sample:
            return False
        return self.open_link(target)

    def open_link(self, target):
        kind, ident = target
        if kind == "faq":
            entry = faq_entry(self.app.language, ident)
            if entry is None or not self.lookup_entry_available(entry):
                return False
            self.search_origin = self._capture_search_origin()
            self.reset_lookup()
            self.lookup_category, self.lookup_entry = "faq", entry
            self.route_canvas.yview_moveto(0)
            if self.guide_section == "lookup":
                self.refresh_guide()
            else:
                self.select_guide_section("lookup", preserve_lookup=True)
            return True
        if kind == "item":
            key, phase, slot = ident
            self.app.show_build_guide(key, phase, gear_slot=slot)
            return True
        if kind == "boss":
            boss = next((boss for boss in self.companion.data.get("bosses", ()) if boss["id"] == ident), None)
            if boss:
                self._show_boss(boss)
            return bool(boss)
        if not self.allows("campaign_tools"):
            return False
        if kind in ("gem", "term", "node"):
            entry = self.app.term_tips.build_lexicon_entry(target)
            if entry:
                from_atlas = self.showing_atlas
                if from_atlas:
                    self.search_origin = self._capture_search_origin()
                    self.reset_lookup()
                self.guide_section = "lookup"
                self._style_tabs()
                self._set_lookup("lexicon", query="", entry=entry)
                if from_atlas:
                    self.lookup_history.clear()
            return True
        act = self._link_data()[1].get(ident)
        if act:
            self._show_lookup_area((act, ident))
        return True

    def campaign_area_for_layout(self, ident):
        state = self.app.state
        index = campaign_index(state.get("routeClues", ()))
        for areas in index.values():
            for key, name in areas.items():
                if campaign_layout_id(CATALOG, name, area_clues(state, name)) == ident:
                    return key
        return None

    def pack_task(self, parent, value, task, *, on_checked=None, **options):
        interactive = self.app.checklist_enabled
        if not task or not (interactive or self.campaign_book_open):
            return self.pack_message(parent, value, **options)
        done = self.app.checklist["checked"].get(task, False)
        options.pop("marker", None)
        row = self.pack_message(parent, value, check_state=done, **options)
        if not interactive:
            return row
        row.configure(cursor="hand2", takefocus=True)

        def toggle():
            if self.app.check_item(task, not done):
                if on_checked:
                    on_checked(not done)
                self.update(self.app.state)

        row.invoke = toggle
        row.bind("<ButtonPress-1>", lambda event: row.focus_set())
        row.bind("<ButtonRelease-1>", lambda event: self.open_link_at(row, event) or (toggle()
                 if 0 <= event.x < row.winfo_width() and 0 <= event.y < row.winfo_height() else None))
        row.bind("<space>", lambda event: toggle())
        row.bind("<Return>", lambda event: toggle())
        return row

    def _begin_gesture(self, operation, event):
        if self.welcome_sample or not self.app.click_through:
            self.layout.begin(operation, event)

    def _move_gesture(self, event):
        if self.welcome_sample or not self.app.click_through:
            self.layout.move(event)

    def _finish_gesture(self, _event=None):
        if self.welcome_sample:
            if self.layout.gesture:
                origin = self.layout.gesture[2][:2]
                self.preview_moved |= (self.layout.x, self.layout.y) != origin
            self.layout.finish(persist=False)
        else:
            moved = self.layout.gesture is not None
            self.layout.finish()
            if moved and self.app.settings_open():
                self.app.settings.sync_hud_dimensions()

    def zoom(self, step):
        self.layout.zoom(step)
        self._style_chrome()
        self._draw_header()
        if self.content_hidden:
            self.window.update_idletasks()
            padding = 2 * self.layout.px(VERTICAL_SHELL_PADDING) if self.vertical_hud else self.layout.px(10)
            self.layout.collapsed_height = self.shell.winfo_reqheight() + padding
            self.layout.place(self.layout.x, self.layout.y, self.layout.width, self.layout.collapsed_height)
        if self.app.settings_open():
            self.app.settings.sync_zoom(self)
        self.refresh_guide()

    def _menu_layout_delay(self):
        return MENU_LAYOUT_SETTLE_MS if self.app.native else 0

    def _refit_route(self, event=None):
        if self.app.closed:
            return
        if self.staged_rows is not None:
            # The next page is still arranging itself outside the viewport.
            self._queue_route_stage()
            return
        if self.measuring is not None or self.desktop_resize_job is not None:
            # While the desktop window edge is dragged, the settled resize refits once.
            return
        if self.route_layout_delay:
            # Embedded cards can send several geometry events while a page is mounting.
            self.measuring = self.window.after(self.route_layout_delay, self._queue_route_fit)
        else:
            self._queue_route_fit()

    def _queue_route_fit(self):
        self.measuring = self.window.after_idle(self._flow_route)

    def _stage_route_rows(self, scroll):
        """Arrange a new page at the viewport width but out of sight; the old page stays until it settles.

        Tk wraps labels and flowing tiles over several geometry rounds. Showing the page only
        afterwards avoids half-built frames, repeated HUD resizes and controls that are mapped
        before Windows has painted them.
        """
        rows = self.route_rows
        width = self._route_width()
        self.staged_rows, self.staged_scroll = rows, scroll
        self.staging_deadline = time.monotonic() + ROUTE_STAGE_LIMIT_MS / 1000
        rows.place(x=-width - self.layout.px(40), y=0, width=width)
        self._queue_route_stage()

    def _queue_route_stage(self):
        # Every geometry event of the staged page restarts the quiet period, up to the limit.
        if self.staging_job is not None:
            self.window.after_cancel(self.staging_job)
        remaining = round(1000 * (self.staging_deadline - time.monotonic()))
        quiet = self.route_layout_delay or MENU_LAYOUT_SETTLE_MS
        self.staging_job = self.window.after(max(0, min(quiet, remaining)), self._finish_route_stage)

    def _cancel_route_stage(self):
        if self.staging_job is not None:
            self.window.after_cancel(self.staging_job)
            self.staging_job = None
        self.staged_rows = None
        self._retire_route_frame(self._cancel_frame_stage())

    def _finish_route_stage(self):
        self.staging_job = None
        rows = self.staged_rows
        if rows is None or self.app.closed:
            return
        waiting = time.monotonic() < self.staging_deadline
        width = self.route_canvas.winfo_width()
        if waiting and width > 1 and rows.winfo_width() != width:
            # The HUD changed its width meanwhile: wrap the page again before showing it.
            rows.place_configure(x=-width - self.layout.px(40), width=width)
            self._queue_route_stage()
            return
        if waiting and self._layout_pending(rows):
            self.staging_job = self.window.after(ROUTE_STAGE_POLL_MS, self._finish_route_stage)
            return
        self.staged_rows = None
        self._show_route_rows(self.staged_scroll, settled=True)
        self._schedule_targets()

    def _show_route_rows(self, scroll, *, settled=False):
        rows, previous = self.route_rows, self.shown_rows
        if rows.winfo_manager() == "place":
            rows.place_forget()
        if rows is not previous:
            self.route_canvas.itemconfigure(self.route_window, window=rows)
            self.shown_rows = rows
            self._retire_route_frame(previous)
        self.wheel_remainder = 0
        if settled:
            # The page already has its final height: resize the HUD once, together with the swap.
            if self.measuring is not None:
                self.window.after_cancel(self.measuring)
            self._flow_route()
            self.route_canvas.yview_moveto(scroll)
        else:
            self.route_canvas.yview_moveto(scroll)
            self._refit_route()

    def _route_width(self):
        """Viewport width for a staged page; a route view that was never shown borrows the shell width.

        _finish_route_stage wraps the page again once the viewport has its real width.
        """
        width = self.route_canvas.winfo_width()
        if width > 1:
            return width
        return self.shell.winfo_width() - 2 * self.layout.px(6) if self.shell.winfo_width() > 1 else 1

    def _route_showing(self):
        """Whether the route view is on screen or about to be mapped by the pending idle round.

        Opening the vertical reader packs the route view in the same call that renders the page.
        """
        if self.route_canvas.winfo_ismapped():
            return True
        if not self.window.winfo_viewable():
            return False
        widget = self.route_canvas
        while widget is not self.window:
            if not widget.winfo_manager():
                return False
            widget = widget.master
        return True

    @staticmethod
    def _layout_pending(widget):
        """Whether Tk has yet to map or size part of a page.

        Tk maps and arranges nested widgets over several idle rounds, so a page can keep its
        final outer size while rows inside are still unplaced.
        """
        stack = [widget]
        while stack:
            for child in stack.pop().winfo_children():
                manager = child.winfo_manager()
                if not manager or manager == "canvas":
                    continue  # Hidden on purpose, or shown by a canvas only within its view.
                if not child.winfo_ismapped() or child.winfo_height() <= 1 < child.winfo_reqheight():
                    return True
                stack.append(child)
        return False

    def _stage_frame(self, frame, done):
        """Arrange a replacement for part of the visible page out of sight, then call done()."""
        self._retire_route_frame(self._cancel_frame_stage())
        width = frame.master.winfo_width()
        frame.place(x=-width - self.layout.px(40), y=0, width=width)
        self.frame_stage = frame, done, time.monotonic() + ROUTE_STAGE_LIMIT_MS / 1000
        self.frame_stage_job = self.window.after(ROUTE_STAGE_POLL_MS, self._finish_frame_stage)

    def _finish_frame_stage(self):
        self.frame_stage_job = None
        if self.frame_stage is None or self.app.closed:
            return
        frame, done, deadline = self.frame_stage
        if not frame.winfo_exists():
            self.frame_stage = None
            return
        if time.monotonic() < deadline and self._layout_pending(frame):
            self.frame_stage_job = self.window.after(ROUTE_STAGE_POLL_MS, self._finish_frame_stage)
            return
        self.frame_stage = None
        done()
        self._schedule_targets()

    def _cancel_frame_stage(self):
        if self.frame_stage_job is not None:
            self.window.after_cancel(self.frame_stage_job)
            self.frame_stage_job = None
        stage, self.frame_stage = self.frame_stage, None
        return stage[0] if stage else None

    def _retained_home(self):
        return self.lookup_home_view[1] if self.lookup_home_view is not None else None

    def _retire_route_frame(self, frame):
        """Hide a replaced page or result list now and destroy it after the new content is on screen."""
        if (frame is None or frame is self.shown_rows or frame is self.staged_rows or frame is self.route_rows
                or frame is self._retained_home() or any(frame is retired for retired in self.retired_frames)
                or not frame.winfo_exists()):
            return
        if not self._menu_layout_delay():
            frame.destroy()  # Without the native HUD there is no settle phase to wait for.
            return
        manager = frame.winfo_manager()
        if manager == "pack":
            frame.pack_forget()
        elif manager == "place":
            frame.place_forget()
        elif manager == "grid":
            frame.grid_forget()
        self.retired_frames.append(frame)
        if self.retire_job is None:
            self.retire_job = self.window.after(ROUTE_RETIRE_MS, self._destroy_retired_frames)

    def _destroy_retired_frames(self):
        self.retire_job = None
        if self.staged_rows is not None or self.frame_stage is not None or self.measuring is not None:
            self.retire_job = self.window.after(ROUTE_RETIRE_MS, self._destroy_retired_frames)
            return
        frames, self.retired_frames = self.retired_frames, []
        kept = (self.shown_rows, self.route_rows, self._retained_home())
        for frame in frames:
            if not any(frame is widget for widget in kept) and frame.winfo_exists():
                frame.destroy()

    def _route_scroll_extent(self, first, last):
        if self.route.winfo_ismapped():
            self.route_scroll.extent(first, last, manage=False)
        self._schedule_targets()

    def height_limit(self):
        layout = self.layout
        return layout.height_limit((layout.x, layout.y, layout.x+layout.width, layout.y+layout.height))

    def compact_height_limit(self):
        layout = self.layout
        return layout.compact_height_limit((layout.x, layout.y, layout.x+layout.width, layout.y+layout.height))

    def _fit_atlas_height(self, content_height):
        if self.vertical_hud_at_bottom:
            above = self.layout.px(VERTICAL_SHELL_PADDING)
            if self.atlas_controls.winfo_manager() == "pack":
                above += self.atlas_controls.winfo_reqheight()
        else:
            above = self.endgame.winfo_rooty() - self.window.winfo_rooty()
        self.fit_height(content_height + above + self._bottom_chrome_height())

    def fit_height(self, wanted):
        layout = self.layout
        if self.desktop_mode or self.content_hidden or (self.welcome_sample and self.welcome_sample.fixed_size):
            return
        if not self.window.winfo_ismapped() or layout.gesture:
            return
        _, top, _, bottom = layout._work_area(layout.x, layout.y, layout.width, layout.height)
        if layout.top_bar:
            if not self.notes_open and (self.objective_details or not self.showing_objective_bar):
                minimum = layout.top_bar_height + self._objective_detail_space()
                limit = self.height_limit()
                if self.showing_vertical_reader_close:
                    # Pages stay compact unless expanded in the header or in Options.
                    compact = self.compact_height_limit()
                    self._set_reader_clipped(int(wanted) > compact)
                    if not self.reader_expanded:
                        limit = min(limit, compact)
                height = min(layout.top_bar_available_height(), max(minimum, min(limit, int(wanted))))
                if layout.height != height:
                    layout.place(layout.x, layout.y, layout.width, height)
            return
        maximum = min(self.height_limit(), bottom - top)
        minimum = min(maximum, layout.px(HUD_MIN_SIZE[1] * layout.scale / 100))
        preferred = self.app.prefs.get(HUD_HEIGHT_LIMIT, maximum)
        limit = min(maximum, max(minimum, preferred)) if type(preferred) is int else maximum
        height = max(minimum, min(limit, int(wanted), bottom - layout.y))
        if layout.height != height:
            layout.place(layout.x, layout.y, layout.width, height)

    def _flow_route(self):
        self.measuring = None
        if self.staged_rows is not None:
            return  # Showing the staged page fits the HUD to it.
        if self.content_hidden or not self.route.winfo_ismapped():
            self.route_layout_delay = 0
            return
        width = self.route_canvas.winfo_width()
        if width <= 1 or self.body.winfo_height() <= 1:
            return
        book = self.campaign_book_button
        book_width = book.winfo_reqwidth() if book.winfo_manager() else 0
        wrap = max(1, width - book_width - self.layout.px(16))
        for button in self.route_links.winfo_children():
            if "wraplength" not in button.keys():
                continue
            if button.winfo_pixels(button.cget("wraplength")) != wrap:
                button.configure(wraplength=wrap)
        if float(self.route_canvas.itemcget(self.route_window, "width")) != width:
            self.route_canvas.itemconfigure(self.route_window, width=width)
            if self.route_layout_delay:
                self._queue_route_fit()
                return
        if self.vertical_hud_at_bottom:
            chrome = self.layout.px(VERTICAL_SHELL_PADDING) + self._bottom_chrome_height()
        else:
            chrome = self.route.winfo_rooty() - self.window.winfo_rooty() + self.layout.px(5)
        content_height = self.route_rows.winfo_reqheight()
        if self.guide_section == "lookup" and content_height <= 1 and self.route_rows.winfo_children():
            # A newly mounted page has not requested its final height yet.
            return
        footer = self.route_footer.winfo_reqheight() if self.route_footer.winfo_manager() else 0
        self.route_layout_delay = 0
        self.fit_height(chrome + footer + content_height)
        height = self.window.winfo_height() if self.desktop_mode else self.layout.height
        space = height - chrome - footer
        if content_height > space:
            if not self.route_scroll.winfo_manager():
                self.route_scroll.pack(anchor="e", after=self.route)
            space -= self.route_scroll.winfo_reqheight()
        else:
            self.route_scroll.pack_forget()
        view_height = min(max(1, space), content_height)
        if self.route_canvas.winfo_pixels(self.route_canvas.cget("height")) != view_height:
            self.route_canvas.configure(height=view_height)
        region = f"0 0 {width} {content_height}"
        if self.route_canvas.cget("scrollregion") != region:
            self.route_canvas.configure(scrollregion=region)
        self._schedule_targets()

    def scroll_guide(self, event):
        if self.app.locked_mouse_passthrough:
            return
        delta = {4: 120, 5: -120}.get(getattr(event, "num", None), getattr(event, "delta", 0))
        point = getattr(event, "x_root", None), getattr(event, "y_root", None)
        self.scroll_by(delta, point if None not in point else None)
        if self.desktop_mode:
            return "break"

    def _wheel_zoom_rect(self, clip):
        for view in tuple(self.wheel_zoom_views):
            if view.winfo_exists() and view.winfo_viewable():
                x, y = view.winfo_rootx(), view.winfo_rooty()
                rect = (max(x, clip[0]), max(y, clip[1]),
                        min(x + view.winfo_width(), clip[2]), min(y + view.winfo_height(), clip[3]))
                if rect[0] < rect[2] and rect[1] < rect[3]:
                    return rect
        return None

    def _wheel_zoom_view(self, x, y):
        """The zoomable view under the pointer. Geometry, because the click-through HUD hides from hit tests."""
        def inside(widget):
            left, top = widget.winfo_rootx(), widget.winfo_rooty()
            return left <= x < left + widget.winfo_width() and top <= y < top + widget.winfo_height()

        viewport = self.route_canvas
        if self.notes_open or self.showing_atlas or not viewport.winfo_ismapped() or not inside(viewport):
            return None
        return next((view for view in tuple(self.wheel_zoom_views)
                     if view.winfo_exists() and view.winfo_viewable() and inside(view)), None)

    def scroll_by(self, delta, point=None):
        if self.content_hidden or not delta:
            return
        widget = self._scroll_widget()
        if widget is self.route_canvas and time.monotonic() - self.route_wheel_at > ROUTE_WHEEL_LATCH_S:
            x, y = point or self.window.winfo_pointerxy()
            view = self._wheel_zoom_view(x, y)
            if view is not None:
                self.wheel_remainder = 0
                view.overlay_wheel(delta, x, y)
                return
        if widget.yview() == (0.0, 1.0):
            return
        if widget is self.route_canvas:
            self.route_wheel_at = time.monotonic()
        total = self.wheel_remainder + delta
        if widget is self.endgame.text:
            # Even steps of a tenth of the view, like the campaign route. Three display lines jumped
            # by whole cards, from 100 to 340 px per notch.
            step = max(self.layout.px(40), widget.winfo_height() // 10)
            pixels = int(total * step / 120)
            self.wheel_remainder = total - pixels * 120 / step
            if pixels:
                # Collecting the click areas walks every widget. While the wheel turns, they follow afterwards.
                if self.wheel_settle_job is not None:
                    self.window.after_cancel(self.wheel_settle_job)
                self.wheel_settle_job = self.window.after(WHEEL_SETTLE_MS, self._wheel_settled)
                self.endgame.scroll_pixels(-pixels)
            self._schedule_targets()
            return
        steps, remainder = divmod(abs(total), 120)
        sign = 1 if total >= 0 else -1
        self.wheel_remainder = sign * remainder
        if steps:
            widget.yview_scroll(-sign * steps * (3 if widget is self.notes_text else 1), "units")
        self._schedule_targets()

    def _activate_hud_tab(self, section, *, search_result=False):
        if not search_result:
            self.search_origin = None
            self.lookup_launch = None
            if section == "lookup":
                self._remember_lookup_launch()
        if section == "quest":
            self._return_to_campaign()
        elif section == "endgame":
            self._open_endgame_home()
        else:
            self.select_guide_section(section)

    def select_guide_section(self, section, *, preserve_lookup=False):
        if section != "lookup":
            self.lookup_launch = None
        if self.notes_open and self.section_available(section):
            self.close_notes(restore_collapse=False)
        if self.section_available(section) and section != self.guide_section:
            previous = self.guide_section
            if previous == "build" and section == "lookup" and self.build_from_lookup:
                preserve_lookup = True
                self.lookup_draft.set(self.lookup_query)
            self.build_from_lookup = section == "build" and previous == "lookup" and preserve_lookup
            if section == "endgame":
                self.endgame_mode = True
                self.endgame_from_lookup = preserve_lookup
            routes = {section, previous}
            if "lookup" in routes and "boss" not in routes and not preserve_lookup:
                self.reset_lookup()
            self.guide_section = section
            self._layout_controls()
            self._style_tabs()
            self.refresh_guide()

    def _main_home(self):
        if self.endgame_mode:
            self._open_endgame_home()
        else:
            self.select_guide_section("quest")

    def _return_to_campaign(self):
        self.endgame_mode = False
        self.endgame_history.clear()
        if self.objective_details and self.guide_section != "quest":
            self.objective_details = False
        self.select_guide_section("quest")

    def _reader_height_labels(self, english):
        grow, shrink = ("▴", "▾") if self.vertical_hud_at_bottom else ("▾", "▴")
        if self.reader_expanded:
            return (f"{shrink} Collapse" if english else f"{shrink} Einklappen"), shrink
        return (f"{grow} Expand" if english else f"{grow} Ausklappen"), grow

    def _reader_height_hint(self):
        if self.reader_expanded:
            return "Seite wieder kompakt zeigen", "Show the page compact again"
        return "Seite in voller Höhe zeigen", "Show the page at full height"

    def _toggle_reader_height(self):
        self.set_reader_expanded(not self.reader_expanded)

    def set_reader_expanded(self, expanded):
        if expanded == self.reader_expanded:
            return
        self.reader_expanded = expanded
        self._draw_header()
        if self.showing_atlas:
            self.endgame._fit()
        else:
            self._refit_route()

    def _set_reader_clipped(self, clipped):
        if clipped != self.reader_clipped:
            self.reader_clipped = clipped
            self._draw_header()

    def _dock_header_bar(self, bar):
        """Show a page's control row inside the vertical header instead of below it."""
        manager = bar.winfo_manager()
        if manager == "grid":
            bar.grid_remove()
        elif manager == "pack":
            bar.pack_forget()
        if self.header_bar is not bar:
            if self.header_bar is not None and self.header_bar.winfo_manager() == "place":
                self.header_bar.place_forget()
            self.header_bar = bar
        self._draw_header()

    def _undock_header_bar(self, bar):
        if bar.winfo_manager() == "place":
            bar.place_forget()
        if self.header_bar is bar:
            self.header_bar = None

    def _clear_page_controls(self):
        """The header row of the page drawn last goes; the next page brings its own if it has one."""
        docked = self.header_bar is self.page_controls
        self._undock_header_bar(self.page_controls)
        for child in self.page_controls.winfo_children():
            child.destroy()
        self.page_controls.configure(bg=self.hud_bg)
        if docked:
            self._draw_header()

    def _hide_atlas_controls(self):
        self._undock_header_bar(self.atlas_controls)
        self.atlas_controls.pack_forget()

    def _collapse_vertical_reader(self):
        if self.showing_vertical_reader_close:
            self.search_origin = self.lookup_launch = None
            self.endgame_mode = False
            self.objective_details = False
            self.select_guide_section("quest", preserve_lookup=True)

    def _open_endgame_home(self):
        self.endgame_history.clear()
        self.endgame_from_lookup = False
        self._open_endgame_page("home", remember=False)

    def _back_from_endgame(self):
        if self.endgame_page == "quests" and self.endgame.back_from_quests():
            return
        if self.endgame_history:
            self._open_endgame_page(self.endgame_history.pop(), remember=False)
        elif self.endgame_from_lookup:
            self.endgame_from_lookup = False
            self.select_guide_section("lookup", preserve_lookup=True)
        else:
            self._open_endgame_home()

    def _open_lookup_tool(self, target, *, keep_filters=False):
        entry = make("tools", LOOKUP_TOOL_TITLES[target][self.display_language == "en"], target)
        if not self.lookup_entry_available(entry):
            return
        if target == "regex":
            self.app.regex_state.query, self.app.regex_state.page = "", 0
        elif target == "affixes" and not keep_filters:
            self.affix_browser = AffixBrowser()
        self.select_guide_section("lookup", preserve_lookup=True)
        self._set_lookup("tools", query="", entry=entry)

    def open_atlas_tab(self, tab, anchor=None, *, page_title=None, from_lookup=False):
        self._open_endgame_page(tab, anchor=anchor, page_title=page_title, from_lookup=from_lookup)

    def _open_endgame_page(self, page, *, remember=True, anchor=None, page_title=None, from_lookup=False):
        if not self.section_available("endgame"):
            return
        if tool := ENDGAME_TOOL_ALIASES.get(page):
            self._open_lookup_tool(tool, keep_filters=page == "affix-search")
            return
        if page not in ENDGAME_READER_PAGES:
            return
        within_endgame = self.guide_section == "endgame"
        if not within_endgame:
            self.endgame_history.clear()
            if not from_lookup and page != "home":
                self.endgame_history.append("home")
        elif remember and self.endgame_page != page:
            self.endgame_history.append(self.endgame_page)
        self.endgame_page = page
        if page in ENDGAME_READER_PAGES:
            tab = "progression" if page == "home" else page
            if self.endgame.tab != tab:
                self.endgame.page = 0
            if tab == "quests" and anchor:
                self.endgame.select_quest_target(anchor)
            elif tab == "progression" and anchor:
                self.endgame.select_progression_target(anchor)
            self.endgame.tab = tab
            self.endgame.details = False
            self.endgame.focus_title = page_title
        if within_endgame:
            if self.notes_open:
                self.close_notes(restore_collapse=False)
            self.refresh_guide()
        else:
            self.select_guide_section("endgame", preserve_lookup=from_lookup)

    def refresh_guide(self):
        self.last_content = None
        if self.showing_atlas:
            self.endgame.invalidate()
        self.update(self.app.state)

    def route_term_colors(self, bosses):
        colors = {term_key(boss_text(boss, self.app.language)["name"]): GOLD for boss in bosses}
        colors.update({name: ROLE_COLORS[TERM_CATALOG[ident]["role"]]
                       for name, ident in term_aliases(self.app.language).items()})
        return colors

    def _layout_image(self, parent, filename):
        try:
            original = tk.PhotoImage(master=parent, file=str(BRAND_IMAGES / filename))
        except tk.TclError as error:
            if filename not in self.missing_layout_images:
                logging.warning("Kampagnenbild %s konnte nicht geladen werden: %s", filename, error)
                self.missing_layout_images.add(filename)
            return
        self.missing_layout_images.discard(filename)
        label = tk.Label(parent, image=original, anchor="w",
                         bg=getattr(parent, "guide_card_color", self.hud_bg), bd=0, padx=0, pady=0)
        label.image = original

        def fit(event):
            scale = max(1, min(8, event.width * 8 // original.width()))
            if scale != getattr(label, "scale", 8):
                label.scale = scale
                label.image = original if scale == 8 else original.zoom(scale).subsample(8)
                label.configure(image=label.image)

        label.bind("<Configure>", fit)
        label.pack(fill="x", padx=4, pady=(2, 5))

    def editor_colors(self, row):
        return {phrase: ROLE_COLORS[role]
                for phrase, role in guide_edit_roles(row, self.app.language).items() if role in ROLE_COLORS}

    def editor_markup(self, row):
        return {"manual_colors": self.editor_colors(row),
                "term_refs": row.get("termRefs", {}).get(self.app.language, {})}

    def update(self, state, *, force=False):
        if self.window.winfo_ismapped():
            if self.desktop_mode and self.app.color_key:
                # Restore desktop input on the regular HUD update if the native frame changes.
                self.app.native.set_desktop_mode(self.window)
            self.layout.enforce_width()
        self._sync_objective_bar()
        if self.vertical_hud:
            clock = self.speedrun_clock
            label = "" if self.content_hidden else self._speedrun_clock_text(state)
            if label != clock.cget("text"):
                clock.configure(text=label)
            if bool(label) != (clock.winfo_manager() == "place"):
                self._draw_header()
        progress = state.get("progress", {})
        zone = str(progress.get("currentAct", "") or "")
        title = CATALOG.get("areas", {}).get(zone.casefold().removeprefix("the "), {}).get(self.display_language, zone)
        if self.welcome_sample:
            title = f"{APP_NAME} · Preview" if self.display_language == "en" else f"{APP_NAME} · Vorschau"
        section = "welcome" if self.welcome_sample else self.guide_section
        checks = self.app.checklist
        confirmation_context = (focus_zone_key(zone), checks["character"].casefold(), checks["runId"])
        if confirmation_context != self.focus_confirmation_context:
            self.focus_confirmations.clear()
            self.live_tracker_alternate = None
            self.focus_confirmation_context = confirmation_context
        self.focus_confirmations[:] = [ident for ident in self.focus_confirmations if checks["checked"].get(ident)]
        if history := self.focus_run_history.get(confirmation_context[1:]):
            for ident in tuple(history):
                if not checks["checked"].get(ident):
                    del history[ident]
        town_in_list = (self.view_mode != "focus" and
                        hub_kind(confirmation_context[0].removesuffix(" (past)")) in {"clearfell", "town"})
        live_tracker = (self.app.live_tracker_for_area(zone, any_mode=self.showing_objective_bar or town_in_list,
                                                       alternate=self.live_tracker_alternate)
                        if section == "quest" else None)
        town_view = live_tracker if town_in_list else None
        act_one = live_tracker is not None and self.view_mode == "focus" and act_one_focus_area(zone)
        finished_camp = bool(confirmation_context[0] == "clearfell encampment" and checks["checked"].get(GEONOR))
        tracker_context = ((zone_key(zone), checks["character"], checks["runId"], finished_camp,
                            self.experience_level, self.view_mode)
                           if live_tracker else None)
        if tracker_context != self.live_tracker_context:
            self._clear_live_tracker_feedback()
            self.live_tracker_context = tracker_context
            town_id = self._town_tip_id(zone) if tracker_context else None
            hidden = set(self.app.prefs.get("hidden_sections", ()))
            # Without Layout and Quests the area tips are the only content Intelligent opens by itself.
            route_hidden = {"Layout", "Quest"} <= hidden
            show_tips = (not finished_camp and (act_one or town_id is not None or route_hidden)
                         and not self._town_tips_closed(town_id) and "Tipps" not in hidden)
            self.live_tracker_section = "Tipps" if show_tips else ""
            self.live_tracker_compact_override = None
        if self.showing_objective_bar and act_one:
            detail = self.live_tracker_section or False
            if self.objective_details != detail:
                self.objective_details = detail
                self._sync_objective_bar()
        boss_focus_context = ((self.companion.boss_id, *confirmation_context)
                              if self.view_mode == "focus" and section == "boss" else None)
        self.companion.sync_boss_focus(boss_focus_context)
        if self.live_tracker_feedback_check is not None:
            if checks["checked"].get(self.live_tracker_feedback_check):
                label = "✓ Previous task done" if self.display_language == "en" else "✓ Letzte Aufgabe erledigt"
                if self.live_tracker_feedback.get() != label:
                    self.live_tracker_feedback.set(label)
            else:
                self._clear_live_tracker_feedback()
        if title != self.area_name:
            self.area_name = title
            self._draw_header()
        self._lookup_controls()
        self._sync_page_tabs()
        if self.notes_open:
            self._schedule_targets()
            return
        if self.showing_objective_bar:
            self._render_objective_bar(state, zone, live_tracker, town_view=bool(town_view))
            if not self.objective_details:
                return
        level_check = state.get("levelCheck", {})
        if self.welcome_sample:
            sample_check = server.campaign_level_check("Mausoleum of the Praetor", 10, 10)
            self._update_metrics({}, sample_check)
        elif not self.showing_objective_bar:
            self._update_metrics(state, level_check)
        self._style_tabs()
        boss_from_lookup = section == "boss" and self.boss_return_section == "lookup"
        lookup_route = section == "lookup" and self.lookup_campaign_result
        book = self.campaign_book_open
        if section == "lookup":
            index = campaign_index(state.get("routeClues", ()))
        if lookup_route:
            act, area = self.lookup_choice or ("", "")
            if area not in index.get(act, {}):
                fallback_act = next(iter(index))
                act, area = next(((act, zone_key(zone)) for act, areas in index.items() if zone_key(zone) in areas),
                                 (fallback_act, next(iter(index[fallback_act]))))
                self.lookup_choice = act, area
            zone = index[act][area]
        if self.showing_atlas:
            # The Atlas is no route page, so another page's header controls go before it shows.
            if self.header_bar is self.page_controls:
                self._clear_page_controls()
            if not self.endgame.winfo_manager():
                self.route_scroll.pack_forget()
                self.route.pack_forget()
                self.route_footer.pack_forget()
                self.endgame.pack(fill="both", expand=True)
                self.endgame.lead_gap = 0
                self.wheel_remainder = 0
            # Below the search bar the Atlas tabs keep the block gap that separates everything under them.
            lead = (max(0, self.endgame.block_gap - self.layout.px(3))
                    if self.lookup_bar.winfo_manager() == "grid" and self.endgame.embedded_navigation else 0)
            if getattr(self.endgame, "lead_gap", None) != lead:
                self.endgame.lead_gap = lead
                self.endgame.pack_configure(pady=(lead, 0))
            if not self.lookup_bar.winfo_manager() or self.atlas_favorite is not None:
                if self.showing_vertical_reader_close and self.header_bar in (None, self.atlas_controls):
                    if self.atlas_controls.winfo_manager() != "place":
                        self._dock_header_bar(self.atlas_controls)
                elif self.atlas_controls.winfo_manager() != "pack":
                    self._undock_header_bar(self.atlas_controls)
                    self.atlas_controls.pack(in_=self.body, fill="x", padx=self.layout.px(6), before=self.endgame)
                self.atlas_back.configure(text="← Back" if self.app.language == "en" else "← Zurück",
                                          **self._button_colors())
                self._style_home_button(self.atlas_home)
                self.atlas_controls.reflow()
            else:
                self._hide_atlas_controls()
            encounter = state.get("bossEncounter") or {}
            self.endgame.set_encounter(encounter if encounter.get("phase") == "endgame" else None)
            checks = self.app.checklist if self.app.checklist_enabled else None
            # The Atlas opens short in every profile; each block explains in detail on request.
            self.endgame.display(self.guide_mode, checks, default_compact=True)
            if self.atlas_favorite is not None:
                tab = self.endgame.tab
                path, label = ("menu", "endgame"), "Endgame"
                if tab in ATLAS_TABS and tab != "progression":
                    path, label = ("atlas", "menu", tab), display_label(ATLAS_TABS[tab][0], self.display_language)
                self.update_favorite_button(self.atlas_favorite, path, label)
            self._schedule_targets()
            return
        if self.endgame.winfo_manager():
            self._hide_atlas_controls()
            self.endgame.pack_forget()
            self.route.pack(fill="x")
            self.wheel_remainder = 0

        uses_route = section not in {"lookup", "endgame"} or lookup_route
        matches = area_clues(state, zone) if uses_route else ()
        bosses = self.companion.bosses_here(zone) if uses_route else ()
        tracked = checks["checked"] if self.app.checklist_enabled and section != "lookup" else {}
        goal = next_objective({} if section == "lookup" else progress, matches, bosses, tracked) if uses_route else None
        level = level_check.get("characterLevel") or max(1, int(progress.get("level", 1) or 1))
        respec_level = min(100, max(1, level))
        showing_respec = section == "lookup" and self.lookup_entry and self.lookup_entry.target == "respec"
        build = self.companion.current_build() if section == "build" else None
        build_campaign_section = ""
        if build and any(stage.get("guide_section") for stage in build["stages"]):
            location = server.get_location_status()
            if (location.get("enabled") and location.get("status") in {"detected", "last_log_entry"}
                    and not location["atlasLocation"]["kind"]):
                build_campaign_section = area_segment(location.get("area_id") or "") or ""
        stage = self.companion.stage_for_level(build, level, build_campaign_section) if build else None
        build_phase_mode = self.companion.automatic_stage(build, level, build_campaign_section)[1] if build else None
        market = None
        if section == "lookup" and self.lookup_category == "market" and self.market_type:
            online = self.app.website_enabled
            load_online = online and not self.content_hidden and self.window.winfo_ismapped()
            market = self._market_view(online=load_online)
        article_uses_mode = self.lookup_category == "lexicon" and self.lookup_entry is not None
        reader_mode = self.guide_mode if section != "lookup" or lookup_route or article_uses_mode else None
        if section in {"quest", "boss"} or self.objective_details == "Boss-Guide":
            reader_mode = self.view_mode
        if book and lookup_route:
            reader_mode = "basis"
        key = (section, zone if uses_route else "", reader_mode, self.app.language, self.app.font_style, goal, matches,
               live_tracker, self._focus_undo_id(live_tracker) if live_tracker else None,
               self.live_tracker_section, self.live_tracker_compact_override, self.objective_details,
               (build["id"], stage["id"], build_phase_mode) if build else None,
               self.companion.boss_id if section == "boss" else None,
               self.endgame_page if section == "endgame" else None,
               checks if (book and lookup_route or self.campaign_bonuses_open or
                          self.app.checklist_enabled and (section in {"quest", "boss", "build"} or lookup_route))
               else None,
               zone_key(state.get("progress", {}).get("currentAct")) if self.campaign_bonuses_open else None,
               (self.lookup_choice, self.lookup_category, self.lookup_query, self.lookup_entry, self.lookup_page,
                self.lookup_campaign_result, self.lookup_subcategory, self.lookup_faq_overview)
               if section == "lookup" else None, self.welcome_sample,
               index if (book or self.campaign_bonuses_open) and not lookup_route else None,
               respec_level if showing_respec and "level" not in self.app.respec_values else None,
               id(self.app.website_lexicon()), self.app.tooltips_enabled,
               (market[1:], online, self.market_type, self.market_league, self.market_unit, self.market_query,
                self.market_show_all)
               if market is not None else None)
        if (not force and market is not None and key != self.last_content and self._market_switch_only(key)
                and callable(getattr(self.route_rows, "retarget_market", None))):
            # League and price currency only restyle their tiles and replace the price list.
            self.route_rows.retarget_market(market)
            self.last_content = key
            self.route_layout_delay = self._menu_layout_delay()
            self._refit_route()
        elif force or key != self.last_content:
            if self.route_layout_delay and self.measuring is not None:
                self.window.after_cancel(self.measuring)
                self.measuring = None
            # A newer page replaces one that is still being arranged.
            self._cancel_route_stage()
            self.route_layout_delay = self._menu_layout_delay()
            if section == "build" and self.route_layout_delay:
                self.route_layout_delay = BUILD_LAYOUT_SETTLE_MS
            scroll = self.route_canvas.yview()[0] if self.last_content and key[:3] == self.last_content[:3] else 0
            if self.restore_route_scroll is not None:
                scroll = self.restore_route_scroll
            old_rows, old_links = self.route_rows, self.route_links
            home = (section == "lookup" and not lookup_route and self.lookup_category == "all"
                    and not self.lookup_query and self.lookup_entry is None)
            cached_home = self.lookup_home_view
            home_style = None
            if home:
                home_style = (self.app.language, self.app.font_style, self.theme, self.hud_bg, self.color_intensity,
                              self.card_background, self.layout.dpi, self.layout.scale, bool(self.app.color_key),
                              self.allows("campaign_tools"), self.app.second_monitor_mode,
                              self.desktop_mode and self.allows("endgame"),
                              # The Blueprint planner's tile shows from this level on.
                              self.allows("experimental"),
                              # The vertical HUD lays its tiles out in more columns.
                              self.vertical_hud,
                              self.favorites_visible and tuple(self.app.favorites.items()))
            reuse_home = home and cached_home is not None and cached_home[0] == home_style
            if reuse_home:
                self.route_rows = cached_home[1]
            else:
                self.route_rows = tk.Frame(self.route_canvas, bg=self.hud_bg)
                self.route_rows.bind("<Configure>", self._refit_route)
            self.route_links = tk.Frame(self.route_footer, bg=self.hud_bg)
            self.route_links.bind("<Configure>", self._refit_route)
            self.objective_return = None
            # Individual tools can replace Back for their own subpages while rendering.
            self.lookup_back.configure(command=self._search_back)
            self._clear_page_controls()
            if section == "welcome":
                self._render_welcome_sample()
            elif section in {"boss", "build"}:
                if section == "boss":
                    english = self.app.language == "en"
                    if not boss_from_lookup:
                        label = "← Back" if english else "← Zurück"
                        self.small_button(self.route_rows, label, self._close_boss).pack(anchor="w", pady=(0, 4))
                        path, name = self._boss_favorite()
                        self._favorite_heading(self.route_rows, path, name)
                self.companion.render(self.route_rows, section, self.guide_mode, level, campaign_section=build_campaign_section)
                if section == "boss" and self.boss_return_section == "quest":
                    for boss in self.companion.bosses_here(zone):
                        if boss["id"] != self.companion.boss_id:
                            self._boss_link(boss)
            elif section == "lookup" and not lookup_route:
                if not reuse_home:
                    self._render_lookup(state, index, respec_level, market)
            elif isinstance(self.objective_details, str) and section == "quest":
                self._render_tracker_sections(matches, bosses, goal, zone, heading=self.objective_details, view=live_tracker)
            elif live_tracker and self.view_mode == "focus" and not self.showing_objective_bar:
                self._render_live_tracker(live_tracker, matches, bosses, goal, zone)
            else:
                if section == "quest":
                    self._favorite_heading(self.route_rows, ("menu", "quest"), HUD_TABS["quest"][self.app.language == "en"])
                if lookup_route:
                    self.pack_message(self.route_rows, title if zone_key(zone) == zone_key(progress.get("currentAct", "")) else
                                      CATALOG.get("areas", {}).get(area, {}).get(self.display_language, zone),
                                      tone="gold")
                self._route_rows(matches, bosses, goal, zone, mode=reader_mode if book else None,
                                 town_view=None if self.showing_objective_bar else town_view)
                self.render_town_tips()
                if (book or section == "quest" and self.app.checklist_enabled) and not self.structured_guide:
                    show_checklist(self, state, zone, matches, bosses, checks, integrated=self.integrated_tasks)
                self.finish_sections()
                if zone:
                    client_id = next((ident for ident, name in server.CLIENT_AREA_IDS.items()
                                      if zone_key(name) == zone_key(zone)), None)
                    if client_id:
                        note = guide_edit("areaNotes", client_id, self.guide_mode)
                        text = note.get(self.app.language)
                        if text:
                            self.pack_task(self.route_rows, text, hud_check_id("area-note", client_id), marker=True,
                                           **self.editor_markup(note))
                if "Boss-Guide" in self.app.prefs.get("hidden_sections", []):
                    for child in self.route_links.winfo_children():
                        child.destroy()
            if (self.showing_objective_bar and self.objective_details and
                    (self.objective_return is None or not self.objective_return.master.master.winfo_manager())):
                children = self.route_rows.pack_slaves()
                header, body = self.guide_card(self.route_rows, "gameplay_title",
                                               close_action=self._toggle_objective_details)
                header.configure(text="Route", state="disabled", takefocus=False, cursor="arrow",
                                 disabledforeground=header.cget("fg"))
                self.objective_return = header.section_close
                if children:
                    body.master.pack_configure(before=children[0])
            if home and not reuse_home:
                self.lookup_home_view = (home_style, self.route_rows)
            old_links.destroy()
            self._sync_route_footer()
            # The page on screen stays until its replacement is shown; other replaced pages go now.
            if old_rows is not self.route_rows:
                self._retire_route_frame(old_rows)
            if home and not reuse_home and cached_home is not None:
                self._retire_route_frame(cached_home[1])
            self.last_content = key
            if (self.route_layout_delay and not reuse_home and self.route_rows is not self.shown_rows
                    and self._route_showing() and self._route_width() > 1):
                self._stage_route_rows(scroll)
            else:
                self._show_route_rows(scroll)
        elif market is not None and self.route_rows.update_market_results(market[0]):
            self.route_layout_delay = self._menu_layout_delay()
            self._refit_route()
        self._schedule_targets()

    def guide_topic_grid(self, parent, *, responsive=False, inset=4):
        px = self.layout.px
        topics = tk.Frame(parent, bg=self.hud_bg, width=1)
        topics.guide_backdrop_tiles = []
        topics.pack(fill="x", padx=px(inset) if inset else 0, pady=(0, px(4)))
        topics.columnconfigure((0, 1), weight=1, uniform="guide_topics")
        if responsive:
            columns = 2
            minimum = self.layout.content_px(190 * self.layout.scale / 100)

            def fit(event):
                nonlocal columns
                tiles = topics.winfo_children()
                count = max(2, min(4, len(tiles), event.width // max(1, minimum)))
                if columns == count:
                    return
                for column in range(max(columns, count)):
                    active = column < count
                    topics.columnconfigure(column, weight=int(active), uniform="guide_topics" if active else "")
                for index, tile in enumerate(tiles):
                    row, column = divmod(index, count)
                    tile.grid_configure(row=row, column=column,
                                        padx=(px(4) if column else 0, px(4) if column < count - 1 else 0))
                for row in range((len(tiles) + 1) // 2):
                    active = row * count < len(tiles)
                    topics.rowconfigure(row, weight=int(active), uniform="guide_topics" if active else "")
                columns = count

            topics.bind("<Configure>", fit)
        return topics

    def build_guide_font(self, points, weight="normal", *, heading=False):
        return (self.title_font if heading else self.ui_font)(points, weight)

    def build_guide_button(self, parent, label, command, *, selected=False, outlined=False):
        theme = self.theme
        surface = theme.field_color if selected else theme.control
        fill = self._card_surface(surface)
        border = theme.accent if selected else theme.edge
        shell = None
        if outlined:
            px = self.layout.px
            if selected:
                surface = mix_color(theme.active, theme.accent, .20)
            shell = self.card_shell(parent, fill=surface, border=border, radius=px(4), inset=px(2), border_inset=0)
            fill = shell.fill
        button = self.small_button(shell.body if shell else parent, label, command)
        hover = self._card_surface(mix_color(surface, theme.text, .07) if outlined else theme.field_color)
        button.configure(bg=fill, activebackground=hover,
                         fg=theme.text, activeforeground=theme.text, disabledforeground=theme.accent,
                         highlightbackground=border, highlightthickness=0 if outlined else 1,
                         highlightcolor=theme.accent, bd=0, relief="flat", overrelief="flat")
        if shell:
            button.pack(fill="both", expand=True)
            button.guide_surface = shell
            shell.activate(button)
        else:
            if not hasattr(parent, "guide_backdrop_tiles"):
                parent.guide_backdrop_tiles = []
            parent.guide_backdrop_tiles.append((button, surface))
        return button

    def build_phase_arrow(self, parent, label, icon, available, command):
        theme, px = self.theme, self.layout.px
        shell = self.card_shell(parent, fill=theme.control, border=theme.edge,
                               radius=px(4), inset=px(2), border_inset=0)
        style_name = "BuildPhaseArrow.TButton"
        style = ttk.Style(shell)
        style.layout(style_name, [("Button.label", {"sticky": "nswe"})])
        style.configure(style_name, background=shell.fill, padding=0)
        style.map(style_name, background=[("disabled", shell.fill), ("pressed", shell.fill), ("active", shell.fill)])
        button = ttk.Button(shell.body, text=label, command=command, style=style_name, width=0,
                            takefocus=available, state="normal" if available else "disabled")
        ink = theme.text if available else mix_color(theme.text, theme.control, .55)
        self._set_hud_icon(button, icon, self._icon_pixels(16), ink)
        image = button.hud_icon
        button.configure(compound="image", image=(image, "disabled", image))
        button.pack(fill="both", expand=True)
        button.guide_surface = shell
        shell.activate(button, focus_color=theme.accent)
        cursor = "hand2" if available else "arrow"
        shell.configure(cursor=cursor)
        button.configure(cursor=cursor)
        return button

    def guide_topic_button(self, parent, label, icon, tone, command, *, index, selected=False, short_label="", artwork=""):
        px = self.layout.px
        color = self.guide_section_accent(tone)
        if tone == "build":
            button = self.build_guide_button(parent, label, command, selected=selected, outlined=True)
            if self.app.card_accents in {"cards", "both"}:
                color = BUILD_TOPIC_ACCENTS.get(icon, self.theme.accent)
        else:
            control = self.theme.control
            tint = mix_color(control, color, .27 if selected else .12)
            button = self.small_button(parent, label, command)
            button.configure(fg=color, activeforeground=color, bg=self._card_surface(tint),
                             activebackground=self._card_surface(mix_color(control, color, .22)),
                             highlightbackground=color if selected else mix_color(control, color, .32),
                             disabledforeground=color, relief="flat", overrelief="flat")
            parent.guide_backdrop_tiles.append((button, tint))
        build = tone == "build"
        padding = self.layout.content_px(7)
        font = self.build_guide_font(11, "bold") if build else self.ui_font(10, "bold")
        if build:
            # A shorter caption must not change the grid width that selected it.
            button.configure(width=1)
        button.configure(font=font, compound="left", anchor="w",
                         padx=padding, pady=px(7 if self.desktop_mode else 5),
                         state="disabled" if self.welcome_sample else "normal")
        size = (26 if artwork else 21) if build else (20 if artwork else 16)
        self._set_hud_icon(button, icon, self._icon_pixels(size), color, artwork=artwork)
        if short_label:
            chrome = self._lookup_label_chrome(button, padding)
            minimum = font.measure(label) + chrome
            compact = self.build_guide_font(9, "bold") if build else font

            def fit(event):
                caption = label if event.width >= minimum else short_label
                fitted_font = font if font.measure(caption) + chrome <= event.width else compact
                if button.cget("text") != caption or str(button.cget("font")) != str(fitted_font):
                    button.configure(text=caption, font=fitted_font)

            button.bind("<Configure>", fit, add="+")
        row, column = divmod(index, 2)
        gap = px(4)
        parent.rowconfigure(row, weight=1, uniform="guide_topics")
        cell = button.guide_surface if build else button
        cell.grid(row=row, column=column, sticky="nsew",
                  padx=(gap, 0) if column else (0, gap), pady=(0, gap))
        return button

    def guide_now_card(self, parent, heading, *, tone="gold", progress=""):
        px = self.layout.px
        theme = self.theme
        card_surface = self.card_surface
        build = tone == "build"
        if build:
            outline = self.card_shell(parent, fill=theme.control, border=theme.edge,
                                      radius=px(5), inset=px(10), border_inset=0)
            card = outline.body
            card_surface = outline.fill
        else:
            card = outline = tk.Frame(parent, bg=card_surface, padx=px(7), pady=px(5))
            outline.guide_card = True
            outline.guide_backdrop_color = theme.control
        card.guide_now_tone = tone
        card.guide_card_color = card_surface
        outline.pack(fill="x", pady=(0, px(9 if build else 6)))
        header = tk.Frame(card, bg=card_surface)
        header.guide_card_color = card_surface
        header.pack(fill="x")
        if progress:
            font = self.build_guide_font if build else self.ui_font
            title = tk.Label(header, text=heading, bg=card_surface, fg=theme.accent,
                             font=font(11 if build else 10, "bold"), padx=px(4), pady=px(2))
            count = tk.Label(header, text=progress, bg=card_surface, fg=mix_color(theme.text, theme.control, .19),
                             font=font(10 if build else 9), padx=px(4), pady=px(2), justify="left")
            rule = tk.Frame(header, bg=theme.edge, width=px(1), height=px(15 if build else 12))
            title.grid(row=0, column=0, sticky="w")
            count.grid(row=0, column=2, sticky="w")
            header.columnconfigure(2, weight=1)
            minimum = title.winfo_reqwidth() + count.winfo_reqwidth() + px(7)

            def fit_progress(event):
                if event.width >= minimum:
                    rule.grid(row=0, column=1, padx=px(3))
                    count.grid_configure(row=0, column=2, columnspan=1)
                    count.configure(wraplength=0)
                else:
                    rule.grid_remove()
                    count.grid_configure(row=1, column=0, columnspan=3)
                    count.configure(wraplength=max(1, event.width - px(8)))

            header.bind("<Configure>", fit_progress)
        else:
            self.pack_message(header, heading, tone=tone, points=10,
                              font=self.build_guide_font(11, "bold") if build else None)
        return card, header

    def guide_now_actions(self, card, english, complete=None):
        px = self.layout.px
        theme = self.theme
        actions = tk.Frame(card, bg=card.guide_card_color)
        actions.pack(fill="x", pady=(px(6), px(2)))
        if complete:
            build = card.guide_now_tone == "build"
            color = theme.field_color if build else mix_color(theme.control, "#ffffff", .08)
            fill = self._card_surface(color)
            if build:
                outline = self.card_shell(actions, bg=card.guide_card_color, fill=color, border=theme.edge,
                                          radius=px(4), inset=px(2))
                fill = outline.fill
                outline.pack(fill="x")
            parent = outline.body if build else actions
            done = self.small_button(parent, "Done" if english else "Erledigt", complete)
            font = self.ui_font(11, "bold")
            done.configure(font=font, compound="left", anchor="w",
                           padx=px(9), pady=px(6 if build else 5), fg=theme.text, activeforeground=theme.text, bg=fill,
                           activebackground=self._card_surface(mix_color(color, "#ffffff", .1)),
                           highlightbackground=theme.edge, highlightthickness=0 if build else 1,
                           disabledforeground=theme.text,
                           state="disabled" if self.welcome_sample else "normal", relief="flat", overrelief="flat")
            self._set_hud_icon(done, "checkbox", self._icon_pixels(22 if build else 18), theme.text)
            done.pack(fill="x")
            if build:
                outline.activate(done)
            else:
                card.guide_backdrop_tiles = [(done, color)]
        return actions

    def _pack_focus_detail(self, parent, view):
        english = self.display_language == "en"
        if view.note:
            leads = {"bonus": ("Bonus", "success"), "optional": ("Optional", "optional")}
            lead, tone = leads.get(view.note_kind, ("", "muted"))
            self.pack_message(parent, view.note, tone="muted", points=10, lead=lead, lead_tone=tone)
        if view.following:
            self.pack_message(parent, view.following, tone="muted", points=10,
                              lead="Next" if english else "Danach", lead_tone="muted")

    def _render_now_card(self, view, matches, zone):
        english = self.display_language == "en"
        parent = self.route_rows
        px = self.layout.px
        card, header = self.guide_now_card(parent, "Now" if english else "Jetzt")
        feedback = tk.Label(header, textvariable=self.live_tracker_feedback, bg=card.guide_card_color,
                            fg=self.section_color(SUCCESS), font=self.ui_font(10, "bold"), padx=0, pady=0)
        feedback.place(relx=1, rely=.5, x=-px(3), anchor="e")
        self.pack_message(card, view.current, font=self.ui_font(13, "bold"), points=13)
        self._pack_focus_detail(card, view)
        if not self.welcome_sample:
            xp_tip = campaign_focus_xp_tip(CATALOG, zone, matches, view.check_id, self.display_language)
            if xp_tip:
                self.pack_message(card, xp_tip, tone="muted", points=10)

        previous_check = self._focus_undo_id(view)
        if view.check_id or previous_check or view.alternate:
            complete = (lambda: self._confirm_live_tracker_step(view.check_id)) if view.check_id else None
            actions = self.guide_now_actions(card, english, complete)
            if previous_check:
                undo = self.small_button(actions, "Back to previous task" if english else "Zurück zur letzten Aufgabe",
                                         lambda: self._restore_live_tracker_step(previous_check))
                undo.configure(padx=px(7), pady=px(5), bg=card.guide_card_color, activebackground=card.guide_card_color)
                undo.pack(anchor="w", pady=(px(4) if view.check_id else 0, 0))
            if view.alternate:
                alternative = self.small_button(actions, "Other task" if english else "Andere Aufgabe",
                                                lambda: self._choose_focus_alternate(view.alternate))
                alternative.pack(anchor="w", pady=(px(3), 0))

    def _render_live_tracker(self, view, matches, bosses, goal, zone):
        hidden = set() if self.welcome_sample else set(self.app.prefs.get("hidden_sections", ()))
        # The current objective comes from Layout and Quests; without both it would only spoil the area.
        # Hidden sections stay available as topics, they just never open by themselves.
        if not {"Layout", "Quest"} <= hidden:
            self._render_now_card(view, matches, zone)
        english = self.display_language == "en"
        topics = self.guide_topic_grid(self.route_rows, inset=0)
        if self.welcome_sample:
            sections = {"Layout": "info", "Quest": "quest", "Optionale Ziele": "optional", "Boss-Guide": "danger"}
        else:
            sections = self._render_tracker_sections(matches, bosses, goal, zone, view=view)
            if bosses:
                sections["Boss-Guide"] = "danger"
        if self.live_tracker_section not in sections:
            self.live_tracker_section = ""
            self.live_tracker_compact_override = None

        for index, (heading, tone) in enumerate(sections.items()):
            de, en, icon = TRACKER_TOPICS.get(heading, (heading, ui_text(heading, "en"), "detailed"))
            if heading == "Permanenter Bonus":
                de = en = "Bonus"
            action = (lambda: self._show_area_boss(bosses, view.check_id)) if heading == "Boss-Guide" else (
                lambda h=heading: self._toggle_tracker_section(h))
            self.guide_topic_button(topics, en if english else de, icon, tone, action, index=index,
                                    selected=heading == self.live_tracker_section)

    def _render_welcome_sample(self):
        language = self.display_language
        if self.view_mode == "focus":
            zone = "Mausoleum of the Praetor"
            self._render_live_tracker(focus_view(zone, {}, language), (), (), None, zone)
            return
        mode = self.guide_mode
        accents = self.welcome_sample.accents
        en, hybrid = language == "en", language == "hybrid"
        compact = mode == "veteran"
        waypoint = "Waypoint" if en or hybrid else "Wegpunkt"
        gem = "Uncut Skill Gem" if en or hybrid else "Ungeschnittene Fertigkeitengemme"
        examples = (
            ("Layout", "info", "◆", waypoint,
             "follow the area edge" if en else "Gebietsrand folgen",
             "Activate it, then follow the edge toward the exit." if en else
             "Aktiviere ihn und folge dann dem Gebietsrand zum Ausgang."),
            ("Permanenter Bonus", "success", "⚔ BOSS", "Beira",
             "+10 % Cold Resistance" if en or hybrid else "+10 % Kältewiderstand",
             "Defeat Beira and use her quest item." if en else
             "Besiege Beira und benutze ihren Questgegenstand."),
            ("Questbelohnungen", "quest", "", "Renly", gem,
             "Talk to Renly to claim your quest reward." if en else
             "Sprich mit Renly, um die Questbelohnung abzuholen."),
            ("Optionale Ziele", "optional", "", "Mysteriöser Lagerplatz" if not (en or hybrid) else "Mysterious Campsite",
             gem, "Open the chest at the campsite when you pass it." if en else
             "Öffne die Truhe am Lagerplatz, wenn du vorbeikommst."),
        )
        for heading, tone, symbol, target, reward, hint in examples:
            button, body = self.guide_card(self.route_rows, tone, section_icon=TRACKER_TOPICS[heading][2],
                                           collapsible=True)
            button.configure(text=ui_text(heading, language), state="disabled",
                             disabledforeground=button.cget("fg"), cursor="arrow")
            button.section_caret.configure(state="disabled", disabledforeground=self.theme.text, cursor="arrow")
            lead = f"{symbol}  {target}" if symbol else target
            text = f"{lead} → {reward}" if compact else f"{lead} · {reward}. {hint}"
            colors = self.route_term_colors([])
            if accents in {"headings", "both"} and symbol:
                colors[symbol] = BOSS_MARKER if tone == "success" else INFO
            colors[target] = {"info": INFO, "success": GOLD, "quest": GUIDE_BLUE, "optional": INFO}[tone]
            if tone == "success":
                colors[reward] = SUCCESS
            self.pack_message(body, text, tone=tone, body_color=self.theme.text,
                              term_colors=colors, check_state=tone == "info")

    # Browser-style page tabs in the second-monitor window ---------------------------------

    def open_gif_viewer(self, clip, title):
        if self.lookup_dialog:
            self.lookup_dialog.lift()
            self.lookup_dialog.focus_force()
            return
        layout = self.layout
        left, top, right, bottom = layout._work_area(layout.x, layout.y, layout.width, layout.height)
        width, height = clip.screen.width(), clip.screen.height()
        limit = max(1, min(right - left - layout.px(40),
                           (bottom - top - layout.px(80)) * width // height))
        view_width, view_height = preview_size(width, height, limit, max_zoom=2)
        theme = self.theme
        dialog = tk.Toplevel(clip)
        dialog.withdraw()
        dialog.title(title)
        dialog.transient(self.window)
        dialog.attributes("-topmost", True)
        dialog.resizable(False, False)
        dialog.configure(bg=theme.panel, padx=layout.px(8), pady=layout.px(8))
        content = tk.Frame(dialog, bg=theme.panel, width=view_width, height=view_height)
        content.pack()
        content.pack_propagate(False)
        AnimatedGif(content, clip.path, background=theme.panel, max_zoom=2).pack(fill="both", expand=True)

        self.track_lookup_dialog(dialog)
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.update_idletasks()
        x = left + (right - left - dialog.winfo_reqwidth()) // 2
        y = top + (bottom - top - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"{x:+d}{y:+d}")
        dialog.deiconify()
        if self.app.native:
            dialog.update_idletasks()
            self.app.native.style_dialog(dialog, palette=(theme.edge, theme.panel, theme.text))
        dialog.focus_force()
        self._schedule_targets()

    def _open_input_dialog(self, title, initial, on_submit, confirm, *, validate=None, width=31):
        if self.lookup_dialog:
            self.lookup_dialog.lift()
            self.lookup_dialog.focus_force()
            return
        english = self.app.language == "en"
        dialog = self.app.show_prompt(title, parent=self.window, fields=(("", initial),), accept=confirm,
                                      cancel="Cancel" if english else "Abbrechen", wait=False,
                                      width=max(360, 120 + 10 * width))
        entry = dialog.entries[0]

        def submit():
            entered = entry.get().strip()
            if validate and not validate(entered):
                dialog.bell()
                entry.focus_set()
                entry.select_range(0, "end")
                return
            dialog.destroy()
            on_submit(entered)

        dialog.ok = submit
        dialog.accept.button.configure(command=submit)
        # Like the HUD's other lookups it stays open beside the game instead of holding the input.
        dialog.grab_release()
        self.track_lookup_dialog(dialog)
        dialog.update_idletasks()
        width, height = dialog.winfo_width(), dialog.winfo_reqheight()
        x = self.window.winfo_rootx() + (self.window.winfo_width() - width) // 2
        y = self.window.winfo_rooty() + self.layout.px(48)
        if self.vertical_hud_at_bottom:
            y = self.header.winfo_rooty() - self.layout.px(8) - height
        self.app.place_prompt(dialog, self.window, at=(x, y))
        entry.focus_force()
        entry.select_range(0, "end")
        self._schedule_targets()

    def _speedrun_clock_text(self, state):
        visible = self.welcome_sample.timer_visible if self.welcome_sample else self.app.timer_visible
        if not self.allows("timers") or not visible:
            return ""
        clock = server.timer_snapshot(state)
        marker = "▶" if clock["status"] == "live" else "Ⅱ"
        return f"{marker} {format_time(timer_elapsed(clock, time.time()))}"

    def _update_metrics(self, state, level_check):
        if self.content_hidden:
            return
        clock_text = "" if self.vertical_hud else self._speedrun_clock_text(state)
        boss_text = ""
        if not self.welcome_sample and self.allows("timers") and self.app.boss_seconds is not None:
            seconds = time.monotonic() - self.app.boss_started if self.app.boss_started else self.app.boss_seconds
            boss_text = f"Boss {format_time(seconds)}"
        if clock_text:
            self.speedrun_clock.configure(bg=self.hud_bg, activebackground=self.hud_bg, font=self.ui_font(9, "bold"),
                                          anchor="e", padx=4, pady=2)
        for column, (widget, text) in enumerate(((self.speedrun_clock, clock_text), (self.boss_metric, boss_text)), 1):
            if text:
                widget.configure(text=text)
                if not widget.winfo_manager():
                    widget.grid(in_=self.telemetry, row=0, column=column, sticky="e")
            elif widget.winfo_manager() == "grid":
                widget.grid_remove()

        badge = self.view_mode == "focus" or self.desktop_mode
        compare = self._can_compare_level(level_check)
        show_level = (self.active_guide_tab not in {"build", "lookup"}
                      and (badge or self.allows("campaign_tools")) and self._show_level(level_check, compare))
        if show_level:
            font = self.ui_font(10 if self.desktop_mode else 9, "bold")
            reserved = sum(widget.winfo_reqwidth() for widget, text in
                           ((self.speedrun_clock, clock_text), (self.boss_metric, boss_text)) if text)
            width = (self.window.winfo_width() if self.desktop_mode else self.layout.width) - reserved - self.layout.px(12)
            if badge:
                self._style_level_badge(self.level_status, level_check, compare, width, self.hud_bg, font)
                self.level_status.grid(row=0, column=0, sticky="w", pady=(0, self.layout.px(3)))
            else:
                text, color = self._level_text(level_check, compare, max(1, width - 8), font)
                self.level_status.configure(text=text, fg=color, bg=self.hud_bg, font=font, width=1, padx=4, pady=2)
                self.level_status.grid(row=0, column=0, sticky="ew", pady=0)
        elif self.level_status.winfo_manager():
            self.level_status.grid_remove()

        if clock_text or boss_text or show_level:
            if not self.telemetry.winfo_manager():
                self.telemetry.grid(row=self._hud_row(4), column=0, sticky="ew")
        elif self.telemetry.winfo_manager():
            self.telemetry.grid_remove()

    def _can_compare_level(self, check):
        return "areaLevel" in check and (self.welcome_sample is not None or not self.app.in_endgame)

    def _show_level(self, check, compare):
        visible = self.welcome_sample.level_visible if self.welcome_sample else self.app.level_visible
        return visible and (compare or check.get("characterLevel") is not None)

    def _update_objective_level(self, state, surface):
        check = state.get("levelCheck", {})
        compare = self._can_compare_level(check)
        if self._show_level(check, compare):
            px = self.layout.px
            font = self.ui_font(9, "bold")
            self._style_level_badge(self.objective_level, check, compare,
                                    self.objective_bar.winfo_width() - 2 * px(OBJECTIVE_INSET), surface, font)
            self.objective_level.grid(row=0, column=0, sticky="w", pady=(0, px(2)))
        else:
            self.objective_level.grid_remove()

    def _style_level_badge(self, label, check, compare, width, surface, font):
        px = self.layout.px
        text, color = self._level_text(check, compare, max(1, width - 2 * px(7)), font, badge=True)
        if self.card_background == "opaque":
            surface = mix_color(self.theme.control, color, .16 if color != self.theme.text else .06)
        label.configure(text=text, fg=color, bg=surface, font=font, width=0, padx=px(7), pady=px(2))

    def _level_text(self, check, compare, max_width, font, *, badge=False):
        level = check.get("characterLevel")
        level_label = "Stufe" if self.display_language == "de" else "Lv"
        prefix = f"{level_label} {level if level is not None else '—'}"
        if not compare:
            return prefix, self.theme.text
        en = self.display_language == "en"
        area = check["areaLevel"]
        area = area if area is not None else "—"
        base = f"{prefix} · {'Area' if en else 'Gebiet'} {area}"
        severity = check.get("severity")
        if not severity:
            if level is None:
                detail = "Waiting for level-up" if en else "Warte auf Level-up"
            else:
                detail = "Waiting for area level" if en else "Warte auf Gebietsstufe"
            text = f"{base} · {detail}"
            return (text if font.measure(text) <= max_width else base), self.theme.text

        names = {"in_range": ("Im Levelbereich", "In range"), "under": ("Unterlevelt", "Underleveled"),
                 "over": ("Überlevelt", "Overleveled")}
        colors = {"green": SUCCESS, "amber": QUEST, "red": HUD_COLLAPSED_RED}
        color = status_color(self.theme, colors[severity])
        status = check["status"]
        xp = f"≈{check['xpMultiplier']:.0%} XP"
        sign = {"in_range": "✓", "under": "↓", "over": "↑"}[status]
        status_label = f"{sign} {names[status][en]}" if badge else names[status][en]
        text = f"{base} · {status_label} · {xp}"
        if font.measure(text) > max_width:
            compact_levels = f"{prefix}/{area} · {status_label} · {xp}"
            if badge and font.measure(compact_levels) <= max_width:
                return compact_levels, color
            short = f"{prefix}/{area} {sign} · {xp}" if badge else f"{level}/{area} {sign} · {xp}"
            text = short if font.measure(short) <= max_width or not badge else f"{sign} {xp}"
        return text, color

    def toggle_content(self, *, automatic=False):
        """Temporarily hide the navigation and content while keeping the quick controls."""
        if self.desktop_mode:
            return
        if not automatic:
            self.app.auto_collapsed_for_context = False
            self.app.ignored_collapse_triggers = self.app.collapse_triggers
        self.content_hidden = not self.content_hidden
        if self.content_hidden:
            self.expanded_height = self.layout.height
            self.layout.expanded_height = self.expanded_height
            self.navigation.grid_remove()
            self.navigation.place_forget()
            self.objective_bar.place_forget()
            self.objective_actions.place_forget()
            self.body.grid_remove()
            self.lookup_bar.grid_remove()
            self._undock_header_bar(self.lookup_bar)
            self.telemetry.grid_remove()
            self.feedback.grid_remove()
            self.guide_update_bar.grid_remove()
            self.guide_update_shown = None
            self.shell.grid_rowconfigure(self._hud_row(6), weight=0)
            self._draw_header()
            self.window.update_idletasks()
            padding = 2 * self.layout.px(VERTICAL_SHELL_PADDING) if self.vertical_hud else self.layout.px(10)
            self.layout.collapsed_height = self.shell.winfo_reqheight() + padding
            self.layout.place(self.layout.x, self.layout.y, self.layout.width, self.layout.collapsed_height)
            self._clear_wheel_target()
        else:
            self.layout.collapsed_height = None
            self.shell.grid_rowconfigure(self._hud_row(6), weight=1)
            self._layout_controls()
            self._draw_header()
            self.body.grid(row=self._hud_row(6))
            self.layout.place(self.layout.x, self.layout.y, self.layout.width, self.expanded_height or self.layout.height)
            self.update(self.app.state, force=True)
            self.sync_guide_update()
            if self.showing_atlas:
                self.endgame._fit()
        self._schedule_targets()
        self.app._refresh_speedrun_hud()


class StandaloneOverlay(OnboardingMixin, SettingsDialogMixin):
    guide_type = GuideWindow  # dialogs in other modules build previews from it

    def __init__(self, http, directory, native=None):
        self.http = http
        self.directory = directory
        self.native = native
        # Only a colour-key backend (Windows) can show the HUD background as see-through.
        self.color_key = bool(native and native.color_key)
        register_bundled_fonts(BASE_DIR / "fonts")
        # X11 window class for taskbars and .desktop matching (StartupWMClass).
        self.root = tk.Tk() if IS_WINDOWS else tk.Tk(className="Buildschmiede-Runbook")
        self.root.withdraw()
        self.tray_menu = None
        self.runbook_panel = None  # the Runbook window's content, see _fill_runbook_window
        self.settings_on_start = False  # started from the taskbar button's "Settings" task
        self.brand_image = tk.PhotoImage(master=self.root, file=str(BRAND_IMAGES / "buildschmiede-runbook.png"))
        if IS_WINDOWS:
            icon_path = str(BASE_DIR / "runbook.ico")
            self.root.iconbitmap(default=icon_path)
            self.root.iconbitmap(icon_path)
        else:
            self.root.iconphoto(True, self.brand_image)
        self.brand_sizes = {}
        self.root.report_callback_exception = self.callback_error
        self._watch_closed_windows()
        families = {family.lower(): family for family in tkfont.families(self.root)}
        self.font_families = families
        candidates = ("fontin", "constantia", "palatino linotype", "georgia", "p052", "liberation serif", "dejavu serif")
        default_family = tkfont.nametofont("TkDefaultFont", root=self.root).actual("family")
        neutral = ("segoe ui", "noto sans", "liberation sans", "dejavu sans")
        self.neutral_family = next((families[name] for name in neutral if name in families), default_family)
        self.ui_family = next((families[name] for name in candidates if name in families), default_family)
        self.title_family = families.get("fontin small caps", self.ui_family)
        self.brand_family = next((families[name] for name in ("cinzel", "trajan pro", "constantia", "georgia")
                                  if name in families), self.title_family)
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        self.companion = load_companion(COMPANION_FILE)
        self.state = server.load_state()
        self.anonymous_checks = set()
        self.checklist = self.confirmed_checklist(server.checklist_snapshot(self.state))
        self.mode = self.state["guideMode"]
        self.build_id = self.state["guideBuild"]
        self.respec_values = {}
        self.regex_state = RegexState()
        self.pob_conversion = None
        self.crafting_helper = CraftingHelperState()
        self.crafting_window = None
        self.current = None
        self.visible = False
        self.closed = False
        self.click_through = True
        self.in_endgame = False
        self.last_location = None
        self.in_quiet_hub = False
        self.in_endgame_map = False
        self.endgame_map_entry = None
        self.game_panels = GamePanelDetection(native)
        self.open_game_panels = frozenset()
        self.ignored_collapse_triggers = frozenset()
        self.auto_collapsed_for_context = False
        self.auto_hidden_for_context = False
        self.auto_campaign_boss = ""
        self.hotkeys = queue.Queue()
        self.item_copy_job = None
        # Open price windows, oldest first: Escape and B close the newest. An item check from the game hands the
        # keyboard back to the game once its window closes.
        self.price_windows = []
        self.price_from_game = False
        self.price_return = False
        self.price_settle_job = None
        self.search_focus_job = None
        self.settings = None
        self.welcome = None
        self.appearance_save = None
        self.prefs_path = directory / "poe2_hud_preferences.json"
        self.tutorial_marker = directory / "tutorial.pending"
        self.prefs = server.load_guide_data(self.prefs_path)
        self.state = self.story_state(self.state)
        if self.second_character:
            self.checklist = self.confirmed_checklist(server.checklist_snapshot(self.state))
        migrated_themes = {key: DEFAULT_THEME for key in ("theme", "beginner_theme")
                           if self.prefs.get(key) == LEGACY_RED_GREEN_THEME}
        if migrated_themes:
            self.save_preferences(red_green_aid=self.prefs.get("red_green_aid", True), **migrated_themes)
        if self.prefs.get("campaign_live_tracker", self.prefs.get("campaign_focus_mode")) is True:
            self.mode = self.state["guideMode"] = server.save_guide_mode("focus")
            self.save_preferences(campaign_live_tracker=False)
        self.experience_level = saved_experience(self.prefs)
        self.boss_clips = BossClipStore(directory, self.clip_staging)
        self.clip_job = False
        self.companion_update_busy = False
        self.startup_update_checked = False
        # (release, confirmed package or None) of a newer Runbook from the check at the start and every hour after;
        # the HUD offers it in the guide's update line.
        self.waiting_update = None
        # Build of the newest Runbook put off with "Later" (or taken): its line stays hidden until the next start.
        self.put_off_update = 0
        self.update_check_job = None
        # Newer versions of a full guide in use, taken over with "Update" in the HUD (or on the next start).
        self.waiting_guides = {}
        # The waiting version the player put off with "Later": its line stays hidden until a newer one arrives.
        self.dismissed_guides = {}
        self.guide_check_job = None
        self.item_check_warmed = False
        if self.prefs.get("card_background") == "glass":
            self.prefs["card_background"] = "translucent"
        self.prefs.pop("level_warnings", None)
        self.theme_name = self._preferred_profile_theme()
        self.theme = self._theme_for(self.theme_name)
        self.style_theme()
        self.checklist_enabled = self.prefs.get("checklist_enabled", "Checkliste" not in self.prefs.get("hidden_sections", []))
        language = self.prefs.get("language")
        self.language = language if isinstance(language, str) and language in LANGUAGES else "hybrid"
        self.timer_visible = self.prefs.get("timer") is True
        self.speedrun_details_open = False
        self.speedrun_hud = None
        self.auto_boss = self.prefs.get("auto_boss", True) is True
        self.boss_started = None
        self.boss_seconds = None
        saved_keys = self.prefs.get("hotkeys")
        saved_keys = saved_keys if isinstance(saved_keys, dict) else {}
        self.keys = {action: str(saved_keys.get(str(action), default)) for action, (_, default) in HUD_HOTKEYS.items()}
        self.hotkey_capture = None
        try:
            bindings = timer_bindings(self.keys)
        except ValueError:
            self.keys = {action: default for action, (_, default) in HUD_HOTKEYS.items()}
            bindings = timer_bindings(self.keys)
        if saved_keys and None in (self.prefs.get("item_check_key_default"), self.prefs.get("item_check_key_alt")):
            # "Item prüfen" has had a key since 1.0.1: Ctrl+D up to 1.0.2, Alt+E since. Profiles that saved their
            # keys before still hold the empty field or Ctrl+D; they get Alt+E once, unless another action
            # already uses it, and see the price check note again with the new key.
            current = self.keys[ITEM_CHECK_ACTION]
            empty = self.prefs.get("item_check_key_default") is None and not current
            old = (self.prefs.get("item_check_key_alt") is None and current
                   and hotkey_binding(current) == hotkey_binding(ITEM_CHECK_OLD_DEFAULT))
            changes = {}
            if empty or old:
                proposal = self.keys | {ITEM_CHECK_ACTION: HUD_HOTKEYS[ITEM_CHECK_ACTION][1]}
                try:
                    bindings = timer_bindings(proposal)
                except ValueError:
                    pass
                else:
                    self.keys = proposal
                    if old and self.prefs.get("item_check_intro_seen") is True:
                        changes["item_check_intro_seen"] = False
            self.save_preferences(hotkeys={str(action): key for action, key in self.keys.items()},
                                  item_check_key_default=True, item_check_key_alt=True, **changes)
        self.website = WebsiteContent(directory)
        self.market = MarketStore(directory)
        self.build_import_store = BuildImportStore(directory)
        self.build_import_interface = None
        self._lexicon_snapshot = (None, None)
        self.term_tips = TermTooltips(self)
        self.package_stamps = {}
        self.package_plans = bundled_plans(stamps=self.package_stamps)
        # Official guides: the website's last downloaded copy replaces the package's, a withdrawn one is gone.
        self.bundled_plans = (self.website.official_plans(self.package_plans) if self.website_enabled
                              else dict(self.package_plans))
        for key, plan in self.bundled_plans.items():
            self._register_editor_build(key, plan)
        if self.website_enabled:
            # Website builds from the last valid download; new downloads apply on the next start.
            added = merge_builds(self.companion, self.website.get("builds"))
            if added:
                server.register_builds(added)
        for key in self.build_import_store.plans:
            self.update_imported_build(key)
        self.state.update(server.guide_preferences())
        self.build_id = self.state["guideBuild"]
        self.current = GuideWindow(self)
        self.current.update(self.state)
        self._follow_location()
        if self.native:
            self.native.configure_hotkeys(self._active_bindings(bindings))
            self.native.start_hotkeys(self.hotkeys)
        self.hotkey_job = self.root.after(35, self.poll_hotkeys)
        self.update_job = self.root.after(500, self.update)
        self.panel_job = self.root.after(PANEL_POLL_MS, self.poll_game_panels)
        self.stream_job = self.root.after(hud_stream.IDLE_MS, self._stream_hud)

    @property
    def website_enabled(self):
        return self.prefs.get("website_content", True) is True

    @property
    def hud_icon_labels(self):
        return self.prefs.get("hud_icon_labels") is True

    @property
    def favorites_enabled(self):
        return self.prefs.get("favorites_enabled") is True

    @property
    def vertical_hud_active(self):
        return self.hud_layout == "top_bar" and not self.second_monitor_mode

    @property
    def campaign_context_tips_enabled(self):
        overrides = self.prefs.get("campaign_context_tips")
        enabled = overrides.get(self.experience_level) if isinstance(overrides, dict) else None
        return enabled if isinstance(enabled, bool) else self.experience_level in {"first_steps", "campaign"}

    def set_campaign_context_tips_enabled(self, enabled):
        overrides = self.prefs.get("campaign_context_tips")
        overrides = overrides.copy() if isinstance(overrides, dict) else {}
        overrides[self.experience_level] = bool(enabled)
        self.save_preferences(campaign_context_tips=overrides)
        self.current.refresh_guide()

    def search_bar_visible(self, section):
        if section == "lookup":
            return True
        if self.experience_level == "first_steps":
            return not self.vertical_hud_active
        if self.vertical_hud_active:
            shown = self.prefs.get("shown_vertical_search_bars", ())
            return isinstance(shown, (list, tuple)) and section in shown
        hidden = self.prefs.get("hidden_search_bars", ())
        return not isinstance(hidden, (list, tuple)) or section not in hidden

    def set_search_bar_visible(self, section, visible):
        if (self.experience_level == "first_steps" or section not in SEARCH_BAR_SECTIONS
                or section == "lookup" or self.search_bar_visible(section) == visible):
            return
        default = not self.vertical_hud_active
        preference = "hidden_search_bars" if default else "shown_vertical_search_bars"
        overrides = [key for key in SEARCH_BAR_SECTIONS if key not in (section, "lookup")
                     and self.search_bar_visible(key) != default]
        if visible != default:
            overrides.append(section)
        self.save_preferences(**{preference: sorted(overrides)})
        if self.settings_open():
            variable = self.settings.search_bar_visibility.get(section)
            if variable is not None:
                variable.set(visible)
        if self.current.search_bar_section == section:
            self.current.refresh_guide()

    @property
    def hud_layout(self):
        return "top_bar" if self.prefs.get("hud_layout") == "top_bar" else "standard"

    @property
    def top_bar_edge(self):
        return "bottom" if self.prefs.get("top_bar_edge") == "bottom" else "top"

    @property
    def vertical_page_height(self):
        return "expanded" if self.prefs.get("vertical_page_height") == "expanded" else "compact"

    @property
    def second_monitor_mode(self):
        return self.prefs.get("second_monitor_mode") is True

    @property
    def click_through(self):
        return self._click_through and not self.second_monitor_mode

    @click_through.setter
    def click_through(self, enabled):
        if enabled:
            self.hud_unlocked_at = None
        elif getattr(self, "_click_through", True):
            self.hud_unlocked_at = time.monotonic()
        self._click_through = enabled

    def set_second_monitor_mode(self, enabled):
        if enabled == self.second_monitor_mode:
            return
        self.save_preferences(second_monitor_mode=enabled)
        guide = self.current
        guide.switch_window_mode(enabled)
        guide.sync_lock_reminder()
        guide.layout.save()
        self._sync_game_panels()
        self._sync_taskbar_window()
        if self.speedrun_hud is not None and self.speedrun_hud.visible:
            self.speedrun_hud._sync_click_mode()
        if self.settings_open():
            self.settings.sync_hud_layout()
            self.settings.attributes("-topmost", not enabled)
            if not enabled:
                self.settings.lift()
        if enabled and guide.window.winfo_viewable():
            # The newly decorated desktop window may overlap Options. Raise
            # it after restoring the native styles and the Options stacking.
            guide.window.lift()
            guide.window.focus_force()

    @property
    def price_check_only(self):
        """Only "Item prüfen" shows by itself, as in Exiled Exchange: the HUD waits for its key or the tray."""
        return self.prefs.get("price_check_only") is True

    def set_price_check_only(self, enabled):
        enabled = bool(enabled)
        if enabled == self.price_check_only:
            return
        self.save_preferences(price_check_only=enabled)
        if enabled and self.visible:
            self.visible = False
            self._sync_game_panels()
            self._sync_hud_visibility()
        elif not enabled and not self.visible and self.welcome is None:
            self.toggle_visibility()

    def set_hud_layout(self, layout):
        if layout not in HUD_LAYOUTS or layout == self.hud_layout:
            return
        self.save_preferences(hud_layout=layout)
        guide = self.current
        guide.objective_details = False
        if layout == "top_bar":
            self._close_auto_boss()
        guide.refresh_guide()
        if self.settings_open():
            self.settings.sync_hud_layout()

    def set_top_bar_edge(self, edge):
        if edge not in TOP_BAR_EDGES or edge == self.top_bar_edge:
            return
        self.save_preferences(top_bar_edge=edge)
        guide = self.current
        guide.refresh_guide()
        guide.layout.save()
        if self.settings_open():
            self.settings.sync_hud_layout()

    def set_vertical_page_height(self, height):
        if height not in VERTICAL_PAGE_HEIGHTS or height == self.vertical_page_height:
            return
        self.save_preferences(vertical_page_height=height)
        self.current.set_reader_expanded(height == "expanded")
        if self.settings_open():
            self.settings.sync_hud_layout()

    def allows(self, feature):
        return experience_allows(self.experience_level, feature)

    def _active_bindings(self, bindings):
        # Controller buttons only where the backend reads a controller (Windows); elsewhere they stay saved, unused.
        pads = bool(getattr(self.native, "controller_hotkeys", False))
        return {key: value for key, value in bindings.items()
                if self._allows_hotkey(key) and (pads or not is_pad_binding(value))}

    def _allows_hotkey(self, action):
        """Every hotkey works at every experience level; only /hideout needs a way to type into the game chat."""
        if action == HIDEOUT_ACTION:
            return bool(getattr(self.native, "game_chat_hotkey", False))
        return True

    def apply_experience(self, level):
        previous_staging = self.clip_staging
        appearance_changes = (self.experience_level == "first_steps") != (level == "first_steps")
        self.experience_level = level
        self._sync_profile_theme(refresh=appearance_changes)
        if self.clip_staging != previous_staging:
            self.boss_clips = BossClipStore(self.directory, self.clip_staging)
        if not self.allows("campaign_tools"):
            self.auto_campaign_boss = ""
            self.term_tips.hide()
        self.current.refresh_experience()
        self._refresh_speedrun_hud()
        if self.native:
            self.native.configure_hotkeys(self._active_bindings(timer_bindings(self.keys)))

    @property
    def clip_staging(self):
        return self.allows("experimental") and self.prefs.get("boss_clips_staging") is True

    def set_experience(self, level):
        if level not in EXPERIENCE_LEVELS or level == self.experience_level:
            return
        try:
            self.save_preferences(experience_level=level)
        except (OSError, ValueError):
            logging.exception("Funktionsumfang konnte nicht gespeichert werden.")
            self.current.flash("Could not save the experience setting." if self.language == "en"
                               else "Der Funktionsumfang konnte nicht gespeichert werden.")
            return
        settings_open = self.settings_open()
        if settings_open:
            self.settings.destroy()
        self.apply_experience(level)
        self.sync_state()
        if settings_open:
            self.open_settings()

    def run_clip_job(self, action, complete):
        if self.clip_job:
            return False
        self.clip_job = True
        result = queue.Queue(maxsize=1)

        def work():
            try:
                result.put((True, action()))
            except Exception as error:
                logging.exception("Boss-Clips konnten nicht geladen werden.")
                result.put((False, str(error)))

        def poll():
            try:
                ok, value = result.get_nowait()
            except queue.Empty:
                self.root.after(100, poll)
                return
            self.clip_job = False
            if self.current:
                self.current.refresh_guide()
            complete(ok, value)

        Thread(target=work, name="boss-clips", daemon=True).start()
        self.root.after(100, poll)
        return True

    def _run_companion_update(self, action, complete):
        self.companion_update_busy = True
        result = queue.Queue(maxsize=1)

        def work():
            try:
                result.put((True, action()))
            except Exception as error:
                logging.warning("Runbook-Update: %s", error)
                result.put((False, None))

        def poll():
            try:
                succeeded, value = result.get_nowait()
            except queue.Empty:
                self.root.after(100, poll)
                return
            self.companion_update_busy = False
            complete(succeeded, value)

        Thread(target=work, name="companion-update", daemon=True).start()
        self.root.after(100, poll)

    def check_companion_update(self, *, manual=False):
        """Ask the release feed for a newer Runbook. Asked for in the menu, the answer comes as a question; the
        automatic check at the start and every hour after keeps a newer Runbook for the HUD's update line."""
        english = self.language == "en"
        title = "Runbook update" if english else "Runbook-Update"
        if self.companion_update_busy:
            if manual:
                self.inform(title, "An update operation is already running." if english else
                            "Die Updateprüfung oder der Download läuft bereits.",
                            parent=self._companion_dialog_parent())
            return
        waiting = self.waiting_update

        def check():
            if IS_WINDOWS and INSTALLED_BUILD:
                from plattform.companion_update_windows import cleanup_finished_updaters

                cleanup_finished_updaters()
            release = check_for_update(BUILD)
            if release and waiting and waiting[0] == release:
                return waiting  # the release on offer, already confirmed (or not) an hour ago
            if release and release.signed and IS_WINDOWS and INSTALLED_BUILD:
                try:
                    from plattform.companion_update_windows import can_install_update, get_update_signer

                    if can_install_update() and (pin := get_update_signer()):
                        return release, verified_setup(release, pin, BUILD)
                except Exception as error:
                    logging.warning("Runbook-Update: Signiertes Setup konnte nicht geprüft werden: %s", error)
            if release and PACKAGE_CHANNEL == "appimage":
                try:
                    from plattform.companion_update_appimage import verified_update

                    return release, verified_update(release)
                except Exception as error:
                    logging.warning("Runbook-Update: AppImage konnte nicht bei GitHub bestätigt werden: %s", error)
            return release, None

        def complete(succeeded, value):
            if not succeeded or value is None:
                if manual:
                    self._offer_companion_download(title, None)
                return
            release, setup = value
            if not release:
                self.waiting_update = None
                if manual:
                    self.inform(title, "No newer release is available." if english else
                                "Kein neuer freigegebener Build verfügbar.", parent=self._companion_dialog_parent())
                return
            if not manual:
                self.waiting_update = value
                return
            if setup is None:
                self._offer_companion_download(title, release)
            elif self.ask(
                title, f"Download and install Runbook {release.version}? Runbook will restart." if english else
                f"Runbook {release.version} herunterladen und installieren? Das Runbook startet danach neu.",
                parent=self._companion_dialog_parent(), accept="Install" if english else "Installieren",
                cancel="Later" if english else "Später",
            ):
                self._install_companion_update(title, release, setup)

        self._run_companion_update(check, complete)

    def _companion_update_parent(self):
        if self.settings_open() and self.settings.winfo_viewable():
            return self.settings
        # Asked in the Runbook window: the answer over it. Beside the HUD it would share the Runbook window's place,
        # and KWin keeps the active window in front of a new one that is not its own. Minimised in the taskbar
        # (Windows), the Runbook window would hide a prompt that belongs to it.
        if self.runbook_panel is not None and self.root.state() == "normal" and self.root.winfo_viewable():
            return self.root
        if self.current.window.winfo_viewable():
            return self.current.window
        return self.root

    def _companion_dialog_parent(self):
        """Window of the next update prompt: Options while they are open, the Runbook window while it shows,
        else the HUD."""
        return self._companion_update_parent()

    def _check_companion_update_hourly(self):
        """Hourly: ask the release feed again while the Runbook runs."""
        self.update_check_job = None
        if self.closed:
            return
        self.check_companion_update()
        self.update_check_job = self.root.after(UPDATE_CHECK_SECONDS * 1000, self._check_companion_update_hourly)

    def waiting_runbook_update(self):
        """(build, (label, action)) of the newer Runbook for the HUD's update line, None while there is none, it was
        put off or an update runs. action: "install" for a confirmed package, "package" for a system package,
        else "download"."""
        if not self.waiting_update or self.companion_update_busy:
            return None
        release, setup = self.waiting_update
        if release.build <= self.put_off_update:
            return None
        action = "install" if setup is not None else "package" if PACKAGE_CHANNEL == "aur" else "download"
        return release.build, (release_label(release.version), action)

    def take_runbook_update(self):
        """The update line's button: install a confirmed package (the Runbook restarts), else open its download
        or, for a system package, name the package manager. The line leaves for this release either way."""
        if not self.waiting_update or self.companion_update_busy:
            return
        release, setup = self.waiting_update
        self.put_off_update = release.build
        title = "Runbook update" if self.language == "en" else "Runbook-Update"
        if setup is None:
            self._offer_companion_download(title, release, confirmed=True)
        else:
            self._install_companion_update(title, release, setup)

    def put_off_runbook_update(self):
        """Hide the line for this release until the next start; a newer release brings it back sooner."""
        if self.waiting_update:
            self.put_off_update = self.waiting_update[0].build

    # Prompts --------------------------------------------------------------------------------------------------
    # Questions, notes and one-line forms in the look of the Blueprint planner's prompts.

    def prompt_looks(self, window):
        """Rounded buttons and fields in the theme's colours, shared with the Blueprint planner."""
        from poe2_build_import_interface_controls import PlanLooks
        from poe2_build_import_interface_workspace import plan_palette

        scale = max(1.0, window.winfo_fpixels("1i") / 96)
        return PlanLooks.of(window, plan_palette(self.theme), self.theme_font(), scale,
                            heading_family=self.theme_font(heading=True), native=self.native)

    def show_prompt(self, title, message="", *, parent=None, accept=None, cancel=None, tone="primary", fields=(),
                    safe_default=False, wait=True, width=440, extra=None):
        """A prompt over its window, or beside the HUD. Returns it; its result is True or the field values once
        accepted, None otherwise. safe_default: Return cancels, for questions whose safe answer is no."""
        from poe2_build_import_interface_controls import PlanPrompt

        window = (parent or self._companion_update_parent()).winfo_toplevel()
        prompt = PlanPrompt(window, self.prompt_looks(window), title, message, fields=fields, accept=accept or "OK",
                            cancel=cancel, tone=tone, width=width, wait=False, extra=extra,
                            default="cancel" if safe_default else "accept")
        self.place_prompt(prompt, window)
        if wait:
            prompt.wait_window(prompt)
        return prompt

    def place_prompt(self, prompt, window, *, at=None):
        """Keep a prompt on the screen of its window, always in front of the game and every other window. Over
        the HUD it moves beside it, where the HUD's always-on-top picture cannot cover it; at places it there
        instead."""
        if not window.winfo_viewable():
            # A transient window shares the state of its master: the prompt of a hidden window shows alone.
            prompt.wm_transient("")
            prompt.deiconify()
        prompt.attributes("-topmost", True)
        prompt.update_idletasks()
        match = re.match(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", prompt.wm_geometry())
        width, _height, x, y = ((int(value) for value in match.groups()) if match else
                                (prompt.winfo_reqwidth(), 0, prompt.winfo_rootx(), prompt.winfo_rooty()))
        width, height = max(width, prompt.winfo_reqwidth()), prompt.winfo_reqheight()
        x, y = at or frame_origin(prompt) or (x, y)
        rect = (window.winfo_rootx(), window.winfo_rooty(), window.winfo_rootx() + window.winfo_width(),
                window.winfo_rooty() + window.winfo_height())
        area = None
        if self.native:
            try:
                area = self.native.work_area(rect=rect)
            except (OSError, ValueError, AttributeError):
                area = None
        area = area or (0, 0, prompt.winfo_screenwidth(), prompt.winfo_screenheight())
        # The position names the outer frame; its border and title bar count towards the room it needs.
        # KWin under Wayland draws its frame around the window without Tk seeing it.
        frame_left, frame_top = frame_offset(prompt)
        border = max(0, prompt.winfo_rootx() - prompt.winfo_x(), frame_left)
        outer = (width + 2 * border, height + max(0, prompt.winfo_rooty() - prompt.winfo_y(), frame_top) + border)
        hud = self.current.window
        if at is None and window is hud and hud.winfo_viewable():
            x, y = dialog_beside(area, rect, outer, (x, y))
        centred = at is None and not window.winfo_viewable()
        if centred:
            # Without a visible window, such as the startup questions before the HUD shows: centred on the screen.
            x = area[0] + max(0, (area[2] - area[0] - outer[0]) // 2)
            y = area[1] + max(0, (area[3] - area[1] - outer[1]) // 2)
        x = max(area[0], min(x, area[2] - outer[0]))
        y = max(area[1], min(y, area[3] - outer[1]))
        place_window(prompt, x, y, width, height)
        if centred:
            # KWin places a window it has just mapped itself and drops a move made in the same moment.
            prompt.after(150, lambda: prompt.winfo_exists() and place_window(prompt, x, y))

    def ask(self, title, message, *, parent=None, accept=None, cancel=None, danger=False, warning=False,
            safe_default=False):
        """A question with an answer and a way out; True once accepted. Danger: red answer, warning: amber,
        both cancel on Return."""
        english = self.language == "en"
        tone = "danger" if danger else "warning" if warning else "primary"
        return self.show_prompt(title, message, parent=parent, accept=accept or ("Yes" if english else "Ja"),
                                cancel=cancel or ("Cancel" if english else "Abbrechen"), tone=tone,
                                safe_default=safe_default or danger or warning).result is True

    def inform(self, title, message, *, parent=None):
        """A note or an error with one OK button."""
        self.show_prompt(title, message, parent=parent, accept="OK")

    def prompt_text(self, title, label="", initial="", *, parent=None, accept=None, validate=None, width=440):
        """One line of text; None after cancelling. validate(text) keeps the prompt open while it is False."""
        english = self.language == "en"
        prompt = self.show_prompt(title, parent=parent, fields=((label, initial),), width=width,
                                  accept=accept or "OK", cancel="Cancel" if english else "Abbrechen", wait=False)
        if validate is not None:
            entry = prompt.entries[0]

            def valid():
                if validate(entry.get().strip()):
                    return True
                entry.focus_set()
                entry.select_range(0, "end")
                return False

            prompt.validate = valid
        prompt.wait_window(prompt)
        return prompt.result[0] if prompt.result else None

    def _offer_companion_download(self, title, release, *, install_failed=False, confirmed=False):
        """Point to the download of a release that cannot install itself. confirmed: asked for with the HUD's
        update line, so the download opens without another question."""
        english = self.language == "en"
        if release and PACKAGE_CHANNEL == "aur":
            # The package manager owns the files of a system install; a download would not replace them.
            self.inform(title, f"Runbook {release.version} is available. Update the package with your "
                        "AUR helper, for example yay -Syu." if english else
                        f"Runbook {release.version} ist verfügbar. Aktualisiere das Paket mit deinem "
                        "AUR-Helfer, zum Beispiel yay -Syu.", parent=self._companion_dialog_parent())
            return
        accept = "Open download page" if english else "Downloadseite öffnen"
        if install_failed:
            question = ("The installation could not be prepared. Open the download page?" if english else
                        "Die Installation konnte nicht vorbereitet werden. Downloadseite öffnen?")
        elif release and PACKAGE_CHANNEL == "appimage":
            accept = "Download" if english else "Herunterladen"
            # Without a GitHub confirmation or a writable folder the user replaces the file manually.
            question = (f"Runbook {release.version} is available. Download the new AppImage? "
                        "You can delete the old file afterwards." if english else
                        f"Runbook {release.version} ist verfügbar. Neue AppImage herunterladen? "
                        "Die alte Datei kannst du danach löschen.")
        elif release:
            accept = "Open download" if english else "Download öffnen"
            question = (f"Runbook {release.version} is available. Open the download?" if english else
                        f"Runbook {release.version} ist verfügbar. Download öffnen?")
        else:
            question = ("The update check is unavailable. Open the download page?" if english else
                        "Die Updateprüfung ist gerade nicht verfügbar. Downloadseite öffnen?")
        if not (confirmed and release and not install_failed) and not self.ask(
                title, question, parent=self._companion_dialog_parent(), accept=accept,
                cancel="Later" if english else "Später"):
            return
        if IS_WINDOWS:
            platform = "windows-setup" if INSTALLED_BUILD else "windows-portable"
        else:
            platform = "linux-appimage" if PACKAGE_CHANNEL == "appimage" else "linux"
        package = (release.packages.get(platform) if release and not install_failed
                   and platform != "windows-setup" else None)
        webbrowser.open(package.url if package else
                        f"{BRAND_URL}companion-hilfe/?sprache={self.language}#companion-download")

    def _install_companion_update(self, title, release, setup):
        if not IS_WINDOWS:
            self._install_appimage_update(title, release, setup)
            return
        from plattform.companion_update_windows import (
            approve_update_install, cancel_update_install, prepare_update_installer, start_update_installer,
        )

        english = self.language == "en"
        language = self.language
        self.current.flash("Downloading the update …" if english else "Update wird heruntergeladen …")

        def download():
            path = stage_setup(setup, self.directory / "update-downloads")
            try:
                if not prepare_update_installer(path, setup.size, setup.sha256):
                    raise UpdateError("Setup signature is not trusted")
                return start_update_installer(path, setup.size, setup.sha256,
                                              payload=release.signed.payload, signature=release.signed.signature,
                                              language=language)
            except Exception:
                path.unlink(missing_ok=True)
                raise

        def complete(succeeded, helper):
            if not succeeded:
                self._offer_companion_download(title, release, install_failed=True)
                return
            committed = False
            try:
                self.close()
                if self.closed:
                    approve_update_install(helper)
                    committed = True
            except (OSError, ValueError) as error:
                logging.warning("Runbook-Setup konnte nicht gestartet werden: %s", error)
                if not self.closed:
                    self._offer_companion_download(title, release, install_failed=True)
            finally:
                if not committed:
                    cancel_update_install(helper)

        self._run_companion_update(download, complete)

    def _install_appimage_update(self, title, release, update):
        from plattform.companion_update_appimage import install_update, restart_after_exit

        english = self.language == "en"
        self.current.flash("Downloading the update …" if english else "Update wird heruntergeladen …")

        def complete(succeeded, path):
            if not succeeded:
                self._offer_companion_download(title, release, install_failed=True)
                return
            self.close()
            if not self.closed:
                self.inform(title, f"Runbook {release.version} is installed and starts next time." if english
                            else f"Runbook {release.version} ist installiert und startet beim nächsten Mal.",
                            parent=self._companion_dialog_parent())
                return
            try:
                restart_after_exit(path, os.getpid())
            except OSError as error:
                logging.warning("Neue AppImage konnte nicht gestartet werden: %s", error)

        self._run_companion_update(lambda: install_update(update, BUILD_LABEL), complete)

    def _sync_appimage_menu_entry(self):
        """Keep the menu entry on the current AppImage file and offer it once."""
        if PACKAGE_CHANNEL != "appimage":
            return
        from plattform import companion_update_appimage as appimage

        path = appimage.running_appimage()
        choice = self.prefs.get("appimage_menu_entry")
        if path is None or choice is False:
            return
        try:
            if appimage.has_desktop_entry():
                appimage.refresh_desktop_entry(path)
                return
            if choice is True:
                appimage.write_desktop_entry(path)
                return
            if appimage.integrated_elsewhere(path):
                return
            english = self.language == "en"
            add = self.ask(
                "Application menu" if english else "Anwendungsmenü",
                "Add Runbook to your application menu? You can change this later under Options → General."
                if english else
                "Runbook ins Anwendungsmenü aufnehmen? Du kannst das später unter Optionen → Allgemein ändern.",
                parent=self._companion_dialog_parent(), accept="Add" if english else "Aufnehmen",
                cancel="Not now" if english else "Nicht jetzt")
            self.save_preferences(appimage_menu_entry=add)
            if add:
                appimage.write_desktop_entry(path)
        except (OSError, ValueError) as error:
            logging.warning("Menüeintrag der AppImage konnte nicht angelegt werden: %s", error)

    def set_appimage_menu_entry(self, enabled):
        from plattform import companion_update_appimage as appimage

        self.save_preferences(appimage_menu_entry=enabled)
        try:
            if enabled and (path := appimage.running_appimage()):
                appimage.write_desktop_entry(path)
            elif not enabled:
                appimage.remove_desktop_entry()
        except (OSError, ValueError) as error:
            logging.warning("Menüeintrag der AppImage konnte nicht geändert werden: %s", error)

    def website_lexicon(self):
        live = self.website.get("lexicon") if self.website_enabled else None
        source, index = self._lexicon_snapshot
        if live is not source or index is None:
            index = merge_published_lexicon(live)
            self._lexicon_snapshot = (live, index)
        return index

    def set_website_enabled(self, enabled):
        self.save_preferences(website_content=enabled)
        if enabled:
            self.website.refresh_in_background()
        else:
            self.term_tips.hide()

    @property
    def can_mirror_background(self):
        """Linux backend: the HUD can be shown see-through through an ARGB mirror window."""
        return bool(self.native and getattr(self.native, "transparent_background", False))

    @property
    def mirrored_background(self):
        # POE2_SHAPE=0 is the emergency switch if the see-through HUD misbehaves on a desktop.
        return (self.can_mirror_background and self.prefs.get("linux_transparent", True) is True
                and os.environ.get("POE2_SHAPE", "1") != "0")

    def translucent_key(self, color, opacity):
        """Key colour (#02xxxx, never 0xFF) the Linux mirror turns into `color` at `opacity`."""
        keys = self.__dict__.setdefault("_translucent_keys", {})
        entry = (color.lower(), round(opacity * 255))
        if entry not in keys:
            index = len(keys) + 1
            keys[entry] = f"#02{index // 250 + 1:02x}{index % 250 + 1:02x}"
        return keys[entry]

    def translucent_colors(self):
        """{(r, g, b) key: ((r, g, b) colour, alpha)} for BackgroundMirror."""
        rgb = lambda value: tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
        return {rgb(key): (rgb(color), alpha)
                for (color, alpha), key in self.__dict__.get("_translucent_keys", {}).items()}

    def set_mirrored_background(self, enabled):
        self.save_preferences(linux_transparent=enabled)
        self.current.flash("Wirkt nach dem Neustart" if self.language != "en" else "Applies after restart")

    @property
    def tooltips_enabled(self):
        return self.prefs.get("term_tooltips", True) is True

    def set_tooltips_enabled(self, enabled):
        self.save_preferences(term_tooltips=enabled)
        self.current.endgame.set_term_tooltips(enabled)
        if not enabled:
            self.term_tips.hide()
        if self.current.guide_section == "lookup" and self.current.lookup_entry:
            self.current.refresh_guide()

    def website_status(self):
        en = self.language == "en"
        names = {"lexicon": ("Lexikon", "Glossary"), "builds": ("Builds", "Builds")}
        states = {"current": ("aktuell", "current"), "cached": ("letzter Stand", "last download"),
                  "bundled": ("mitgelieferte Daten", "bundled data")}
        lines = []
        for key, label in names.items():
            state, revision = self.website.status.get(key, ("bundled", ""))
            text = f"{label[en]}: {states[state][en]}"
            digest = revision.removeprefix("sha256:")[:12] if revision.startswith("sha256:") else revision
            lines.append(text + (f" · {digest}" if digest else ""))
        return "\n".join(lines)

    def brand_mark(self, pixels):
        mark = build_icon(self.root, "topics/runbook-brand.png", pixels)
        if mark is not None:
            return mark
        factor = max(1, round(self.brand_image.width() / pixels))
        if factor not in self.brand_sizes:
            self.brand_sizes[factor] = self.brand_image.subsample(factor)
        return self.brand_sizes[factor]

    def _open_taskbar_window(self):
        """The Runbook window: the root window with the taskbar button on Windows, also behind the HUD's brand
        icon. It shows, sets up or quits the Runbook when the HUD is out of reach or confusing."""
        self._fill_runbook_window()
        self._sync_taskbar_window()

    def _fill_runbook_window(self):
        root = self.root
        if self.runbook_panel is None:
            root.title(f"{APP_NAME} {BUILD_LABEL}")
            root.resizable(False, False)
            root.protocol("WM_DELETE_WINDOW", self.hide_runbook_window)
            # A click on the taskbar button restores it, too: in front of the game like the HUD.
            root.bind("<Map>", self._runbook_window_mapped, add="+")
        else:
            self.runbook_panel.destroy()  # the root's other children are the HUD's windows
        from poe2_build_import_interface_controls import Pill

        looks = self.prompt_looks(root)
        colors, px = looks.palette, looks.px
        english = self.language == "en"
        root.configure(bg=colors.shell)
        panel = self.runbook_panel = tk.Frame(root, bg=colors.shell)
        panel.pack(fill="both", expand=True, padx=px(22), pady=(px(20), px(16)))
        head = tk.Frame(panel, bg=colors.shell)
        head.pack(fill="x")
        root.brand_wordmark = self.brand_mark(px(56))
        tk.Label(head, image=root.brand_wordmark, bg=colors.shell, bd=0).pack(side="left")
        names = tk.Frame(head, bg=colors.shell)
        names.pack(side="left", padx=(px(12), 0))
        tk.Label(names, text=APP_NAME, bg=colors.shell, fg=colors.accent, bd=0,
                 font=(looks.heading_family, 18, "bold")).pack(anchor="w")
        tk.Label(names, text=f"{BUILD_LABEL} · {'running' if english else 'läuft'}", bg=colors.shell,
                 fg=colors.muted, bd=0, font=(looks.family, 11)).pack(anchor="w")
        actions = tk.Frame(panel, bg=colors.shell)
        actions.pack(fill="x", pady=(px(20), 0))
        # Wide enough for the whole title "Buildschmiede Runbook v.…" in the title bar, and easy to hit.
        tk.Frame(actions, bg=colors.shell, width=px(420), height=0).pack()
        root.action_icons = []
        for german, english_text, icon, tone, action in self._runbook_actions():
            if tone == "danger":
                tk.Frame(actions, bg=looks.edge_soft(colors.shell), height=1).pack(fill="x", pady=(px(6), px(12)))
            image = hud_icon(root, icon, px(22), colors.tones[tone][2])
            root.action_icons.append(image)
            pill = Pill(actions, english_text if english else german,
                        lambda action=action: self._run_runbook_action(action), looks=looks, tone=tone, size=13,
                        image=image, padx=14, pady=10, ground=colors.shell)
            base = pill.button.cget("style")
            # Icons in one column: the row's label starts at the left like a menu entry.
            looks.style.configure(f"Row.{base}", anchor="w", space=px(12))
            pill.button.configure(style=f"Row.{base}")
            pill.pack(fill="x", pady=(0, px(8)))
        site = tk.Label(panel, text="buildschmiede.de ↗", bg=colors.shell, fg=colors.muted, bd=0, cursor="hand2",
                        font=(looks.family, 10))
        site.pack(anchor="w", pady=(px(8), 0))
        site.bind("<Button-1>", lambda _: webbrowser.open(BRAND_URL))
        site.bind("<Enter>", lambda _: site.configure(fg=colors.accent))
        site.bind("<Leave>", lambda _: site.configure(fg=colors.muted))
        root.update_idletasks()
        self._fit_runbook_window()
        if root.winfo_ismapped():
            looks.dress(root, caption=colors.bar)

    def _fit_runbook_window(self):
        """At least as large as its content, where it stands. Its size is fixed once it has been placed, and Windows
        restores a window that was minimised before it ever showed at Tk's empty 200 × 200: a click on the
        taskbar button brought back a window too small to read. A new language or font needs more room, too."""
        root = self.root
        if self.runbook_panel is None or not root.winfo_exists():
            return
        root.update_idletasks()
        width, height = root.winfo_reqwidth(), root.winfo_reqheight()
        if not root.winfo_ismapped():
            root.geometry(f"{width}x{height}")
            return
        if root.winfo_width() >= width and root.winfo_height() >= height:
            return
        # Under KWin even a size alone moves a framed window down by its title bar: the frame's place goes along.
        place_window(root, *window_origin(root), max(width, root.winfo_width()), max(height, root.winfo_height()))

    def _runbook_actions(self):
        """The Runbook window's and the tray menu's actions; quit stands apart, in red."""
        return (
            ("Runbook anzeigen", "Show Runbook", "eye", "primary", self.recover),
            ("Optionen", "Settings", "settings", "plain", self.open_settings),
            ("Willkommen", "Welcome", "learn", "plain", self.open_welcome),
            ("Nach Updates suchen", "Check for updates", "refresh", "plain",
             lambda: self.check_companion_update(manual=True)),
            ("Runbook beenden", "Quit Runbook", "power", "danger", self.close),
        )

    def _run_runbook_action(self, action):
        # Show, settings and welcome lead elsewhere; the window steps aside. Updates answer over it.
        if action in (self.recover, self.open_settings, self.open_welcome):
            self.hide_runbook_window()
        action()

    def _runbook_window_mapped(self, event):
        if event.widget is self.root:
            self.root.attributes("-topmost", True)
            self.root.lift()
            # Restored by the taskbar button without show_runbook_window: its size once the restore has settled.
            self.root.after_idle(self._fit_runbook_window)

    def show_runbook_window(self):
        """The Runbook window in front, beside the HUD."""
        root = self.root
        if self.runbook_panel is None:
            self._fill_runbook_window()
        root.deiconify()
        hud = self.current.window
        # Above the game like the HUD; place_prompt keeps it clear of the HUD's always-on-top picture.
        self.place_prompt(root, hud)
        root.lift()
        try:
            root.focus_force()
        except tk.TclError:
            pass
        looks = self.prompt_looks(root)
        self.runbook_panel.after_idle(lambda: looks.dress(root, caption=looks.palette.bar))

    def hide_runbook_window(self):
        # Windows keeps it in the taskbar; elsewhere and in second-screen mode the HUD has its own button.
        if IS_WINDOWS and not self.second_monitor_mode:
            self.root.iconify()
        else:
            self.root.withdraw()

    def _set_jump_list(self):
        """Tasks in the taskbar button's right-click menu (Windows). Settings and quit reach the running Runbook
        through a second start, see main()."""
        setter = getattr(self.native, "set_jump_list", None)
        if not IS_WINDOWS or setter is None:
            return
        english = self.language == "en"
        program, arguments = runbook_command()
        tasks = (
            ("Show Runbook" if english else "Runbook anzeigen", program, arguments),
            ("Settings" if english else "Optionen", program, f"{arguments} --runbook settings".strip()),
            None,
            ("Quit Runbook" if english else "Runbook beenden", program, f"{arguments} --runbook quit".strip()),
        )
        try:
            setter(tasks, icon=str(BASE_DIR / "runbook.ico"))
        except OSError:
            logging.warning("Sprungliste der Taskleiste konnte nicht gesetzt werden.", exc_info=True)

    def _restyle_runbook_window(self):
        if self.runbook_panel is not None:
            self._fill_runbook_window()

    def _open_tray_menu(self, x, y):
        """The tray icon's menu: the Runbook window's actions in a small popup of the interface's colours.

        A Tk menu on X11 has no item padding and draws its hover as a raised bevel. A click outside, Escape or
        leaving the popup for another window closes it.
        """
        self._close_tray_menu()
        looks = self.prompt_looks(self.root)
        colors, px = looks.palette, looks.px
        surface = colors.card
        popup = self.tray_menu = tk.Toplevel(self.root, bg=looks.edge_soft(surface))
        popup.withdraw()
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        items = tk.Frame(popup, bg=surface, pady=px(5))
        items.pack(padx=1, pady=1)
        font = (looks.family, 12)
        popup.icons = []
        # As wide as the shell's own menus at least; the rows are easy to hit.
        tk.Frame(items, bg=surface, width=px(260), height=0).pack()
        english = self.language == "en"
        for german, english_text, icon, tone, action in self._runbook_actions():
            ink = DANGER if tone == "danger" else colors.text
            if tone == "danger":
                tk.Frame(items, bg=looks.edge_soft(surface), height=1).pack(fill="x", padx=px(12), pady=px(5))
            image = hud_icon(popup, icon, px(20), colors.accent if tone == "primary" else ink)
            popup.icons.append(image)
            tk.Button(items, text=english_text if english else german, image=image, compound="left", anchor="w",
                      font=font, command=lambda action=action: self._run_tray_action(action), cursor="hand2",
                      bd=0, relief="flat", overrelief="flat", highlightthickness=0, padx=px(16), pady=px(9),
                      bg=surface, fg=ink, activebackground=colors.tones["plain"][3],
                      activeforeground=colors.accent if tone != "danger" else ink).pack(fill="x")
        for button in items.winfo_children():
            if isinstance(button, tk.Button):
                # A blank between icon and text.
                button.configure(text=f"  {button.cget('text')}")
        popup.update_idletasks()
        width, height = popup.winfo_reqwidth(), popup.winfo_reqheight()
        area = None
        if self.native is not None and hasattr(self.native, "work_area"):
            try:
                area = self.native.work_area(point=(x, y))
            except (OSError, ValueError, AttributeError, TypeError):
                area = None
        left, top, right, bottom = area or (0, 0, popup.winfo_screenwidth(), popup.winfo_screenheight())
        # Like the shell's own menus: above the pointer and never under the taskbar.
        x = max(left, min(x, right - width))
        y = max(top, min(y - height if y + height > bottom else y, bottom - height))
        popup.geometry(f"+{x}+{y}")
        popup.deiconify()
        popup.lift()
        if self.native is not None and hasattr(self.native, "style_popup"):
            try:
                self.native.style_popup(popup, border=looks.edge_soft(surface))
            except (OSError, tk.TclError, AttributeError):
                pass
        popup.opened = time.monotonic()
        popup.bind("<Escape>", lambda _: self._close_tray_menu())
        popup.bind("<ButtonPress>", self._tray_menu_press)
        popup.bind("<FocusOut>", lambda _: popup.after(80, self._tray_menu_focus_left, popup))
        popup.focus_force()
        # The tray click can still hold the pointer, so take the grab a little later.
        popup.after(150, self._grab_tray_menu, popup)

    def _grab_tray_menu(self, popup):
        if popup is self.tray_menu:
            try:
                popup.grab_set_global()
            except tk.TclError:
                pass  # Another program holds the pointer; Escape and the focus check still close the popup.

    def _tray_menu_press(self, event):
        popup = self.tray_menu
        if popup is not None and not (0 <= event.x_root - popup.winfo_rootx() < popup.winfo_width()
                                      and 0 <= event.y_root - popup.winfo_rooty() < popup.winfo_height()):
            self._close_tray_menu()

    def _tray_menu_focus_left(self, popup):
        # A window manager may take the focus back right after the popup opens; ignore that moment.
        if popup is not self.tray_menu or time.monotonic() - popup.opened < .5:
            return
        try:
            focus = popup.focus_get()
        except (KeyError, tk.TclError):
            focus = None
        if focus is None or not str(focus).startswith(str(popup)):
            self._close_tray_menu()

    def _run_tray_action(self, action):
        self._close_tray_menu()
        action()

    def _close_tray_menu(self):
        popup, self.tray_menu = self.tray_menu, None
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def _sync_taskbar_window(self):
        if IS_WINDOWS and hasattr(self.root, "brand_wordmark"):
            if self.second_monitor_mode:
                self.root.withdraw()
            elif self.root.state() == "withdrawn":
                self.root.iconify()

    def _watch_closed_windows(self):
        """Windows 11 keeps a caption tooltip ("Schließen") of a closed window on screen: clean up after each one."""
        if hasattr(self.native, "hide_stale_tooltips"):
            self.root.bind_class("Toplevel", "<Destroy>", self._window_closed, add="+")

    def _window_closed(self, event):
        """A window of the guide closed: hide a caption tooltip it left behind, at once and once more after the
        tooltip delay, in case Windows showed it just before."""
        hide = getattr(self.native, "hide_stale_tooltips", None)
        if hide is None or event.widget.winfo_class() != "Toplevel":
            return
        for delay in (60, 600):
            try:
                self.root.after(delay, hide)
            except tk.TclError:  # the guide itself is closing
                return

    def callback_error(self, kind, value, trace):
        logging.error("Fehler im Runbook", exc_info=(kind, value, trace))
        if self.current:
            self.current.flash("Fehler im Runbook · Details in Optionen.")

    @property
    def api_base(self):
        return f"http://127.0.0.1:{self.http.server_port}"

    def _open_data_exchange(self, _event):
        query = f"?lang={self.language}&mode={self.current.guide_mode}"
        try:
            webbrowser.open(self.api_base + "/datenaustausch.html" + query)
        except (OSError, webbrowser.Error):
            logging.exception("Datenaustausch konnte nicht geöffnet werden.")
        return "break"

    def open_module(self, module):
        if module == "settings":
            self.open_settings()
            return
        if module == "builds" and self.current.section_available("build"):
            self.current._layout_controls()
            from_results = self.current.guide_section == "lookup" and bool(self.current.lookup_query)
            self.current.select_guide_section("build", preserve_lookup=from_results)
        else:
            self.current._main_home()
        if not self.visible:
            self.toggle_visibility()

    @property
    def font_style(self):
        value = self.prefs.get("font_style")
        return value if isinstance(value, str) and value in FONT_STYLES else DEFAULT_FONT_STYLE

    def set_font_style(self, style):
        if style in FONT_STYLES and style != self.font_style:
            self.save_preferences(font_style=style)
            self.current.apply_theme()
            self._refresh_speedrun_hud()
            self._restyle_build_import_interface()
            self._restyle_runbook_window()

    def theme_font(self, *, heading=False, fallback=None, theme=None):
        if self.font_style == "poe2":
            return self.ui_family
        treatment = (theme or self.theme).treatment
        families = treatment.heading_fonts + treatment.body_fonts if heading else treatment.body_fonts
        return next((self.font_families[name.lower()] for name in families if name.lower() in self.font_families),
                    fallback or self.neutral_family)

    def style_theme(self):
        theme = self.theme
        style = ttk.Style(self.root)
        field = theme.field_color
        selected = theme.selection_color
        selected_text = theme.selection_text
        for name, inset in (("Atlas.TCombobox", (8, 5)), ("Guide.TCombobox", (12, 8))):
            style.configure(name, fieldbackground=field, foreground=theme.text, background=field,
                            arrowcolor=theme.accent, bordercolor=theme.edge, lightcolor=field,
                            darkcolor=field, arrowsize=15, padding=inset,
                            selectbackground=selected, selectforeground=selected_text)
            style.map(name, fieldbackground=[("readonly", field)], foreground=[("readonly", theme.text)],
                      bordercolor=[("focus", theme.accent), ("active", theme.accent)])
        for key, color in (("background", field), ("foreground", theme.text),
                           ("selectBackground", selected), ("selectForeground", selected_text)):
            self.root.option_add("*TCombobox*Listbox." + key, color)

        # Tk creates the listbox lazily and caches it, including across theme switches.
        def update_popdowns(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Combobox):
                    listbox = str(child) + ".popdown.f.l"
                    if child.tk.getboolean(child.tk.call("winfo", "exists", listbox)):
                        child.tk.call(listbox, "configure", "-background", field, "-foreground", theme.text,
                                      "-selectbackground", selected, "-selectforeground", selected_text)
                update_popdowns(child)
        update_popdowns(self.root)

    def _preferred_profile_theme(self, level=None):
        expert_theme = self.prefs.get("theme")
        if (level or self.experience_level) == "first_steps":
            beginner_theme = self.prefs.get("beginner_theme")
            if isinstance(beginner_theme, str) and beginner_theme in THEMES:
                return beginner_theme
        if expert_theme == "Default":
            return "PoE2"
        return expert_theme if isinstance(expert_theme, str) and expert_theme in THEMES else DEFAULT_THEME

    def _sync_profile_theme(self, *, refresh=False):
        name = self._preferred_profile_theme()
        if name != self.theme_name or self.theme.red_green_aid != self.red_green_aid:
            self._apply_theme_preset(name)
        elif refresh:
            self.current.apply_theme()

    def set_theme(self, name):
        if name not in THEMES or name == self.theme_name:
            return
        background, accents, intensity = THEME_APPEARANCE[name]
        if self.experience_level == "first_steps":
            self.save_preferences(beginner_theme=name, beginner_card_background=background)
        else:
            self.save_preferences(theme=name, card_background=background, card_accents=accents, color_intensity=intensity)
        self._apply_theme_preset(name)

    def _apply_theme_preset(self, name):
        self.theme_name = name
        self.theme = self._theme_for(name)
        self.style_theme()
        self.current.apply_theme()
        self._refresh_speedrun_hud()
        self._restyle_build_import_interface()
        self._restyle_runbook_window()

    def _theme_for(self, name):
        return THEMES[name]._replace(red_green_aid=True) if self.red_green_aid else THEMES[name]

    def set_red_green_aid(self, enabled):
        if enabled != self.red_green_aid:
            self.save_preferences(red_green_aid=enabled)
            self._sync_profile_theme()

    def _sync_hub_content(self, status):
        enabled = self.prefs.get("collapse_in_hubs") is True
        hub = hub_kind(status.get("zone", ""))
        if not enabled or status.get("status") in ("detected", "last_log_entry"):
            self.in_quiet_hub = enabled and hub in ("clearfell", "town", "hideout", "ziggurat")
        location = status.get("atlasLocation") or {}
        self.in_endgame_map = (status.get("status") in ("detected", "last_log_entry")
                               and not hub and location.get("kind") == "map")
        entry = location.get("entry") if self.in_endgame_map else None
        if entry != self.endgame_map_entry:
            self.ignored_collapse_triggers -= {"endgame_map"}
            self.endgame_map_entry = entry
        self._sync_automatic_collapse()

    @property
    def collapse_when_panels_open(self):
        return self.prefs.get("collapse_when_panels_open", True) is True

    @property
    def game_panel_modes(self):
        saved = self.prefs.get("game_panel_modes")
        legacy_panels = self.prefs.get("collapse_panels")
        has_legacy_modes = any(key in self.prefs for key in (
            "hide_when_panels_open", "collapse_panels", "collapse_controller_menu"))
        legacy_active = "collapse" if has_legacy_modes and self.prefs.get("hide_when_panels_open") is not True else "hide"
        modes = {key: legacy_active if not isinstance(legacy_panels, list) or key in legacy_panels else "visible"
                 for key in PANEL_NAMES}
        modes["interaction"] = "hide"
        modes[CONTROLLER_PANEL] = legacy_active if self.prefs.get("collapse_controller_menu", True) is True else "visible"
        if isinstance(saved, dict):
            for key, mode in saved.items():
                if key in modes and isinstance(mode, str) and mode in PANEL_VISIBILITY_MODES:
                    modes[key] = mode
        return modes

    @property
    def selected_game_panels(self):
        return frozenset(key for key, mode in self.game_panel_modes.items() if mode != "visible"
                         and (key != CONTROLLER_PANEL or self.game_panels.controller_supported))

    def set_game_panel_modes(self, enabled, modes):
        previous = self.game_panel_modes
        updated = {key: modes.get(key, mode) for key, mode in previous.items()}
        self.save_preferences(collapse_when_panels_open=enabled, game_panel_modes=updated)
        self.ignored_collapse_triggers -= {key for key, mode in updated.items() if mode != previous[key]}
        self._sync_game_panels()

    def _sync_game_panels(self):
        overridden_panels = self.open_game_panels & self.ignored_collapse_triggers
        scan_panels = self.collapse_when_panels_open and bool(self.selected_game_panels)
        scan_boss = self.boss_fight_detection_enabled
        active = not self.second_monitor_mode and (self.visible or overridden_panels) and self.welcome is None
        if active and scan_boss:
            self.open_game_panels = self.game_panels.poll(
                keep_unobserved=overridden_panels, detect_boss=True, detect_panels=scan_panels)
        elif active and scan_panels:
            self.open_game_panels = self.game_panels.poll(keep_unobserved=overridden_panels)
        else:
            self.game_panels.reset()
            self.open_game_panels = frozenset()
        self._sync_automatic_collapse()
        if self.settings_open() and hasattr(self.settings, "refresh_panel_status"):
            self.settings.refresh_panel_status()

    def _sync_automatic_collapse(self):
        triggers = self.collapse_triggers
        self.ignored_collapse_triggers &= triggers
        if not self.visible or self.welcome is not None:
            return
        active = triggers - self.ignored_collapse_triggers
        if self.current.keep_hud_for_item_check:
            active -= {"inventory", "stash", "interaction", CONTROLLER_PANEL}
        active -= self.build_guide_panels()
        hide = {key for key, mode in self.game_panel_modes.items() if mode == "hide"}
        if self.prefs.get("hide_in_hubs") is True:
            hide.add("hub")
        if self.endgame_map_visibility == "hide":
            hide.add("endgame_map")
        if self.boss_fight_visibility == "hide":
            hide.add(BOSS_FIGHT)
        hidden = bool(active & hide)
        visibility_changed = self.auto_hidden_for_context != hidden
        self.auto_hidden_for_context = hidden
        if visibility_changed and hidden:
            self._sync_hud_visibility()

        collapse = active - hide
        if not self.current.notes_open:
            if collapse and not self.current.content_hidden:
                self.auto_collapsed_for_context = True
                self.current.toggle_content(automatic=True)
            elif not collapse and self.auto_collapsed_for_context:
                self.auto_collapsed_for_context = False
                if self.current.content_hidden:
                    self.current.toggle_content(automatic=True)

        if visibility_changed and not hidden:
            self._sync_hud_visibility()

    @property
    def build_guide_panels_visible(self):
        return self.prefs.get("build_guide_panels_visible", True) is True

    def set_build_guide_panels_visible(self, enabled):
        self.save_preferences(build_guide_panels_visible=bool(enabled))
        self._sync_game_panels()

    def build_guide_panels(self):
        """Game panels that belong to the open build guide page and leave the HUD as it is."""
        guide = self.current
        if not self.build_guide_panels_visible or guide.guide_section != "build" or guide.notes_open:
            return frozenset()
        panels = self.open_game_panels
        topic = guide.companion.build_topic
        if topic == "skills":
            return frozenset({"gems", *((CONTROLLER_PANEL,) if SKILL_VIEW in panels else ())})
        if topic == "passives" and PASSIVE_VIEW in panels:
            # The passive tree covers the whole game view, so no other panel is open beside it.
            return frozenset({*PANEL_NAMES, CONTROLLER_PANEL})
        return frozenset()

    @property
    def collapse_triggers(self):
        if self.second_monitor_mode:
            return frozenset()
        panels = (self.open_game_panels & self.selected_game_panels
                  if self.collapse_when_panels_open else frozenset())
        if self.in_quiet_hub:
            panels |= {"hub"}
        if self.in_endgame_map and self.current.endgame_mode and self.endgame_map_visibility != "visible":
            panels |= {"endgame_map"}
        if self.boss_fight_detection_enabled and BOSS_FIGHT in self.open_game_panels:
            panels |= {BOSS_FIGHT}
        return panels

    @property
    def boss_fight_visibility(self):
        mode = self.prefs.get("boss_fight_visibility")
        return mode if isinstance(mode, str) and mode in PANEL_VISIBILITY_MODES else "visible"

    @property
    def boss_fight_detection_enabled(self):
        return (self.game_panels.boss_supported and self.boss_fight_visibility != "visible"
                and self.current.showing_objective_bar)

    def set_boss_fight_visibility(self, mode):
        self.save_preferences(boss_fight_visibility=mode)
        self.ignored_collapse_triggers -= {BOSS_FIGHT}
        self._sync_game_panels()

    @property
    def endgame_map_visibility(self):
        mode = self.prefs.get("endgame_map_visibility")
        return mode if isinstance(mode, str) and mode in PANEL_VISIBILITY_MODES else "collapse"

    def set_endgame_map_visibility(self, mode):
        self.save_preferences(endgame_map_visibility=mode)
        self.ignored_collapse_triggers -= {"endgame_map"}
        self._sync_automatic_collapse()

    def set_collapse_in_hubs(self, enabled, *, hide=None):
        changes = {"collapse_in_hubs": enabled}
        if hide is not None:
            if hide != (self.prefs.get("hide_in_hubs") is True):
                self.ignored_collapse_triggers -= {"hub"}
            changes["hide_in_hubs"] = hide
        self.save_preferences(**changes)
        self._sync_hub_content(server.get_location_status())

    def _follow_location(self):
        status = server.get_location_status()
        self._sync_hub_content(status)
        zone = status.get("zone", "")
        location = status.get("atlasLocation", {})
        kind = location.get("kind")
        key = (zone_key(zone), kind, location.get("entry"))
        if key == self.last_location:
            return
        self.last_location = key
        hub = hub_kind(zone)
        if hub == "ziggurat" or (not hub and kind):
            self.in_endgame = True
        elif hub == "hideout":
            pass
        elif hub or key[0] in server.CAMPAIGN_ZONES:
            self.in_endgame = False
        else:
            return
        encounter = self.state.get("bossEncounter") if self.auto_boss and self.allows("campaign_tools") else None
        guide = self.current
        if guide.notes_open:
            return
        if self.in_endgame:
            self._close_auto_boss()
            if not hub and encounter and encounter["phase"] == "endgame" and guide.guide_section != "lookup" and (
                    "endgame" not in self.prefs.get("hidden_hud_tabs", ())):
                guide.open_atlas_tab("boss")
            return
        if (not hub and encounter and encounter["phase"] == "campaign" and not guide.endgame_mode
                and not (guide.guide_section == "quest"
                         and self.live_tracker_for_area(zone, any_mode=guide.showing_objective_bar))
                and guide.guide_section != "lookup"):
            guide._show_boss(encounter, automatic=True)
        else:
            self._close_auto_boss()

    def _close_auto_boss(self):
        if self.auto_campaign_boss:
            guide = self.current
            if guide.guide_section == "boss" and guide.companion.boss_id == self.auto_campaign_boss:
                guide._close_boss()
            self.auto_campaign_boss = ""

    def confirmed_checklist(self, snapshot):
        if not snapshot["character"] and snapshot["runId"] == "initial":
            # The unnamed initial run is shared by unidentified characters across launches.
            snapshot = {**snapshot, "checked": {key: True for key in snapshot["checked"]
                                                if key in self.anonymous_checks or key.startswith("setup:")}}
        # Steps the account already unlocked count as done only in memory; the saved run keeps the real checks.
        return {**snapshot, "checked": with_account_unlocks(snapshot["checked"])} if self.second_character else snapshot

    def check_item(self, ident, checked, *, live_tracker=False):
        if not self.checklist_enabled and not live_tracker:
            return
        try:
            snapshot = server.change_checklist({"id": ident, "checked": checked,
                                                      "character": self.checklist["character"],
                                                      "runId": self.checklist["runId"]})
        except (OSError, ValueError):
            self.current.flash("Checkliste konnte nicht gespeichert werden.")
            return False
        if not snapshot["character"] and snapshot["runId"] == "initial":
            if checked:
                self.anonymous_checks.add(ident)
            else:
                self.anonymous_checks.discard(ident)
        self.checklist = self.confirmed_checklist(snapshot)
        return True

    def start_checklist_run(self, dialog):
        english = self.language == "en"
        title = "New run checklist" if english else "Neue Run-Checkliste"
        message = ("Start a new checklist for the active character? The previous run stays saved." if english else
                   "Eine neue Checkliste für den aktiven Charakter starten? Der bisherige Run bleibt gespeichert.")
        if not self.ask(title, message, parent=dialog, accept="Start new" if english else "Neu starten"):
            return
        try:
            self.checklist = self.confirmed_checklist(server.change_checklist(
                {"action": "new", "character": self.checklist["character"], "runId": self.checklist["runId"]}))
        except (OSError, ValueError):
            self.inform(title, "Could not start a new checklist." if english else
                        "Die neue Checkliste konnte nicht gestartet werden.", parent=dialog)
            return
        self.anonymous_checks.clear()
        self.current.refresh_guide()

    def toggle_mode(self):
        modes = tuple(MODE_LABELS)
        self.set_mode(modes[(modes.index(self.mode) + 1) % len(modes)])

    def set_checklist_enabled(self, enabled):
        self.save_preferences(checklist_enabled=enabled)
        self.checklist_enabled = enabled
        if self.settings_open():
            self.settings.sync_checklist()
        self.current.refresh_guide()

    def set_sections_visible(self, visible, names):
        hidden = set(self.prefs.get("hidden_sections", []))
        hidden.difference_update(("Checkliste", "Questbelohnungen"))
        hidden.update(names)
        hidden.difference_update(visible)
        self._save_hidden_sections(hidden)

    def set_section_visible(self, name, enabled):
        hidden = set(self.prefs.get("hidden_sections", []))
        hidden.difference_update(("Checkliste", "Questbelohnungen"))
        if enabled:
            hidden.discard(name)
        else:
            hidden.add(name)
        self._save_hidden_sections(hidden)

    def _save_hidden_sections(self, hidden):
        self.save_preferences(hidden_sections=sorted(hidden), checklist_enabled=self.checklist_enabled)
        # Intelligent picks the section it opens by itself again, e.g. the tips once the route is hidden.
        self.current.live_tracker_context = None
        self.current.refresh_guide()

    def live_tracker_for_area(self, zone, *, any_mode=False, alternate=None):
        if self.mode != "focus" and not any_mode:
            return None
        location = server.get_location_status()
        visited = location.get("recent_zones", ()) if focus_zone_key(location.get("zone")) == focus_zone_key(zone) else ()
        return focus_view(zone, self.checklist["checked"], self.language, visited=visited, alternate=alternate)

    def _sync_campaign_view_settings(self):
        if self.settings_open() and hasattr(self.settings, "sync_campaign_view"):
            self.settings.sync_campaign_view()

    def set_mode(self, mode):
        self.mode = server.save_guide_mode(mode)
        self._initialize_detailed_zoom()
        self._sync_campaign_view_settings()
        self.sync_state()

    def _initialize_detailed_zoom(self):
        layout = self.current.layout
        if self.mode != "basis" or layout.detailed_zoom_initialized:
            return
        layout.detailed_zoom_initialized = True
        if layout.scale != DETAILED_DEFAULT_ZOOM:
            self.current.zoom(DETAILED_DEFAULT_ZOOM - layout.scale)
        else:
            layout.save()

    def select_build(self, build_id):
        try:
            server.save_guide_setting("build", build_id)
        except (OSError, ValueError):
            logging.exception("Build-Auswahl konnte nicht gespeichert werden.")
            self.current.flash("Build-Auswahl konnte nicht gespeichert werden.")
            return False
        self.sync_state()
        self.current.refresh_guide()
        return True

    def close_build_guide(self):
        if not self.select_build(""):
            return
        guide = self.current
        guide.search_origin = guide.lookup_launch = None
        guide.reset_lookup()
        guide._scroll_widget().yview_moveto(0)
        guide._lookup_controls()

    def _await_website(self, worker):
        """Wait in the Tk loop for the background download, then take over the guides it brought."""
        if self.closed:
            return
        if worker.is_alive():
            self.root.after(500, self._await_website, worker)
            return
        self.apply_website_guides()
        # "Geprüft 18:31" under the guide's title follows each check, also when nothing changed.
        if self.current:
            self.current.companion.update_build_stamp()

    def _check_website_guides(self):
        """Hourly: ask the website for newer guides while the Runbook runs."""
        self.guide_check_job = None
        if self.closed:
            return
        if self.website_enabled:
            self._await_website(self.website.refresh_guides_in_background())
        self.guide_check_job = self.root.after(GUIDE_CHECK_SECONDS * 1000, self._check_website_guides)

    def apply_website_guides(self):
        """Take over new and updated planner guides from the website at once. A full guide in use never changes
        under the player: its newer version waits for "Update" in the HUD or the next start. Withdrawn guides
        leave on the next start."""
        plans = self.website.official_plans(self.package_plans)
        changed = [key for key, plan in plans.items() if self.bundled_plans.get(key) is not plan
                   and self.waiting_guides.get(key) is not plan]
        # The version on show, downloaded again (first start after an update, a cleared cache), is no new version:
        # it replaces its twin without a notice and ends any offer of another version.
        for key in [key for key in changed if plans[key] == self.bundled_plans.get(key)]:
            self.bundled_plans[key] = plans[key]
            self.waiting_guides.pop(key, None)
            self.dismissed_guides.pop(key, None)
            changed.remove(key)
        waiting = {key for key in changed if key == self.build_id and key in self.bundled_plans}
        for key in waiting:
            self.waiting_guides[key] = plans[key]
        changed = [key for key in changed if key not in waiting]
        for key in changed:
            self.waiting_guides.pop(key, None)
            self.dismissed_guides.pop(key, None)
            self._replace_guide(key, plans[key])
        if changed and self.current:
            entry = self.current.lookup_entry
            if entry and entry.category == "builds" and isinstance(entry.target, dict) and entry.target.get("id") in changed:
                self.current.lookup_entry = None
            self.current.refresh_guide()
        return changed

    def waiting_guide(self):
        """(key, name) of the newer version that waits for the guide in use. A guide no longer in use takes
        its waiting version at once."""
        for key in [key for key in self.waiting_guides if key != self.build_id]:
            self.take_website_guide(key)
        plan = self.waiting_guides.get(self.build_id)
        if plan is None or self.dismissed_guides.get(self.build_id) is plan:
            return None
        return self.build_id, plan.get("name") or self.build_id

    def put_off_website_guide(self, key):
        """Hide the offer for this waiting version; it still applies on the next start or another build."""
        if key in self.waiting_guides:
            self.dismissed_guides[key] = self.waiting_guides[key]

    def build_updated(self, key):
        """(changed, checked) of the build version on show: the website's release time of an official guide
        (or of the package's copy), the last save of a local plan; and for a website guide while the hourly check
        runs, when the website last answered for it (None before that)."""
        plan = self.bundled_plans.get(key)
        if plan is not None:
            stamp = self.website.guide_updated(key, plan)
            if stamp is None and self.package_plans.get(key) is plan:
                stamp = self.package_stamps.get(key)
            checked = self.website.guides_checked if self.website_enabled and key.startswith("editor-guide-") else None
            return stamp, checked
        return self.build_import_store.updated_at(key), None

    def _replace_guide(self, key, plan):
        """Register a newer version of an official guide. Ticks follow their lines by text within each phase, so
        an inserted or removed line does not move them onto another task."""
        old = next((build for build in self.companion.get("builds", ()) if build["id"] == key), None)
        self.bundled_plans[key] = plan
        self._register_editor_build(key, plan)
        new = next((build for build in self.companion.get("builds", ()) if build["id"] == key), None)
        if old is not None and new is not None and self.checklist_enabled:
            for ident, checked in carried_build_checks(old, new, self.checklist["checked"], self.language).items():
                if not self.check_item(ident, checked):
                    break

    def take_website_guide(self, key):
        """Switch to the waiting version of a guide."""
        plan = self.waiting_guides.pop(key, None)
        self.dismissed_guides.pop(key, None)
        if plan is None:
            return False
        self._replace_guide(key, plan)
        if self.current:
            entry = self.current.lookup_entry
            if entry and entry.category == "builds" and isinstance(entry.target, dict) and entry.target.get("id") == key:
                self.current.lookup_entry = None
            self.current.refresh_guide()
        return True

    def update_imported_build(self, key):
        self._register_editor_build(key, self.build_import_store.plans[key])
        if self.current:
            entry = self.current.lookup_entry
            if entry and entry.category == "builds" and isinstance(entry.target, dict) and entry.target.get("id") == key:
                self.current.lookup_entry = None
            self.current.refresh_guide()

    def confirm_delete_imported_build(self, key, parent):
        plan = self.build_import_store.plans.get(key)
        if not plan or key in self.bundled_plans:
            return False
        name = plan["name"]
        english = self.language == "en"
        title = "Delete local build" if english else "Lokalen Build löschen"
        prompt = f'Delete “{name}” from this device?' if english else f'„{name}“ lokal löschen?'
        if not self.ask(title, prompt, parent=parent, accept="Delete" if english else "Löschen", danger=True):
            return False
        try:
            return self.delete_imported_build(key)
        except OSError as error:
            self.inform(title, str(error), parent=parent)
            return False

    def delete_imported_build(self, key):
        if key in self.bundled_plans or not self.build_import_store.delete(key):
            return False
        builds = self.companion["builds"]
        builds[:] = [build for build in builds if build["id"] != key]
        sources = self.companion.get("sources", {})
        for ident in tuple(sources):
            if ident.startswith(f"{key}:"):
                del sources[ident]
        server.unregister_build(key)
        entry = self.current.lookup_entry
        if entry and entry.category == "builds" and isinstance(entry.target, dict) and entry.target.get("id") == key:
            self.current.lookup_entry = None
        interface = self.build_import_interface
        if interface is not None and interface.window.winfo_exists():
            interface.build_deleted(key)
        self.sync_state()
        self.current.refresh_guide()
        return True

    def open_build_import_interface(self):
        """The Blueprint planner of the Runbook: the Build Import Interface (also Ctrl+Shift+Alt+B)."""
        self._open_build_import_interface(None)

    def open_build_in_blueprint(self, build_id, phase_id=None, section=None, *, target=None, tree_scope=None):
        """Open a Runbook build in the Blueprint planner at its phase; the guide's tree passes its path and node.

        Own builds open as themselves, shipped and website guides as a draft that saving copies.
        """
        if not self.allows("experimental"):
            return
        self.open_build_import_interface()
        interface = self.build_import_interface
        if interface is None:
            return
        if build_id not in (interface.key, interface.hud_source_key):
            if build_id in self.build_import_store.plans:
                plan, key, source = self.build_import_store.plans[build_id], build_id, None
            elif build_id in self.bundled_plans:
                plan, key, source = self.bundled_plans[build_id], None, build_id
            else:
                build = next((row for row in self.companion.get("builds", ()) if row.get("id") == build_id), None)
                if build is None:
                    return
                try:
                    plan = plan_from_guide(build, self.companion.get("sources", {}))
                except (KeyError, TypeError, ValueError) as error:
                    interface.error(error)
                    return
                key, source = None, build_id
            if not interface.discard():
                return
            interface.load(plan, key, hud_source_key=source)
            if key is None:
                interface.give_status("Guide als Entwurf geöffnet. Speichern legt eine eigene Kopie an.",
                                      "Guide opened as a draft. Save to create your own copy.")
        if phase_id is not None:
            interface.open_hud_section(phase_id, section, target, tree_scope)

    def _open_build_import_interface(self, _event):
        # Only "I open PoB before the game" sees the planner; every other level imports builds as files or codes.
        if not self.allows("experimental"):
            return "break"
        from poe2_build_import_interface_ui import BuildImportInterfaceWindow

        if self.build_import_interface is None or not self.build_import_interface.window.winfo_exists():
            self.build_import_interface = BuildImportInterfaceWindow(self)
        window = self.build_import_interface.window
        window.deiconify()
        window.lift()
        window.focus_force()
        return "break"

    def open_crafting_window(self):
        """The crafting workbench of the website as its own window; it keeps its item while the Runbook runs."""
        from poe2_crafting_window import CraftingWindow

        if self.crafting_window is None or not self.crafting_window.window.winfo_exists():
            self.crafting_window = CraftingWindow(self)
        window = self.crafting_window.window
        window.deiconify()
        window.lift()
        window.focus_force()

    def _restyle_build_import_interface(self):
        """An open Build Import Interface follows theme, font and language, keeping its draft."""
        interface = self.build_import_interface
        if interface is not None and interface.window.winfo_exists():
            self.build_import_interface = interface.restyle()

    def _register_editor_build(self, key, plan):
        build = guide_build(key, plan)
        builds = self.companion.setdefault("builds", [])
        index = next((i for i, row in enumerate(builds) if row["id"] == key), len(builds))
        builds[index:index + 1] = [build]
        sources = guide_sources(plan)
        stages = [build, *build["stages"]]
        for stage in stages:
            verified = []
            for ident in stage["sources"]:
                source = sources.get(ident.removeprefix(f"{key}:"))
                if isinstance(source, dict) and all(isinstance(source.get(field), str) for field in ("url", "label")):
                    if source["url"].startswith(("https://", "http://")):
                        self.companion.setdefault("sources", {})[ident] = source
                        verified.append(ident)
            stage["sources"] = verified
        server.register_builds((key,))

    def show_build_guide(self, key, phase_id=None, *, gear_slot=None, topic=None):
        if not self.select_build(key):
            return
        self.open_module("builds")
        panel = self.current.companion
        stage = phase_id or ""
        if gear_slot and stage:
            context = ("build", key, stage)
            panel.gear_selection[context] = gear_slot
            topic = "craft"
        if topic:
            panel.build_topic = topic
        if panel.stage_id != stage or topic:
            panel._pick_stage(stage)

    def import_build(self):
        """Build importieren reads everything the Blueprint planner reads, for every experience level."""
        source = self.ask_build_source()
        if source is None:
            return
        kind, value = source
        first = None
        try:
            for plan in self.with_planner_gems(import_plans(value) if kind == "file" else import_text(value)):
                key = next((key for key, saved in self.build_import_store.plans.items() if saved == plan), None)
                if key is None:
                    key = self.build_import_store.save(plan, origin="imported")
                self._register_editor_build(key, self.build_import_store.plans[key])
                first = first or key
        except (OSError, ValueError) as error:
            self.inform("Import build" if self.language == "en" else "Build importieren", str(error),
                        parent=self.current.window)
        if first:
            self.show_build_guide(first)

    def convert_build_to_pob(self, parent=None):
        """PoB2 converter: a build file or code in, a Path of Building 2 code out on the clipboard. Nothing is saved
        among the Runbook's builds. Returns the conversion (also kept for the converter page) or None."""
        from poe2_pob_export import pob_export

        english = self.language == "en"
        title = "PoB2 converter" if english else "PoB2-Konverter"
        parent = parent or self.current.window
        source = self.ask_build_source(title=title, accept="Convert" if english else "Umwandeln", message=(
            "Paste a poe.ninja or PoB2 code, a Blueprint code or a Schmiedeplan short link, or choose a file: "
            "Mobalytics ZIP, PoE2 build, Buildschmiede JSON or PoB2 XML." if english else
            "Füge einen poe.ninja- oder PoB2-Code, einen Blueprint-Code oder einen Kurzlink aus dem Schmiedeplan ein "
            "oder wähle eine Datei: Mobalytics-ZIP, PoE2-Build, Buildschmiede-JSON oder PoB2-XML."))
        if source is None:
            return None
        kind, value = source
        try:
            plans = self.with_planner_gems(import_plans(value) if kind == "file" else import_text(value))
            conversion = pob_export(plans)
        except (OSError, ValueError) as error:
            self.inform(title, str(error), parent=parent)
            return None
        conversion["name"] = " · ".join(plan.get("name") or "Build" for plan in plans)
        self.pob_conversion = conversion
        self.copy_pob_code(parent)
        return conversion

    def copy_pob_code(self, parent=None):
        english = self.language == "en"
        try:
            window = (parent or self.current.window).winfo_toplevel()
            window.clipboard_clear()
            window.clipboard_append(self.pob_conversion["code"])
        except tk.TclError:
            self.current.flash("Could not copy." if english else "Kopieren fehlgeschlagen.")
            return
        self.current.flash("PoB2 code copied. In PoB2: Import/Export Build › Import from code." if english else
                           "PoB2-Code kopiert. In PoB2: Import/Export Build › Import from code.")

    def save_pob_file(self, parent=None):
        """The last conversion as a PoB2 build file, by default in PoB2's own build folder where its list shows it."""
        conversion = self.pob_conversion
        english = self.language == "en"
        folder = Path.home() / "Documents" / "Path of Building (PoE2)" / "Builds"
        name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", conversion["name"]).split()).strip(" .")[:80] or "Build"
        path = filedialog.asksaveasfilename(
            parent=parent or self.current.window, title="Save as PoB2 file" if english else "Als PoB2-Datei speichern",
            initialdir=str(folder) if folder.is_dir() else None, initialfile=name + ".xml", defaultextension=".xml",
            filetypes=[("Path of Building 2", "*.xml"), ("All files" if english else "Alle Dateien", "*")])
        if not path:
            return
        try:
            Path(path).write_bytes(conversion["xml"])
        except OSError as error:
            self.inform("Save as PoB2 file" if english else "Als PoB2-Datei speichern", str(error), parent=parent)
            return
        self.current.flash(f"Saved: {Path(path).name}" if english else f"Gespeichert: {Path(path).name}")

    def with_planner_gems(self, plans):
        """A PoB2 code without gems, as poe.ninja exports its characters, takes them from a Build Planner file."""
        from poe2_build_interchange import PLANNER_GEMS_PROMPT, needs_planner_gems, planner_gems

        if not needs_planner_gems(plans):
            return plans
        english = self.language == "en"
        title, message, accept, dialog = PLANNER_GEMS_PROMPT["en" if english else "de"]
        parent = self.current.window
        if self.show_prompt(title, message, parent=parent, accept=accept,
                            cancel="Cancel" if english else "Abbrechen").result is not True:
            return plans
        path = filedialog.askopenfilename(parent=parent, title=dialog, filetypes=[
            ("Build Planner", "*.build *.zip"), ("All files" if english else "Alle Dateien", "*")])
        return [planner_gems(plans[0], path)] if path else plans

    def ask_build_source(self, *, title=None, message=None, accept=None):
        """("code", text) for a pasted Blueprint code, short link or PoB2 code, ("file", path) for a build file."""
        from poe2_blueprint import is_code, short_link_key

        parent = self.current.window
        english = self.language == "en"
        title = title or ("Import build" if english else "Build importieren")
        try:
            clipboard = parent.clipboard_get().strip()
        except tk.TclError:
            clipboard = ""
        pob = re.fullmatch(r"[A-Za-z0-9_+/=-]{120,}", clipboard) is not None
        pasted = clipboard if is_code(clipboard) or short_link_key(clipboard) or pob else ""

        prompt = self.show_prompt(title, message or (
            "Paste a Blueprint code, a Schmiedeplan short link or a PoB2 export code. Files work too: "
            "Buildschmiede JSON, PoE2 build, Mobalytics ZIP and PoB2 XML." if english else
            "Füge einen Blueprint-Code, einen Kurzlink aus dem Schmiedeplan oder einen PoB2-Exportcode ein. "
            "Dateien gehen auch: Buildschmiede-JSON, PoE2-Build, Mobalytics-ZIP und PoB2-XML."),
            parent=parent, fields=(("Code or short link" if english else "Code oder Kurzlink", pasted),),
            accept=accept or ("Import" if english else "Importieren"), cancel="Cancel" if english else "Abbrechen",
            extra="Choose file …" if english else "Datei wählen …", width=540, wait=False)
        prompt.validate = lambda: bool(prompt.entries[0].get().strip())
        prompt.wait_window(prompt)
        if prompt.result == "extra":
            path = filedialog.askopenfilename(
                parent=parent, title=title,
                filetypes=[("Build files" if english else "Build-Dateien",
                            "*.json *.build *.zip *.xml *.pob *.pob2 *.txt"),
                           ("Buildschmiede JSON", "*.json"), ("PoE2 / Mobalytics", "*.build *.zip"),
                           ("Path of Building 2", "*.xml *.txt *.pob *.pob2"),
                           ("All files" if english else "Alle Dateien", "*")])
            return ("file", path) if path else None
        if prompt.result:
            return "code", prompt.result[0]
        return None

    def sync_state(self):
        previous_default = self.state["guideMode"]
        self.state = self.story_state(server.load_state())
        self.checklist = self.confirmed_checklist(server.checklist_snapshot(self.state))
        if self.state["guideMode"] != previous_default:
            self.mode = self.state["guideMode"]
            self._initialize_detailed_zoom()
            if self.live_tracker_for_area(self.state.get("progress", {}).get("currentAct", "")):
                self._close_auto_boss()
            self._sync_campaign_view_settings()
            self.current._draw_header()
        previous_build = self.build_id
        self.build_id = self.state.get("guideBuild", self.build_id)
        if self.experience_level == "first_steps" and self.build_id != previous_build:
            self.current.refresh_experience()
        self._follow_location()
        self.current.update(self.state)
        self._refresh_speedrun_hud()
        if self.settings_open() and hasattr(self.settings, "refresh_manual_level"):
            self.settings.refresh_manual_level()

    def update(self):
        self.update_job = None
        try:
            self.sync_state()
            self.current.sync_lock_reminder()
            self.current.sync_guide_update()
        finally:
            if not self.closed:
                self.update_job = self.root.after(500, self.update)

    def poll_game_panels(self):
        self.panel_job = None
        try:
            self._sync_game_panels()
        finally:
            if not self.closed:
                self.panel_job = self.root.after(PANEL_POLL_MS, self.poll_game_panels)

    def _stream_hud(self):
        """Hand the HUD's picture to the OBS browser source /hud-overlay.html while the page asks for it."""
        self.stream_job = None
        if self.closed:
            return
        delay = hud_stream.IDLE_MS
        if hud_stream.STREAM.wanted():
            delay = hud_stream.FRAME_MS
            try:
                hud_stream.STREAM.publish(*self._stream_frame())
            except (OSError, tk.TclError):
                logging.debug("HUD-Bild für OBS nicht lesbar", exc_info=True)
                hud_stream.STREAM.publish(None, None, ())
        self.stream_job = self.root.after(delay, self._stream_hud)

    def _stream_frame(self):
        """(rect, monitor, layers) of the visible HUD: translucent backdrops first, then the HUD window."""
        guide, native = self.current, self.native
        capture = getattr(native, "window_pixels", None)
        if guide is None or capture is None or guide.window.state() == "withdrawn" or not guide.window.winfo_viewable():
            return None, None, ()
        layers = []
        # Both backdrops lie directly below the HUD, the card backdrop above the menu backdrop.
        for name in ("menu", "cards"):
            state, backdrop = guide.backdrop_states.get(name), guide.backdrops.get(name)
            if state and backdrop and backdrop[0].winfo_viewable():
                shot = capture(backdrop[0])
                if shot:
                    layers.append((*shot, state[1]))
        shot = capture(guide.window)
        if not shot:
            return None, None, ()
        alpha = self.overlay_alpha() if self.color_key and not guide.desktop_mode else 255
        layers.append((*shot, alpha))
        return shot[:4], native.display_bounds(guide.window), layers

    def poll_hotkeys(self):
        self.hotkey_job = None
        try:
            if self.native and self.native.recovery_requested():
                self.recover()
            for command in self.native.requested_commands() if self.native else ():
                if command == "settings":
                    self.open_settings()
                elif command == "quit":
                    self.close()  # the Blueprint planner may still ask about unsaved changes
            if self.closed:
                return
            while True:
                action = self.hotkeys.get_nowait()
                if isinstance(action, tuple):
                    owner, delta = action
                    if (self.hud_visible and owner is self.current
                            and (self.second_monitor_mode or (self.click_through and not self.locked_mouse_passthrough))):
                        owner.scroll_by(delta)
                    continue
                if not self._allows_hotkey(action):
                    continue
                if self.hotkey_capture is not None and action in self.keys:
                    # A hotkey field in the options has focus: the key goes into the field, its action rests.
                    self.hotkey_capture(self.keys[action])
                    continue
                if action == 1:
                    self.toggle_visibility()
                elif action == 2:
                    self.toggle_click_mode()
                elif action == 3:
                    self.close()
                    return
                elif action == 4:
                    self.recover()
                elif action == 5:
                    self.control_timer("toggle")
                elif action == 6:
                    self.control_timer("reset")
                elif action == 7:
                    self.control_boss_timer()
                elif action == 8:
                    self.open_settings()
                elif action == 9 and self.hud_visible:
                    self.current.toggle_content()
                elif action == 10:
                    self.open_lookup()
                elif action == SEARCH_FOCUS_ACTION:
                    self.focus_search()
                elif action == 11:
                    self.toggle_mode()
                elif action == 12:
                    enabled = self.prefs.get("mouse_passthrough_when_locked") is not True
                    self.set_locked_mouse_passthrough(enabled)
                    labels = ("Mausdurchlässigkeit aus", "Mausdurchlässigkeit an") if self.language != "en" else (
                        "Mouse passthrough off", "Mouse passthrough on")
                    self.current.flash(labels[enabled])
                elif action == 13 and self.welcome is None:
                    self.current._open_market_item_check()
                elif action == ITEM_COPY_ACTION and self.welcome is None:
                    self.check_hovered_item()
                elif action == PRICE_CLOSE_ACTION:
                    self.close_price_window()
                elif action == 14:
                    self.open_lookup("market", subcategory="")
                elif action in (15, 16):
                    self._open_hotkey_tab("endgame" if action == 15 else "build")
                elif action == 17 and self.hud_visible:
                    self.current._search_back()
                elif action == 18 and self.welcome is None:
                    self.set_second_monitor_mode(not self.second_monitor_mode)
        except queue.Empty:
            pass
        except (OSError, tk.TclError):
            logging.exception("Runbook-Tastenkürzel fehlgeschlagen.")
        if not self.closed:
            self.hotkey_job = self.root.after(35, self.poll_hotkeys)

    def check_hovered_item(self):
        """Let the game copy the item under the mouse and open it in "Item prüfen"."""
        if self.item_copy_job is not None:
            # Pressed again while waiting: the new press starts over, its copy must not wait in vain.
            self.root.after_cancel(self.item_copy_job)
            self.item_copy_job = None
        # The game was in front: the price window that opens hands the keyboard back to it when it closes.
        self.price_from_game = True
        # The clipboard stays untouched: its copy counter (or its text) tells the fresh copy apart.
        sequence = self.native.clipboard_sequence()
        previous = self._clipboard_text()
        self.native.allow_item_copy()
        self._await_copied_item(sequence, previous, time.monotonic() + 1)

    def _clipboard_text(self):
        try:
            return self.root.clipboard_get()
        except tk.TclError:
            return ""

    def _await_copied_item(self, sequence, previous, deadline):
        self.item_copy_job = None
        copied = self._clipboard_text()
        now = time.monotonic()
        # Past the first second the wait goes on while the keys are still held or the copy is tried again.
        busy = getattr(self.native, "item_copy_busy", None)
        waiting = now < deadline or (now < deadline + ITEM_COPY_WAIT and callable(busy) and busy() is True)
        if sequence is not None:
            fresh = self.native.clipboard_sequence() != sequence
        else:
            # Without a counter the same item copied twice only shows once the wait is over.
            fresh = copied != previous or not waiting
        if fresh and copied.strip():
            self.current._open_market_item_check(copied)
        elif waiting:
            self.item_copy_job = self.root.after(
                40, lambda: self._await_copied_item(sequence, previous, deadline))
        else:
            # Nothing under the mouse: "Item prüfen" opens as before, ready for a pasted item.
            self.current._open_market_item_check()

    def track_price_window(self, window):
        """A price window opened: while one is open, Escape closes the newest, also with the game in front, and B
        does on a controller."""
        self.price_windows.append(window)
        window.bind("<Destroy>", lambda event: self._price_window_gone(event, window), add="+")
        if self.native and hasattr(self.native, "set_price_close"):
            self.native.set_price_close(True)

    def close_price_window(self):
        while self.price_windows:
            window = self.price_windows[-1]
            if window.winfo_exists():
                dialog = getattr(window, "trade_dialog", None)
                dialog.close() if dialog is not None else window.destroy()
                return
            self.price_windows.pop()

    def price_window_closed(self):
        """A price window that held the keyboard closed. Windows hands the keyboard to the HUD then, and the next
        item check would find the Runbook in front instead of the game: an item from the game gives it back."""
        if self.price_from_game:
            self.price_return = True

    def _price_window_gone(self, event, window):
        if event.widget is not window:
            return
        if window in self.price_windows:
            self.price_windows.remove(window)
        if not self.price_windows and not self.closed and self.price_settle_job is None:
            # The detailed view replaces a small one in the same step: only a check that really ended counts.
            self.price_settle_job = self.root.after_idle(self._price_windows_settled)

    def _price_windows_settled(self):
        self.price_settle_job = None
        if self.price_windows or self.closed:
            return
        native = self.native
        if native and hasattr(native, "set_price_close"):
            native.set_price_close(False)
            if self.price_return:
                native.return_to_game()
        self.price_from_game = self.price_return = False

    def _open_hotkey_tab(self, section):
        if self.welcome is not None:
            return
        if not self.current.section_available(section):
            english = self.language == "en"
            name = {"endgame": ("Der Atlas", "The Atlas"), "build": ("Der Build-Guide", "The build guide")}[section]
            self.current.flash(f"{name[english]} is hidden at your experience level." if english else
                               f"{name[english]} ist in deiner Erfahrungsstufe ausgeblendet.")
            return
        if not self.hud_visible:
            self.toggle_visibility()
        if self.current.content_hidden:
            self.current.toggle_content()
        self.current._activate_hud_tab(section)

    def open_lookup(self, category=None, *, subcategory=None, entry=None):
        if self.welcome is not None:
            return
        if not self.visible or (category is not None and not self.hud_visible):
            self.toggle_visibility()
        guide = self.current
        if guide.content_hidden:
            guide.toggle_content()
        guide._remember_lookup_launch()
        guide.select_guide_section("lookup")
        if category is not None:
            guide._set_lookup(category, subcategory=subcategory, entry=entry)
        if self.hud_visible:
            if category is not None:
                guide.window.lift()
            guide.lookup_input.focus_force()

    def focus_search(self):
        """Hotkey: open the search with the cursor in its field, ready to type.

        A locked HUD takes no keyboard input. The hotkey unlocks it and locks it again as soon as the
        Runbook loses the focus, for example when the player clicks back into the game.
        """
        if self.welcome is not None:
            return
        self.open_lookup()
        guide = self.current
        if self.click_through and not self.second_monitor_mode and not guide.desktop_mode:
            self.set_click_mode(False)
            if not self.click_through:
                self._watch_search_focus(time.monotonic() + SEARCH_FOCUS_GRACE_S, seen=False)
        guide.window.focus_force()
        guide.lookup_input.focus_force()
        guide.lookup_input.select_range(0, "end")
        guide.lookup_input.icursor("end")

    def _watch_search_focus(self, deadline, *, seen):
        """Lock the HUD again once the Runbook loses the focus the search hotkey gave it."""
        if self.search_focus_job is not None:
            self.root.after_cancel(self.search_focus_job)
        self.search_focus_job = None
        if self.closed or self.click_through:
            return  # closed, or the player locked the HUD in the meantime
        try:
            focused = self.root.focus_get() is not None
        except (KeyError, tk.TclError):
            focused = False  # focus inside a widget that is just being destroyed
        if focused or (not seen and time.monotonic() < deadline):
            self.search_focus_job = self.root.after(
                SEARCH_FOCUS_CHECK_MS, lambda: self._watch_search_focus(deadline, seen=seen or focused))
            return
        self.set_click_mode(True)

    def toggle_click_mode(self):
        if not self.second_monitor_mode:
            self.set_click_mode(not self.click_through)

    @property
    def locked_mouse_passthrough(self):
        return bool(self.native and self.click_through and self.prefs.get("mouse_passthrough_when_locked") is True)

    def set_locked_mouse_passthrough(self, enabled):
        self.save_preferences(mouse_passthrough_when_locked=enabled)
        if self.settings_open() and hasattr(self.settings, "sync_mouse_passthrough"):
            self.settings.sync_mouse_passthrough()
        if self.hud_visible:
            self.current.set_click_mode(self.click_through)
        if self.speedrun_hud is not None and self.speedrun_hud.visible:
            self.speedrun_hud._sync_click_mode()
        self.term_tips.hide()

    def set_click_mode(self, enabled):
        old_mode = self.click_through
        unlocked_at = getattr(self, "hud_unlocked_at", None)
        self.click_through = enabled
        try:
            if self.hud_visible:
                if self.locked_mouse_passthrough:
                    self.term_tips.hide()
                self.current.set_click_mode(enabled)
                if not enabled and self.color_key and not self.settings_visible() and not self.current.lookup_dialog:
                    self.current.window.focus_force()
        except (OSError, tk.TclError):
            self.click_through = old_mode
            self.hud_unlocked_at = unlocked_at
            self.current._draw_header()
            logging.exception("Klickmodus konnte nicht gesetzt werden. Vorgabe: %s", enabled)
            self.current.flash("F9 nicht übernommen · Strg+Umschalt+F9 setzt Bedienung zurück.")
            return
        if self.speedrun_hud is not None and self.speedrun_hud.visible:
            self.speedrun_hud._sync_click_mode()

    @property
    def hud_visible(self):
        return self.visible and not self.auto_hidden_for_context and self.welcome is None

    def _sync_hud_visibility(self):
        if self.hud_visible:
            if self.current.window.state() == "withdrawn":
                self.current.enter()
        elif self.current.window.state() != "withdrawn":
            self.term_tips.hide()
            self.current.leave()
        self._refresh_speedrun_hud()

    def toggle_visibility(self):
        if self.visible and self.auto_hidden_for_context:
            self._restore_context_visibility()
            return
        self.visible = not self.visible
        if self.visible:
            self._sync_hub_content(server.get_location_status())
        else:
            self._sync_game_panels()
        self._sync_hud_visibility()

    def _restore_context_visibility(self):
        self.ignored_collapse_triggers = self.collapse_triggers
        self._sync_automatic_collapse()

    def recover(self):
        if self.second_monitor_mode and self.current.window.state() == "iconic":
            self.current.window.deiconify()
            self.current.window.lift()
            return
        self.current.leave()
        if not self.second_monitor_mode:
            self.click_through = False
        self.visible = True
        if self.auto_hidden_for_context:
            self._restore_context_visibility()
        self._sync_hud_visibility()
        if self.speedrun_hud is not None and self.speedrun_hud.visible:
            self.speedrun_hud._sync_click_mode()
        self.current.flash("Bedienbar")

    @property
    def card_accents(self):
        value = self.prefs.get("card_accents") if self.experience_level != "first_steps" else None
        return value if isinstance(value, str) and value in CARD_ACCENTS else THEME_APPEARANCE[self.theme_name][1]

    @property
    def card_background(self):
        key = "beginner_card_background" if self.experience_level == "first_steps" else "card_background"
        value = self.prefs.get(key)
        return value if isinstance(value, str) and value in CARD_BACKGROUNDS else THEME_APPEARANCE[self.theme_name][0]

    def _confirm_cards_off(self, parent):
        english = self.language == "en"
        title = "Turn off card effects?" if english else "Kacheleffekte ausschalten?"
        message = ("Turning off all card effects can make the layout look unusual." if english else
                   "Wenn alle Kacheleffekte aus sind, kann das Layout ungewohnt aussehen.")
        return self.ask(title, message, parent=parent, accept="Turn off" if english else "Ausschalten", warning=True)

    @property
    def menu_background(self):
        value = self.prefs.get("menu_background") if self.experience_level != "first_steps" else None
        return value if isinstance(value, str) and value in MENU_BACKGROUNDS else "opaque"

    @property
    def color_intensity(self):
        value = self.prefs.get("color_intensity") if self.experience_level != "first_steps" else None
        return value if isinstance(value, str) and value in COLOR_INTENSITY else THEME_APPEARANCE[self.theme_name][2]

    @property
    def red_green_aid(self):
        return self.prefs.get("red_green_aid") is True

    def overlay_alpha(self):
        return max(26, round(255 * (1 - self.prefs.get("transparency", 0) / 100)))

    def settings_open(self):
        return self.settings is not None and self.settings.winfo_exists()

    def settings_visible(self):
        return self.settings_open() and self.settings.winfo_viewable()

    @property
    def show_welcome_on_start(self):
        return (self.prefs.get("welcome_setup_completed") is not True
                or self.prefs.get("show_welcome_on_start") is True)

    @property
    def late_act_guides(self):
        """Guides for Acts 5 and 6: on unless the player chose to play the end of the story unspoiled."""
        return self.prefs.get("late_act_guides") is not False

    @property
    def late_act_choice_open(self):
        return not isinstance(self.prefs.get("late_act_guides"), bool)

    def story_state(self, state):
        return state if self.late_act_guides else without_late_acts(state)

    @property
    def second_character(self):
        """Second character mode: campaign steps the account already unlocked drop out of the guide."""
        return getattr(self, "prefs", {}).get("second_character") is True

    def set_second_character(self, enabled):
        self.save_preferences(second_character=bool(enabled))
        self.checklist = self.confirmed_checklist(server.checklist_snapshot(self.state))
        if self.current is not None:
            self.current.live_tracker_context = None
            self.current.refresh_guide()

    def set_late_act_guides(self, enabled):
        self.save_preferences(late_act_guides=bool(enabled))
        self.sync_state()
        if self.current is not None:
            self.current.refresh_guide()

    def ask_late_act_guides(self, on_done=None):
        """Ask once, after the welcome and before the tutorial, whether Acts 5 and 6 get guides; then on_done."""
        english = self.language == "en"
        title = "Acts 5 and 6" if english else "Akt 5 und 6"
        message = ("Acts 5 and 6 tell the end of the story. Do you want guides with areas, quests and routes for "
                   "these acts, or would you rather experience the ending spoiler-free?\n\nYou can change this "
                   "any time in the settings under Campaign display." if english else
                   "Akt 5 und 6 erzählen das Ende der Geschichte. Möchtest du für diese Akte Guides mit Gebieten, "
                   "Aufgaben und Routen sehen, oder das Ende lieber spoilerfrei selbst erleben?\n\nDu kannst das "
                   "jederzeit in den Einstellungen unter Kampagnenanzeige ändern.")
        prompt = self.show_prompt(title, message, accept="Enable guides" if english else "Guides aktivieren",
                                  cancel="Play spoiler-free" if english else "Spoilerfrei spielen", wait=False)

        def answered(event):
            if event.widget is not prompt or self.closed:
                return
            # Closing the question keeps the story unspoiled; the settings switch brings the guides back.
            self.set_late_act_guides(prompt.result is True)
            if on_done is not None:
                self.root.after_idle(on_done)

        prompt.bind("<Destroy>", answered, add="+")
        return prompt

    def after_late_act_choice(self, on_done):
        """on_done, preceded by the Acts 5 and 6 question while the player has not answered it."""
        if not self.late_act_choice_open:
            return on_done
        return lambda: self.ask_late_act_guides(on_done)

    @property
    def item_check_intro_open(self):
        return self.prefs.get("item_check_intro_seen") is not True and bool(self.keys.get(ITEM_CHECK_ACTION))

    def show_item_check_intro(self, on_done=None):
        """Once, before the tutorial: the key that checks an item's price, with an example; then on_done."""
        from poe2_build_import_interface_controls import PlanPrompt
        from poe2_item_check_intro import build_item_check_example, item_check_texts

        english = self.language == "en"
        key = display_hotkey(self.keys[ITEM_CHECK_ACTION], english)
        title, message = item_check_texts(key, self.language)
        window = self._companion_update_parent().winfo_toplevel()
        looks = self.prompt_looks(window)
        prompt = PlanPrompt(window, looks, title, message, accept="Got it" if english else "Alles klar", width=760,
                            wait=False)
        build_item_check_example(prompt.body, looks, self.theme, self.language, looks.px, key,
                                 font=self.current.ui_font).pack(fill="x", pady=(looks.px(16), 0))
        self.place_prompt(prompt, window)

        def closed(event):
            if event.widget is not prompt or self.closed:
                return
            self.save_preferences(item_check_intro_seen=True)
            if on_done is not None:
                self.root.after_idle(on_done)

        prompt.bind("<Destroy>", closed, add="+")
        return prompt

    def after_item_check_intro(self, on_done):
        """on_done, preceded by the note on the price check key while the player has not seen it."""
        if not self.item_check_intro_open:
            return on_done
        return lambda: self.show_item_check_intro(on_done)

    def after_startup_questions(self, on_done):
        """The Acts 5 and 6 question and the price check note, each while still open, then on_done."""
        return self.after_late_act_choice(self.after_item_check_intro(on_done))

    @property
    def show_tutorial_on_start(self):
        choice = self.prefs.get("show_tutorial_on_start")
        if isinstance(choice, bool):
            return choice
        return self.prefs.get("tutorial_seen_build") != BUILD or self.tutorial_marker.is_file()

    def open_feedback(self):
        webbrowser.open(feedback_url(self.language))

    def pick_client_log(self):
        path = filedialog.askopenfilename(parent=self.settings, title=ui_text("PoE2-Spiel-Log auswählen", self.language),
                                          filetypes=[(ui_text("PoE2-Log", self.language), "Client.txt"), (ui_text("Textdateien", self.language), "*.txt")])
        if path:
            server.set_location_config({"enabled": True, "client_log_path": path})
            self.settings.destroy()
            self.current.flash(ui_text("Spiel-Log gespeichert.", self.language))

    def set_language(self, language):
        if language in LANGUAGES and language != self.language:
            self.save_preferences(language=language)
            self.language = language
            guide = self.current
            selected = guide.lookup_entry
            guide.lookup_entry = None
            if selected and selected.category in ("faq", "constructs"):
                guide.lookup_entry = next((entry for entry in editorial_entries(language)
                                           if entry.category == selected.category
                                           and entry.target["id"] == selected.target["id"]), None)
            elif selected and selected.category == "tips" and selected.url:
                guide.lookup_entry = next((entry for entry in editorial_entries(language)
                                           if entry.category == "tips" and entry.target == selected.target), None)
            elif selected and selected.category == "lexicon":
                group = selected.target["group"]
                if group == "terms":
                    ident = selected.target["row"]["id"]
                    if ident in league_guides() or ident in lineage_sources().locations:
                        term = self.website_lexicon().get(ident)
                        if term:
                            guide.lookup_entry = next(published_terms(language, {ident: term}), None)
                elif group == "nodes" and selected.target["facet"] == "support":
                    guide.lookup_entry = lineage_support_entries(language).get(selected.target["ident"])
            guide._draw_header()
            guide._style_nav_icons()
            guide.update(self.state)
            self._refresh_speedrun_hud()
            self._restyle_build_import_interface()
            self._restyle_runbook_window()
            self._set_jump_list()

    def set_timer(self, enabled):
        self.save_preferences(timer=enabled)
        self.timer_visible = enabled
        if not enabled:
            self.speedrun_details_open = False
        if self.settings_open():
            self.settings.timer_visible.set(enabled)
        self.current.update(self.state)
        self._refresh_speedrun_hud()

    def toggle_speedrun_details(self):
        self.set_speedrun_details(not self.speedrun_details_open)

    def set_speedrun_details(self, enabled):
        self.speedrun_details_open = enabled and self.timer_visible and self.allows("timers")
        self._refresh_speedrun_hud()

    def _refresh_speedrun_hud(self):
        visible = (self.hud_visible and self.speedrun_details_open and self.timer_visible and self.allows("timers")
                   and not self.current.content_hidden)
        if not visible:
            if self.speedrun_hud is not None:
                self.speedrun_hud.hide()
            return
        if self.speedrun_hud is None:
            self.speedrun_hud = SpeedrunHUD(self)
        self.speedrun_hud.refresh(server.speedrun_snapshot(self.state))
        self.speedrun_hud.show()

    @property
    def level_visible(self):
        return self.prefs.get("level_visible") is True

    def set_level_visible(self, enabled):
        self.save_preferences(level_visible=enabled)
        self.current.update(self.state)

    def set_manual_level(self, level):
        server.set_manual_character_level(level)
        self.sync_state()

    def set_auto_boss(self, enabled):
        self.save_preferences(auto_boss=enabled)
        self.auto_boss = enabled

    def set_hud_visibility(self, key, *, names=(), visible):
        if not names:
            self.save_preferences(**{key: visible})
        else:
            hidden = set(self.prefs.get(key, ()))
            if visible:
                hidden.difference_update(names)
            else:
                hidden.update(names)
            self.save_preferences(**{key: sorted(hidden)})
        guide = self.current
        tabs = [name for name, _ in guide._nav_buttons()]
        if guide.guide_section in guide.tabs and guide.guide_section not in tabs:
            guide.select_guide_section(tabs[0] if tabs else "quest")
        if guide.content_hidden and guide.eye_button not in guide._visible_quick_buttons():
            guide.toggle_content()
        guide._layout_controls()
        guide._style_tabs()
        guide._draw_header()
        guide.refresh_guide()

    def set_favorites_enabled(self, enabled):
        """Stars and the favorites list stay off unless chosen; saved favorites survive either way."""
        self.save_preferences(favorites_enabled=enabled)
        self.current.sync_favorite_controls()

    def set_hud_icon_labels(self, enabled):
        self.save_preferences(hud_icon_labels=enabled)
        self.current._style_tabs()
        self.current._draw_header()
        if self.current.guide_section == "build":
            self.current.refresh_guide()
        if self.current.content_hidden:
            guide, layout = self.current, self.current.layout
            guide.window.update_idletasks()
            layout.collapsed_height = guide.shell.winfo_reqheight() + layout.px(10)
            layout.place(layout.x, layout.y, layout.width, layout.collapsed_height)
        self.current._schedule_targets()

    def save_preferences(self, **changes):
        prefs = self.prefs | changes
        # Keep the change for this session even if the file stays locked; the next save writes it again.
        self.prefs = prefs
        temporary = self.prefs_path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(prefs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            replace_file(temporary, self.prefs_path)
        except OSError:
            logging.exception("Einstellungen konnten nicht gespeichert werden.")
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    @property
    def favorites(self):
        stored = self.prefs.get("favorites", {})
        return stored if isinstance(stored, dict) else {}

    def toggle_favorite(self, key, label):
        favorites = self.favorites.copy()
        if key in favorites:
            del favorites[key]
        else:
            favorites[key] = label
        self.save_preferences(favorites=favorites)
        return key in favorites

    def flush_appearance(self):
        self.appearance_save = None
        self.save_preferences()

    def reset_options(self):
        english = self.language == "en"
        title = "Reset settings" if english else "Einstellungen zurücksetzen"
        prompt = ("Restore the factory settings for Runbook?" if english
                  else "Möchtest du die Werkseinstellungen des Runbooks wiederherstellen?")
        if not self.ask(title, prompt, parent=self.settings, accept="Reset" if english else "Zurücksetzen",
                        danger=True):
            return
        self.settings.destroy()
        self.set_second_monitor_mode(False)
        self.set_price_check_only(False)
        self.set_hud_layout("standard")
        self.set_top_bar_edge("top")
        self.set_vertical_page_height("compact")
        background, accents, intensity = THEME_APPEARANCE[DEFAULT_THEME]
        self.keys = {action: default for action, (_, default) in HUD_HOTKEYS.items()}
        self.prefs.pop(HUD_HEIGHT_LIMIT, None)
        self.prefs.pop("endgame_height_limit", None)
        self.prefs.pop("background_blur", None)
        self.prefs.pop("menu_background", None)
        self.prefs.pop("collapsed_town_tips", None)
        self.prefs.pop("campaign_context_tips", None)
        for key in ("hide_when_panels_open", "collapse_panels", "collapse_controller_menu"):
            self.prefs.pop(key, None)
        self.save_preferences(hotkeys=self.keys, language="hybrid", hidden_sections=[], checklist_enabled=True,
                              theme=DEFAULT_THEME, beginner_theme=DEFAULT_THEME, font_style=DEFAULT_FONT_STYLE,
                              red_green_aid=False,
                              auto_boss=True, timer=False, level_visible=False, transparency=0,
                              collapse_in_hubs=False, hide_in_hubs=False, mouse_passthrough_when_locked=False,
                              collapse_when_panels_open=True, game_panel_modes={}, endgame_map_visibility="collapse",
                              boss_fight_visibility="visible",
                              card_background=background, beginner_card_background=background,
                              card_accents=accents, color_intensity=intensity,
                              focus_detail_mode=None,
                              campaign_book=False, focus_detail_checklist=False,
                              checklist_fold_completed=True, checklist_hide_completed=False,
                              hidden_hud_tabs=[], hidden_search_bars=[], shown_vertical_search_bars=[],
                              hidden_hud_quick=[], hud_quick_visible=True, hud_icon_labels=False,
                              favorites_enabled=False)
        self._sync_profile_theme()
        self.language, self.checklist_enabled, self.auto_boss, self.timer_visible = "hybrid", True, True, False
        self.speedrun_details_open = False
        self._sync_game_panels()
        self._sync_hub_content(server.get_location_status())
        if self.hud_visible:
            self.current.set_click_mode(self.click_through)
        if self.native:
            self.native.configure_hotkeys(self._active_bindings(timer_bindings(self.keys)))
        guide, layout = self.current, self.current.layout
        layout.reset_top_bar_geometry()
        layout.reset_second_monitor_geometry()
        layout.scale = 100
        layout._resize_fonts()
        layout.place(layout.x, layout.y, layout.px(HUD_SIZE[0]), layout.px(HUD_SIZE[1]))
        guide.apply_theme()
        guide._schedule_targets()
        if self.native:
            self.native.set_opacity(guide.window, 255)
        else:
            guide.window.attributes("-alpha", 1)
        layout.save()
        self.set_mode(DEFAULT_GUIDE_MODE)
        self.open_settings()

    def save_hotkeys(self, fields):
        keys = {action: entry.get().strip() for action, entry in fields.items()}
        try:
            parsed = timer_bindings(keys, lambda text: ui_text(text, self.language))
            if not getattr(self.native, "controller_hotkeys", False) and (pad := next(
                    (keys[action] for action, binding in parsed.items() if is_pad_binding(binding)), None)):
                # Only the Windows backend reads a controller: elsewhere the key would be saved and do nothing.
                raise ValueError(ui_text("Controller-Knöpfe gehen als Kürzel bisher nur unter Windows: {key}",
                                         self.language).format(key=pad))
            bindings = self._active_bindings(parsed)
            if self.native:
                self.native.configure_hotkeys(bindings, strict=True)
            try:
                # Saved keys are the player's choice: the key migration of older profiles never runs again.
                self.save_preferences(hotkeys=keys, item_check_key_default=True, item_check_key_alt=True)
            except OSError:
                if self.native:
                    self.native.configure_hotkeys(self._active_bindings(timer_bindings(self.keys)))
                raise
        except HotkeyRegistrationError as error:
            message = ui_text(str(error), self.language).format(key=keys.get(error.action, ""))
            self.inform(ui_text("Hotkeys", self.language), message, parent=self.settings)
            return
        except (OSError, ValueError) as error:
            self.inform(ui_text("Hotkeys", self.language), str(error), parent=self.settings)
            return
        self.keys = keys
        self.current.refresh_guide()
        self.current.flash(ui_text("Hotkeys gespeichert", self.language))

    def control_timer(self, action):
        clock = server.run_timer(action)
        if not self.timer_visible:
            self.set_timer(True)
        self.sync_state()
        if action == "reset":
            labels = ("Timer zurückgesetzt", "Timer reset")
        elif action == "finish":
            labels = ("Lauf beendet", "Run finished")
        elif clock["status"] == "live":
            labels = ("Timer läuft", "Timer running")
        else:
            labels = ("Timer pausiert", "Timer paused")
        self.current.flash(labels[self.language == "en"])

    def control_boss_timer(self):
        if self.boss_started is None:
            self.boss_started = time.monotonic()
            self.boss_seconds = 0
            self.current.flash("Boss-Zeit läuft")
        else:
            self.boss_seconds = time.monotonic() - self.boss_started
            self.boss_started = None
            self.current.flash(f"Boss-Zeit {format_time(self.boss_seconds)}")
        self.current.update(self.state)

    def close(self):
        if self.closed:
            return
        if self.build_import_interface is not None and self.build_import_interface.window.winfo_exists():
            self.build_import_interface.close()
            if self.build_import_interface.window.winfo_exists():
                return
        self.closed = True
        self.game_panels.close()
        self.term_tips.stop()
        if self.speedrun_hud is not None:
            self.speedrun_hud.close()
        if self.welcome is not None:
            self.welcome.destroy()
        if self.appearance_save:
            self.root.after_cancel(self.appearance_save)
            self.flush_appearance()
        for job in (self.hotkey_job, self.update_job, self.panel_job, self.item_copy_job, self.search_focus_job,
                    self.stream_job, self.price_settle_job):
            if job:
                self.root.after_cancel(job)
        self.current.close()
        self.root.destroy()

    def finish_startup(self):
        if self.closed:
            return
        if not self.visible and not self.price_check_only:
            self.toggle_visibility()
        if IS_WINDOWS:
            self._open_taskbar_window()
            self._set_jump_list()
        if show_tray_icon := getattr(self.native, "show_tray_icon", None):
            try:
                show_tray_icon(self.root, self.brand_image, self.recover, self._open_tray_menu,
                               icon=str(BASE_DIR / "runbook.ico"))
            except (OSError, tk.TclError):
                logging.warning("Tray-Symbol konnte nicht angelegt werden.", exc_info=True)
        if self.settings_on_start:
            self.settings_on_start = False
            self.open_settings()
        if self.website_enabled:
            self._await_website(self.website.refresh_in_background())
        if self.guide_check_job is None:
            self.guide_check_job = self.root.after(GUIDE_CHECK_SECONDS * 1000, self._check_website_guides)
        if not self.startup_update_checked:
            self.startup_update_checked = True
            self._sync_appimage_menu_entry()
            self.check_companion_update()
            self.update_check_job = self.root.after(UPDATE_CHECK_SECONDS * 1000, self._check_companion_update_hourly)
        self.term_tips.start()
        self.root.after(1500, self._warm_item_check)

    def _warm_item_check(self):
        """Read the item tables once in the background, so the first "Item prüfen" opens without a wait."""
        if self.closed or self.item_check_warmed or not (self.keys.get(ITEM_CHECK_ACTION)
                                                         or self.keys.get(ITEM_COPY_ACTION)):
            return
        self.item_check_warmed = True
        from poe2_item_actions_ui import warm_item_check
        language = self.language

        def work():
            try:
                warm_item_check(language)
            except Exception:
                logging.warning("Item prüfen: Vorladen fehlgeschlagen.", exc_info=True)

        Thread(target=work, name="item-check-warm", daemon=True).start()

    def _show_startup_tutorial(self):
        self.open_tutorial(on_done=self._finish_startup_after_tutorial, startup=True)

    def _finish_startup_after_tutorial(self):
        if self.closed:
            return
        try:
            self.save_preferences(tutorial_seen_build=BUILD)
            self.tutorial_marker.unlink(missing_ok=True)
        except OSError:
            logging.exception("Tutorial-Status konnte nicht gespeichert werden.")
        self.finish_startup()

    def run(self):
        next_step = self._show_startup_tutorial if self.show_tutorial_on_start else self.finish_startup
        if self.show_welcome_on_start:
            # The welcome asks the Acts 5 and 6 question and shows the price check note once it closes.
            self.root.after_idle(lambda: self.open_welcome(on_done=next_step, startup=True))
        else:
            self.root.after_idle(self.after_startup_questions(next_step))
        self.root.mainloop()


def dialog_beside(area, avoid, size, current):
    """Where a dialog of size fits in area clear of the avoid rectangle; current if it already is."""
    left, top, right, bottom = area
    width, height = size
    x, y = current

    def clear(spot_x, spot_y):
        return (spot_x + width <= avoid[0] or spot_x >= avoid[2] or spot_y + height <= avoid[1]
                or spot_y >= avoid[3])

    if clear(x, y):
        return current
    room_left, room_right = avoid[0] - left, right - avoid[2]
    if max(room_left, room_right) >= width:
        y = max(top, min(bottom - height, y))
        if room_right >= room_left:
            return avoid[2] + (room_right - width) // 2, y
        return left + (room_left - width) // 2, y
    room_top, room_bottom = avoid[1] - top, bottom - avoid[3]
    if max(room_top, room_bottom) >= height:
        x = max(left, min(right - width, x))
        if room_bottom >= room_top:
            return x, avoid[3] + (room_bottom - height) // 2
        return x, top + (room_top - height) // 2
    return current


def _rotate_log(path, limit=ERROR_LOG_LIMIT):
    """Keep one previous log as <name>.alt.txt once the log exceeds the limit."""
    try:
        if path.stat().st_size > limit:
            os.replace(path, path.with_name(f"{path.stem}.alt{path.suffix}"))
    except OSError:
        # Missing log, or the previous guide still holds it open: keep appending.
        pass


class RepeatedLogFilter(logging.Filter):
    """Keeps overlay_fehler.txt small when one error repeats in a fast loop: the first few of each kind per
    minute are written, the rest only counted and named with the next one written after that minute."""

    WINDOW, LIMIT = 60.0, 3

    def __init__(self):
        super().__init__()
        self.lock = Lock()
        self.seen = {}  # (level, place, message, error type) -> (start of the minute, count)

    def filter(self, record):
        kind = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else ""
        key = (record.levelno, record.pathname, record.lineno, record.getMessage()[:200], kind)
        now = time.monotonic()
        with self.lock:
            start, count = self.seen.get(key, (now, 0))
            if now - start >= self.WINDOW:
                if count > self.LIMIT:
                    record.msg = f"{record.msg} [{count - self.LIMIT} gleiche Meldungen davor nicht protokolliert]"
                start, count = now, 0
            if len(self.seen) > 512:
                self.seen.clear()
            self.seen[key] = (start, count + 1)
        return count < self.LIMIT


def runbook_command():
    """Program and arguments that start this Runbook again: the installed program or Python with this script."""
    if getattr(sys, "frozen", False):
        return sys.executable, ""
    python = Path(sys.executable)
    windowed = python.with_name("pythonw.exe")
    if python.name.lower() == "python.exe" and windowed.exists():
        python = windowed  # no console window
    return str(python), f'-E -B "{Path(__file__).resolve()}"'


def main():
    log = ERROR_LOG
    native = None
    http = None
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        set_app_id()
        _rotate_log(log)
        logging.basicConfig(filename=log, encoding="utf-8", format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
        for handler in logging.getLogger().handlers:
            handler.addFilter(RepeatedLogFilter())
        # The taskbar button's tasks: settings and quit go to the running Runbook; quit starts none.
        command = sys.argv[2] if sys.argv[1:2] == ["--runbook"] and len(sys.argv) > 2 else ""
        if command in ("settings", "quit") and (send_command(command) or command == "quit"):
            return 0
        if IS_WINDOWS and INSTALLED_BUILD:
            from plattform.companion_update_windows import update_in_progress

            if sys.argv[1:2] == ["--updated-build"] and sys.argv[2:] != [str(BUILD)]:
                logging.error("Runbook-Update: Installierte Buildnummer passt nicht zur Freigabe.")
                return 2
            if update_in_progress():
                return 0
        native = create_native_overlay()
        if native and not native.claim():
            return 0
        http = server.start_local_server(DATA_DIR, port=server.PORT, allow_alternate_port=True)
        overlay = StandaloneOverlay(http, DATA_DIR, native)
        overlay.settings_on_start = command == "settings"
        logging.info("%s %s gestartet.", APP_NAME, BUILD_LABEL)
        overlay.run()
        return 0
    except Exception as error:
        logging.exception("%s konnte nicht starten.", APP_NAME)
        messagebox.showerror(f"{TITLE} · {BUILD_LABEL}", f"{error}\n\nDiagnose: {log}")
        return 1
    finally:
        if http:
            http.stop()
        if native:
            native.close()


if __name__ == "__main__":
    raise SystemExit(main())
