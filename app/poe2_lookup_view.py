"""Search in the HUD: search bar, filters, page tabs, start page tiles, FAQ, and result rows."""

from __future__ import annotations

import re
import tkinter as tk
import webbrowser
from dataclasses import replace as dataclass_replace
from itertools import chain
from threading import Thread
from tkinter import ttk

import server
from poe2_affix_ui import AffixBrowser, render_affix_tip, render_affix_tool
from poe2_build_art import build_icon
from poe2_campaign_bonuses import CAMPAIGN_BONUS_PAGE, CAMPAIGN_BONUSES
from poe2_companion_ui import build_class_photo, build_classes, build_entry_class
from poe2_crafting_helper import render_craft_helper
from poe2_endgame_atlas_ui import ATLAS_TABS
from poe2_game_settings_ui import render_game_settings
from poe2_hotkeys import HUD_HOTKEYS
from poe2_item_sheet import FACT_LABELS, ItemSheet, prose_paragraphs
from poe2_language import CATALOG, LANGUAGES, boss_text, display_label, ui_text
from poe2_lexicon import league_guides
from poe2_lexicon_ui import (
    LEAGUE_VISUALS, LexiconBrowser, RUNBOOK_ACTIONS_LABEL, WEB_ACTIONS_LABEL, WEB_ENTRY_LABEL, _native_guide,
    gem_attribute_badges, lexicon_entry_visual, render_lexicon,
)
from poe2_market import MARKET_ICONS, MARKET_SEARCH_SCOPES, MARKET_TYPES, market_category_league
from poe2_overlay_base import (
    ATLAS_SLOT_ART, BUILD_CLASS_ATTRIBUTES, BUILD_IMPORT_ACCENT, DANGER, GUIDE_BLUE, HUD_TABS, LOOKUP_MENU_AREAS,
    LOOKUP_SEARCH_FILTERS, LOOKUP_VISUALS, MUTED, PAGE_TAB_LIMIT, PageTab, SEARCH_BAR_SECTIONS, SETTINGS_TABS,
    SUCCESS, SearchOrigin, area_clues, campaign_index, campaign_layout_id, zone_key,
)
from poe2_overlay_controls import AttributeGradientButton, FlowRow, GuideSearchEntry
from poe2_overlay_lookup import (
    AFFIX_TIPS, CATEGORIES, FAQ_TOPICS, GAME_SETTINGS_GUIDE, GEM_ATTRIBUTE_BADGES, PAGE_SIZE, QUERY_LIMIT,
    SHORTCUT_TOPICS, construct_catalog, editorial_entries, find_entries, game_settings_guide, lookup_alternate_title,
    favorite_key, favorite_path, lookup_entries, lookup_favorite_path, lookup_kind, lookup_tag, make, published_terms,
    search_entries,
    search_filter_selected, shortcut_entries, toggle_search_filter, warm_search_catalogue,
)
from poe2_overlay_theme_art import mix_color
from poe2_pob_converter_ui import POB_CONVERTER, render_pob_converter
from poe2_r18_features import TERM_CATALOG, term_aliases, term_key, term_labels
from poe2_regex_ui import render_regex
from poe2_respec import render_respec
from poe2_stash_tabs import STASH_TABS_FAQ, render_stash_tabs
from poe2_wayfinder import WAYFINDER_QUESTIONS, WAYFINDER_TITLE, wayfinder_tool_url, wayfinder_tour_url
from poe2_website_content import localized_text


class LookupViewMixin:
    """Methods of GuideWindow, kept apart to keep the HUD module readable."""

    def _build_lookup_bar(self):
        bar = self.lookup_bar = tk.Frame(self.shell, bg=self.hud_bg)
        bar.columnconfigure(2, weight=1)
        bar.bind("<Configure>", self._refit_route, add="+")
        self.shell.bind("<Configure>", self._fit_lookup_bar_width, add="+")
        self.lookup_bar_style = None
        self.lookup_favorite = None
        if self.favorites_visible:
            self.lookup_favorite = self.favorite_button(bar, ("menu", "lookup"), "Nachschlagen")
            self.lookup_favorite.grid(row=0, column=4, sticky="e")
        # Classic Tk stipples disabled image buttons, obscuring the muted arrow.
        self.lookup_back = ttk.Button(bar, command=self._search_back, style="LookupBack.TButton", width=0)
        self.lookup_back.grid(row=0, column=0, sticky="ns", padx=(0, self.layout.px(2)))
        self.lookup_home = self.small_button(bar, "", self._search_home)
        self.lookup_home.grid(row=0, column=1, sticky="ns", padx=(0, self.layout.px(2)))
        self.lookup_input = GuideSearchEntry(bar, textvariable=self.lookup_draft, width=1)
        self.lookup_input.grid(row=0, column=2, sticky="nsew")
        self.lookup_placeholder = tk.Label(self.lookup_input, anchor="w", cursor="xterm", bd=0, padx=0)
        self.lookup_placeholder.bind("<Button-1>", lambda _: self.lookup_input.focus_force())
        self.lookup_input.bind("<FocusIn>", self._sync_lookup_placeholder)
        self.lookup_input.bind("<FocusOut>", self._sync_lookup_placeholder)
        self.lookup_input.bind("<Return>", self._submit_lookup)
        self.lookup_input.bind("<KP_Enter>", self._submit_lookup)
        self.lookup_input.bind("<Escape>", self._clear_lookup)
        self.lookup_search = self.small_button(bar, "", self._submit_lookup)
        self.lookup_search.grid(row=0, column=3, sticky="ns", padx=(self.layout.px(2), 0))
        self.lookup_hide = self.small_button(bar, "", self._hide_lookup_bar)
        self.lookup_hide.grid(row=0, column=4, sticky="ns", padx=(self.layout.px(2), 0))
        self.lookup_draft.trace_add("write", self._sync_lookup_placeholder)
        self.lookup_draft.trace_add("write", self._queue_lookup_preview)

    @property
    def search_bar_section(self):
        return "notes" if self.notes_open else self.active_guide_tab

    def _hide_lookup_bar(self):
        self.app.set_search_bar_visible(self.search_bar_section, False)

    def _sync_lookup_placeholder(self, *_):
        if self.lookup_draft.get() or self.lookup_input.focus_get() is self.lookup_input:
            self.lookup_placeholder.place_forget()
        else:
            self.lookup_placeholder.place(x=self.layout.px(6), rely=.5, anchor="w")

    def _fit_lookup_bar_width(self, event=None):
        if self.lookup_bar.winfo_manager() != "grid":
            return
        inset = 0
        if self.desktop_mode:
            px = self.layout.px
            width = event.width if event is not None else self.shell.winfo_width()
            inset = max(px(8), (width - px(340)) // 5)
        if self.lookup_bar.grid_info()["padx"] != inset:
            self.lookup_bar.grid_configure(padx=inset)

    def _lookup_controls(self):
        bar = self.lookup_bar
        section = self.search_bar_section
        if self.welcome_sample or self.content_hidden or not self.app.search_bar_visible(section):
            bar.grid_remove()
            self._undock_header_bar(bar)
            return
        lookup = section == "lookup"
        show_back = self._search_back_action() is not None
        show_filters = (self.desktop_mode and self.guide_section == "lookup" and lookup
                        and self.lookup_category == "all" and self.lookup_entry is None)
        px, theme = self.layout.px, self.theme
        english = self.app.language == "en"
        home_labels = ("Startseite", "Home")
        if self.search_origin is not None:
            target = "notes" if self.search_origin.notes else self.search_origin.section
            labels = SEARCH_BAR_SECTIONS.get(target, ("Boss-Guide", "Boss guide"))
            home_labels = f"{labels[0]} wieder öffnen", f"Return to {labels[1]}"
        can_hide = self.experience_level != "first_steps"
        # The vertical HUD shows the bar in the header's free middle, like the campaign's objective.
        in_header = self.showing_vertical_reader_close and not show_filters
        style = (section, show_back, show_filters, can_hide, self.desktop_mode, in_header, self.lookup_query, home_labels,
                 english, self.app.font_style, theme, self.hud_bg, self.layout.dpi, self.layout.scale, self.layout.content_scale)
        if self.lookup_favorite is not None:
            if lookup:
                self.lookup_favorite.grid()
                self.update_favorite_button(self.lookup_favorite, *self._lookup_favorite())
            else:
                self.lookup_favorite.grid_remove()
        if style == self.lookup_bar_style and bar.winfo_manager():
            return
        self.lookup_bar_style = style
        if in_header:
            self._dock_header_bar(bar)
        else:
            self._undock_header_bar(bar)
            bar.grid(row=3, column=0, sticky="ew", pady=(0, px(3)))
            self._fit_lookup_bar_width()
        bar.configure(bg=self.hud_bg)
        if lookup or not can_hide:
            self.lookup_hide.grid_remove()
        else:
            self.lookup_hide.grid()
        self.lookup_back.configure(command=self._search_back, state="normal" if show_back else "disabled",
                                   cursor="hand2" if show_back else "arrow", takefocus=show_back)
        self._style_search_entry(self.lookup_input)
        self.lookup_input.configure(font=self.ui_font(10))
        self.lookup_input.grid_configure(ipady=px(7 if self.desktop_mode else 3))
        self.lookup_placeholder.configure(text="Search Runbook" if english else "Runbook durchsuchen",
                                          bg=theme.field_color, fg=mix_color(theme.text, theme.field_color, .27),
                                          font=self.ui_font(10 if self.desktop_mode else 9))
        self._sync_lookup_placeholder()
        size = self._icon_pixels(17 if self.desktop_mode else 15)
        back_style = self.lookup_back.cget("style")
        control_style = ttk.Style(self.lookup_back)
        skin = theme.control
        muted = mix_color(theme.text, skin, .58)
        hover = mix_color(skin, theme.text, .10)
        control_style.configure(back_style, background=skin, bordercolor=theme.edge, lightcolor=skin, darkcolor=skin,
                                focuscolor=theme.text, relief="flat", padding=(px(6), px(2)))
        control_style.map(back_style, background=[("disabled", skin), ("pressed", hover), ("active", hover)],
                          lightcolor=[("disabled", skin)], darkcolor=[("disabled", skin)],
                          bordercolor=[("disabled", theme.edge)], relief=[("pressed", "flat")])
        self._set_hud_icon(self.lookup_back, "back", size, theme.text if show_back else muted)
        back_icon = self.lookup_back.hud_icon
        self.lookup_back.configure(text="← Back" if english else "← Zurück", compound="image",
                                   image=(back_icon, "disabled", back_icon))
        for button, icon, de, en in ((self.lookup_home, "home", *home_labels),
                                     (self.lookup_search, "lookup", "Suchen", "Search"),
                                     (self.lookup_hide, "eye_off", "Suchleiste hier ausblenden", "Hide search on this page")):
            ink = theme.accent if icon == "lookup" else theme.text
            self._set_hud_icon(button, icon, size, ink)
            button.configure(text=en if english else de, compound="none", **self._button_colors(),
                             width=size + 2 * px(5), height=size + 2 * px(2), padx=0, pady=0)
        if show_filters:
            self._show_lookup_search_filters()
        elif self.lookup_filter_controls is not None:
            self.lookup_filter_controls.grid_remove()

    def _show_lookup_search_filters(self):
        english = self.app.language == "en"
        px, theme = self.layout.px, self.theme
        if self.lookup_filter_controls is None:
            self.lookup_filter_controls = tk.Frame(self.lookup_bar)
            self.lookup_filter_toolbar = tk.Frame(self.lookup_filter_controls)
            self.lookup_filter_toolbar.pack(fill="x")
            self.lookup_filter_toolbar.columnconfigure(1, weight=1)
            self.lookup_filter_toggle = self.small_button(
                self.lookup_filter_toolbar, "", self._toggle_lookup_search_filters)
            self.lookup_filter_toggle.grid(row=0, column=0, sticky="nw")
            self.lookup_filter_mode_row = FlowRow(self.lookup_filter_toolbar, bg=self.hud_bg)
            self.lookup_filter_choices = FlowRow(self.lookup_filter_controls, bg=self.hud_bg)
            self.lookup_filter_modes = {
                operator: self.small_button(self.lookup_filter_mode_row, "",
                                            lambda operator=operator: self._set_lookup_filter_operator(operator))
                for operator in ("#", "!")
            }
            self.lookup_filter_buttons = {
                scope: self.small_button(self.lookup_filter_choices, "", lambda scope=scope: self._apply_lookup_filter(scope))
                for scope, *_ in LOOKUP_SEARCH_FILTERS
            }
        controls = self.lookup_filter_controls
        controls.configure(bg=self.hud_bg)
        controls.grid(row=1, column=0, columnspan=7, sticky="ew", pady=(px(3), 0))
        self.lookup_filter_toolbar.configure(bg=self.hud_bg)
        arrow = "▾" if self.lookup_filters_open else "▸"
        font = self.ui_font(9, "bold")
        self.lookup_filter_toggle.configure(
            text=f"{arrow} {'Filters' if english else 'Filter'}",
            font=font, **{
                **self._button_colors(),
                "fg": theme.accent,
                "bg": mix_color(theme.control, theme.accent, .16 if self.lookup_filters_open else .08),
            })
        modes, choices = self.lookup_filter_mode_row, self.lookup_filter_choices
        if not self.lookup_filters_open:
            modes.grid_remove()
            choices.pack_forget()
            return
        modes.configure(bg=self.hud_bg)
        modes.grid(row=0, column=1, sticky="ew", padx=(px(8), 0))
        choices.configure(bg=self.hud_bg)
        choices.pack(fill="x", pady=(px(5), 0))

        def style(button, label, accent, active):
            colors = self._button_colors()
            colors.update(activeforeground=theme.text, highlightcolor=theme.text,
                          relief="flat", overrelief="flat", bd=0)
            if accent:
                colors.update(
                    fg=accent, bg=mix_color(theme.control, accent, .27 if active else .10),
                    activebackground=mix_color(theme.control, accent, .34), activeforeground=accent,
                    highlightbackground=accent if active else mix_color(theme.edge, accent, .44),
                )
            button.configure(text=label, font=font, **colors)

        operators = {"#": self.section_color(SUCCESS), "!": self.section_color(DANGER)}
        for operator, label in (("#", "+ Include" if english else "+ Einschließen"),
                                ("!", "− Exclude" if english else "− Ausschließen")):
            style(self.lookup_filter_modes[operator], label, operators[operator], operator == self.lookup_filter_operator)
        for scope, de, en, icon in LOOKUP_SEARCH_FILTERS:
            button = self.lookup_filter_buttons[scope]
            selected = search_filter_selected(self.lookup_query, scope)
            prefix = "+ " if selected == "#" else "− " if selected == "!" else ""
            style(button, prefix + (en if english else de), operators.get(selected), bool(selected))
            self._set_hud_icon(button, icon, self._icon_pixels(15), theme.text)
            button.configure(compound="left")
        modes.reflow()
        choices.reflow()

    def _toggle_lookup_search_filters(self):
        self.lookup_filters_open = not self.lookup_filters_open
        self._show_lookup_search_filters()
        self._refit_route()

    def _set_lookup_filter_operator(self, operator):
        self.lookup_filter_operator = operator
        self._show_lookup_search_filters()

    def _apply_lookup_filter(self, scope):
        query = self.lookup_draft.get()
        updated = toggle_search_filter(query, scope, self.lookup_filter_operator)
        if updated != query:
            self._set_lookup(query=updated)

    def _style_search_entry(self, entry):
        theme = self.theme
        entry.configure(bg=theme.field_color, fg=theme.text, insertbackground=theme.text,
                        selectbackground=theme.selection_color, selectforeground=theme.selection_text,
                        font=self.ui_font(11), bd=1, relief="flat", highlightthickness=1,
                        highlightbackground=theme.edge, highlightcolor=theme.accent)

    def _boss_favorite(self):
        ident = self.companion.boss_id
        boss = next((row for row in self.companion.data.get("bosses", ()) if row["id"] == ident), None)
        return ("boss", ident), boss_text(boss, self.display_language)["name"] if boss else ident

    def _lookup_favorite(self):
        language = self.display_language
        category = self.lookup_category
        if self.guide_section == "boss":
            return self._boss_favorite()
        if self.lookup_entry:
            return lookup_favorite_path(self.lookup_entry), self.lookup_entry.title
        if self.lookup_campaign_result and self.lookup_choice:
            act, area = self.lookup_choice
            name = CATALOG.get("areas", {}).get(area, {}).get(language, area)
            return ("campaign", act, area), name
        if self.campaign_bonuses_open:
            return ("lookup", "campaign", CAMPAIGN_BONUS_PAGE), display_label(CAMPAIGN_BONUSES, language)
        if category == "faq" and self.lookup_subcategory in FAQ_TOPICS:
            topic = self.lookup_subcategory
            return ("lookup", "faq", topic), display_label(FAQ_TOPICS[topic][0], language)
        if category != "all" and category in CATEGORIES:
            return ("lookup", category), display_label(CATEGORIES[category], language)
        return ("menu", "lookup"), HUD_TABS["lookup"][language == "en"]

    def inline_search(self, parent, title, initial, on_submit, *, home=None, back=None, compact=False):
        english = self.app.language == "en"
        row = tk.Frame(parent, bg=parent.cget("background"))
        row.pack(fill="x", pady=(self.layout.px(3), self.layout.px(4)))
        column = int(home is not None)
        row.columnconfigure(column, weight=1)
        if not compact:
            tk.Label(row, text=title, bg=row.cget("background"), fg=self.theme.accent,
                     anchor="w", font=self.ui_font(9, "bold")).grid(
                row=0, column=0, columnspan=column + 3, sticky="ew")
        if home is not None:
            navigation = tk.Frame(row, bg=row.cget("background"))
            navigation.grid(row=1, column=0, sticky="ns", padx=(0, self.layout.px(3)))
            button = self.small_button(navigation, "", home)
            self._style_home_button(button)
            button.pack(side="left", fill="y")
            if back is not None:
                self.small_button(navigation, "← Back" if english else "← Zurück", back).pack(
                    side="left", fill="y", padx=(self.layout.px(3), 0))
        field_surface = None
        if compact:
            theme, px = self.theme, self.layout.px
            field_surface = self.card_shell(row, fill=theme.field_color, radius=px(4), inset=px(2))
        field = GuideSearchEntry(field_surface.body if field_surface else row, width=1)
        self._style_search_entry(field)
        if compact:
            field.configure(bg=field_surface.fill, font=self.ui_font(10), highlightthickness=0, bd=0)
        field.insert(0, initial)
        if field_surface:
            field.pack(fill="x", padx=px(5), ipady=px(4))
            field_surface.grid(row=1, column=column, sticky="nsew")
            field.bind("<FocusIn>", lambda _: field_surface.set_colors(border=theme.accent), add="+")
            field.bind("<FocusOut>", lambda _: self.set_card_shell(field_surface, border=theme.edge), add="+")
        else:
            field.grid(row=1, column=column, sticky="nsew", ipady=self.layout.px(2))
        if compact:
            background = field.cget("bg")
            hint_color = mix_color(self.theme.field_color, self.theme.text, .72)
            placeholder = tk.Label(field, text=title, anchor="w", cursor="xterm", bd=0, padx=0,
                                   bg=background, fg=hint_color, font=field.cget("font"))

            def sync_placeholder(event=None):
                if field.get() or field.focus_get() is field:
                    placeholder.place_forget()
                else:
                    placeholder.place(x=self.layout.px(5), rely=.5, anchor="w")

            placeholder.bind("<Button-1>", lambda _: field.focus_force())
            field.bind("<FocusIn>", sync_placeholder, add="+")
            field.bind("<FocusOut>", sync_placeholder, add="+")
            sync_placeholder()

        def submit(event=None):
            on_submit(field.get().strip())
            return "break"

        def clear(event=None):
            field.delete(0, "end")
            on_submit("")
            return "break"

        field.bind("<Return>", submit)
        field.bind("<KP_Enter>", submit)
        field.bind("<Escape>", clear)
        search_label = "Search" if english else "Suchen"
        if compact:
            search = self._market_choice(row, search_label, submit)
            self._style_market_icon_button(search, "lookup")
            search.market_surface.grid(row=1, column=column + 1, sticky="ns", padx=(self.layout.px(4), 0))
        else:
            self.small_button(row, "Clear" if english else "Leeren", clear).grid(
                row=1, column=column + 2, sticky="ns", padx=(self.layout.px(3), 0))
            self.small_button(row, search_label, submit).grid(
                row=1, column=column + 1, sticky="ns", padx=(self.layout.px(3), 0))
        return field

    def _lookup_nav(self, parent, *, back=None, home=None):
        english = self.app.language == "en"
        row = tk.Frame(parent, bg=self.hud_bg)
        row.pack(fill="x", pady=(0, self.layout.px(4)))
        button = self.small_button(row, "", home or self._lookup_home)
        self._style_home_button(button)
        button.pack(side="left")
        self.small_button(row, "← Back" if english else "← Zurück", back or self._lookup_back).pack(
            side="left", padx=(self.layout.px(3), 0))

    def _style_home_button(self, button):
        px = self.layout.px
        size = self._icon_pixels(18)
        self._set_hud_icon(button, "home", size, self.theme.text)
        button.configure(text="Home" if self.app.language == "en" else "Startseite", compound="none", takefocus=True,
                         **self._button_colors(), width=size + 2 * px(6), height=size + 2 * px(3), padx=0, pady=0)

    def _submit_lookup(self, event=None):
        self._set_lookup_query(self.lookup_draft.get())
        return "break"

    def _warm_search_on_start(self):
        self.search_warmup_job = None
        self._warm_search()

    def _warm_search(self):
        """Start or return the background build of the search catalogue for the current language.

        The main thread never waits for this thread with join(). Garbage collection in the worker can
        release Tk images, and Tk hands that call to the main loop.
        """
        language = self.app.language
        if self.search_warmup is None or self.search_warmup[0] != language:
            worker = Thread(target=warm_search_catalogue, args=(language, self.app.website_lexicon()),
                            name="search-warmup", daemon=True)
            worker.start()
            self.search_warmup = language, worker
        return self.search_warmup[1]

    def _queue_lookup_preview(self, *_):
        if self.lookup_preview_job is not None:
            self.window.after_cancel(self.lookup_preview_job)
            self.lookup_preview_job = None
        if (self.guide_section == "lookup" and self.lookup_category == "all"
                and self.lookup_entry is None and self.lookup_dialog is None and not self.notes_open):
            query = self.lookup_draft.get()[:QUERY_LIMIT].strip()
            preview = query if len(query) >= 2 else ""
            if preview != self.lookup_query:
                self._warm_search()
                self.lookup_preview_job = self.window.after(220, self._preview_lookup_query)

    def _preview_lookup_query(self):
        self.lookup_preview_job = None
        if self._warm_search().is_alive():
            # Building the catalogue here would block typing for over a second. Check again shortly.
            self.lookup_preview_job = self.window.after(50, self._preview_lookup_query)
            return
        if (self.guide_section == "lookup" and self.lookup_category == "all"
                and self.lookup_entry is None and self.lookup_dialog is None and not self.notes_open):
            query = self.lookup_draft.get()[:QUERY_LIMIT].strip()
            if len(query) >= 2:
                self._remember_search_origin()
            self._set_lookup(query=query if len(query) >= 2 else "", preserve_draft=True)

    def _clear_lookup(self, event=None):
        self.lookup_draft.set("")
        if self.guide_section == "lookup" and self.lookup_query and not self.notes_open:
            self._set_lookup_query("")
        return "break"

    def reset_lookup(self):
        self.lookup_search_context = None
        self.build_from_lookup = False
        self.lookup_category, self.lookup_query, self.lookup_choice = "all", "", None
        self.lookup_entry, self.lookup_campaign_result, self.lookup_page = None, False, 0
        self.lookup_subcategory = ""
        self.lookup_faq_overview = False
        self.market_type = self.market_query = ""
        self.market_show_all = False
        self.lookup_history.clear()
        self.game_settings_filter = "", ""
        self.game_settings_expanded.clear()
        self.lexicon = LexiconBrowser(detail_overrides=self.lexicon.detail_overrides)
        self.lookup_draft.set("")

    def _lookup_home(self):
        self.search_origin = None
        self.lookup_launch = None
        if self.lookup_dialog:
            self.lookup_dialog.destroy()
        if self.notes_open:
            self.close_notes(restore_collapse=False)
        self.reset_lookup()
        self.route_canvas.yview_moveto(0)
        if self.guide_section == "lookup":
            self.refresh_guide()
        else:
            self.select_guide_section("lookup")

    def _lookup_state(self):
        return (self.lookup_category, self.lookup_query, self.lookup_entry, self.lookup_page,
                self.lookup_subcategory, self.lookup_choice, self.lookup_campaign_result,
                self.market_type, self.market_query, self.market_show_all, self.lookup_search_context,
                self.lookup_faq_overview)

    def _remember_lookup(self):
        self.lookup_launch = None
        state = self._lookup_state()
        if not self.lookup_history or self.lookup_history[-1] != state:
            self.lookup_history.append(state)

    def _lookup_back(self):
        if not self.lookup_history:
            self._search_home()
            return
        self._restore_lookup_state(self.lookup_history.pop())
        self.refresh_guide()

    def _restore_lookup_state(self, state):
        (self.lookup_category, self.lookup_query, self.lookup_entry, self.lookup_page,
         self.lookup_subcategory, self.lookup_choice, self.lookup_campaign_result,
         self.market_type, self.market_query, self.market_show_all, self.lookup_search_context,
         self.lookup_faq_overview) = state
        if self.lookup_entry and self.lookup_entry.target == GAME_SETTINGS_GUIDE:
            self.lookup_entry = game_settings_guide(self.display_language)
        self.lookup_draft.set(self.lookup_query)
        self.route_canvas.yview_moveto(0)

    def _capture_search_origin(self):
        section = self.guide_section
        tab = self.active_guide_tab
        lookup = campaign = build = atlas = boss = None
        if tab == "lookup":
            lookup = (self._lookup_state(), tuple(self.lookup_history), self.lexicon,
                      self.affix_browser, self.game_settings_filter, self.game_settings_expanded.copy())
        if section == "quest":
            campaign = (self.live_tracker_context, self.live_tracker_section,
                        self.live_tracker_compact_override, self.objective_details)
        if tab == "build":
            panel = self.companion
            build = self.app.build_id, panel.stage_id, panel.build_topic, panel.build_phases_expanded
        if tab == "endgame":
            reader = self.endgame
            fields = ("tab", "page", "details", "focus_title", "stage_index", "progression_topic",
                      "progression_quest_open", "device_goal", "device_mods", "device_city", "quest_index",
                      "quest_chooser", "quest_step", "quest_from_menu", "quest_jump", "quest_category_state", "slot_index",
                      "build_index", "layer_index", "craft_view", "tablet_view", "tablet_index", "tablet_query",
                      "preset_index", "regex_index", "lower_tiers", "farming_open")
            atlas = self.endgame_page, tuple(self.endgame_history), {k: getattr(reader, k) for k in fields}
        if section == "boss":
            boss = self.companion.boss_id, self.boss_return_section
        return SearchOrigin(section, self.notes_open, self.endgame_mode,
                            self._scroll_widget().yview()[0], lookup, campaign, build, atlas, boss)

    def _remember_lookup_launch(self):
        if self.search_origin is None and (self.guide_section != "lookup" or self.notes_open):
            self.lookup_launch = self._capture_search_origin(), self._current_search_context()

    def _remember_search_origin(self):
        if self.search_origin is None:
            if (self.lookup_launch and self.guide_section == "lookup" and self.lookup_category == "all"
                    and not self.lookup_query and self.lookup_entry is None and not self.notes_open):
                self.search_origin, self.lookup_search_context = self.lookup_launch
            else:
                self.search_origin = self._capture_search_origin()
        self.lookup_launch = None

    def _lookup_has_subpage(self):
        return bool(self.lookup_query or self.lookup_category != "all" or self.lookup_entry is not None)

    def _tab_home_action(self):
        if self.notes_open:
            return self.close_notes
        if self.guide_section == "boss":
            return {"lookup": self._lookup_home, "endgame": self._open_endgame_home}.get(
                self.boss_return_section, self._close_boss)
        if self.guide_section == "lookup" and self._lookup_has_subpage():
            return self._lookup_home
        if self.guide_section == "build" and (self.companion.build_topic or self.companion.build_phases_expanded):
            return self.companion._open_build_page
        if self.guide_section == "endgame" and self.endgame_page != "home":
            return self._open_endgame_home
        if self.guide_section == "quest":
            if self.showing_objective_bar:
                return self._toggle_objective_details if self.objective_details else None
            default_tips = (self.live_tracker_section == "Tipps" and self.live_tracker_context
                            and (self._act_one_focus_topic() or self._town_tip_id(self.live_tracker_context[0]) is not None))
            if self.view_mode == "focus" and self.live_tracker_section and not default_tips:
                return lambda: self._toggle_tracker_section(self.live_tracker_section)
        return None

    def _search_back_action(self):
        if self.notes_open:
            return self.close_notes
        if self.guide_section == "boss":
            return self._close_boss
        if self.guide_section == "lookup" and (
                self.lookup_history or self._lookup_has_subpage() or self.search_origin is not None):
            return self._lookup_back
        if self.guide_section == "build" and self.build_from_lookup:
            return lambda: self.select_guide_section("lookup")
        if self.guide_section == "endgame" and (
                self.endgame_page != "home" or self.endgame_history or self.endgame_from_lookup):
            return self._back_from_endgame
        return self._tab_home_action()

    def _search_back(self):
        if action := self._search_back_action():
            action()

    def _search_home(self):
        origin = self.search_origin
        self.search_origin = None
        self.lookup_launch = None
        if origin is None or not self.section_available(origin.section):
            if action := self._tab_home_action():
                action()
            return
        self._apply_search_origin(origin)

    def _apply_search_origin(self, origin):
        if self.lookup_dialog:
            self.lookup_dialog.destroy()
        if self.notes_open:
            self.close_notes(restore_collapse=False)
        self.reset_lookup()
        self.endgame_mode = origin.endgame_mode and self.section_available("endgame")
        self.endgame_from_lookup = False
        if origin.lookup is not None:
            state, history, lexicon, affixes, settings_filter, expanded = origin.lookup
            if self.lookup_category_available(state[0]) and (state[2] is None or self.lookup_entry_available(state[2])):
                self.lookup_history[:] = history
                self.lexicon, self.affix_browser = lexicon, affixes
                self.game_settings_filter, self.game_settings_expanded = settings_filter, expanded
                self._restore_lookup_state(state)
        if origin.campaign is not None:
            context, heading, compact, detail = origin.campaign
            checks = self.app.checklist
            zone = self.app.state.get("progress", {}).get("currentAct", "")
            if context and context[:3] == (zone_key(zone), checks["character"], checks["runId"]):
                self.live_tracker_context = context
                self.live_tracker_section = heading
                self.live_tracker_compact_override = compact
                self.objective_details = detail
        if origin.build is not None:
            key, stage, topic, expanded = origin.build
            if key != self.app.build_id and (not key or any(b["id"] == key for b in self.companion.available_builds())):
                self.app.select_build(key)
            self.companion.build_id = key
            self.companion.stage_id, self.companion.build_topic = stage, topic
            self.companion.build_phases_expanded = expanded
        if origin.atlas is not None:
            self.endgame_page, history, fields = origin.atlas
            self.endgame_history[:] = history
            for key, value in fields.items():
                setattr(self.endgame, key, value)
            self.endgame.invalidate()
        if origin.boss is not None:
            self.companion.boss_id, self.boss_return_section = origin.boss
        self.guide_section = origin.section
        self._layout_controls()
        self._style_tabs()
        # A staged page is shown later; it takes over the stored position instead of the top.
        self.restore_route_scroll = origin.scroll
        try:
            self.refresh_guide()
        finally:
            self.restore_route_scroll = None
        if origin.notes:
            self.toggle_notes()
        self._scroll_widget().yview_moveto(origin.scroll)

    def _page_tab_title(self):
        language = self.display_language
        english = language == "en"
        if self.notes_open:
            return SEARCH_BAR_SECTIONS["notes"][english]
        section = self.guide_section
        if section == "lookup":
            if self.lookup_entry is not None:
                return self.lookup_entry.title
            if self.lookup_category == "market" and self.market_type in MARKET_TYPES:
                return display_label(MARKET_TYPES[self.market_type], language)
            if self.lookup_query:
                return f"“{self.lookup_query}”" if english else f"„{self.lookup_query}“"
            if self.campaign_bonuses_open:
                return display_label(CAMPAIGN_BONUSES, language)
            if self.lookup_category in CATEGORIES:
                return display_label(CATEGORIES[self.lookup_category], language)
        elif section == "boss":
            boss = next((boss for boss in self.companion.data.get("bosses", ())
                         if boss["id"] == self.companion.boss_id), None)
            if boss:
                return boss_text(boss, self.app.language)["name"]
        elif section == "endgame":
            if self.endgame.focus_title:
                return self.endgame.focus_title
            if self.endgame_page in ATLAS_TABS:
                return display_label(ATLAS_TABS[self.endgame_page][0], language)
        elif section == "build":
            build = self.companion.current_build()
            if build:
                return build["name"]
        elif section == "quest":
            return self.area_name or display_label(CATEGORIES["campaign"], language)
        return SEARCH_BAR_SECTIONS.get(section, ("", ""))[english]

    def _sync_page_tabs(self):
        bar = self.page_tab_bar
        if not (self.desktop_mode and not self.content_hidden and self.welcome_sample is None):
            if bar.winfo_manager():
                bar.grid_remove()
            return
        tabs = self.page_tabs
        tabs[self.page_tab_index] = tabs[self.page_tab_index]._replace(title=self._page_tab_title())
        if not bar.winfo_manager():
            bar.grid(row=1, column=0, sticky="ew", pady=(0, self.layout.px(4)))
        width = bar.winfo_width()
        signature = (tuple(tab.title for tab in tabs), self.page_tab_index, width, self.theme, self.hud_bg,
                     self.menu_surface, self.layout.dpi, self.layout.scale, self.app.font_style, self.display_language)
        if signature != self.page_tab_signature:
            self.page_tab_signature = signature
            self._draw_page_tabs(width)

    def _draw_page_tabs(self, width):
        bar = self.page_tab_bar
        for child in bar.winfo_children():
            child.destroy()
        bar.configure(bg=self.hud_bg)
        px, theme = self.layout.px, self.theme
        english = self.display_language == "en"
        font, close_font = self.ui_font(9, "bold"), self.ui_font(10)
        tabs = self.page_tabs
        closable = len(tabs) > 1
        gap = px(3)
        height = font.metrics("linespace") + px(8)
        add_width = height + gap
        close_width = close_font.measure("×") + px(10) if closable else 0
        slot = min(px(210), max(px(56), (max(1, width) - add_width) // len(tabs) - gap))
        hints = []

        def fit(text):
            limit = max(1, slot - close_width - px(12))
            if font.measure(text) <= limit:
                return text
            while text and font.measure(text + "…") > limit:
                text = text[:-1]
            return text.rstrip() + "…"

        for index, tab in enumerate(tabs):
            active = index == self.page_tab_index
            fill = theme.active if active else self.menu_surface
            color = theme.accent if active else theme.text
            cell = tk.Frame(bar, bg=fill, width=slot, height=height, cursor="hand2")
            cell.pack_propagate(False)
            cell.pack(side="left", padx=(0, gap))
            title = tab.title or HUD_TABS["lookup"][english]
            label = tk.Label(cell, text=fit(title), font=font, bg=fill, fg=color, anchor="w", padx=px(6), cursor="hand2")
            if closable:
                close = tk.Label(cell, text="×", font=close_font, bg=fill, fg=MUTED, padx=px(5), cursor="hand2")
                close.pack(side="right", fill="y")
                close.bind("<Button-1>", lambda _event, index=index: self._close_page_tab(index))
                close.bind("<Enter>", lambda _event, close=close: close.configure(fg=theme.accent))
                close.bind("<Leave>", lambda _event, close=close: close.configure(fg=MUTED))
                hints.append((close, "Close tab" if english else "Tab schließen"))
            label.pack(side="left", fill="both", expand=True)
            for widget in (cell, label):
                widget.bind("<Button-1>", lambda _event, index=index: self._switch_page_tab(index))
                widget.bind("<Button-2>", lambda _event, index=index: self._close_page_tab(index))
            if label.cget("text") != title:
                hints.append((label, title))
        holder = tk.Frame(bar, bg=self.menu_surface, width=height, height=height)
        holder.pack_propagate(False)
        holder.pack(side="left")
        add = tk.Label(holder, text="+", font=self.ui_font(11, "bold"), bg=self.menu_surface,
                       fg=theme.accent if len(tabs) < PAGE_TAB_LIMIT else MUTED, cursor="hand2")
        add.pack(fill="both", expand=True)
        for widget in (holder, add):
            widget.bind("<Button-1>", lambda _event: self._new_page_tab())
        hints.append((add, "New tab" if english else "Neuer Tab"))
        self.page_tab_hints = tuple(hints)

    def _bind_new_page_tab(self, widget, action):
        """Middle click or Ctrl+click opens the target in a new tab, as in a browser."""
        def open_new(_event):
            self._open_in_new_page_tab(action)
            return "break"

        widget.bind("<Button-2>", open_new)
        widget.bind("<Control-Button-1>", open_new)

    def _open_in_new_page_tab(self, action):
        if self.app.locked_mouse_passthrough:
            return
        if not self.desktop_mode or len(self.page_tabs) >= PAGE_TAB_LIMIT:
            action()
            return
        self._store_page_tab()
        # The new tab starts from the current page; its browsers must not change the stored ones.
        self.lexicon = dataclass_replace(self.lexicon)
        if self.affix_browser is not None:
            self.affix_browser = dataclass_replace(self.affix_browser)
        self.page_tabs.append(PageTab(None, None, None, ""))
        self.page_tab_index = len(self.page_tabs) - 1
        action()
        self._sync_page_tabs()

    def _store_page_tab(self):
        self.page_tabs[self.page_tab_index] = PageTab(self._capture_search_origin(), self.search_origin,
                                                      self.lookup_launch, self._page_tab_title())

    def _show_page_tab(self, index):
        self.page_tab_index = index
        tab = self.page_tabs[index]
        if tab.origin is None or not self.section_available(tab.origin.section):
            self._lookup_home()
        else:
            self._apply_search_origin(tab.origin)
            self.search_origin, self.lookup_launch = tab.search_origin, tab.launch
            self._lookup_controls()
        self._sync_page_tabs()

    def _switch_page_tab(self, index):
        if self.app.locked_mouse_passthrough or index == self.page_tab_index or not 0 <= index < len(self.page_tabs):
            return
        self._store_page_tab()
        self._show_page_tab(index)

    def _new_page_tab(self):
        if self.app.locked_mouse_passthrough or len(self.page_tabs) >= PAGE_TAB_LIMIT:
            return
        self._store_page_tab()
        self.page_tabs.append(PageTab(None, None, None, ""))
        self._show_page_tab(len(self.page_tabs) - 1)
        self.lookup_input.focus_set()

    def _close_page_tab(self, index):
        tabs = self.page_tabs
        if self.app.locked_mouse_passthrough or len(tabs) < 2 or not 0 <= index < len(tabs):
            return
        del tabs[index]
        if index == self.page_tab_index:
            self._show_page_tab(min(index, len(tabs) - 1))
        else:
            if index < self.page_tab_index:
                self.page_tab_index -= 1
            self._sync_page_tabs()

    def _set_lookup(self, category=None, *, subcategory=None, query=None, entry=None, page=0,
                    preserve_draft=False, market_query=None):
        if not self.section_available("lookup"):
            return
        if category is not None and not self.lookup_category_available(category):
            return
        if entry is not None and not self.lookup_entry_available(entry):
            return
        new_category = category is not None and category != self.lookup_category
        new_subcategory = subcategory is not None and subcategory != self.lookup_subcategory
        navigating = new_category or new_subcategory
        switching_faq_topic = (self.lookup_faq_overview and self.lookup_category == category == "faq"
                               and subcategory in FAQ_TOPICS and entry is None)
        opening_entry = entry is not None and entry != self.lookup_entry
        if (navigating and not switching_faq_topic) or opening_entry:
            self._remember_lookup()
        if navigating:
            self.lookup_category = category or self.lookup_category
            self.lookup_subcategory = subcategory or ""
            self.lookup_faq_overview = switching_faq_topic or (
                self.lookup_category == "faq" and not self.lookup_subcategory and entry is None)
            self.market_type = self.lookup_subcategory if self.lookup_category == "market" else ""
            self.market_query = ""
            self.market_show_all = False
        if navigating or entry is not None:
            self.lookup_query = ""
            self.lookup_draft.set("")
        if query is not None:
            self.lookup_query = query[:QUERY_LIMIT].strip()
            if not preserve_draft:
                self.lookup_draft.set(self.lookup_query)
        if market_query is not None:
            self.market_query = market_query
        self.lookup_entry = entry
        self.lexicon.variant_page = 0
        self.lookup_campaign_result = False
        self.lookup_page = page
        self.route_canvas.yview_moveto(0)
        self.refresh_guide()

    def _current_search_context(self):
        if self.notes_open:
            return ("notes", "", "")
        if self.guide_section == "quest":
            return ("campaign", zone_key(self.app.state.get("progress", {}).get("currentAct")), "")
        if self.guide_section == "boss":
            return ("boss", self.companion.boss_id, "")
        if self.guide_section == "build":
            current = getattr(self, "build_reference_context", ())
            return ("builds", *current) if len(current) == 2 else ("builds", self.app.build_id, "")
        if self.guide_section == "endgame":
            return ("atlas", self.endgame_page, "")
        if self.lookup_category == "all":
            return self.lookup_search_context
        if self.lookup_category == "lexicon":
            return ("lexicon", self.lexicon.group, "")
        if self.lookup_category == "campaign" and self.lookup_choice:
            return ("campaign", self.lookup_choice[1], "")
        return (self.lookup_category, self.lookup_subcategory, "")

    def _set_lookup_query(self, query):
        query = query[:QUERY_LIMIT].strip()
        if not query and (self.guide_section != "lookup" or self.notes_open):
            return
        if query:
            self._remember_search_origin()
        context = self._current_search_context()
        if self.lookup_dialog:
            self.lookup_dialog.destroy()
        if self.notes_open:
            self.close_notes(restore_collapse=False)
        self.reset_lookup()
        if self.guide_section != "lookup":
            self.guide_section = "lookup"
            self._layout_controls()
        self.lookup_search_context = context if query else None
        self._set_lookup(query=query)

    def _lookup_campaign_boss(self):
        zone = str(self.app.state.get("progress", {}).get("currentAct") or "")
        bosses = self.companion.bosses_here(zone)
        return next((boss for boss in bosses if boss["id"] == self.companion.boss_id), None) or (
            bosses[0] if len(bosses) == 1 else None)

    def _lookup_menu_entries(self, language):
        english = language == "en"

        def menu(target, labels, *aliases, parent=(), content=(), scopes=(), league=""):
            label = display_label(labels, language)
            if parent:
                label = f"{display_label(parent, language)} · {label}"
                aliases += tuple(f"{group} {name}" for group, name in zip(parent, labels))
            else:
                aliases += tuple(labels)
            return make("overlay-menu", label, target, aliases=aliases, content=content, scopes=scopes, league=league)

        settings = ("Optionen", "Optionen", "Settings")
        yield menu(("settings",), settings, "Einstellungen", "Preferences")
        for page, (de, en) in SETTINGS_TABS.items():
            aliases = {"hud": ("Spielansicht & Bedienung", "HUD & Bedienung", "HUD & Controls"), "design": ("Appearance", "Design"),
                       "hotkeys": ("Hotkeys", "Keybinds")}.get(page, ())
            yield menu(("settings", page), (de, de, en), *aliases,
                       f"Einstellungen {de}", f"Preferences {en}", parent=settings)

        for tab in ("quest", "build", "lookup"):
            de, en, _ = HUD_TABS[tab]
            target = ("home",) if tab == "lookup" else ("tab", tab)
            aliases = ("Runbook-Suche", "Runbook search", "Overlay-Suche", "Companion-Suche", "Companion search", "Nachschlagen Startseite") if tab == "lookup" else ()
            yield menu(target, (de, de, en), *aliases)
        yield menu(("notes",), ("Notizen", "Notizen", "Notes"), "Eigene Notizen", "My notes",
                   content=(self._read_saved_notes().text,))
        yield menu(("campaign-boss",), ("Boss-Guide zum Gebiet", "Boss-Guide zum Gebiet", "Area boss guide"),
                   "Boss-Guide", "Boss Guide", "Boss-Guides", "Boss Guides")
        yield menu(("endgame", "boss"), ("Endgame-Boss-Guide", "Endgame-Boss-Guide", "Endgame boss guide"),
                   "Atlas boss guide")

        builds, market = CATEGORIES["builds"], CATEGORIES["market"]
        choose_build = ("Build auswählen", "Build auswählen", "Choose build")
        label = choose_build if self.experience_level == "first_steps" else builds
        yield menu(("lookup", "builds"), label, "Builds durchsuchen", "Browse builds", *choose_build)
        yield menu(("lookup", "builds", "all"), ("Alle Builds", "Alle Builds", "All builds"))
        german_classes = dict(build_classes("de"))
        for key, name in build_classes("en"):
            yield menu(("lookup", "builds", key), (german_classes[key], name, name), parent=builds)
        yield menu(("import-build",), ("Build importieren", "Build importieren", "Import build"), "Build-Import", "Build import")

        yield menu(("lookup", "market"), market, "Alle Kategorien", "All categories", "Market", "Markt")
        market_aliases = {"Fragments": ("Fragmente", "Fragments"), "Delirium": ("Delirium",),
                          "Breach": ("Breach", "Riss"), "SoulCores": ("Seelenkern", "Soul Core")}
        for kind, labels in MARKET_TYPES.items():
            yield menu(("lookup", "market", kind), labels, *market_aliases.get(kind, ()),
                       parent=market, scopes=MARKET_SEARCH_SCOPES[kind], league=market_category_league(kind))

        faq_topics = self._available_faq_topics(language)
        for category, topics in (("faq", FAQ_TOPICS), ("shortcuts", SHORTCUT_TOPICS)):
            labels = CATEGORIES[category]
            yield menu(("lookup", category), labels)
            for key, (names, _, _) in topics.items():
                if category != "faq" or key in faq_topics:
                    yield menu(("lookup", category, key), names, parent=labels)
        yield menu(("lookup", "constructs"), CATEGORIES["constructs"], "Konstrukt-Karten")
        yield menu(("lookup", "campaign", CAMPAIGN_BONUS_PAGE), CAMPAIGN_BONUSES,
                   "Permanente Belohnungen", "Kampagnenbelohnungen", "Questbelohnungen", "Skillpunkte",
                   "Waffenset-Punkte", "Weapon set points", "Wille", "Spirit", "Widerstände", "Resistances",
                   "Campaign rewards", "Permanent rewards", "Quest rewards")
        yield menu(("league-lexicon",), ("Liga-Mechaniken", "Liga-Mechaniken", "League mechanics"), "Lexikon Liga", "Lexicon league")

        for page, (labels, _) in ATLAS_TABS.items():
            aliases = ("Kartengerät", "Tafelplätze", "Tablet slots") if page == "device" else ()
            yield menu(("endgame", page), labels, *aliases, parent=("Atlas", "Atlas", "Atlas"))

    def _lookup_areas(self, state, index):
        language = self.app.language
        areas = CATALOG.get("areas", {})
        aliases = term_aliases(language)
        client_ids = {zone_key(name): ident for ident, name in server.CLIENT_AREA_IDS.items()}

        def guide_lines(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, list):
                for row in value:
                    yield from guide_lines(row)
            elif isinstance(value, dict):
                for key, row in value.items():
                    if key not in {"termRefs", "accents"}:
                        yield from guide_lines(row)

        fields = ("cue", "instruction", "note", "target", "veteranText", "compactSteps", "gameplayTip",
                  "layoutSteps", "areaRewards", "campsiteTip", "mudBurrowTip")
        for act, places in index.items():
            for area, canonical in places.items():
                names = areas.get(area, {})
                term = TERM_CATALOG.get(aliases.get(term_key(canonical)), {})
                labels = term_labels(term, language)
                title = names.get(language, labels[0] if labels else canonical)
                content = []
                clues = area_clues(state, canonical)
                diagram = CATALOG.get("areaLayouts", {}).get(campaign_layout_id(CATALOG, canonical, clues), {})
                for section in diagram.get("sections", ()):
                    content.append(section["heading"])
                guide_rows = (line for section in diagram.get("sections", ()) for line in section["lines"])
                for line in chain(guide_rows, diagram.get("steps", ())):
                    content.extend(line[lang] for lang in LANGUAGES if line.get(lang))
                content.extend(guide_lines(CATALOG.get("areaNotes", {}).get(client_ids.get(area), {})))
                for clue in clues:
                    content.extend(guide_lines([clue.get(field) for field in fields]))
                    ident = clue["id"]
                    for source in ("routes", "routeEdits"):
                        content.extend(guide_lines(CATALOG.get(source, {}).get(ident, {})))
                translated_act = act.replace("Act ", "Akt ")
                yield act, area, title, (canonical, act, translated_act, *names.values(),
                                         *term.get("aliases", ()), *term.get("routeAliases", ())), content

    def _runbook_search_entries(self, state, index, hotkeys):
        language = self.app.language
        website = self.app.website_lexicon()
        builds = tuple(self.companion.available_builds())
        bosses = tuple(self.companion.data.get("bosses", ()))
        # State polling replaces the route list even when only player progress changes.
        # Reuse normalized pages until their inputs, language, or hotkeys actually change.
        key = (language, self.guide_mode, state.get("routeClues"), hotkeys, builds, bosses, website)
        cached = getattr(self, "_runbook_search_index", None)
        if cached is None or cached[0] != key:
            pages = lookup_entries(language, self._lookup_areas(state, index),
                                   {"builds": builds, "bosses": bosses}, hotkeys, self.guide_mode,
                                   website=website, search_catalogue=True)
            self._runbook_search_index = key, tuple(pages)
        yield from self._runbook_search_index[1]
        yield from self._lookup_menu_entries(language)
        if self.allows("campaign_tools"):
            yield from self.companion.searchable_build_sections(language)
        if self.lookup_category_available("market"):
            yield from self.app.market.search_entries(language, self.market_league)

    def _render_lookup(self, state, index, respec_level, market):
        language = self.app.language
        english = language == "en"
        parent = self.route_rows
        if self.campaign_book_open:
            self._render_campaign_book(parent, index, language)
            return
        if self.campaign_bonuses_open:
            self._render_campaign_bonuses(parent, state, index, language)
            return
        if self.lookup_category == "wayfinder":
            self._render_wayfinder_detail(parent, self.lookup_subcategory, language)
            return
        if market is not None:
            self._render_market(parent, market, language)
            return
        if self.lookup_category == "market":
            self._lookup_grid(parent, self._market_tiles(language), shortcuts="market-categories")
            if not self.desktop_mode and self.allows("experimental"):
                px = self.layout.px
                tile = self._market_item_check_tile(language)
                surface, _ = self._lookup_shortcut_card(parent, tile, padding=(px(6), px(4)), icon_size=22, points=10)
                surface.pack(fill="x", pady=(px(5), 0))
            return
        if self.lookup_category == "lexicon":
            if self.lookup_entry or self.lexicon.group == "league" or self.lexicon.base:
                render_lexicon(self, parent)
            return
        if self.lookup_entry:
            entry = self.lookup_entry
            if entry.target == GAME_SETTINGS_GUIDE:
                render_game_settings(self, parent, entry)
                return
            if entry.target == "respec":
                render_respec(self, parent, respec_level)
                return
            if entry.target == "regex":
                render_regex(self, parent)
                return
            if entry.target == "affixes":
                render_affix_tool(self, parent)
                return
            if entry.target == "crafting-helper":
                render_craft_helper(self, parent)
                return
            if entry.target == POB_CONVERTER:
                render_pob_converter(self, parent)
                return
            if entry.category == "faq":
                self._render_faq(parent, entry, language)
                return
            self.pack_message(parent, entry.title, tone="gold")
            if entry.category == "tips" and entry.target in AFFIX_TIPS:
                render_affix_tip(self, parent, entry.target)
            elif entry.category == "builds":
                self.pack_message(parent, entry.target["author"], tone="muted", points=10)
                self.small_button(parent, "Open build" if english else "Build öffnen",
                                  lambda: self.app.show_build_guide(entry.target["id"])).pack(anchor="w", pady=4)
            else:
                for line in entry.details:
                    if line:
                        self.pack_message(parent, line)
                url = entry.url or (entry.target.get("url") if isinstance(entry.target, dict) else None)
                if url:
                    self.small_button(parent, "Read on buildschmiede.de" if english else "Auf buildschmiede.de lesen",
                                      lambda: webbrowser.open(url)).pack(anchor="w", pady=(4, 0))
            return
        if not self.lookup_query and self.lookup_category == "all":
            self._render_lookup_home(parent, language, state, index)
            return
        if self.lookup_category == "constructs":
            overview = construct_catalog()
            if overview and not self.lookup_query:
                self.pack_message(parent, overview["hinweis_" + language])
        if self.lookup_category == "builds":
            selection = self.lookup_subcategory
            if selection:
                title = dict(build_classes(language)).get(selection, "All builds" if english else "Alle Builds")
                self.pack_message(parent, title, tone="gold")
                self.companion.render_build_browser(parent, class_name=None if selection == "all" else selection)
            else:
                self._lookup_grid(parent, self._build_tiles(language), roomy=True, build_actions=True)
            return
        if self.lookup_category == "shortcuts" and not self.lookup_subcategory:
            self._lookup_grid(parent, self._shortcut_tiles(language), roomy=True)
            return
        if self.lookup_category == "faq" and (self.lookup_faq_overview or not self.lookup_subcategory):
            topic = FAQ_TOPICS.get(self.lookup_subcategory)
            selected = display_label(topic[0], language) if topic else None
            self._lookup_grid(parent, self._faq_tiles(language), shortcuts="faq", selected_label=selected)
            if not self.lookup_subcategory:
                return

        global_search = self.lookup_category == "all"
        hotkeys = self._lookup_hotkeys(language)
        if global_search:
            entries = self._runbook_search_entries(state, index, hotkeys)
        elif self.lookup_category == "faq":
            entries = editorial_entries(language)
        elif self.lookup_category == "shortcuts":
            entries = shortcut_entries(language, hotkeys)
        else:
            entries = lookup_entries(language, (), {}, hotkeys, self.guide_mode, website={})
        available = (entry for entry in entries if self.lookup_entry_available(entry))
        matches = (search_entries(available, self.lookup_query, browse_scopes=True, limit=None, complete=True,
                                  context=self.lookup_search_context or ("all", "", "")) if global_search else
                   find_entries(available, "", self.lookup_category))
        if self.lookup_category == "faq":
            topic = self.lookup_subcategory
            if not self.lookup_faq_overview:
                self.pack_message(parent, display_label(FAQ_TOPICS[topic][0], language), tone="gold")
            matches = [entry for entry in matches if entry.target["topic"] == topic]
            if topic == "basics":
                if self.lookup_page == 0:
                    self._render_faq_basics_links(parent, language)
                if not matches:
                    return
        elif self.lookup_category == "shortcuts":
            self.pack_message(parent, display_label(SHORTCUT_TOPICS[self.lookup_subcategory][0], language), tone="gold")
            matches = [entry for entry in matches if entry.target == self.lookup_subcategory]
        if not matches:
            self.pack_message(parent, "No matches. Try a more specific name." if english else
                              "Keine Treffer. Gib einen genaueren Namen ein.")
            return
        start = self.lookup_page * PAGE_SIZE
        end = min(start + PAGE_SIZE, len(matches))
        for entry in matches[start:end]:
            tag = lookup_tag(entry, language) if global_search else ""
            alternate = (entry.details[0] if entry.category == "build-section" else
                         lookup_alternate_title(entry, language) if global_search else "")
            self._lookup_result_row(parent, entry, tag, alternate=alternate)
        if len(matches) <= PAGE_SIZE:
            return
        pages = FlowRow(parent, bg=self.hud_bg)
        pages.pack(fill="x", pady=4)
        if start:
            self.small_button(pages, "Previous" if english else "Zurück", lambda: self._set_lookup(page=self.lookup_page - 1))
        if end < len(matches):
            self.small_button(pages, "Next" if english else "Weiter", lambda: self._set_lookup(page=self.lookup_page + 1))

    def _wayfinder_card(self, parent, item, title, action, *, description=""):
        theme, px = self.theme, self.layout.px
        surface = self.card_shell(parent, border=theme.edge, radius=px(9), inset=px(2))
        fill = surface.fill
        picture = tk.Label(surface.body, bg=fill, bd=0, padx=0, pady=0)
        self._set_hud_icon(picture, item.icon, self._icon_pixels(38 if description else 34),
                           theme.accent, artwork=item.art)
        picture.pack(side="left", padx=(px(7), px(8)), pady=px(6))
        arrow = tk.Label(surface.body, text="↗" if description else "›", bg=fill, fg=theme.accent,
                         font=self.ui_font(10, "bold"), bd=0, padx=0, pady=0)
        arrow.pack(side="right", padx=(px(3), px(7)))
        labels = tk.Frame(surface.body, bg=fill, width=1)
        labels.pack(side="left", fill="x", expand=True, pady=px(5))
        button = self.small_button(labels, title, action)
        focus_edge = mix_color(theme.edge, theme.text, .25)
        button.configure(anchor="w", justify="left", width=1, bd=0, padx=0, pady=0, highlightthickness=0,
                         font=self.ui_font(11, "bold"), bg=fill, fg=theme.accent if description else theme.text,
                         activebackground=fill, activeforeground=theme.accent, highlightcolor=focus_edge)
        button.pack(fill="x")
        hit_widgets = [surface.body, picture, arrow, labels]
        text_widgets = [button]
        if description:
            subtitle = tk.Label(labels, text=description, width=1, anchor="w", justify="left", bg=fill, fg=theme.text,
                                font=self.ui_font(10), bd=0, padx=0, pady=0)
            subtitle.pack(fill="x", pady=(px(2), 0))
            hit_widgets.append(subtitle)
            text_widgets.append(subtitle)
        for widget in hit_widgets:
            widget.configure(cursor="hand2")
            widget.bind("<ButtonRelease-1>", lambda _, button=button: button.invoke())

        def fit_labels(event):
            wrap = max(1, event.width)
            for widget in text_widgets:
                if widget.winfo_pixels(widget.cget("wraplength")) != wrap:
                    widget.configure(wraplength=wrap)

        labels.bind("<Configure>", fit_labels)
        surface.activate(button, focus_color=focus_edge)
        return surface

    def _wayfinder_heading(self, parent, language):
        px = self.layout.px
        self.pack_message(parent, display_label(WAYFINDER_TITLE, language), tone="gold", points=14, padding=6)
        tk.Frame(parent, bg=self.theme.edge, height=px(1)).pack(fill="x", pady=(0, px(8)))

    def _render_wayfinder_home(self, parent, language):
        px = self.layout.px
        self._wayfinder_heading(parent, language)
        grid = tk.Frame(parent, bg=self.hud_bg, width=1)
        grid.pack(fill="x", pady=(0, px(6)))
        grid.columnconfigure((0, 1), weight=1, uniform="wayfinder")
        for index, (ident, question) in enumerate(WAYFINDER_QUESTIONS.items()):
            row, column = divmod(index, 2)
            surface = self._wayfinder_card(
                grid, question, display_label(question.label, language),
                lambda ident=ident: self._set_lookup("wayfinder", subcategory=ident))
            surface.grid(row=row, column=column, sticky="nsew", padx=(0, px(7)) if column == 0 else 0,
                         pady=(0, px(6)))

    def _render_wayfinder_detail(self, parent, ident, language):
        px = self.layout.px
        english = language == "en"
        question = WAYFINDER_QUESTIONS.get(ident)
        if question is None:
            self._render_lookup_home(parent, language)
            return
        self._wayfinder_heading(parent, language)
        self.small_button(parent, "‹ All questions" if english else "‹ Alle Fragen",
                          self._lookup_back).pack(anchor="w", pady=(0, px(10)))
        heading = tk.Frame(parent, bg=self.hud_bg)
        heading.pack(fill="x")
        icon = tk.Label(heading, bg=self.hud_bg, bd=0, padx=0, pady=0)
        self._set_hud_icon(icon, question.icon, self._icon_pixels(44), self.theme.accent, artwork=question.art)
        icon.pack(side="left", padx=(px(4), px(8)))
        self.pack_message(heading, display_label(question.title, language),
                          font=self.title_font(15, "bold"), padding=4)
        self.pack_message(parent, display_label(question.intro, language), padding=7)

        for tool in question.tools:
            url = wayfinder_tool_url(tool, language)
            self._wayfinder_card(parent, tool, display_label(tool.title, language),
                                 lambda url=url: webbrowser.open(url),
                                 description=display_label(tool.description, language)).pack(fill="x", pady=(0, px(6)))
        self.small_button(parent, "Guided tour on the website ↗" if english else "Geführte Tour im Web ↗",
                          lambda: webbrowser.open(wayfinder_tour_url(ident, language))).pack(
                              anchor="w", pady=(px(7), px(2)))

    def _lookup_hotkeys(self, language):
        english = language == "en"
        return [(self.app.keys.get(action) or ("Off" if english else "Aus"), ui_text(label, language),
                 (label, ui_text(label, "en"))) for action, (label, _) in HUD_HOTKEYS.items()
                if self.app._allows_hotkey(action)]

    def _render_lookup_home(self, parent, language, state=None, index=None):
        px = self.layout.px
        if self.lookup_category_available("wayfinder"):
            self._render_wayfinder_home(parent, language)
        favorites = self.favorites_visible and bool(self.app.favorites)
        if favorites:
            self._render_favorites(parent, language, state, index)
        sections = (
            ("faq", self._faq_tiles),
            ("builds", self._build_tiles),
            ("market", lambda language: self._market_tiles(language, start=not self.desktop_mode)),
        )
        for category, tiles in sections:
            if not self.lookup_category_available(category):
                continue
            label = display_label(CATEGORIES[category], language)
            header = tk.Frame(parent, bg=self.hud_bg)
            header.pack(fill="x", pady=(px(5 if category == "faq" and not favorites else 9), px(4)))
            heading = self.small_button(header, label, lambda category=category: self._set_lookup(category))
            heading.configure(anchor="w", bg=self.hud_bg, fg=self.theme.accent,
                              bd=0, padx=0, pady=px(2), highlightbackground=self.hud_bg,
                              font=self.title_font(12, "bold"))
            heading.pack(side="left")
            if self.desktop_mode:
                self._bind_new_page_tab(heading, lambda category=category: self._set_lookup(category))
            tk.Frame(header, bg=self.theme.edge, height=px(1)).pack(side="left", fill="x", expand=True,
                                                                  padx=(px(7), 0))
            if category == "builds" and self.experience_level == "first_steps":
                english = language == "en"
                choices = (
                    ("Choose build" if english else "Build auswählen", "build", GUIDE_BLUE,
                     lambda: self._set_lookup("builds")),
                    ("Import build" if english else "Build importieren", "import", BUILD_IMPORT_ACCENT, self.app.import_build),
                )
                self._lookup_grid(parent, choices, shortcuts="beginner")
            else:
                self._lookup_grid(parent, tiles(language), shortcuts=category, build_actions=category == "builds")

    def _render_favorites(self, parent, language, state, index):
        """The starred menus and entries, in the order they were starred (opt-in, Options › HUD & controls)."""
        px = self.layout.px
        header = tk.Frame(parent, bg=self.hud_bg)
        header.pack(fill="x", pady=(px(5), px(4)))
        tk.Label(header, text="Favorites" if language == "en" else "Favoriten", bg=self.hud_bg, fg=self.theme.accent,
                 font=self.title_font(12, "bold"), pady=px(2)).pack(side="left")
        tk.Frame(header, bg=self.theme.edge, height=px(1)).pack(side="left", fill="x", expand=True, padx=(px(7), 0))
        for key, label in self.app.favorites.items():
            label = str(label)
            row, _ = self.lookup_row(parent, label, lambda key=key, label=label: self._open_favorite(key, label, state, index),
                                     "star", self.theme.accent)
            self.favorite_button(row, favorite_path(key), label).grid(row=0, column=2, sticky="e")

    def _open_favorite(self, key, label, state=None, index=None):
        def enter_lookup():
            if self.guide_section != "lookup":
                self.select_guide_section("lookup")

        match favorite_path(key):
            case ("menu", "lookup"):
                self._lookup_home()
            case ("menu", "notes"):
                if not self.notes_open:
                    self.toggle_notes(search_result=True)
            case ("menu", section):
                self._activate_hud_tab(section, search_result=True)
            case ("atlas", "menu", tab):
                self.open_atlas_tab(tab, from_lookup=True)
            case ("lookup", category, *subcategory):
                enter_lookup()
                self._set_lookup(category, subcategory=subcategory[0] if subcategory else None)
            case ("campaign", act, area):
                self._show_lookup_area((act, area))
            case ("market", category, _):
                enter_lookup()
                self._set_lookup("market", subcategory=category, market_query=label)
            case ("builds", build) if any(row.get("id") == build for row in self.companion.available_builds()):
                self.app.show_build_guide(build)
            case _:
                # Lexicon entries, bosses, tools, FAQ …: the search entry with the same favorite path
                state = self.app.state if state is None else state
                index = campaign_index(state.get("routeClues", ())) if index is None else index
                entries = self._runbook_search_entries(state, index, self._lookup_hotkeys(self.app.language))
                entry = next((entry for entry in entries if favorite_key(lookup_favorite_path(entry)) == key), None)
                if entry is not None:
                    enter_lookup()
                    self._pick_lookup(entry)
                else:
                    self._set_lookup_query(label)

    def _render_faq_basics_links(self, parent, language):
        guide = game_settings_guide(language)
        _, icon, accent = FAQ_TOPICS["basics"]
        color = self.section_color(accent)
        settings = "Which game settings should I use?" if language == "en" else (
            "Welche Spieleinstellungen sollte ich verwenden?")
        runbook_shortcuts = ("Which Runbook shortcuts should I know?" if language == "en"
                             else "Welche Tastenkürzel sollte ich im Runbook kennen?")
        game_shortcuts = ("Which in-game shortcuts should I know?" if language == "en"
                          else "Welche Tastenkürzel sollte ich im Spiel kennen?")
        self.lookup_row(parent, settings, lambda: self._pick_lookup(guide), icon, color)
        self.lookup_row(parent, runbook_shortcuts, lambda: self._set_lookup("shortcuts", subcategory="hud"), icon, color)
        self.lookup_row(parent, game_shortcuts, lambda: self._set_lookup("shortcuts", subcategory="game"), icon, color)

    def _build_lookup_actions(self, parent, all_builds):
        english = self.app.language == "en"
        px = self.layout.px
        actions = [all_builds]
        short = ["Builds"]
        if self.experience_level != "first_steps":
            actions.append(("Web planner" if english else "Web-Planer", "external", None,
                            self.companion.open_planner_website))
            short.append("Web")
        # The Blueprint planner is for players who open PoB before the game; the others import builds instead.
        if self.allows("experimental"):
            actions.append(("Blueprint planner" if english else "Blueprint-Planer", "blueprint", None,
                            self.app.open_build_import_interface))
            short.append("Blueprint")
        actions.append(("Import build" if english else "Build importieren", "import", None, self.app.import_build))
        short.append("Import")
        gap = px(5)
        controls = tk.Frame(parent, bg=self.hud_bg, width=1)
        controls.pack(fill="x", pady=(0, px(6)))
        cells = []
        for column, tile in enumerate(actions):
            surface, button = self._lookup_shortcut_card(controls, tile, padding=(px(5), px(3)), icon_size=14, points=9)
            # Request a bounded width so the label cannot expand the action grid.
            button.configure(width=1)
            controls.columnconfigure(2 * column, weight=1, uniform="lookup-actions")
            if column:
                controls.columnconfigure(2 * column - 1, minsize=gap)
            surface.grid(row=0, column=2 * column, sticky="nsew")
            cells.append(button)

        labels = tuple(tile[0] for tile in actions)
        parent.hover_actions = tuple(zip(cells, labels))
        variants = []
        for captions in (labels, tuple(short)):
            for points, glyph, inset in ((9, 14, 5), (8, 13, 4), (7, 12, 3)):
                font = self.ui_font(points, "bold")
                icon_size, padding = self._icon_pixels(glyph), px(inset)
                needed = max(map(font.measure, captions)) + icon_size + 2 * padding + px(6)
                variants.append((needed, font, icon_size, padding, captions))

        def fit(_event):
            width = controls.winfo_width()
            if width <= 1:
                return
            available = (width - gap * (len(cells) - 1)) // len(cells) - 2 * px(2)
            _, font, icon_size, padding, captions = next(
                (variant for variant in variants if variant[0] <= available), variants[-1])
            for button, tile, caption in zip(cells, actions, captions):
                if (button.cget("text"), str(button.cget("font")), button.winfo_pixels(button.cget("padx"))) != (
                        caption, str(font), padding):
                    button.configure(text=caption, font=font, padx=padding)
                self._set_hud_icon(button, tile[1], icon_size, self.theme.text)

        controls.bind("<Configure>", fit, add="+")
        controls.bind("<Map>", fit, add="+")

    def _build_tiles(self, language):
        tiles = [("All builds" if language == "en" else "Alle Builds", "detailed", GUIDE_BLUE,
                  lambda: self._set_lookup("builds", subcategory="all"))]
        tiles.extend((name, "build", None,
                      lambda key=key: self._set_lookup("builds", subcategory=key), key)
                     for key, name in build_classes(language))
        return tiles

    def _shortcut_tiles(self, language):
        return (
            (display_label(names, language), icon, tone, lambda topic=topic: self._set_lookup("shortcuts", subcategory=topic))
            for topic, (names, icon, tone) in SHORTCUT_TOPICS.items()
        )

    def _available_faq_topics(self, language):
        return {"basics"} | {entry.target["topic"] for entry in editorial_entries(language)
                             if entry.category == "faq" and self.lookup_entry_available(entry)}

    def _faq_tiles(self, language):
        topics = self._available_faq_topics(language)
        tiles = [(display_label(names, language), icon, tone,
                  lambda topic=topic: self._set_lookup("faq", subcategory=topic))
                 for topic, (names, icon, tone) in FAQ_TOPICS.items() if topic in topics]
        # Where the skill points and other lasting rewards of the campaign are: one list, each row to its area.
        tiles.append((display_label(CAMPAIGN_BONUSES, language), "passive", FAQ_TOPICS["campaign"][2],
                      lambda: self._set_lookup("campaign", subcategory=CAMPAIGN_BONUS_PAGE)))
        return tiles

    def _lookup_tiles(self, parent, tiles, *, columns=3):
        """Large start tiles in the look of the Builds & Knowledge cards: soft edge, text ink, accent symbol."""
        px = self.layout.px
        gap = px(6)
        controls = FlowRow(parent, bg=self.hud_bg, gap=gap, distribute=True, max_columns=columns)
        controls.pack(fill="x", pady=(0, gap))
        for tile in tiles:
            self._lookup_shortcut_card(controls, tile, padding=(px(7), px(9)), icon_size=22, points=10,
                                       icon_tone=self.theme.accent, stacked=True)

    def _lookup_grid(self, parent, tiles, *, roomy=False, build_actions=False, shortcuts="", selected_label=None):
        px = self.layout.px
        if build_actions:
            tiles = iter(tiles)
            self._build_lookup_actions(parent, next(tiles))
            shortcuts = "builds"
        tiles = tuple(tiles)
        if not tiles:
            return
        grouped, faq_shortcuts = bool(shortcuts), shortcuts == "faq"
        market_shortcuts = shortcuts in {"market", "market-categories"}
        market_categories = shortcuts == "market-categories"
        gap = px(5 if grouped else 4)
        grid = tk.Frame(parent, bg=self.hud_bg, width=1)
        grid.pack(fill="x", pady=(0, px(3) if grouped or roomy else 0))
        wide = self.guide_section == "lookup" and self.desktop_mode
        # The vertical HUD is wide and low, so its tiles take as many columns as their labels allow.
        flowing = wide or self.vertical_hud
        wrap = 0 if grouped else px(220 if roomy or wide else 106)
        cells = []
        minimum_width = 0 if market_shortcuts else self.layout.content_px(144 * self.layout.scale / 100)
        extra_padding = 2 if self.desktop_mode else 0
        faq_wrap = self.layout.content_px(128 * self.layout.scale / 100)
        category_padding = px(5 + extra_padding)
        row_minimum = (2 * self.ui_font(10, "bold").metrics("linespace") +
                       2 * (category_padding + px(2)) + gap) if market_categories else 0

        for index, tile in enumerate(tiles):
            has_portrait = len(tile) > 4 and bool(tile[4])
            if grouped:
                vertical_padding = px((2 if has_portrait or faq_shortcuts else 3) + extra_padding)
                padding, points = (px(6), category_padding if market_categories else vertical_padding), 10
                selected = tile[0] == selected_label
                emphasis = selected
                cell, button = self._lookup_shortcut_card(
                    grid, tile, padding=padding, icon_size=30 if market_categories else 22,
                    points=points, portrait_size=25,
                    emphasis=emphasis, icon_tone=self.theme.accent if faq_shortcuts or emphasis else self.theme.text,
                )
                limit = faq_wrap if faq_shortcuts else None
                if shortcuts == "beginner":
                    focus_edge = mix_color(self.theme.edge, self.theme.text, .25)
                    cell.focus_color = focus_edge
                    button.configure(highlightcolor=focus_edge)
                if selected:
                    button.configure(fg=self.theme.accent)
                if limit is not None:
                    button.configure(wraplength=limit)
            else:
                if roomy:
                    padding, icon_size, points = (px(7), px(5 + extra_padding)), 20, 10
                else:
                    # The narrow scroll and checklist drawings occupy less of their square.
                    icon_size = 19 if tile[1] in {"quest", "checklist"} else 17
                    padding, points = (px(4), px(3 + extra_padding)), 9
                cell = button = self._lookup_tile(grid, tile, padding=padding, wrap=wrap, icon_size=icon_size,
                                                  portrait_size=24 if roomy else 22, points=points)
                limit = None if wide else wrap
            self._fit_lookup_label(button, padding[0], limit, class_points=points if has_portrait else None)
            cells.append(cell)
            if flowing or market_shortcuts:
                text_width = self.ui_font(points, "bold").measure(tile[0])
                if limit:
                    text_width = min(text_width, limit)
                if wide and has_portrait:
                    text_width = self.ui_font(points - 1, "bold").measure(tile[0])
                chrome = self._lookup_label_chrome(button, padding[0]) + (px(4) if grouped else 0)
                minimum_width = max(minimum_width, text_width + chrome)

        columns = 0
        rows = 0

        def reflow(count):
            nonlocal columns, rows
            if count == columns:
                return
            for column in range(max(count, columns)):
                enabled = column < count
                grid.columnconfigure(column, weight=int(enabled), uniform="lookup" if enabled else "")
            columns = count
            row_count = (len(cells) + columns - 1) // columns
            for position, widget in enumerate(cells):
                row, column = divmod(position, columns)
                vertical_gap = ((0, gap if faq_shortcuts or row + 1 < row_count else 0) if grouped else
                                (gap if row else 0, 0) if roomy else (0, gap))
                widget.grid(row=row, column=column, sticky="nsew",
                            padx=(0, gap) if column + 1 < columns else 0, pady=vertical_gap)
            if faq_shortcuts or market_categories or not (grouped or roomy):
                for row in range(max(rows, row_count)):
                    enabled = row < row_count
                    grid.rowconfigure(row, weight=int(enabled), uniform="lookup" if enabled else "",
                                      minsize=row_minimum if enabled else 0)
                rows = row_count

        if (flowing or market_shortcuts) and len(cells) > 2:
            max_columns = 6 if self.vertical_hud else 3 if grouped and not build_actions else 4

            def fit(event):
                count = min(max_columns, len(cells), (event.width + gap) // (minimum_width + 2 * gap))
                reflow(max(2, count))

            grid.bind("<Configure>", fit)
        reflow(2)

    def _lookup_shortcut_card(self, parent, tile, *, padding, icon_size, points, portrait_size=25,
                              emphasis=False, icon_tone=None, stacked=False):
        theme, px = self.theme, self.layout.px
        surface = self.card_shell(parent, border=theme.accent if emphasis else theme.edge, radius=px(6), inset=px(2))
        button = self._lookup_tile(surface.body, tile, padding=padding, wrap=0, icon_size=icon_size,
                                   portrait_size=portrait_size, points=points, grouped=True, icon_tone=icon_tone,
                                   stacked=stacked)
        button.pack(fill="both", expand=True)
        surface.activate(button)
        return surface, button

    def _lookup_label_chrome(self, button, padding):
        return button.hud_icon.width() + 2 * padding + self.layout.px(6) + getattr(button, "lookup_badge_width", 0)

    def _fit_lookup_label(self, button, padding, limit, *, class_points=None):
        space = self._lookup_label_chrome(button, padding)
        label = str(button.cget("text"))
        class_fonts = ([self.ui_font(points, "bold") for points in range(class_points, 6, -1)]
                       if class_points else [])

        def fit(_event):
            # Cached lookup pages have no viewport until they are mounted again.
            if not button.winfo_viewable():
                return
            available = button.winfo_width() - space
            width = max(1, min(limit, available) if limit is not None else available)
            if isinstance(button, AttributeGradientButton):
                button.set_wraplength(width)
            elif button.winfo_pixels(button.cget("wraplength")) != width:
                button.configure(wraplength=width)
            if class_fonts:
                font = str(next((font for font in class_fonts if font.measure(label) <= width), class_fonts[-1]))
                if isinstance(button, AttributeGradientButton):
                    if button.style.lookup(button.style_name, "font") != font:
                        button.style.configure(button.style_name, font=font)
                elif button.cget("font") != font:
                    button.configure(font=font)

        button.bind("<Configure>", fit, add="+")
        button.bind("<Map>", fit, add="+")

    def _lookup_tile(self, parent, tile, *, padding, wrap, icon_size, portrait_size=22, points=9, stacked=False,
                     grouped=False, icon_tone=None, new_tab=True):
        label, icon, tone, action, *art = tile
        key = art[0] if art else None
        artwork = art[1] if len(art) > 1 else ""
        font = self.ui_font(points, "bold")
        if isinstance(tone, tuple) and not grouped and self.card_background == "opaque":
            colors = tuple(self.section_color(color) for color in tone)
            tone = colors[0]
            ink = mix_color(mix_color(*colors, .5), self.theme.text, .2)
            button = AttributeGradientButton(parent, label, action, key=key, colors=colors,
                                             surface=self.theme.control, ink=ink, font=font,
                                             padding=padding, wraplength=wrap)
        else:
            button = self.small_button(parent, label, action)
            if grouped:
                tone = self.theme.text
                surface = parent.cget("bg")
                active = self._card_surface(mix_color(self.theme.control, self.theme.text, .08))
                button.configure(bd=0, relief="flat", overrelief="flat", highlightbackground=surface)
            elif tone is None:
                control = self.theme.control
                gray = round(sum(int(control[i:i+2], 16) for i in (1, 3, 5)) / 3)
                tint = mix_color("#" + f"{gray:02x}" * 3, "#888888", .24)
                surface = self._card_surface(tint)
                button.card_backdrop_color = tint
                tone = self.theme.text
                active = self._card_surface(mix_color(tint, "#888888", .18))
                button.configure(bd=0, relief="flat", overrelief="flat", highlightbackground=surface)
            else:
                if isinstance(tone, tuple):
                    tone = mix_color(*tone, .5)
                tone = self.section_color(tone)
                tint = mix_color(self.theme.control, tone, .16)
                button.card_backdrop_color = tint
                surface = self._card_surface(tint)
                active = self._card_surface(mix_color(self.theme.control, tone, .28))
                button.configure(highlightbackground=self._card_border(tone) or surface)
            alignment = "center" if stacked else "left"
            button.configure(compound="top" if stacked else "left", anchor="center" if stacked else "w",
                             justify=alignment, font=font, wraplength=wrap, padx=padding[0], pady=padding[1],
                             bg=surface, fg=tone, activebackground=active, activeforeground=self.theme.text)
        portrait_pixels = self._icon_pixels(portrait_size)
        photo = build_class_photo(button, key, portrait_pixels) if key else None
        if photo is not None:
            button.configure(image=photo)
            button.hud_icon = photo
        else:
            icon_pixels = portrait_pixels if key else self._icon_pixels(icon_size)
            self._set_hud_icon(button, icon, icon_pixels, self.theme.text if key else icon_tone or tone, artwork=artwork)
        if grouped and key in BUILD_CLASS_ATTRIBUTES:
            self._lookup_class_badges(button, BUILD_CLASS_ATTRIBUTES[key])
        if new_tab and self.desktop_mode and callable(action):
            # Tiles lead to pages like result rows do, so a middle click opens them in a new tab too.
            self._bind_new_page_tab(button, action)
            for badge in button.winfo_children():
                self._bind_new_page_tab(badge, action)
                for part in badge.winfo_children():
                    self._bind_new_page_tab(part, action)
        return button

    def _lookup_class_badges(self, button, attributes):
        px = self.layout.px
        surface = self.theme.control
        badges = tk.Frame(button, bg=button.cget("bg"), cursor="hand2")
        inset, gap = px(4), px(2)
        button.lookup_badge_width = inset
        badges.bind("<ButtonRelease-1>", lambda _event: button.invoke())
        for attribute in attributes:
            title, raw_color = GEM_ATTRIBUTE_BADGES[attribute]
            color = self.section_color(raw_color)
            fill = mix_color(surface, color, .16)
            badge = tk.Label(badges, text=title.upper(), fg=color, bg=fill, bd=0,
                             padx=gap, pady=px(1), font=self.ui_font(7, "bold"), cursor="hand2", highlightthickness=0)
            badge.pack(side="left", padx=(gap, 0))
            badge.bind("<ButtonRelease-1>", lambda _event: button.invoke())
            button.lookup_badge_width += badge.winfo_reqwidth() + gap
        badges.place(relx=1, rely=.5, x=-inset, anchor="e")

    def _open_league_lexicon(self):
        self.lexicon.group, self.lexicon.facet = "league", ""
        self.lexicon.query, self.lexicon.base = "", None
        self._set_lookup("lexicon", query="")

    def _render_faq(self, parent, entry, language):
        """A FAQ answer reads like a Lexicon article: a header card with the question and its topic, the
        answer as its own card in short paragraphs with glossary colors, then its Runbook target and its page
        on the web as link lists."""
        faq = entry.target
        answer = next((line for line in entry.details if line), "")
        # In-game chat commands stand out in gold, so they can be typed as shown.
        commands = {command: self.theme.accent for command in re.findall(r"(?<!\w)/[a-z]+", answer)}

        def prose(container, value, **style):
            return self.pack_message(container, value, glossary_colors=True, manual_colors=commands, **style)

        sheet = ItemSheet(self, parent, language, prose)
        topic = FAQ_TOPICS.get(faq.get("topic"))
        color = self.section_color(topic[2]) if topic else self.theme.accent
        chips = [("FAQ", color, None)]
        if topic:
            chips.append((display_label(topic[0], language), color,
                          lambda: self._set_lookup("faq", subcategory=faq["topic"], query="")))
        sheet.header(entry.title, None, None, chips, (faq["patch"], faq.get("patchStatus")))
        sheet.close_facts()
        if faq["id"] == STASH_TABS_FAQ:
            render_stash_tabs(self, parent, language)
        else:
            sheet.text_card(display_label(FACT_LABELS["answer"], language), prose_paragraphs(answer),
                            tone=color, icon=topic[1] if topic else "learn")
        # The league mechanics an answer names lead to their Lexicon articles, before its general target.
        targets = []
        guides = {row.get("slug"): row for row in league_guides().values()}
        for slug in faq.get("leagues", ()):
            if slug in guides and (action := _native_guide(self, {"kind": "league", "id": slug}, "", language)):
                targets.append((localized_text(guides[slug]["title"], language), action))
        if target := self._faq_target(faq, language):
            targets.append(target)
        if targets:
            sheet.links(display_label(RUNBOOK_ACTIONS_LABEL, language), targets)
        if url := entry.url or faq.get("url"):
            sheet.links(display_label(WEB_ACTIONS_LABEL, language), [(display_label(WEB_ENTRY_LABEL, language), url)],
                        external=True)

    def _faq_target(self, faq, language):
        """Title and action of the Runbook page a FAQ answer leads on to, or None."""
        english = language == "en"
        target = faq["target"]
        dependency = target["dependency"]
        anchor = target["anchor"]

        def action(callback, icon):
            callback.link_icon = (icon, "")
            return callback

        if dependency == "constructs" and self.lookup_category_available("constructs"):
            return (display_label(CATEGORIES["constructs"], language),
                    action(lambda: self._set_lookup("constructs", query=""), "endgame"))
        if dependency == "atlas" and self.lookup_category_available("atlas"):
            return ("Atlas quests" if english else "Atlas-Quests",
                    action(lambda: self.open_atlas_tab("quests", anchor, from_lookup=True), "atlas_quests"))
        if target["path"].startswith("/lexikon/") and self.lookup_category_available("lexicon"):
            if dependency == "mechanics" and anchor == "lexikon-filter":
                return ("League mechanics" if english else "Liga-Mechaniken",
                        action(lambda: self._open_league_lexicon(), "endgame"))
            slug = anchor.removeprefix("begriff-")
            terms = self.app.website_lexicon()
            term = next((t for t in terms.values() if t.get("slug") == slug), None)
            local = next(published_terms(language, {term["id"]: term}), None) if term else None
            if local:
                return local.title, action(lambda: self._pick_lookup(local), "lookup")
            return None
        if faq.get("build") and self.lookup_category_available("builds"):
            build = next((b for b in self.companion.data.get("builds", ()) if b["id"] == faq["build"]), None)
            if build:
                local = make("builds", build["name"], target=build)
                return build["name"], action(lambda: self._set_lookup("builds", query="", entry=local), "build")
            return None
        if faq["id"] == "loot-craft-sell" and self.allows("crafting"):
            title = "Crafting Helper" if english else "Crafting-Helfer"
            return title, action(lambda: self._pick_lookup(make("tools", title, "crafting-helper")), "tools")
        if faq["id"] == "quest-bonus-refund":
            return (display_label(CAMPAIGN_BONUSES, language),
                    action(lambda: self._set_lookup("campaign", subcategory=CAMPAIGN_BONUS_PAGE), "passive"))
        if target["path"].startswith("/kampagne/"):
            # A website campaign page such as /kampagne/volcanic-warrens/ is the same area in the Runbook.
            slug = target["path"].strip("/").partition("/")[2].split("/")[0]
            area = zone_key(slug.replace("-", " "))
            if act := self._link_data()[1].get(area):
                name = CATALOG.get("areas", {}).get(area, {}).get(language, area.title())
                return name, action(lambda: self._show_lookup_area((act, area)), "quest")
        return None

    def lookup_badge_color(self, entry, accent=None):
        if league := LEAGUE_VISUALS.get(entry.league):
            return self.section_color(league[0])
        kind = lookup_kind(entry)
        if kind == "omen":
            accent = None
        accent = accent or LOOKUP_VISUALS.get(kind, ("lookup", None))[1]
        if accent:
            return self.section_color(accent)
        muted = mix_color(self.theme.control, self.theme.text, .76)
        shade = round(sum(int(muted[i:i + 2], 16) for i in (1, 3, 5)) / 3)
        return "#" + f"{shade:02x}" * 3

    def style_lookup_badge(self, widget, color, *, tint=.13):
        backdrop = self.theme.control
        effects = self.welcome_sample.accents if self.welcome_sample else self.app.card_accents
        if effects in {"cards", "both"}:
            backdrop = mix_color(backdrop, color, tint)
        widget.card_backdrop_color = backdrop
        surface = self._card_surface(backdrop)
        widget.configure(fg=color, bg=surface, highlightthickness=0)
        if isinstance(widget, tk.Button):
            widget.configure(activeforeground=color, activebackground=surface)

    def _lookup_result_row(self, parent, entry, tag, *, alternate=""):
        px = self.layout.px
        kind = lookup_kind(entry)
        area = kind
        if entry.category == "overlay-menu":
            area = "atlas" if entry.target[:1] == ("endgame",) else LOOKUP_MENU_AREAS.get(entry.target[:2], kind)
        elif entry.category == "atlas" and kind == "overlay-menu":
            area = "atlas"
        icon, accent = LOOKUP_VISUALS.get(area, ("lookup", None))
        ref, fallback_art = entry.artwork, ""
        if entry.category == "lexicon":
            art_accent, ref = lexicon_entry_visual(entry)
            if art_accent:
                accent = art_accent
        elif kind == "faq" and (topic := FAQ_TOPICS.get(entry.target["topic"])):
            _, icon, accent = topic
        elif kind == "market" or (entry.category == "overlay-menu" and entry.target[:2] == ("lookup", "market")):
            market = entry.target[0] if kind == "market" else (entry.target[2:] or ("Currency",))[0]
            icon, fallback_art = MARKET_ICONS[market], f"topics/market/{market}"
        elif (kind == "atlas" and entry.target["tab"] == "crafting" and entry.favorite_ref
              and (slot := ATLAS_SLOT_ART.get(entry.favorite_ref[-1]))):
            ref = f"assets/ui/icon_{slot}.png"
        color = self.lookup_badge_color(entry, accent)
        size = self._icon_pixels(18)
        if kind == "builds":
            image = build_class_photo(parent, build_entry_class(entry.target), size=size)
        else:
            image = build_icon(parent, ref, size) or build_icon(parent, fallback_art, size)
        badge = " · ".join(filter(None, (tag, entry.details[0]))) if entry.category == "shortcuts" else tag
        row, _ = self.lookup_row(parent, entry.title, lambda: self._pick_lookup(entry), icon, color,
                                 badge=badge, image=image, subtitle=alternate)
        right_column = 2
        if attributes := gem_attribute_badges(self, row, entry):
            for label in attributes.winfo_children():
                self.style_lookup_badge(label, label.cget("fg"), tint=.16)
            attributes.grid(row=0, column=right_column, sticky="e", padx=(px(2), 0))
            right_column += 1
        if self.favorites_visible:
            self.favorite_button(row, lookup_favorite_path(entry), entry.title).grid(row=0, column=right_column, sticky="e")

    def lookup_row(self, parent, title, action, icon, color, *, badge="", image=None, subtitle=""):
        px = self.layout.px
        theme = self.theme
        size = self._icon_pixels(18)
        row = tk.Frame(parent, bg=self.hud_bg)
        row.pack(fill="x", pady=(0, px(2)))
        row.columnconfigure(0, weight=1)
        button = self.small_button(row, title, action)
        button.configure(anchor="w", justify="left", compound="left", bg=self.hud_bg, bd=0,
                         relief="flat", overrelief="flat", highlightbackground=self.hud_bg,
                         padx=self.layout.content_px(5), pady=self.layout.content_px(7),
                         wraplength=max(1, self.layout.width - size - px(125)))
        if image:
            button.configure(image=image)
            button.hud_icon = image
        else:
            self._set_hud_icon(button, icon, size, color)
        button.grid(row=0, column=0, sticky="nsew")
        button.bind("<Configure>", lambda event: button.configure(wraplength=max(1, event.width - size - px(12))))
        badge_label = None
        if badge:
            badge_font = self.ui_font(8, "bold")
            wrap_width = max(self.layout.content_px(100), min(badge_font.measure(badge), self.layout.content_px(150)))
            badge_label = self.small_button(row, badge, action)
            self.style_lookup_badge(badge_label, color)
            badge_label.configure(takefocus=False,
                                  padx=self.layout.content_px(5), pady=px(3 if self.desktop_mode else 2),
                                  wraplength=wrap_width, font=badge_font,
                                  relief="flat", overrelief="flat", bd=0)
            if badge_font.measure(badge) > wrap_width:
                # Tk can request less space than the wrap limit after a word break.
                # Reserve the text width and padding for multiline values.
                row.columnconfigure(1, minsize=wrap_width + 2 * self.layout.content_px(5) + px(6))
            badge_label.grid(row=0, column=1, sticky="ew", padx=(px(4), px(2)))
        if subtitle:
            alternate = self.small_button(row, subtitle, action)
            alternate.configure(anchor="w", justify="left", bg=self.hud_bg, bd=0, takefocus=False,
                                relief="flat", overrelief="flat", highlightbackground=self.hud_bg,
                                padx=size + self.layout.content_px(5), pady=0, font=self.ui_font(8),
                                fg=mix_color(theme.text, self.hud_bg, .24))
            alternate.grid(row=1, column=0, sticky="ew")
            alternate.bind("<Configure>", lambda event: alternate.configure(
                wraplength=max(1, event.width - 2 * size - px(12))))
        tk.Frame(row, bg=theme.edge, height=1).grid(row=2 if subtitle else 1, column=0, columnspan=4, sticky="ew")
        if self.desktop_mode:
            for widget in (button, badge_label, alternate if subtitle else None):
                if widget is not None:
                    self._bind_new_page_tab(widget, action)
        return row, badge_label

    def _pick_lookup(self, entry):
        if not self.lookup_entry_available(entry):
            return
        if lookup_kind(entry) == "overlay-menu" and (self.app.locked_mouse_passthrough or self.lookup_dialog
                                                     or self.app.welcome is not None or self.app.settings_visible()):
            return
        if entry.category == "overlay-menu":
            self._open_lookup_menu(entry.target)
        elif entry.category == "campaign":
            self._show_lookup_area(entry.target)
        elif entry.category == "boss":
            self._show_boss(entry.target)
        elif entry.category == "build-section":
            build, stage, topic = entry.target
            self.app.show_build_guide(build, stage, topic=topic)
        elif entry.category == "market":
            category, name = entry.target
            self._set_lookup("market", subcategory=category, market_query=name)
        elif entry.category == "atlas":
            if entry.target["tab"] == "home":
                self._open_endgame_home()
            else:
                self.open_atlas_tab(entry.target["tab"], entry.target.get("anchor"),
                                    page_title=entry.target.get("page_title"), from_lookup=True)
        elif entry.target == "build-planner-web":
            self.companion.open_planner_website()
        elif entry.category == "tools":
            if entry.target == "regex":
                self.app.regex_state.query, self.app.regex_state.page = "", 0
            elif entry.target == "affixes":
                self.affix_browser = AffixBrowser()
            self._set_lookup("tools", query="", entry=entry)
        elif entry.category == "lexicon":
            self._set_lookup("lexicon", entry=entry)
        else:
            self._set_lookup(entry.category, entry=entry)

    def _open_lookup_menu(self, target):
        match target:
            case ("tab", tab):
                self._activate_hud_tab(tab, search_result=True)
            case ("settings", *page):
                self.app.open_settings(page=page[0] if page else None)
            case ("home",):
                self._lookup_home()
            case ("notes",):
                self.toggle_notes(search_result=True)
            case ("campaign-boss",):
                self._show_boss(self._lookup_campaign_boss())
            case ("endgame", page):
                self.open_atlas_tab(page, from_lookup=True)
            case ("lookup", category, *subcategory):
                self._set_lookup(category, subcategory=subcategory[0] if subcategory else None)
            case ("league-lexicon",):
                self._open_league_lexicon()
            case ("import-build",):
                self.app.import_build()
