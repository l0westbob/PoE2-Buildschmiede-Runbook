"""The Runbook options dialog: pages, search, and every setting the HUD offers."""

from __future__ import annotations

import time
import tkinter as tk
import webbrowser
from tkinter import ttk

import server
from plattform import IS_LINUX, IS_WINDOWS
from poe2_boss_clips import BossClipStore
from poe2_build_import_interface_controls import PlanLooks, photo, surface_grid
from poe2_experience import EXPERIENCE_LEVELS
from poe2_game_panels import BOSS_FIGHT, CONTROLLER_PANEL, CONTROLLER_PANEL_NAME, PANEL_NAMES, PANEL_STATUS
from poe2_hotkeys import (HIDEOUT_ACTION, HUD_HOTKEYS, ITEM_CHECK_ACTION, MODIFIER_KEYSYMS, PadCapture,
                          display_hotkey, pad_text, pressed_hotkey)
from poe2_hud_icons import hud_icon
from poe2_language import LANGUAGES, ui_text
from poe2_overlay_base import (
    BUTTON_BG, CAMPAIGN_CONTEXT_TIPS_LABEL, CARD_ACCENTS, CARD_BACKGROUNDS, ERROR_LOG, FONT_STYLES, GUIDE_SECTIONS,
    HUD_HEIGHT_LIMIT, HUD_LAYOUTS, HUD_QUICK, HUD_TABS, MENU_BACKGROUNDS, MENU_LAYOUT_SETTLE_MS, MODE_LABELS,
    PANEL_EDGE, PANEL_VISIBILITY_MODES, PREVIEW_BG, ROUTE_STAGE_LIMIT_MS, ROUTE_STAGE_POLL_MS, SEARCH_BAR_SECTIONS,
    SETTINGS_TABS, THEMES, TOP_BAR_EDGES, VERTICAL_PAGE_HEIGHTS, theme_label,
)
from poe2_overlay_controls import AutoHideScrollbar, BrassSlider, FlowRow, SettingsSearch, SettingsSwitch, bind_wheel
from poe2_overlay_layout import HUD_MIN_SIZE
from poe2_overlay_lookup import game_settings_guide, search_text
from poe2_overlay_theme_art import (
    CHRISTMAS_MOTIF, CLASSIC, mix_color, paint_christmas_ornaments, paint_christmas_scene, paint_rule,
)
from poe2_overlay_version import APP_NAME, BUILD_LABEL, PACKAGE_CHANNEL
from poe2_second_character import SECOND_CHARACTER_LABEL, second_character_summary


def card_corners(widget, fill, edge, ground, radius, cache):
    """Smooth rounded corners over a flat widget with a one-pixel ring: four small images in its corners."""
    key = (fill, edge, ground, radius)
    if key not in cache:
        size = 2 * (radius + 1) + 1
        grid = surface_grid(size, size, radius, fill, edge, ground)
        half = radius + 1
        cache[key] = [photo(widget, tuple(row[x:x + half] for row in grid[y:y + half]))
                      for x, y in ((0, 0), (size - half, 0), (size - half, size - half), (0, size - half))]
    corners = getattr(widget, "plan_corners", None)
    if corners is None:
        corners = widget.plan_corners = [tk.Label(widget, bd=0, highlightthickness=0, padx=0, pady=0)
                                         for _ in range(4)]
    for label, image, (relx, rely, anchor) in zip(corners, cache[key], ((0, 0, "nw"), (1, 0, "ne"), (1, 1, "se"),
                                                                        (0, 1, "sw"))):
        label.configure(image=image, bg=fill)
        label.place(relx=relx, rely=rely, anchor=anchor, bordermode="outside")
        label.lift()


class SettingsDialogMixin:
    """Methods of StandaloneOverlay, kept apart to keep the HUD module readable."""

    def _capture_hotkey(self, entry):
        """The field takes the key pressed in it instead of typed text. Backspace or Delete alone empties it, Tab
        and Escape keep their usual meaning. A key the Runbook already uses globally never reaches the field: while
        the field has focus, poll_hotkeys hands such a key to it instead of running its action."""
        held = set()
        pad = {"job": None, "capture": None}
        read_pad = getattr(self.native, "controller_buttons", None) if getattr(
            self.native, "controller_hotkeys", False) else None

        def take(text):
            entry.delete(0, "end")
            entry.insert(0, display_hotkey(text, self.language == "en"))

        def poll_pad():
            # A controller combination pressed while the field has focus goes into it like a key.
            pad["job"] = None
            buttons = read_pad()
            if buttons is None:
                return
            if pad["capture"] is None:
                pad["capture"] = PadCapture(buttons)
            elif mask := pad["capture"].update(buttons):
                take(pad_text(mask, self.language == "en"))
            pad["job"] = entry.after(40, poll_pad)

        def stop_pad():
            if pad["job"] is not None:
                entry.after_cancel(pad["job"])
            pad["job"] = pad["capture"] = None

        def focus_in(_event=None):
            held.clear()
            self.hotkey_capture = take
            if read_pad is not None and pad["job"] is None:
                poll_pad()

        def focus_out(_event=None):
            held.clear()
            stop_pad()
            if getattr(self, "hotkey_capture", None) is take:
                self.hotkey_capture = None

        def press(event):
            if event.keysym in MODIFIER_KEYSYMS:
                held.add(MODIFIER_KEYSYMS[event.keysym])
                return "break"
            modifiers = set(held)
            if event.state & 0x1:
                modifiers.add("shift")
            if event.state & 0x4:
                modifiers.add("ctrl")
            if event.keysym in ("Tab", "ISO_Left_Tab", "Escape") and not modifiers - {"shift"}:
                return None
            if event.keysym in ("BackSpace", "Delete") and not modifiers:
                entry.delete(0, "end")
                return "break"
            if event.keysym == "Return" and not modifiers:
                return None
            text = pressed_hotkey(event.keysym, event.char, modifiers, self.language == "en",
                                  virtual_key=event.keycode if IS_WINDOWS else None)
            if text:
                entry.delete(0, "end")
                entry.insert(0, text)
            return "break"

        def release(event):
            held.discard(MODIFIER_KEYSYMS.get(event.keysym))

        entry.bind("<KeyPress>", press)
        entry.bind("<KeyRelease>", release, add="+")
        entry.bind("<FocusIn>", focus_in, add="+")
        entry.bind("<FocusOut>", focus_out, add="+")
        entry.bind("<Destroy>", focus_out, add="+")
        # Pasting would bypass the key check; the field shows only what was pressed.
        for sequence in ("<<Paste>>", "<<PasteSelection>>", "<Button-2>"):
            entry.bind(sequence, lambda _event: "break")

    def open_settings(self, *, page=None):
        if self.welcome is not None:
            self.welcome.lift()
            return
        if self.current.lookup_dialog:
            self.current.lookup_dialog.destroy()
        if self.settings_open():
            if page is not None:
                self.settings.select_page(page)
            if self.settings.state() in {"iconic", "withdrawn"}:
                self.settings.deiconify()
            self.settings.lift()
            self.settings.focus_force()
            return
        # Keep Options independent of HUD remaps and minimization.
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        self.settings = dialog
        style = ttk.Style(dialog)
        from poe2_build_import_interface_workspace import plan_palette

        # The look of the Build Import Interface: its palette, rounded buttons, fields, lists and cards.
        plan = {"looks": None, "palette": None, "family": None}
        plan_buttons, plan_entries, dropdown_boxes, corner_images = [], [], [], {}

        def plan_style(tone, ground, bold, prefix="Settings."):
            # The interface's rounded button in the settings' own pixel font size, whatever Tk's point scaling.
            name = prefix + plan["looks"].button(tone, ground, size=10, bold=bold)
            style.configure(name, font=(plan["family"], -px(13), "bold" if bold else "normal"))
            return name

        def dress_button(button, tone, ground, bold):
            button.configure(style=plan_style(tone, getattr(plan["palette"], ground), bold))

        def plan_button(parent, tone="card", ground="card", *, bold=False, **options):
            button = ttk.Button(parent, cursor="hand2", takefocus=True, **options)
            plan_buttons.append((button, tone, ground, bold))
            if plan["looks"] is not None:
                dress_button(button, tone, ground, bold)
            return button

        guide = self.current
        layout = guide.layout
        px = layout.px
        left, top, right, bottom = layout._work_area(layout.x, layout.y, layout.width, layout.height)
        width = min(px(900), right - left - px(24))
        default_height = min(px(700), bottom - top - px(40))
        fit_job = None
        guide._clear_wheel_target()

        def restore_inputs(event):
            if event.widget is dialog:
                if fit_job is not None:
                    dialog.after_cancel(fit_job)
                self.settings = None
                if not self.closed and self.hud_visible and self.current is guide:
                    guide._sync_click_mode()
                    guide._schedule_targets()
        dialog.bind("<Destroy>", restore_inputs)
        dialog.bind("<Configure>", lambda event: guide._schedule_targets() if event.widget is dialog else None)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        labels = []
        def caption(text):
            variable = tk.StringVar(dialog)
            labels.append((variable, text))
            return variable

        def update_labels():
            tr = lambda value: ui_text(value, self.language)
            name = "Settings" if self.language == "en" else "Optionen"
            dialog.title(f"{name} · {APP_NAME}")
            for variable, value in labels:
                variable.set(value(tr) if callable(value) else tr(value))
            sync_page_label()
            welcome_actions.reflow()
            dialog.refresh_manual_level()
            dialog.refresh_panel_status()
            dialog.sync_hud_layout()
            settings_search.set_language(self.language)

        dialog.attributes("-topmost", not self.second_monitor_mode)
        dialog.resizable(True, True)
        dialog.configure(bg=PANEL_EDGE, padx=0, pady=0)
        bar = tk.Frame(dialog, padx=px(16), pady=px(9))
        bar.pack(fill="x")
        bar_line = tk.Frame(dialog, height=1, bd=0)
        bar_line.pack(fill="x")
        trim = tk.Canvas(dialog, bd=0, highlightthickness=0, height=guide.layout.px(8))

        def draw_trim(event=None):
            trim.delete("all")
            paint_rule(trim, self.theme, trim.winfo_width(), trim.winfo_height(), guide.layout.px)

        trim.bind("<Configure>", draw_trim)
        bar.columnconfigure(1, weight=1)
        mark = tk.Label(bar, image=self.brand_mark(px(48)), bd=0)
        mark.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, px(9)))
        title = tk.Label(bar, textvariable=caption(lambda _: APP_NAME),
                         anchor="w", justify="left", bd=0, padx=0, pady=0)
        title.grid(row=0, column=1, sticky="ew")
        title.bind("<Configure>", lambda event: title.configure(wraplength=max(1, event.width)))
        port = tk.Label(bar, text=f"Port {self.http.server_port}", anchor="w", bd=0)
        port.grid(row=1, column=1, sticky="w", pady=(px(1), 0))
        finish_button = plan_button(bar, "plain", "bar", textvariable=caption(
            lambda _: "Quit Runbook" if self.language == "en" else "Runbook beenden"),
            command=self.close, padding=(px(12), px(5)))
        finish_button.grid(row=0, column=2, rowspan=2, sticky="e", padx=(px(10), 0))
        ornaments = tk.Canvas(bar, bd=0, highlightthickness=0, takefocus=False, width=1, height=1)
        sidebar_scene_visible = False

        def draw_options_ornaments(event=None):
            ornaments.delete("christmas_ornament")
            ornaments.delete("christmas_scene")
            theme = self.theme
            start = max(title.winfo_x() + title.winfo_reqwidth(), port.winfo_x() + port.winfo_width()) + px(15)
            right = finish_button.winfo_x() - px(12)
            top = px(7)
            height = bar.winfo_height() - top - px(7)
            if theme.treatment.motif != CHRISTMAS_MOTIF or right - start < px(17) or height < px(13):
                ornaments.place_forget()
                return
            ornaments.configure(bg=bar.cget("bg"))
            ornaments.place(x=start, y=top, width=right-start, height=height)
            width = right - start
            if not sidebar_scene_visible and paint_christmas_scene(
                    ornaments, theme, (0, 0, width, height), px):
                return
            paint_christmas_ornaments(ornaments, theme, (0, 0, width, height), px, limit=5)

        for widget in (bar, title, port, finish_button):
            widget.bind("<Configure>", draw_options_ornaments, add="+")

        footer = tk.Frame(dialog, padx=px(12), pady=px(8))
        footer.pack(side="bottom", fill="x")
        footer_line = tk.Frame(dialog, height=1, bd=0)
        footer_line.pack(side="bottom", fill="x")
        settings_body = tk.Frame(dialog, bd=0)
        settings_body.pack(fill="both", expand=True)
        settings_body.columnconfigure(1, weight=1)
        settings_body.rowconfigure(0, weight=1)
        pane = tk.Frame(settings_body, bd=0)
        pane.grid(row=0, column=1, sticky="nsew", padx=(px(18), px(14)), pady=(px(12), px(4)))
        viewport = tk.Canvas(pane, bg=BUTTON_BG, bd=0, highlightthickness=0)
        scroll = ttk.Scrollbar(pane, orient="vertical", command=viewport.yview, style="Settings.Vertical.TScrollbar")

        def sync_scroll(first, last):
            scroll.set(first, last)
            if float(first) > 0 or float(last) < 1:
                if not scroll.winfo_manager():
                    scroll.place(in_=viewport, relx=1, x=-px(2), rely=0.02, relheight=0.96, anchor="ne")
                    scroll.lift()
            elif scroll.winfo_manager():
                scroll.place_forget()

        viewport.configure(yscrollcommand=sync_scroll)
        sheet = tk.Frame(viewport, padx=px(12), pady=px(8))
        experience_keys = tuple(EXPERIENCE_LEVELS)
        experience_index = experience_keys.index(self.experience_level)
        first_steps = self.experience_level == "first_steps"
        campaign_options = self.allows("campaign_tools")
        clip_options = self.allows("endgame")
        timer_options = self.allows("timers")
        experimental_options = self.allows("experimental")
        footer_buttons = []
        hotkey_rows = []
        column_count = None
        action_columns = None
        gap = layout.px(7)  # space between option cards
        row_gap = layout.px(1)  # vertical space between rows inside a card
        inline_buttons = []
        reference_buttons = []

        def group(parent, label, explanation=None):
            panel = tk.LabelFrame(parent, labelanchor="nw")
            heading = tk.Label(panel, textvariable=caption(label), anchor="w")
            panel.configure(labelwidget=heading)
            if explanation:
                heading.bind("<Enter>", lambda _: show_explanation(heading, explanation[self.language == "en"]))
                heading.bind("<Leave>", lambda _: nav_hint.place_forget())
            return panel

        settings_pages = {}
        page_buttons = {}
        available_pages = SETTINGS_TABS.copy()
        if not campaign_options:
            available_pages.pop("website")
        nav = tk.Frame(settings_body, bd=0, highlightthickness=0)
        nav.grid(row=0, column=0, sticky="ns")
        nav.columnconfigure(1, minsize=px(10))
        nav.rowconfigure(0, weight=1)
        nav_view = tk.Canvas(nav, height=1, bd=0, highlightthickness=0)
        nav_view.grid(row=0, column=0, sticky="ns")
        nav_scroll = AutoHideScrollbar(nav, orient="vertical", command=nav_view.yview,
                                       style="Settings.Vertical.TScrollbar")
        nav_scroll.grid(row=0, column=1, sticky="ns")
        nav_view.configure(yscrollcommand=nav_scroll.set)
        nav_divider = tk.Frame(nav, width=px(1), bd=0)
        nav_divider.grid(row=0, column=2, rowspan=3, sticky="ns")
        status_rule = tk.Frame(nav, height=px(1), bd=0)
        status_rule.grid(row=1, column=0, columnspan=2, sticky="ew", padx=px(10))
        nav_status = tk.Frame(nav, padx=px(10), pady=px(9), bd=0)
        nav_status.grid(row=2, column=0, columnspan=2, sticky="ew")
        status_version = tk.Label(nav_status, text=BUILD_LABEL, bd=0, padx=0, pady=0)
        status_version.pack(fill="x", pady=(0, px(3)))
        update_button = plan_button(nav_status, "plain", "rail", compound="left", padding=(px(8), px(4)),
                                    textvariable=caption(
            lambda _: "Check for updates" if self.language == "en" else "Nach Updates suchen"),
            command=lambda: self.check_companion_update(manual=True))
        update_button.pack(fill="x")
        page_nav = tk.Frame(nav_view, pady=px(10))
        page_nav.columnconfigure(1, weight=1)
        nav_window = nav_view.create_window(0, 0, anchor="nw", window=page_nav)
        page_heading = tk.Frame(pane, bd=0)
        page_heading.pack(fill="x")
        page_heading.columnconfigure(0, weight=1)
        page_title = tk.Label(page_heading, anchor="w", padx=px(12), pady=px(3), bd=0)
        page_title.grid(row=0, column=0, sticky="ew")
        page_subtitle = tk.Label(pane, anchor="w", justify="left", padx=px(12), pady=px(2), bd=0)
        page_subtitle.pack(fill="x")
        page_subtitle.bind("<Configure>", lambda event: page_subtitle.configure(
            wraplength=max(1, event.width - 2 * px(12))))
        viewport.pack(fill="both", expand=True)
        nav.lower(pane)
        nav_hint = tk.Label(dialog, bd=0, highlightthickness=1, padx=px(8), pady=px(4),
                            wraplength=px(260), justify="left")
        active_page = None
        compact_nav = None
        section_labels = []
        page_markers = {}
        page_icons = {"general": "home", "hud": "modifier", "design": "ritual", "hotkeys": "keyboard",
                      "campaign": "quest", "website": "external"}

        def draw_sidebar_christmas():
            nonlocal sidebar_scene_visible
            nav_view.delete("christmas_scene")
            theme = self.theme
            sidebar_scene_visible = (theme.treatment.motif == CHRISTMAS_MOTIF and paint_christmas_scene(
                nav_view, theme, (px(6), page_nav.winfo_reqheight() + px(10),
                                  nav_view.winfo_width() - px(6), nav_view.winfo_height() - px(9)), px))
            draw_options_ornaments()

        def update_nav_region(event=None):
            content_height = page_nav.winfo_reqheight()
            visible_height = nav_view.winfo_height()
            nav_view.configure(scrollregion=(0, 0, nav_view.winfo_width(),
                                             max(content_height, visible_height)))
            if content_height <= visible_height:
                nav_view.yview_moveto(0)
            draw_sidebar_christmas()

        def fit_nav_view(event):
            nav_view.itemconfigure(nav_window, width=event.width)
            update_nav_region()
            button = dialog.focus_get()
            reveal_nav_button(button if button in page_buttons.values() else page_buttons[active_page])

        def reveal_nav_button(button):
            height = nav_view.winfo_height()
            top = nav_view.canvasy(0)
            y = button.winfo_y()
            bottom = y + button.winfo_height()
            if y < top or bottom > top + height:
                nav_view.yview_moveto((y if y < top else bottom - height) / page_nav.winfo_reqheight())

        def show_explanation(widget, message, *, navigation=False):
            nav_hint.configure(text=message)
            x = widget.winfo_rootx() - dialog.winfo_rootx()
            y = widget.winfo_rooty() - dialog.winfo_rooty()
            if navigation:
                x = nav.winfo_rootx() + nav.winfo_width() - dialog.winfo_rootx() + px(3)
            else:
                y += widget.winfo_height() + px(2)
            x = max(0, min(x, dialog.winfo_width() - nav_hint.winfo_reqwidth()))
            y = max(0, min(y, dialog.winfo_height() - nav_hint.winfo_reqheight()))
            nav_hint.place(x=x, y=y)
            nav_hint.lift()

        def show_nav_hint(button, key=None):
            label = button.getvar(button.cget("textvariable"))
            if key is not None:
                detail = page_subtitles[key][self.language == "en"]
                show_explanation(button, f"{label}\n{detail}" if compact_nav else detail, navigation=True)
            elif compact_nav:
                show_explanation(button, label, navigation=True)

        def arrange_navigation(width):
            nonlocal compact_nav
            if width <= 1:
                return
            full_width = px(176)
            compact = width < full_width + px(10) + gap + px(510)
            if compact == compact_nav:
                return
            compact_nav = compact
            nav_hint.place_forget()
            nav_width = px(54) if compact else full_width
            nav_view.configure(width=nav_width)
            for label in section_labels:
                label.grid_remove() if compact else label.grid()
            for button in page_buttons.values():
                button.configure(compound="none" if compact else "left")
            style_page_buttons()
            status_version.configure(anchor="center" if compact else "w")
            update_button.configure(compound="none" if compact else "left")
            # Keep the dialog's requested width constant when the rail narrows.
            content_request = body_request - nav_width - px(10) - px(1) - px(32)
            viewport.configure(width=max(1, content_request))
            queue_fit()

        def style_page_buttons():
            looks, colors = plan["looks"], plan["palette"]
            if looks is None:
                return
            rail = colors.rail
            for key, button in page_buttons.items():
                selected = key == active_page
                icon = hud_icon(button, page_icons[key], px(15), colors.accent if selected else colors.muted)
                button.nav_icon = icon
                # A row of the rail: text from the left, a narrow rail shows the icon alone.
                name = plan_style("selected" if selected else "page", rail, selected,
                                  "Icon.Settings." if compact_nav else "Nav.Settings.")
                style.configure(name, anchor="center" if compact_nav else "w",
                                padding=(px(6), px(6)) if compact_nav else (px(10), px(6)))
                button.configure(image=icon, style=name)
                page_markers[key].configure(bg=colors.accent if selected else rail)

        page_subtitles = {
            "general": ("Sprache, Funktionsumfang und was beim Start passiert.",
                        "Language, feature profile, and what happens at startup."),
            "hud": ("Lege fest, welche Reiter und Bedienelemente in der Spielansicht sichtbar sind.",
                    "Choose which tabs and controls appear in the in-game view."),
            "design": ("Passe Darstellung, Größe und Farben des HUDs an.",
                       "Adjust the in-game view’s appearance, size, and colors."),
            "hotkeys": ("Lege Tastenkürzel für das Runbook fest.", "Set keyboard shortcuts for Runbook."),
            "campaign": ("Stelle Kampagnenansicht, Gebietserkennung und Verhalten der Spielansicht ein.",
                         "Set the campaign view, area detection, and in-game view behavior."),
            "website": ("Verwalte Website-Inhalte und Boss-Clips im Runbook.",
                        "Manage website content and boss clips in Runbook."),
        }
        if first_steps:
            page_subtitles.update({
                "hud": ("Wähle die Anordnung und die Schnelleinstellungen der Spielansicht.",
                        "Choose the in-game layout and quick controls."),
                "design": ("Wähle ein Theme und passe die Größe der Spielansicht an.",
                           "Choose a theme and adjust the size of the in-game view."),
            })
        def place_game_settings_link(event=None):
            if active_page == "campaign":
                width = page_heading.winfo_width()
                narrow = 1 < width < page_title.winfo_reqwidth() + game_settings_link.winfo_reqwidth() + 2 * gap
                game_settings_link.grid(row=1 if narrow else 0, column=0 if narrow else 1,
                                        columnspan=2 if narrow else 1, sticky="e", padx=gap, pady=px(2))
            else:
                game_settings_link.grid_remove()
            if event is not None:
                queue_fit()

        def sync_page_label():
            button = page_buttons[active_page]
            page_title.configure(text=button.getvar(button.cget("textvariable")))
            page_subtitle.configure(text=page_subtitles[active_page][self.language == "en"])
            place_game_settings_link()

        page_stage = {"job": None, "key": None, "deadline": 0}

        def cancel_page_stage():
            if page_stage["job"] is not None:
                dialog.after_cancel(page_stage["job"])
                page_stage["job"] = None
            if page_stage["key"] is not None:
                settings_pages[page_stage["key"]].place_forget()
                page_stage["key"] = None

        def finish_page_stage():
            page_stage["job"] = None
            key = page_stage["key"]
            if key is None or not dialog.winfo_exists():
                return
            page = settings_pages[key]
            if time.monotonic() < page_stage["deadline"] and self.guide_type._layout_pending(page):
                page_stage["job"] = dialog.after(ROUTE_STAGE_POLL_MS, finish_page_stage)
                return
            page.place_forget()
            page_stage["key"] = None
            show_page(key)

        def select_page(key, *, staged=False):
            if key not in settings_pages:
                return
            cancel_page_stage()
            width = sheet.winfo_width() - 2 * int(sheet.cget("padx"))
            if staged and self.native and key != active_page and width > 1 and sheet.winfo_ismapped():
                # A page shown for the first time creates its native controls. It is arranged
                # outside the viewport while the current page stays visible.
                settings_pages[key].place(x=-width - px(40), y=0, width=width)
                page_stage.update(key=key, deadline=time.monotonic() + ROUTE_STAGE_LIMIT_MS / 1000)
                page_stage["job"] = dialog.after(MENU_LAYOUT_SETTLE_MS, finish_page_stage)
                return
            show_page(key)

        def show_page(key):
            nonlocal active_page
            settings_search.clear_highlight()
            if active_page is not None:
                settings_pages[active_page].pack_forget()
            active_page = key
            sync_page_label()
            style_page_buttons()
            nav_hint.place_forget()
            nav_view.after_idle(lambda: reveal_nav_button(page_buttons[active_page]))
            settings_pages[key].pack(fill="x")
            viewport.yview_moveto(0)
            queue_fit()

        dialog.select_page = select_page

        row = 0
        for name, keys_in_section in (("Runbook", ("general",)),
                                      (("Controls" if self.language == "en" else "Bedienung"), ("hud", "design", "hotkeys")),
                                      ("PoE2", ("campaign", "website"))):
            label = tk.Label(page_nav, text="\u2009".join(name.upper()), anchor="w", bd=0)
            section_labels.append(label)
            label.grid(row=row, column=1, sticky="ew", padx=(px(15), px(10)), pady=(px(13) if row else px(2), px(4)))
            row += 1
            for key in keys_in_section:
                if key not in available_pages:
                    continue
                de, en = available_pages[key]
                settings_pages[key] = tk.Frame(sheet)
                page_markers[key] = tk.Frame(page_nav, width=px(3))
                page_markers[key].grid(row=row, column=0, sticky="ns", padx=(px(4), 0), pady=px(5))
                button = ttk.Button(page_nav, cursor="hand2", compound="left", takefocus=True,
                                    textvariable=caption(lambda _, de=de, en=en: en if self.language == "en" else de),
                                    command=lambda key=key: select_page(key, staged=True))
                page_buttons[key] = button
                button.grid(row=row, column=1, sticky="ew", padx=(px(5), px(10)), pady=px(1))
                button.bind("<Enter>", lambda event, key=key: show_nav_hint(event.widget, key))
                button.bind("<Leave>", lambda _: nav_hint.place_forget())
                button.bind("<FocusIn>", lambda event: reveal_nav_button(event.widget))
                row += 1
        nav_view.bind("<Configure>", fit_nav_view)
        page_nav.bind("<Configure>", update_nav_region)
        update_button.bind("<Enter>", lambda event: show_nav_hint(event.widget))
        update_button.bind("<Leave>", lambda _: nav_hint.place_forget())
        update_button.bind("<FocusIn>", lambda event: show_nav_hint(event.widget))
        update_button.bind("<FocusOut>", lambda _: nav_hint.place_forget())
        search_aliases = (
            (("Anordnung der Spielansicht", "In-game view layout"), "position ausrichtung oben mittig vertikal vertical hud layout"),
            (("Suchleiste pro Seite", "Search bar by page"), "suche einblenden ausblenden runbook search show hide"),
            (("Automatische Sichtbarkeit", "Automatic visibility"), "auto hide autohide auto collapse"),
            (("Hotkeys", "Tastenkürzel", "Shortcuts"), "hotkey tastatur shortcut keybind"),
            (("Lagertruhe", "Stash"), "stash lagertruhe"),
            (("Inventar", "Inventory"), "inventory inventar"),
            (("Gebietserkennung", "Area detection"), "client.txt log zonenerkennung"),
            (CAMPAIGN_CONTEXT_TIPS_LABEL, "intelligent fokus focus tipps hints gebiet quest"),
            (("Kampagnenanzeige", "Campaign display"), "kampagnenbuch campaign book hinweise tips"),
            (("Bei passender Build-Guide-Seite sichtbar lassen", "Keep visible beside the matching build guide page"),
             "gem fenster gems passivbaum passive tree build guide sichtbar ausblenden"),
            (("Standardansicht der Kampagne", "Default campaign view"), "intelligent fokus focus kompakt ausführlich compact detailed"),
        )
        settings_search = SettingsSearch(dialog, settings_pages, available_pages, select_page,
                                         viewport, sheet, px, search_text, search_aliases)
        # The search sits atop the page column, as the page row of the Build Import Interface.
        settings_search.pack(in_=pane, before=page_heading, fill="x", pady=(0, px(12)))
        footer.lift(settings_body)
        settings_search.bind("<Configure>", lambda _: queue_fit())
        dialog.bind("<Configure>", lambda event: settings_search.limit_results(2 if event.height < px(390) else 5)
                    if event.widget is dialog else None, add="+")
        frame = settings_pages["general"]

        def detail_group(label, available=True, *, explanation=None):
            panel = group(frame, label, explanation)
            if available:
                panel.pack(fill="x", pady=(0, gap))
            return panel

        def inline_button(parent, tone="card", ground="card", **options):
            button = plan_button(parent, tone, ground, padding=(px(11), px(4)), **options)
            inline_buttons.append(button)
            return button

        def open_reference(category, **target):
            dialog.withdraw()
            self.open_lookup(category, **target)

        def reference_button(parent, labels, command):
            button = inline_button(parent, "plain", "shell", compound="left", command=command,
                                   textvariable=caption(lambda _: labels[self.language == "en"]))
            reference_buttons.append(button)
            return button

        game_settings_link = reference_button(
            page_heading, ("Empfohlene Spieleinstellungen", "Recommended game settings"),
            lambda: open_reference("tips", entry=game_settings_guide(self.language)),
        )
        settings_search.page_actions["campaign"] = game_settings_link
        page_heading.bind("<Configure>", place_game_settings_link)
        sheet_window = viewport.create_window(0, 0, anchor="nw", window=sheet)

        def fit_page():
            nonlocal fit_job
            fit_job = None
            page_heading_height = page_heading.winfo_reqheight() + page_subtitle.winfo_reqheight()
            chrome = sum(widget.winfo_reqheight() for widget in (bar, bar_line, settings_search, footer, footer_line))
            chrome += page_heading_height + px(12) + px(12) + px(4) + px(2)
            chrome += trim.winfo_reqheight() if trim.winfo_manager() else 0
            if dialog.winfo_ismapped():
                # The client origin already includes the title bar and top border.
                available_height = bottom - max(top, dialog.winfo_rooty()) - px(8)
            else:
                available_height = bottom - top - px(38)
            available = max(px(90), available_height - chrome)
            rail_minimum = (page_nav.winfo_reqheight() + nav_status.winfo_reqheight() + status_rule.winfo_reqheight()
                            - page_heading_height - settings_search.winfo_reqheight() - px(28))
            requested = max(sheet.winfo_reqheight(), rail_minimum, default_height - chrome)
            height = min(requested, available)
            if viewport.winfo_pixels(viewport.cget("height")) != height:
                viewport.configure(height=height)

        def queue_fit():
            nonlocal fit_job
            if fit_job is None:
                fit_job = viewport.after_idle(fit_page)

        def update_region(event=None):
            box = viewport.bbox(sheet_window)
            if box:
                visible_height = viewport.winfo_height()
                viewport.configure(scrollregion=(0, 0, box[2], max(box[3], visible_height)))
                if box[3] <= visible_height:
                    viewport.yview_moveto(0)
            if event is not None and event.widget is sheet:
                queue_fit()

        def arrange_actions(width):
            nonlocal action_columns
            side_padding = 2 * sum(footer.winfo_pixels(footer.cget(option)) for option in ("padx", "highlightthickness"))
            button_width = max(button.winfo_reqwidth() for button in footer_buttons) + 8
            columns = max(1, min(len(footer_buttons), (width - side_padding) // button_width))
            if columns == action_columns:
                return
            action_columns = columns
            single_row = columns == len(footer_buttons)
            for col in range(len(footer_buttons)):
                expanding = col == columns - 1 if single_row else col < columns
                footer.columnconfigure(col, weight=int(expanding),
                                       uniform="actions" if col < columns and not single_row else "")
            for i, button in enumerate(footer_buttons):
                row, column = divmod(i, columns)
                span = columns - column if button is feedback_button else 1
                anchor = ("e" if button is feedback_button else "w") if single_row else "nsew"
                button.grid(row=row, column=column, columnspan=span, sticky=anchor, padx=px(4), pady=px(1))

        def arrange_footer(event):
            arrange_actions(event.width)
            queue_fit()

        def arrange(width):
            nonlocal column_count
            if width <= 1:
                return
            # Two pairs per row only while every field keeps room for a combination such as Ctrl+Shift+F10.
            half = (len(hotkey_rows) + 1) // 2
            needed = sum(max(label.winfo_reqwidth() for label, _ in part) + max(entry.winfo_reqwidth() for _, entry in part)
                         for part in (hotkey_rows[:half], hotkey_rows[half:]) if part) + layout.px(70)
            wide = width >= max(layout.px(670), needed)
            columns = 4 if wide else 2
            if columns != column_count:
                column_count = columns
                hotkey_split = (len(hotkey_rows) + 1) // 2 if wide else len(hotkey_rows)
                for i, (label, entry) in enumerate(hotkey_rows):
                    row, column = i % hotkey_split, (i // hotkey_split) * 2
                    label.grid(row=row, column=column, sticky="w", padx=(layout.px(18) if column else 0, layout.px(10)),
                               pady=row_gap)
                    entry.grid(row=row, column=column+1, sticky="ew", pady=row_gap)
                keys.columnconfigure(3, weight=int(wide))
                hotkey_hint.grid(row=hotkey_split, column=0, columnspan=columns, sticky="w", pady=(layout.px(6), 0))
                hotkey_save.grid(row=hotkey_split + 1, column=0, columnspan=columns, sticky="e",
                                 pady=(gap, row_gap))
            viewport.itemconfigure(sheet_window, width=max(1, width - px(4)))
            update_region()
        sheet.bind("<Configure>", update_region)
        viewport.configure(yscrollincrement=layout.px(24))

        def scroll_options(steps):
            first, last = viewport.yview()
            if (steps < 0 and first > 0) or (steps > 0 and last < 1):
                viewport.yview_scroll(steps, "units")
            return "break"

        def scroll_nav(steps):
            nav_hint.place_forget()
            first, last = nav_view.yview()
            if (steps < 0 and first > 0) or (steps > 0 and last < 1):
                nav_view.yview_scroll(steps, "units")
            return "break"

        bind_wheel(dialog, scroll_options)
        for widget in (nav, nav_view, nav_scroll, page_nav, *section_labels,
                       *page_buttons.values(), *page_markers.values()):
            bind_wheel(widget, scroll_nav)

        def settings_dropdown(parent, width):
            box = ttk.Combobox(parent, style="Settings.Guide.TCombobox", state="readonly", width=width)
            bind_wheel(box, scroll_options)
            dropdown_boxes.append(box)
            return box

        experience = group(
            frame, lambda _: "Feature profile" if self.language == "en" else "Funktionsumfang",
            ("Hier wählst du, wie viele Werkzeuge und Menüs das Runbook zeigt.",
             "Choose how many tools and menus Runbook shows."))
        experience.pack(fill="x", pady=(0, gap))
        experience_box = settings_dropdown(experience, width=24)
        experience_box.pack(fill="x")

        def update_experience_choices():
            experience_box.configure(values=[labels[self.language == "en"] for labels in EXPERIENCE_LEVELS.values()])
            experience_box.current(experience_index)

        def select_experience(event):
            index = experience_box.current()
            if index >= 0 and index != experience_index:
                self.set_experience(experience_keys[index])

        update_experience_choices()
        experience_box.bind("<<ComboboxSelected>>", select_experience)
        experience_description = tk.Label(experience, justify="left", anchor="w",
                                          textvariable=caption(lambda _: EXPERIENCE_LEVELS[self.experience_level][
                                              2 + (self.language == "en")]))
        experience_description.pack(fill="x", pady=(layout.px(5), row_gap))
        experience_description.bind("<Configure>", lambda event: experience_description.configure(
            wraplength=event.width) if event.width > 1 else None)

        frame = settings_pages["hud"]
        arrangement = detail_group(lambda _: "In-game view layout" if self.language == "en" else "Anordnung der Spielansicht")
        price_view = detail_group(
            lambda _: "Price check view" if self.language == "en" else "Preis-Check-Ansicht",
            explanation=("So sieht das Fenster aus, das der Preis-Check-Hotkey öffnet.",
                         "How the window the price check hotkey opens looks."))
        arrangement_box = settings_dropdown(arrangement, width=24)
        arrangement_box.pack(fill="x")
        edge_controls = tk.Frame(arrangement)
        tk.Label(edge_controls, anchor="w", textvariable=caption(
            lambda _: "Icon bar position" if self.language == "en" else "Position der Symbolleisten")).pack(fill="x")
        edge_box = settings_dropdown(edge_controls, width=24)
        edge_box.pack(fill="x")
        tk.Label(edge_controls, anchor="w", textvariable=caption(
            lambda _: "Page height" if self.language == "en" else "Höhe der Seiten")).pack(fill="x", pady=(row_gap, 0))
        page_height_box = settings_dropdown(edge_controls, width=24)
        page_height_box.pack(fill="x")

        def select_top_bar_edge(_event):
            index = edge_box.current()
            if index >= 0:
                self.set_top_bar_edge(tuple(TOP_BAR_EDGES)[index])

        def select_page_height(_event):
            index = page_height_box.current()
            if index >= 0:
                self.set_vertical_page_height(tuple(VERTICAL_PAGE_HEIGHTS)[index])

        def sync_hud_layout():
            english = self.language == "en"
            arrangement_box.configure(values=[labels[english] for labels in HUD_LAYOUTS.values()])
            arrangement_box.current(tuple(HUD_LAYOUTS).index(self.hud_layout))
            state = "disabled" if self.second_monitor_mode else "readonly"
            arrangement_box.configure(state=state)
            edge_box.configure(values=[labels[english] for labels in TOP_BAR_EDGES.values()], state=state)
            edge_box.current(tuple(TOP_BAR_EDGES).index(self.top_bar_edge))
            page_height_box.configure(values=[labels[english] for labels in VERTICAL_PAGE_HEIGHTS.values()], state=state)
            page_height_box.current(tuple(VERTICAL_PAGE_HEIGHTS).index(self.vertical_page_height))
            if self.hud_layout == "top_bar":
                edge_controls.pack(after=arrangement_box, fill="x", pady=(row_gap, 0))
            else:
                edge_controls.pack_forget()
            update_search_bar_options()
            dialog.sync_hud_dimensions()

        def select_hud_layout(_event):
            index = arrangement_box.current()
            if index >= 0:
                self.set_hud_layout(tuple(HUD_LAYOUTS)[index])

        dialog.sync_hud_layout = sync_hud_layout
        arrangement_box.bind("<<ComboboxSelected>>", select_hud_layout)
        edge_box.bind("<<ComboboxSelected>>", select_top_bar_edge)
        page_height_box.bind("<<ComboboxSelected>>", select_page_height)
        hud_controls = detail_group(lambda _: "In-game tabs" if self.language == "en" else "Reiter der Spielansicht",
                                    not first_steps)
        search_controls = detail_group(lambda _: "Search bar by page" if self.language == "en" else "Suchleiste pro Seite",
                                       not first_steps)
        quick_controls = detail_group(lambda _: "Quick settings" if self.language == "en" else "Schnelleinstellungen")
        quick_visible = tk.BooleanVar(dialog, self.prefs.get("hud_quick_visible", True))
        hud_visibility_buttons = []
        switch_language = caption(lambda _: self.language)

        def switch(parent, **options):
            return SettingsSwitch(parent, language=switch_language, px=px, **options)

        second_monitor = tk.BooleanVar(dialog, self.second_monitor_mode)
        switch(arrangement, variable=second_monitor,
               textvariable=caption(lambda _: "Second monitor mode" if self.language == "en" else "Zweitmonitor-Modus"),
               command=lambda: self.set_second_monitor_mode(second_monitor.get())).pack(fill="x", pady=row_gap)
        price_check_only = tk.BooleanVar(dialog, self.price_check_only)
        switch(arrangement, variable=price_check_only,
               textvariable=caption(lambda _: "Price check only (no HUD)" if self.language == "en"
                                    else "Nur Preis-Check (ohne HUD)"),
               command=lambda: self.set_price_check_only(price_check_only.get())).pack(fill="x", pady=row_gap)

        from poe2_price_views import view_choices, view_key

        price_view_box = settings_dropdown(price_view, width=24)
        price_view_box.pack(fill="x")
        price_view_text = tk.Label(price_view, justify="left", anchor="w", textvariable=caption(
            lambda _: next(text for key, _, text in view_choices(self.language) if key == view_key(self))))
        price_view_text.pack(fill="x", pady=(px(5), row_gap))
        price_view_text.bind("<Configure>", lambda event: price_view_text.configure(
            wraplength=event.width) if event.width > 1 else None)

        def update_price_view_choices():
            choices = view_choices(self.language)
            price_view_box.configure(values=[name for _, name, _ in choices])
            price_view_box.current([key for key, _, _ in choices].index(view_key(self)))

        def select_price_view(_event):
            index = price_view_box.current()
            if index >= 0:
                self.save_preferences(item_check_view=view_choices(self.language)[index][0])
                update_labels()

        update_price_view_choices()
        price_view_box.bind("<<ComboboxSelected>>", select_price_view)

        def press_toggle(event):
            # Keep the normal ttk release and keyboard bindings without drawing focus on mouse clicks.
            button = event.widget
            if button.instate(("!disabled",)):
                if dialog.focus_get() == button:
                    dialog.focus_set()
                button.state(("pressed",))
            return "break"

        def visibility_options(container, items, preference):
            icons = {"lookup": "learn", "lock": "locked"}
            for key, (de, en, feature) in items.items():
                if feature is not None and not self.allows(feature):
                    continue
                checked = tk.BooleanVar(dialog, key not in self.prefs.get(preference, ()))
                control = switch(
                    container, variable=checked, compound="left",
                    textvariable=caption(lambda _, de=de, en=en: en if self.language == "en" else de),
                    command=lambda key=key, checked=checked: self.set_hud_visibility(
                        preference, names=(key,), visible=checked.get()))
                control.pack(fill="x", pady=row_gap)
                hud_visibility_buttons.append((control.button, icons.get(key, key)))

        if not first_steps:
            visibility_options(hud_controls, HUD_TABS, "hidden_hud_tabs")

        dialog.search_bar_visibility = {}
        search_layout = tk.StringVar(dialog)
        tk.Label(search_controls, textvariable=search_layout, anchor="w", justify="left").pack(fill="x", pady=row_gap)

        def update_search_bar_options():
            for key, variable in dialog.search_bar_visibility.items():
                variable.set(self.search_bar_visible(key))
            if self.vertical_hud_active:
                search_layout.set("Vertical HUD" if self.language == "en" else "Vertikales HUD")
            else:
                search_layout.set("Classic HUD and second monitor" if self.language == "en"
                                  else "Klassisches HUD und Zweitmonitor")

        for key, (de, en, feature) in (() if first_steps else SEARCH_BAR_SECTIONS.items()):
            if feature and not self.allows(feature):
                continue
            checked = tk.BooleanVar(dialog, self.search_bar_visible(key))
            dialog.search_bar_visibility[key] = checked
            if key == "lookup":
                de, en = "Nachschlagen (immer sichtbar)", "Lookup (always visible)"
            control = switch(search_controls, variable=checked,
                             textvariable=caption(lambda _, de=de, en=en: en if self.language == "en" else de),
                             command=lambda key=key, checked=checked: self.set_search_bar_visible(key, checked.get()))
            if key == "lookup":
                control.state(("disabled",))
            control.pack(fill="x", pady=row_gap)

        def toggle_quick_bar():
            self.set_hud_visibility("hud_quick_visible", visible=quick_visible.get())
            if quick_visible.get():
                quick_visibility.pack(fill="x", pady=(px(5), row_gap))
            else:
                quick_visibility.pack_forget()

        switch(quick_controls, variable=quick_visible,
               textvariable=caption(lambda _: "Show quick settings" if self.language == "en"
                                    else "Schnelleinstellungen anzeigen"),
               command=toggle_quick_bar).pack(fill="x", pady=row_gap)
        quick_visibility = tk.Frame(quick_controls, bd=0, highlightthickness=0)
        if quick_visible.get():
            quick_visibility.pack(fill="x", pady=(px(5), row_gap))
        visibility_options(quick_visibility, HUD_QUICK, "hidden_hud_quick")

        interaction = detail_group(lambda _: "Interaction" if self.language == "en" else "Bedienung")
        hud_labels = tk.BooleanVar(dialog, self.hud_icon_labels)
        switch(interaction, variable=hud_labels,
               textvariable=caption(lambda _: "Show labels below in-game icons" if self.language == "en"
                                    else "Beschriftungen unter Symbolen anzeigen"),
               command=lambda: self.set_hud_icon_labels(hud_labels.get())).pack(fill="x", pady=row_gap)
        favorites = tk.BooleanVar(dialog, self.favorites_enabled)
        switch(interaction, variable=favorites,
               textvariable=caption(lambda _: "Favorites: stars and list in Lookup" if self.language == "en"
                                    else "Favoriten: Sterne und Liste im Nachschlagen"),
               command=lambda: self.set_favorites_enabled(favorites.get())).pack(fill="x", pady=row_gap)
        frame = settings_pages["design"]
        display = detail_group("Anzeige")
        rect = self.native.display_bounds(guide.window) if self.native else layout._screen()
        resolution = tk.Label(display, text=f"{rect[2]-rect[0]} × {rect[3]-rect[1]}   ·   {layout.dpi} DPI")
        resolution.grid(row=0, columnspan=3, sticky="w", pady=(0, layout.px(4)))

        def dimension_ranges():
            if not self.second_monitor_mode and self.hud_layout == "top_bar":
                return layout.top_bar_dimensions()
            height_max = guide.height_limit()
            height_min = min(height_max, layout.px(HUD_MIN_SIZE[1] * layout.scale / 100))
            return {
                "width": layout.standard_width_limits(),
                "height": (height_min, height_max,
                           min(height_max, self.prefs.get(HUD_HEIGHT_LIMIT, height_max))),
            }

        def adjust(key, value):
            value = int(float(value))
            if key == "zoom":
                guide.zoom(value - layout.scale)
            elif key in ("width", "height") and self.hud_layout == "top_bar":
                layout.set_top_bar_size(key, value)
                guide._fit_objective_bar()
            elif key == "width":
                layout.set_standard_width(value)
            else:
                self.prefs[HUD_HEIGHT_LIMIT if key == "height" else key] = value
                if self.appearance_save:
                    self.root.after_cancel(self.appearance_save)
                self.appearance_save = self.root.after(220, self.flush_appearance)
                if key == "height":
                    if guide.showing_atlas:
                        guide.endgame._fit()
                    else:
                        guide._refit_route()
                    return
                if self.native:
                    if key == "transparency":
                        self.native.set_opacity(guide.window, self.overlay_alpha())
                else:
                    guide.window.attributes("-alpha", self.overlay_alpha()/255)
                if self.speedrun_hud is not None:
                    self.speedrun_hud.apply_opacity()
                guide._schedule_targets()
        ranges = dimension_ranges()
        height_label = caption("Maximale Höhe")
        dimension_sliders = {}
        sliders = [("Transparenz", "transparency", 0, 90, self.prefs.get("transparency", 0)),
                   ("Zoom", "zoom", 80, 160, layout.scale),
                   ("Breite", "width", *ranges["width"]),
                   ("Maximale Höhe", "height", *ranges["height"])]
        for row, (label, key, low, high, initial) in enumerate(sliders, 1):
            tk.Label(display, textvariable=height_label if key == "height" else caption(label)).grid(
                row=row, column=0, sticky="w")
            unit = " px" if key in ("width", "height") else "%"
            number = tk.StringVar(display, value=f"{initial}{unit}")
            def change(value, key=key, unit=unit, number=number):
                adjust(key, value)
                if key in dimension_sliders:
                    dialog.sync_hud_dimensions()
                else:
                    number.set(f"{value}{unit}")
            slider = BrassSlider(display, low, high, initial, change, layout.px)
            slider.configure(height=layout.px(22))
            slider.grid(row=row, column=1, sticky="ew", padx=14, pady=row_gap)
            tk.Label(display, textvariable=number, width=7, anchor="e").grid(row=row, column=2)
            if key in ranges:
                dimension_sliders[key] = slider, number
            if key == "zoom":
                def sync_zoom(window, slider=slider, number=number):
                    if window is guide:
                        slider.set(layout.scale, notify=False)
                        number.set(f"{layout.scale}%")
                        dialog.sync_hud_dimensions()
                dialog.sync_zoom = sync_zoom

        def sync_hud_dimensions():
            for widget in overlay_display_widgets:
                if self.second_monitor_mode:
                    widget.grid_remove()
                else:
                    widget.grid()
            if self.second_monitor_mode:
                desktop_window_hint.grid()
                return
            desktop_window_hint.grid_remove()
            if self.hud_layout == "top_bar":
                height_label.set("Height" if self.language == "en" else "Höhe")
            else:
                height_label.set(ui_text("Maximale Höhe", self.language))
            for key, (low, high, value) in dimension_ranges().items():
                slider, number = dimension_sliders[key]
                new_limits = (low, high) != (slider.low, slider.high)
                slider.low, slider.high = low, high
                slider.set(value, notify=False)
                if new_limits:
                    slider.draw()
                number.set(f"{slider.value} px")

        dialog.sync_hud_dimensions = sync_hud_dimensions
        tk.Label(display, textvariable=caption(lambda _: "Card background" if self.language == "en" else "Kachelhintergrund")).grid(
            row=len(sliders)+1, column=0, sticky="w")
        cards = settings_dropdown(display, width=16)
        cards.grid(row=len(sliders)+1, column=1, columnspan=2, sticky="ew", padx=(14, 0), pady=row_gap)

        def update_card_choices():
            cards.configure(values=[label[self.language == "en"] for label in CARD_BACKGROUNDS.values()])
            cards.current(list(CARD_BACKGROUNDS).index(self.card_background))

        def select_card_background(event):
            index = cards.current()
            if index >= 0:
                value = list(CARD_BACKGROUNDS)[index]
                if value == "off" and self.card_background != "off" and not self._confirm_cards_off(dialog):
                    update_card_choices()
                    return
                key = "beginner_card_background" if self.experience_level == "first_steps" else "card_background"
                self.save_preferences(**{key: value})
                guide.apply_theme()

        update_card_choices()
        cards.bind("<<ComboboxSelected>>", select_card_background)
        tk.Label(display, textvariable=caption(lambda _: "Section colors" if self.language == "en" else "Abschnittsfarben")).grid(
            row=len(sliders)+2, column=0, sticky="w")
        accent_box = settings_dropdown(display, width=16)
        accent_box.grid(row=len(sliders)+2, column=1, columnspan=2, sticky="ew", padx=(14, 0), pady=row_gap)

        def update_accent_choices():
            accent_box.configure(values=[label[self.language == "en"] for label in CARD_ACCENTS.values()])
            accent_box.current(list(CARD_ACCENTS).index(self.card_accents))

        def select_card_accent(event):
            index = accent_box.current()
            if index >= 0:
                self.save_preferences(card_accents=list(CARD_ACCENTS)[index])
                guide.refresh_guide()

        update_accent_choices()
        accent_box.bind("<<ComboboxSelected>>", select_card_accent)
        vivid_colors = tk.BooleanVar(dialog, value=self.color_intensity == "strong")

        def select_intensity():
            self.save_preferences(color_intensity="strong" if vivid_colors.get() else "soft")
            guide.apply_theme()

        switch(display, variable=vivid_colors,
               textvariable=caption(lambda _: "Vivid section colors" if self.language == "en"
                                    else "Kräftige Abschnittsfarben"),
               command=select_intensity).grid(
                   row=len(sliders)+3, column=0, columnspan=3, sticky="ew", pady=row_gap)
        aid_enabled = tk.BooleanVar(dialog, value=self.red_green_aid)
        red_green_control = switch(
            display, variable=aid_enabled,
            textvariable=caption(lambda _: "Red–green color vision aid" if self.language == "en"
                                 else "Rot-Grün-Schwäche"),
            command=lambda: self.set_red_green_aid(aid_enabled.get()))
        red_green_control.grid(row=len(sliders)+4, column=0, columnspan=3, sticky="ew", pady=row_gap)
        tk.Label(display, textvariable=caption(lambda _: "Menu background" if self.language == "en" else "Menüleisten-Hintergrund")).grid(
            row=len(sliders)+5, column=0, sticky="w")
        menu_choices = settings_dropdown(display, width=16)
        menu_choices.grid(row=len(sliders)+5, column=1, columnspan=2, sticky="ew", padx=(14, 0), pady=row_gap)

        def update_menu_choices():
            menu_choices.configure(values=[label[self.language == "en"] for label in MENU_BACKGROUNDS.values()])
            menu_choices.current(list(MENU_BACKGROUNDS).index(self.menu_background))

        def select_menu_background(event):
            self.save_preferences(menu_background=list(MENU_BACKGROUNDS)[menu_choices.current()])
            guide._style_chrome()
            guide._draw_header()
            guide._sync_click_mode()
            guide._schedule_targets()

        update_menu_choices()
        menu_choices.bind("<<ComboboxSelected>>", select_menu_background)
        if experimental_options and self.can_mirror_background:
            shaped = tk.BooleanVar(dialog, self.prefs.get("linux_transparent", True) is True)
            switch(display, variable=shaped,
                   textvariable=caption(lambda _: "See-through background (after restart)" if self.language == "en"
                                        else "Durchsichtiger Hintergrund (nach Neustart)"),
                   command=lambda: self.set_mirrored_background(shaped.get())).grid(
                       row=len(sliders)+6, column=0, columnspan=3, sticky="ew", pady=row_gap)
        if first_steps:
            for widget in display.grid_slaves():
                if widget is not red_green_control and int(widget.grid_info()["row"]) > len(sliders):
                    widget.grid_remove()
        overlay_display_widgets = tuple(widget for widget in display.grid_slaves()
                                        if int(widget.grid_info()["row"]) in {1, 3, 4, len(sliders)+1, len(sliders)+5})
        desktop_window_hint = tk.Label(
            display, justify="left", anchor="w", wraplength=layout.px(288), textvariable=caption(
                lambda _: "Resize the window at its edges or corners. The window and cards are opaque."
                if self.language == "en" else "Die Fenstergröße lässt sich an Kanten und Ecken ändern. "
                                              "Fenster und Kacheln sind deckend."))
        desktop_window_hint.grid(row=len(sliders)+7, column=0, columnspan=3, sticky="ew", pady=(0, row_gap))
        sync_hud_layout()
        display.columnconfigure(1, weight=1)
        themes = group(frame, "Themes")
        themes.pack(before=display, fill="x", pady=(0, gap))
        theme_box = settings_dropdown(themes, width=16)

        def update_theme_choices():
            theme_box.configure(values=[theme_label(name, self.language) for name in THEMES])
            theme_box.current(list(THEMES).index(self.theme_name))

        update_theme_choices()
        theme_box.pack(side="left", padx=(0, px(9)), fill="x", expand=True)
        swatches = tk.Canvas(themes, height=px(17), width=px(75), bg="#151515",
                             highlightthickness=0, bd=0)
        swatches.pack(side="left")
        font_panel = group(frame, lambda _: "Font" if self.language == "en" else "Schriftart",
                           ("Neutral verwendet die Kampagnenschrift. PoE2 verwendet die Serifenschrift.",
                            "Neutral uses the campaign typeface. PoE2 uses the serif typeface."))
        font_panel.pack(before=display, fill="x", pady=(0, gap))
        font_box = settings_dropdown(font_panel, width=16)
        font_box.configure(values=[label[self.language == "en"] for label in FONT_STYLES.values()])
        font_box.current(list(FONT_STYLES).index(self.font_style))
        font_box.pack(fill="x")
        frame = settings_pages["general"]
        language_card = detail_group(
            lambda _: "Language" if self.language == "en" else "Sprache",
            explanation=("Wählt die Sprache der Menüs und Guide-Texte. In Hybrid bleiben Spielbegriffe auf Englisch.",
                         "Choose the language for menus and guides. Hybrid keeps game terms in English."))
        startup = detail_group(
            lambda _: "Startup" if self.language == "en" else "Beim Start",
            explanation=("Lege fest, ob beim Start die Einrichtung und das Tutorial erscheinen.",
                         "Choose whether setup and the tutorial appear when you launch Runbook."))
        language_box = settings_dropdown(language_card, width=16)
        language_box.configure(values=list(LANGUAGES.values()))
        language_box.set(LANGUAGES[self.language])
        language_box.pack(fill="x")
        def select_language(event):
            self.set_language(list(LANGUAGES)[language_box.current()])
            update_labels()
            update_experience_choices()
            update_price_view_choices()
            update_theme_choices()
            update_card_choices()
            update_menu_choices()
            update_accent_choices()
            sync_campaign_view()
            sync_panel_choice_labels()
            clip_status.set("")
            update_clip_rows()
            dialog.after_idle(lambda: arrange_actions(footer.winfo_width()))
        language_box.bind("<<ComboboxSelected>>", select_language)
        frame = settings_pages["campaign"]
        mode_box = detail_group(lambda _: "Default campaign view" if self.language == "en"
                                else "Standardansicht der Kampagne")
        mode_choice = settings_dropdown(mode_box, width=16)
        mode_choice.pack(fill="x", pady=row_gap)
        focus_hint = tk.Label(mode_box, textvariable=caption(
            lambda _: "Intelligent shows the current objective. Compact and Detailed show the area's tasks as a list."
            if self.language == "en" else
            "Intelligent zeigt das aktuelle Ziel. Kompakt und Ausführlich zeigen die Aufgaben des Gebiets als Liste."),
            anchor="w", justify="left")
        focus_hint.pack(fill="x", pady=(px(3), row_gap))
        focus_hint.bind("<Configure>", lambda event: focus_hint.configure(wraplength=event.width))

        def select_campaign_view(event):
            index = mode_choice.current()
            if index >= 0:
                self.set_mode(tuple(MODE_LABELS)[index])

        mode_choice.bind("<<ComboboxSelected>>", select_campaign_view)

        def sync_campaign_view():
            mode_choice.configure(values=[labels[self.language == "en"] for labels in MODE_LABELS.values()])
            mode_choice.current(tuple(MODE_LABELS).index(self.mode))

        dialog.sync_campaign_view = sync_campaign_view
        sync_campaign_view()
        campaign_display = detail_group(
            lambda _: "Campaign display" if self.language == "en" else "Kampagnenanzeige",
            explanation=("Situative Hinweise ergänzen Intelligent um passende Tipps zum Gebiet. "
                         "Das Kampagnenbuch öffnet alle Kampagnengebiete unter dem Guide.",
                         "Contextual tips add matching area tips to Intelligent. "
                         "The campaign book opens every campaign area below the guide."))
        context_tips = tk.BooleanVar(dialog, self.campaign_context_tips_enabled)
        switch(campaign_display, variable=context_tips,
               textvariable=caption(lambda _: CAMPAIGN_CONTEXT_TIPS_LABEL[self.language == "en"]),
               command=lambda: self.set_campaign_context_tips_enabled(context_tips.get())).pack(fill="x", pady=row_gap)
        book = tk.BooleanVar(dialog, self.prefs.get("campaign_book") is True)

        def set_campaign_book():
            self.save_preferences(campaign_book=book.get())
            guide.refresh_guide()

        switch(campaign_display, variable=book, command=set_campaign_book, textvariable=caption(
            lambda _: "Show campaign book" if self.language == "en" else "Kampagnenbuch anzeigen")).pack(fill="x", pady=row_gap)
        # Every level sees it: the answer to the question after the welcome stays correctable here.
        dialog.late_act_guides = late_acts = tk.BooleanVar(dialog, self.late_act_guides)
        switch(campaign_display, variable=late_acts, command=lambda: self.set_late_act_guides(late_acts.get()),
               textvariable=caption(lambda _: "Show guides for Acts 5 and 6" if self.language == "en"
                                    else "Guides für Akt 5 und 6 anzeigen"),
               descriptionvariable=caption(lambda _: "Off: experience the end of the story spoiler-free."
                                           if self.language == "en"
                                           else "Aus: Du erlebst das Ende der Geschichte spoilerfrei.")
               ).pack(fill="x", pady=row_gap)
        dialog.second_character = second_character = tk.BooleanVar(dialog, self.second_character)
        switch(campaign_display, variable=second_character,
               command=lambda: self.set_second_character(second_character.get()),
               textvariable=caption(lambda _: SECOND_CHARACTER_LABEL[self.language == "en"]),
               descriptionvariable=caption(lambda _: second_character_summary(self.language))
               ).pack(fill="x", pady=row_gap)
        frame = settings_pages["campaign"]
        checklist = detail_group(lambda _: "Checklist" if self.language == "en" else "Checkliste", campaign_options)
        checking = tk.BooleanVar(dialog, self.checklist_enabled)
        options = []

        def sync_checklist():
            checking.set(self.checklist_enabled)
            for option in options:
                option.state(["!disabled"] if checking.get() else ["disabled"])

        dialog.sync_checklist = sync_checklist
        switch(checklist, variable=checking,
               textvariable=caption(lambda _: "Enable checklist" if self.language == "en" else "Checkliste aktivieren"),
               command=lambda: self.set_checklist_enabled(checking.get())).pack(fill="x", pady=row_gap)
        mouse_passthrough = tk.BooleanVar(dialog, self.prefs.get("mouse_passthrough_when_locked") is True)
        dialog.sync_mouse_passthrough = lambda: mouse_passthrough.set(
            self.prefs.get("mouse_passthrough_when_locked") is True)
        mouse_option = switch(interaction, variable=mouse_passthrough,
                              textvariable=caption(lambda _: "Pass mouse input through when locked"
                                                   if self.language == "en" else "Klicks bei gesperrter Spielansicht durchlassen"),
                              command=lambda: self.set_locked_mouse_passthrough(mouse_passthrough.get()))
        mouse_option.pack(fill="x", pady=row_gap)
        if not self.native:
            mouse_option.state(["disabled"])
        for key, default, german, english in (
                ("focus_detail_checklist", False, "Checkliste in Detailkacheln für Intelligent",
                 "Checklist in Intelligent detail cards"),
                ("checklist_fold_completed", True, "Abgeschlossene Abschnitte automatisch einklappen", "Auto-collapse completed sections"),
                ("checklist_hide_completed", False, "Abgeschlossene Abschnitte automatisch ausblenden", "Auto-hide completed sections")):
            variable = tk.BooleanVar(dialog, self.prefs.get(key, default))
            def set_behavior(key=key, variable=variable):
                self.save_preferences(**{key: variable.get()})
                guide.refresh_guide()
            option = switch(checklist, variable=variable,
                            textvariable=caption(lambda _, de=german, en=english: en if self.language == "en" else de),
                            command=set_behavior)
            option.pack(fill="x", pady=row_gap)
            if not checking.get():
                option.state(["disabled"])
            options.append(option)

        inline_button(checklist, command=lambda: self.start_checklist_run(dialog), textvariable=caption(
            lambda _: "New run checklist" if self.language == "en" else "Neue Run-Checkliste")).pack(
                anchor="w", pady=(layout.px(6), row_gap))

        # Every experience level keeps its defaults but may hide guide sections, e.g. to avoid spoilers.
        sections = detail_group(lambda _: "Area sections" if self.language == "en" else "Gebietsabschnitte")
        section_hint = tk.Label(sections, textvariable=caption(
            lambda _: "Applies to lists and Intelligent. Intelligent shows “Now” while Layout or Quests are visible."
            if self.language == "en" else
            "Gilt für Listen und Intelligent. Intelligent zeigt „Jetzt“, solange Layout oder Quests eingeblendet sind."),
            anchor="w", justify="left", padx=0)
        section_hint.pack(fill="x", pady=(0, row_gap))
        section_hint.bind("<Configure>", lambda event: section_hint.configure(wraplength=event.width))
        section_toggles = {}
        for name in GUIDE_SECTIONS:
            if name == "Boss-Guide" and not campaign_options:
                continue
            enabled = tk.BooleanVar(dialog, name not in self.prefs.get("hidden_sections", []))
            label = ("Quests und Questbelohnungen", "Quests and quest rewards") if name == "Quest" else (
                name, ui_text(name, "en"))
            option = switch(sections, textvariable=caption(lambda _, label=label: label[self.language == "en"]),
                            variable=enabled, command=lambda n=name, v=enabled: self.set_section_visible(n, v.get()))
            option.pack(fill="x", pady=row_gap)
            section_toggles[name] = enabled

        def show_sections(names):
            self.set_sections_visible(names, section_toggles)
            for name, variable in section_toggles.items():
                variable.set(name in names)

        section_presets = tk.Frame(sections)
        section_presets.pack(anchor="w", pady=(layout.px(5), row_gap))
        inline_button(section_presets, command=lambda: show_sections({"Tipps"}), textvariable=caption(
            lambda _: "Tips only (no spoilers)" if self.language == "en" else "Nur Tipps (ohne Spoiler)")).pack(
                side="left", padx=(0, gap))
        inline_button(section_presets, command=lambda: show_sections(set(section_toggles)), textvariable=caption(
            lambda _: "Show all" if self.language == "en" else "Alle einblenden")).pack(side="left")
        if campaign_options:
            boss = tk.BooleanVar(dialog, self.auto_boss)
            switch(sections, variable=boss,
                   textvariable=caption("Boss-Guide in bekannten Boss-Gebieten automatisch öffnen"),
                   command=lambda: self.set_auto_boss(boss.get())).pack(fill="x", pady=(layout.px(5), row_gap))

        location = detail_group(lambda _: "Area detection" if self.language == "en" else "Gebietserkennung",
                                not first_steps)
        if not first_steps:
            location.columnconfigure(0, weight=1)
            tk.Label(location, textvariable=caption(server.get_location_status().get("message", "")),
                     wraplength=layout.px(270), justify="left", anchor="w").grid(row=0, column=0, sticky="ew", pady=row_gap)
            inline_button(location, textvariable=caption("Client.txt wählen"), command=self.pick_client_log).grid(
                row=0, column=1, sticky="e", padx=(gap, 0))
        collapse = detail_group(
            lambda _: "Automatic visibility" if self.language == "en" else "Automatische Sichtbarkeit",
            explanation=("Bestimmt, wann Runbook eingeklappt oder ganz ausgeblendet wird.",
                         "Choose when Runbook collapses or hides completely."))
        collapse.columnconfigure(0, weight=1)
        nested_options = (px(12), 0)
        visibility_group_gap = (px(9), row_gap)
        collapse_in_hubs = tk.BooleanVar(dialog, self.prefs.get("collapse_in_hubs") is True)
        hide_in_hubs = tk.BooleanVar(dialog, self.prefs.get("hide_in_hubs") is True)

        def save_hub_visibility():
            self.set_collapse_in_hubs(collapse_in_hubs.get(), hide=hide_in_hubs.get())
            hub_hide_switch.state(["!disabled" if collapse_in_hubs.get() else "disabled"])

        switch(collapse, variable=collapse_in_hubs,
               textvariable=caption(lambda _: "Automatically collapse in towns and hideouts" if self.language == "en"
                                    else "In Städten und Verstecken automatisch einklappen"),
               descriptionvariable=caption(
                   lambda _: "With this off, entering towns or hideouts does not change Runbook’s visibility."
                   if self.language == "en" else
                   "Ist die Einstellung aus, ändern Städte und Verstecke die Sichtbarkeit des Runbooks nicht automatisch."),
               command=save_hub_visibility).grid(row=0, column=0, columnspan=2, sticky="ew", pady=row_gap)
        hub_hide_switch = switch(collapse, variable=hide_in_hubs,
                                 textvariable=caption(lambda _: "Hide the view completely instead" if self.language == "en"
                                                      else "Spielansicht stattdessen ganz ausblenden"),
                                 command=save_hub_visibility)
        hub_hide_switch.grid(row=1, column=0, columnspan=2, sticky="ew", padx=nested_options, pady=row_gap)
        hub_hide_switch.state(["!disabled" if collapse_in_hubs.get() else "disabled"])

        panels_on = tk.BooleanVar(dialog, self.collapse_when_panels_open)
        panel_names = dict(PANEL_NAMES)
        if self.game_panels.controller_supported:
            panel_names[CONTROLLER_PANEL] = CONTROLLER_PANEL_NAME
        panel_controls = {}
        panel_dependents = []

        def sync_panel_choice_states():
            enabled = panels_on.get() and self.game_panels.supported
            for box in (*panel_controls.values(), *panel_dependents):
                box.state(["!disabled" if enabled else "disabled"])

        def sync_panel_choice_labels():
            choices = [labels[self.language == "en"] for labels in PANEL_VISIBILITY_MODES.values()]
            modes = self.game_panel_modes
            for key, box in panel_controls.items():
                box.configure(values=choices)
                box.current(tuple(PANEL_VISIBILITY_MODES).index(modes[key]))
            map_choice.configure(values=choices)
            map_choice.current(tuple(PANEL_VISIBILITY_MODES).index(self.endgame_map_visibility))
            boss_choice.configure(values=choices)
            boss_choice.current(tuple(PANEL_VISIBILITY_MODES).index(self.boss_fight_visibility))

        def save_panel_choices():
            keys = tuple(PANEL_VISIBILITY_MODES)
            modes = {key: keys[box.current()] for key, box in panel_controls.items() if box.current() >= 0}
            self.set_game_panel_modes(panels_on.get(), modes)
            sync_panel_choice_states()

        panel_switch = switch(collapse, variable=panels_on,
                              textvariable=caption(lambda _: "When game panels are open" if self.language == "en"
                                                   else "Bei geöffneten Spielfenstern"),
                              command=save_panel_choices)
        panel_switch.grid(row=2, column=0, columnspan=2, sticky="ew", pady=visibility_group_gap)
        for row, (key, (de, en)) in enumerate(panel_names.items(), start=3):
            label = tk.Label(collapse, textvariable=caption(lambda _, de=de, en=en: en if self.language == "en" else de),
                             anchor="w", padx=0)
            label.grid(row=row, column=0, sticky="ew", padx=nested_options, pady=row_gap)
            box = settings_dropdown(collapse, width=17)
            box.configure(takefocus=True)
            box.grid(row=row, column=1, sticky="ew", pady=row_gap)
            box.bind("<<ComboboxSelected>>", lambda _event: save_panel_choices())
            panel_controls[key] = box
        status_row = 3 + len(panel_names)
        map_label = tk.Label(collapse, textvariable=caption(lambda _: "In Endgame maps" if self.language == "en"
                                                            else "In Endgame-Maps"), anchor="w", padx=0)
        map_label.grid(row=status_row + 1, column=0, sticky="ew", pady=visibility_group_gap)
        map_choice = settings_dropdown(collapse, width=17)
        map_choice.grid(row=status_row + 1, column=1, sticky="ew", pady=visibility_group_gap)

        def save_map_visibility(_event):
            index = map_choice.current()
            if index >= 0:
                self.set_endgame_map_visibility(tuple(PANEL_VISIBILITY_MODES)[index])

        map_choice.bind("<<ComboboxSelected>>", save_map_visibility)
        boss_label = tk.Label(collapse, textvariable=caption(
            lambda _: "During boss fights (vertical view)" if self.language == "en"
            else "Bei Bosskämpfen (vertikale Spielansicht)"), anchor="w", padx=0)
        boss_label.grid(row=status_row + 2, column=0, sticky="ew", pady=row_gap)
        boss_choice = settings_dropdown(collapse, width=17)
        boss_choice.grid(row=status_row + 2, column=1, sticky="ew", pady=row_gap)

        def save_boss_visibility(_event):
            index = boss_choice.current()
            if index >= 0:
                self.set_boss_fight_visibility(tuple(PANEL_VISIBILITY_MODES)[index])

        boss_choice.bind("<<ComboboxSelected>>", save_boss_visibility)
        build_panels = tk.BooleanVar(dialog, self.build_guide_panels_visible)
        build_panel_switch = switch(collapse, variable=build_panels, textvariable=caption(
            lambda _: "Keep visible beside the matching build guide page" if self.language == "en"
            else "Bei passender Build-Guide-Seite sichtbar lassen"),
            command=lambda: self.set_build_guide_panels_visible(build_panels.get()))
        build_panel_switch.grid(row=status_row + 3, column=0, columnspan=2, sticky="ew", pady=(visibility_group_gap[0], 0))
        build_panel_hint = tk.Label(collapse, textvariable=caption(
            lambda _: "The gem window leaves “Skills & Supports” open, the passive tree leaves "
                      "“Passives & Ascendancy” open." if self.language == "en" else
                      "Das Gem-Fenster lässt „Fertigkeiten & Supports“ offen, der Passivbaum "
                      "„Passivbaum & Aszendenz“."),
            anchor="w", justify="left", padx=0)
        build_panel_hint.grid(row=status_row + 4, column=0, columnspan=2, sticky="ew", padx=nested_options,
                              pady=(0, row_gap))
        build_panel_hint.bind("<Configure>", lambda event: build_panel_hint.configure(wraplength=event.width))
        panel_dependents.append(build_panel_switch)
        sync_panel_choice_labels()
        if not self.game_panels.boss_supported:
            boss_choice.state(["disabled"])
        if not self.game_panels.supported:
            panel_switch.state(["disabled"])
            tk.Label(collapse, textvariable=caption(lambda _: "Game panel detection requires Windows OCR or X11 with Tesseract."
                                                     if self.language == "en" else
                                                     "Für die Fenstererkennung ist Windows-OCR oder X11 mit Tesseract nötig."),
                     anchor="w", justify="left", wraplength=px(330), padx=0).grid(
                         row=status_row, column=0, columnspan=2, sticky="w", padx=nested_options, pady=row_gap)
        panel_status = tk.StringVar(dialog)
        status_label = tk.Label(collapse, textvariable=panel_status, anchor="w", justify="left",
                                wraplength=px(410), padx=0)
        status_label.grid(row=status_row, column=0, columnspan=2, sticky="w", padx=nested_options, pady=row_gap)

        def refresh_panel_status():
            status, detected = self.game_panels.last_scan
            watch_panels = self.game_panels.supported and panels_on.get() and self.selected_game_panels
            watch_boss = self.boss_fight_detection_enabled
            boss_detected = watch_boss and BOSS_FIGHT in self.open_game_panels
            if (self.second_monitor_mode or not (watch_panels or watch_boss)
                    or (status in ("waiting", "scanning") and not boss_detected)):
                if status_label.winfo_manager():
                    status_label.grid_remove()
                return
            if not status_label.winfo_manager():
                status_label.grid()
            english = self.language == "en"
            message = PANEL_STATUS[status][english]
            names = [labels[english] for key, labels in panel_names.items() if key in detected and watch_panels]
            if boss_detected:
                names.append("Boss fight" if english else "Bosskampf")
            if names:
                message = ("Detected: " if english else "Erkannt: ") + ", ".join(names)
            message = ("Last check: " if english else "Letzte Prüfung: ") + message
            if panel_status.get() != message:
                panel_status.set(message)

        dialog.refresh_panel_status = refresh_panel_status
        sync_panel_choice_states()

        frame = settings_pages.get("website") or tk.Frame(sheet)
        website = detail_group(lambda _: "Website content" if self.language == "en" else "Website-Inhalte", campaign_options)
        website.columnconfigure(0, weight=1)
        website_on = tk.BooleanVar(dialog, self.website_enabled)
        switch(website, variable=website_on,
               textvariable=caption(lambda _: "Load glossary and builds from buildschmiede.de" if self.language == "en"
                                    else "Lexikon und Builds von buildschmiede.de laden"),
               command=lambda: self.set_website_enabled(website_on.get())).grid(
                   row=0, column=0, sticky="ew", pady=row_gap)
        tooltips_on = tk.BooleanVar(dialog, self.tooltips_enabled)
        switch(website, variable=tooltips_on,
               textvariable=caption(lambda _: "Explain highlighted terms on hover" if self.language == "en"
                                    else "Hervorgehobene Begriffe beim Überfahren erklären"),
               command=lambda: self.set_tooltips_enabled(tooltips_on.get())).grid(
                   row=1, column=0, sticky="ew", pady=row_gap)
        tk.Label(website, textvariable=caption(lambda _: self.website_status()), justify="left", anchor="w").grid(
            row=2, column=0, sticky="w", pady=row_gap)
        tk.Label(website, textvariable=caption(lambda _: "New builds appear after the next start." if self.language == "en"
                                               else "Neue Builds erscheinen nach dem nächsten Start."),
                 justify="left", anchor="w").grid(row=3, column=0, sticky="w", pady=row_gap)

        clips = detail_group(lambda _: "Boss clips" if self.language == "en" else "Boss-Clips", clip_options)
        clips_staging = tk.BooleanVar(dialog, self.prefs.get("boss_clips_staging", False))
        clip_status = tk.StringVar(dialog)

        def clip_text(de, en):
            return en if self.language == "en" else de

        def update_clip_rows():
            for child in clip_rows.winfo_children():
                child.destroy()
            store = self.boss_clips
            acts = sorted({item["act"] for item in store.catalogue.values()})
            for act in acts:
                pending = store.missing(act)
                total = sum(item["act"] == act for item in store.catalogue.values())
                size = sum(item["bytes"] for item in pending)
                megabytes = f"{size / 1_000_000:.1f}".replace(".", clip_text(",", "."))
                label = clip_text(act.replace("Act ", "Akt "), act)
                if pending:
                    label = clip_text(f"{label} herunterladen", f"Download {label}")
                    label += f" · {len(pending)}/{total} · {megabytes} MB"
                    button = inline_button(clip_rows, text=label,
                                           command=lambda store=store, pending=pending: download_clips(store, pending))
                else:
                    label += " · " + clip_text("offline bereit", "available offline")
                    button = inline_button(clip_rows, text=label, command=lambda: None)
                    button.configure(state="disabled")
                button.pack(fill="x", pady=row_gap)

        def finish_clips(ok, count):
            if not clips.winfo_exists():
                return
            if ok:
                status = (clip_text("Clip-Liste geladen.", "Clip list loaded.") if count is None else
                          clip_text(f"{count} Clips jetzt offline verfügbar.", f"{count} clips now available offline."))
                if count is None and not self.boss_clips.catalogue:
                    status = clip_text("Für diese Website sind keine Clips zugeordnet.", "No clips are assigned on this site yet.")
            elif count == "HTTP 401":
                status = clip_text("Diese Website verlangt eine Anmeldung. Lokale Clips sind verfügbar.",
                                   "This website requires sign-in. Local clips are available.")
            else:
                status = clip_text("Abruf fehlgeschlagen. Gespeicherte Clips bleiben verfügbar.",
                                   "Could not load clips. Saved clips are still available.")
            clip_status.set(status)
            update_clip_rows()

        def refresh_clip_list():
            if self.run_clip_job(self.boss_clips.refresh, finish_clips):
                clip_status.set(clip_text("Clip-Liste wird geladen …", "Loading clip list …"))

        def select_clip_source():
            if self.clip_job:
                clips_staging.set(self.prefs.get("boss_clips_staging", False))
                return
            staging = clips_staging.get()
            self.save_preferences(boss_clips_staging=staging)
            self.boss_clips = BossClipStore(self.directory, staging)
            self.current.refresh_guide()
            update_clip_rows()
            refresh_clip_list()

        def download_clips(store, items):
            if self.run_clip_job(lambda: store.download(items), finish_clips):
                clip_status.set(clip_text("Clips werden heruntergeladen …", "Downloading clips …"))

        if experimental_options:
            switch(clips, variable=clips_staging,
                   textvariable=caption(lambda _: clip_text("Testumgebung verwenden", "Use staging website")),
                   command=select_clip_source).pack(fill="x", pady=row_gap)
        inline_button(clips, textvariable=caption(lambda _: clip_text("Clip-Liste laden", "Load clip list")),
                      command=refresh_clip_list).pack(anchor="w", pady=row_gap)
        tk.Label(clips, textvariable=clip_status, justify="left", anchor="w",
                 wraplength=layout.px(300)).pack(anchor="w", pady=row_gap)
        clip_rows = tk.Frame(clips)
        clip_rows.pack(fill="x")
        update_clip_rows()

        frame = settings_pages["campaign"]
        level_box = detail_group(lambda _: "Level display" if self.language == "en" else "Levelanzeige", campaign_options)
        level_box.columnconfigure(0, weight=1)
        level_visible = tk.BooleanVar(dialog, self.level_visible)
        switch(level_box, variable=level_visible,
               textvariable=caption(lambda _: "Show level and XP efficiency" if self.language == "en"
                                    else "Level und XP-Ausbeute anzeigen"),
               command=lambda: self.set_level_visible(level_visible.get())).grid(row=0, column=0, sticky="ew",
                                                                                  pady=row_gap)

        manual_panel = tk.Frame(level_box)
        manual_level = tk.StringVar(dialog)
        manual_feedback = tk.StringVar(dialog)
        current_level_text = tk.StringVar(dialog)

        def refresh_manual_level():
            check = self.state.get("levelCheck", {})
            value = check.get("characterLevel")
            en = self.language == "en"
            if value is None:
                text = "No level detected yet" if en else "Level noch unbekannt"
            else:
                source = ("manual" if en else "manuell") if check.get("manualLevel") else ("automatic" if en else "automatisch")
                text = f"{'Current level' if en else 'Aktuelles Level'} {value} ({source})"
            if current_level_text.get() != text:
                current_level_text.set(text)

        dialog.refresh_manual_level = refresh_manual_level
        manual_entry = ttk.Entry(manual_panel, textvariable=manual_level, width=6, justify="center")
        plan_entries.append(manual_entry)
        manual_entry.grid(row=0, column=0, padx=(0, 6))
        def apply_manual_level(event=None):
            raw = manual_level.get().strip()
            if not (1 <= len(raw) <= 3 and raw.isdecimal() and 1 <= int(raw) <= 100):
                manual_feedback.set("Enter a level from 1 to 100." if self.language == "en"
                                    else "Gib ein Level von 1 bis 100 ein.")
                return
            manual_feedback.set("")
            self.set_manual_level(int(raw))

        def clear_manual_level():
            manual_level.set("")
            manual_feedback.set("")
            self.set_manual_level(None)

        inline_button(manual_panel, textvariable=caption(lambda _: "Apply level" if self.language == "en" else "Level übernehmen"),
                      command=apply_manual_level).grid(row=0, column=1, padx=(0, 6))
        inline_button(manual_panel, textvariable=caption(lambda _: "Automatic" if self.language == "en" else "Automatisch"),
                      command=clear_manual_level).grid(row=0, column=2)
        tk.Label(manual_panel, textvariable=caption(lambda _: "The next detected level-up takes over."
                                                   if self.language == "en" else "Das nächste erkannte Level-up übernimmt automatisch."),
                 anchor="w", justify="left").grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        tk.Label(manual_panel, textvariable=current_level_text, anchor="w").grid(row=2, column=0, columnspan=3, sticky="w")
        tk.Label(manual_panel, textvariable=manual_feedback, anchor="w").grid(row=3, column=0, columnspan=3, sticky="w")
        manual_entry.bind("<Return>", apply_manual_level)

        def toggle_manual_panel():
            if manual_panel.winfo_manager():
                manual_panel.grid_remove()
            else:
                check = self.state.get("levelCheck", {})
                current_level = check.get("characterLevel")
                manual_level.set("" if current_level is None else str(current_level))
                manual_feedback.set("")
                manual_panel.grid(row=2, column=0, columnspan=2, sticky="e", pady=(4, 0))
                manual_entry.focus_set()
                manual_entry.selection_range(0, "end")

        inline_button(level_box, textvariable=caption(lambda _: "Set level manually" if self.language == "en"
                                                       else "Level manuell einstellen"),
                      command=toggle_manual_panel).grid(row=0, column=1, sticky="e", padx=(gap, 0))

        dialog.timer_visible = timer = tk.BooleanVar(dialog, self.timer_visible)
        if timer_options:
            switch(level_box, variable=timer,
                   textvariable=caption(lambda _: "Show speedrun timer" if self.language == "en"
                                        else "Speedrun-Timer anzeigen"),
                   command=lambda: self.set_timer(timer.get())).grid(row=1, column=0, sticky="ew", pady=row_gap)
        show_welcome = tk.BooleanVar(dialog, self.show_welcome_on_start)
        welcome_toggle = switch(
            startup, variable=show_welcome,
            textvariable=caption(lambda _: "Show welcome at startup" if self.language == "en"
                                 else "Willkommen beim Start anzeigen"),
            descriptionvariable=caption(lambda _: "Use the welcome screen to set up Runbook."
                                        if self.language == "en"
                                        else "Im Willkommensfenster kannst du das Runbook einrichten."),
            command=lambda: self.save_preferences(show_welcome_on_start=show_welcome.get(),
                                                  welcome_setup_completed=True),
        )
        welcome_toggle.pack(fill="x", pady=row_gap)
        show_tutorial = tk.BooleanVar(dialog, self.show_tutorial_on_start)
        tutorial_toggle = switch(
            startup, variable=show_tutorial,
            textvariable=caption(lambda _: "Show tutorial at startup" if self.language == "en"
                                 else "Tutorial beim Start anzeigen"),
            descriptionvariable=caption(lambda _: "See tips for getting started and how to use Runbook."
                                        if self.language == "en"
                                        else "Das Tutorial zeigt dir Tipps für den Einstieg und die Bedienung."),
            command=lambda: self.save_preferences(show_tutorial_on_start=show_tutorial.get()),
        )
        tutorial_toggle.pack(fill="x", pady=row_gap)
        if PACKAGE_CHANNEL == "appimage":
            from plattform.companion_update_appimage import has_desktop_entry, running_appimage

            if running_appimage():
                menu_entry = tk.BooleanVar(dialog, has_desktop_entry())
                switch(startup, variable=menu_entry,
                       textvariable=caption(lambda _: "Show in application menu" if self.language == "en"
                                            else "Im Anwendungsmenü anzeigen"),
                       descriptionvariable=caption(lambda _: "Start this AppImage from the menu of your desktop."
                                                   if self.language == "en"
                                                   else "Startet diese AppImage aus dem Menü deines Desktops."),
                       command=lambda: self.set_appimage_menu_entry(menu_entry.get())).pack(fill="x", pady=row_gap)
        welcome_actions = FlowRow(startup, bg=self.theme.control, gap=px(7))
        welcome_actions.pack(fill="x", pady=(px(6), 0))
        inline_button(welcome_actions, command=self.open_welcome,
                      textvariable=caption(lambda _: "Open welcome" if self.language == "en" else "Willkommen öffnen"))
        inline_button(welcome_actions, command=self.open_tutorial,
                      textvariable=caption(lambda _: "Open tutorial" if self.language == "en" else "Tutorial öffnen"))
        frame = settings_pages["hotkeys"]
        keys = detail_group("Hotkeys")
        fields = {}
        for action, (label, _) in HUD_HOTKEYS.items():
            entry = ttk.Entry(keys, width=17)
            plan_entries.append(entry)
            entry.insert(0, display_hotkey(self.keys[action], self.language == "en"))
            self._capture_hotkey(entry)
            if self._allows_hotkey(action):
                hotkey_rows.append((tk.Label(keys, textvariable=caption(label)), entry))
            fields[action] = entry
        keys.columnconfigure(1, weight=1)
        def hotkey_help(language):
            example = ("Click a field and press the key or combination  |  Backspace = off" if language == "en"
                       else "Feld anklicken und Taste oder Kombination drücken  |  Rücktaste = aus")
            if getattr(self.native, "controller_hotkeys", False):
                example += ("\nController: press buttons together in the field, e.g. LB+A. The game still sees them."
                            if language == "en" else
                            "\nController: Knöpfe gemeinsam im Feld drücken, z. B. LB+A. Das Spiel sieht sie trotzdem.")
            if self._allows_hotkey(HIDEOUT_ACTION):
                advice = ("Use /hideout with the chat closed and Enter assigned to open it." if language == "en"
                          else "/hideout bei geschlossenem Spielchat verwenden. Eingabe öffnet den Chat.")
                if self._allows_hotkey(ITEM_CHECK_ACTION):
                    advice += ("\nIn game, the item check takes the item under the mouse along." if language == "en"
                               else "\nIm Spiel übernimmt „Item prüfen öffnen“ das Item unter der Maus.")
            elif IS_LINUX:
                advice = ("The /hideout shortcut requires XTEST." if language == "en"
                          else "Das Kürzel für /hideout benötigt die X11-Erweiterung XTEST.")
            else:
                return example
            return f"{example}\n{advice}"

        hotkey_hint = tk.Label(keys, textvariable=caption(hotkey_help), anchor="w", justify="left")
        hotkey_save = inline_button(keys, "primary", textvariable=caption("Hotkeys speichern"),
                                    command=lambda: self.save_hotkeys(fields))
        reference_button(
            frame, ("PoE-2-Tastenbelegung", "PoE 2 key bindings"),
            lambda: open_reference("shortcuts", subcategory="game"),
        ).pack(anchor="w", pady=(0, gap))
        if experimental_options:
            footer_buttons.append(plan_button(footer, "plain", "bar", textvariable=caption(
                lambda _: "Error log" if self.language == "en" else "Fehlerprotokoll"),
                command=lambda: webbrowser.open(ERROR_LOG.as_uri()), padding=(px(12), px(5))))
        footer_buttons.append(plan_button(footer, "plain", "bar", textvariable=caption(
            lambda _: "Reset settings" if self.language == "en" else "Einstellungen zurücksetzen"),
            command=self.reset_options, padding=(px(12), px(5))))
        feedback_button = plan_button(footer, "primary", "bar", bold=True, command=self.open_feedback,
                                      padding=(px(14), px(5)),
                                      textvariable=caption(lambda _: "Send feedback ↗" if self.language == "en"
                                                           else "Feedback geben ↗"))
        footer_buttons.append(feedback_button)

        def style_panel(widget, surface, family):
            theme = self.theme
            treatment = theme.treatment
            for child in widget.winfo_children():
                child_surface = theme.control if isinstance(child, tk.LabelFrame) else surface
                if isinstance(child, BrassSlider):
                    child.apply_theme(theme._replace(panel=surface))
                if isinstance(child, (tk.Label, tk.LabelFrame, tk.Radiobutton, tk.Checkbutton, tk.Scale, tk.Button)):
                    child.configure(bg=child_surface, fg=theme.text, font=(family, -px(40 / 3)))
                if isinstance(child, SettingsSwitch):
                    child.apply_theme(theme, family)
                elif isinstance(child, tk.Frame):
                    child.configure(bg=surface)
                if isinstance(child, tk.LabelFrame):
                    # A card of the Build Import Interface: one soft outline with rounded corners, the title
                    # inside the card.
                    colors = plan["palette"]
                    edge = plan["looks"].edge_soft(colors.card)
                    child.configure(bd=0, relief="flat", highlightthickness=1,
                                    highlightbackground=edge, highlightcolor=edge, padx=px(14), pady=px(9))
                    card_corners(child, colors.card, edge, surface, plan["looks"].px(8), corner_images)
                if isinstance(child, tk.Button):
                    child.configure(relief="flat", bd=0, bg=theme.control, highlightthickness=1,
                                    highlightbackground=theme.edge, highlightcolor=theme.accent, takefocus=True)
                if isinstance(child, (tk.Button, tk.Checkbutton)):
                    child.configure(activebackground=theme.active, activeforeground=theme.text)
                if isinstance(child, (tk.Checkbutton, tk.Radiobutton)):
                    child.configure(selectcolor=PREVIEW_BG)
                if isinstance(child, (ttk.Checkbutton, ttk.Radiobutton)):
                    child.bind("<ButtonPress-1>", press_toggle)
                if type(child) is tk.Entry:
                    child.configure(bg=theme.field_color,
                                    fg=theme.text, insertbackground=theme.text, font=(family, -px(40 / 3)),
                                    relief="flat", bd=0, highlightthickness=1,
                                    highlightbackground=theme.edge, highlightcolor=theme.accent)
                style_panel(child, child_surface, family)
        def color_settings(event=None):
            if event is not None and event.widget is theme_box and theme_box.current() >= 0:
                name = list(THEMES)[theme_box.current()]
                self.set_theme(name)
                update_card_choices()
                update_accent_choices()
                vivid_colors.set(self.color_intensity == "strong")
            theme = self.theme
            family = self.theme_font()
            heading_family = self.theme_font(heading=True)
            treatment = theme.treatment
            colors = plan_palette(theme)
            looks = PlanLooks.of(dialog, colors, family, px(100) / 100, heading_family=heading_family,
                                 native=self.native)
            plan.update(looks=looks, palette=colors, family=family)
            surface, shell, rail, top, muted = colors.card, colors.shell, colors.rail, colors.bar, colors.muted
            card_edge = looks.edge_soft(surface)
            SettingsSwitch.configure_style(style, theme, family, px)
            for button, icon in hud_visibility_buttons:
                button.hud_icon = hud_icon(button, icon, px(15), theme.text)
                button.configure(image=button.hud_icon)
            plan_buttons[:] = [item for item in plan_buttons if item[0].winfo_exists()]
            for item in plan_buttons:
                dress_button(*item)
            for box in dropdown_boxes:
                box.configure(style=looks.combobox(surface), font=(family, -px(40 / 3)))
                looks.dropdown(box, size=10)
            entry_style = "Settings." + looks.entry(surface)
            style.configure(entry_style, padding=(px(6), px(3)))
            for entry in plan_entries:
                entry.configure(style=entry_style, font=(family, -px(40 / 3)))
            scroll.configure(style=looks.scrollbar(shell))
            nav_scroll.configure(style=looks.scrollbar(rail))
            style.configure("Settings.Vertical.TScrollbar", troughcolor=surface, background=colors.field,
                            bordercolor=surface, lightcolor=colors.field, darkcolor=colors.field,
                            arrowcolor=colors.accent, arrowsize=px(10), width=px(10), gripcount=0)
            dialog.configure(bg=shell)
            bar.configure(bg=top, highlightthickness=0)
            for line in (bar_line, footer_line):
                line.configure(bg=card_edge)
            mark.configure(bg=top)
            title.configure(bg=top, fg=colors.accent, font=(heading_family, -px(52 / 3), "bold"))
            # A plain line under the bar, as in the Build Import Interface.
            trim.pack_forget()
            port.configure(bg=top, fg=muted, font=(family, -px(12)))
            footer.configure(bg=top, highlightthickness=0)
            sheet.configure(bg=shell)
            viewport.configure(bg=shell)
            manual_panel.configure(bg=surface)
            swatches.configure(bg=surface)
            swatches.delete("all")
            swatch = theme.edge if treatment == CLASSIC else theme.accent
            for i, shade in enumerate((theme.panel, swatch, theme.text)):
                x = i * px(25)
                swatches.create_rectangle(x+1, 1, x+px(22), px(16), fill=shade, outline=card_edge)
            style_panel(sheet, shell, family)
            experience_description.configure(fg=muted)
            for toggle in (welcome_toggle, tutorial_toggle):
                toggle.description.configure(fg=muted, font=(family, -px(12)))
            focus_hint.configure(fg=muted)
            settings_body.configure(bg=shell)
            pane.configure(bg=shell)
            nav.configure(bg=rail)
            nav_view.configure(bg=rail)
            draw_sidebar_christmas()
            page_nav.configure(bg=rail)
            rail_line = mix_color(card_edge, rail, 0.3)
            nav_divider.configure(bg=rail_line)
            status_rule.configure(bg=rail_line)
            nav_status.configure(bg=rail)
            status_version.configure(bg=rail, fg=muted, font=(family, -px(11)))
            update_button.status_icon = hud_icon(update_button, "refresh", px(14), colors.accent)
            update_button.configure(image=update_button.status_icon)
            nav_hint.configure(bg=surface, fg=colors.text, highlightbackground=card_edge, font=(family, -px(13)))
            page_heading.configure(bg=shell)
            page_title.configure(bg=shell, font=(heading_family, -px(25), "bold"),
                                 fg=colors.text if treatment.motif == CHRISTMAS_MOTIF else colors.accent)
            page_subtitle.configure(bg=shell, fg=muted, font=(family, -px(12)))
            for label in section_labels:
                label.configure(bg=rail, fg=mix_color(muted, rail, 0.25), font=(family, -px(10), "bold"))
            field_edge = looks.edge_soft(theme.field_color)
            settings_search.on_ring = lambda color: card_corners(
                settings_search.search_box, theme.field_color, color, shell, px(7), corner_images)
            settings_search.apply_theme(theme._replace(panel=shell, edge=field_edge), family)
            style_panel(footer, top, family)
            for button in reference_buttons:
                button.reference_icon = hud_icon(button, "external", px(14), colors.accent)
                button.configure(image=button.reference_icon)
            place_game_settings_link()
            style_page_buttons()
            for panel in (experience, arrangement, hud_controls, search_controls, quick_controls, display, themes, font_panel, language_card, mode_box,
                          campaign_display, checklist, sections, interaction, location, collapse, website, clips, level_box,
                          startup, keys):
                dialog.nametowidget(str(panel.cget("labelwidget"))).configure(
                    bg=surface, fg=colors.text, font=(heading_family, -px(15), "bold"), padx=px(11), pady=px(5))
            queue_fit()
            if event is not None:
                arrange_actions(footer.winfo_width())
                arrange_navigation(settings_body.winfo_width())
                looks.dress(dialog, caption=top)
        def select_font_style(event):
            if font_box.current() >= 0:
                self.set_font_style(list(FONT_STYLES)[font_box.current()])
                color_settings(event)

        theme_box.bind("<<ComboboxSelected>>", color_settings)
        font_box.bind("<<ComboboxSelected>>", select_font_style)
        select_page(page if page in settings_pages else "general")
        color_settings()
        update_labels()
        dialog.update_idletasks()
        dialog.minsize(min(width, px(540)), min(bottom - top, px(300)))
        dialog.maxsize(right - left - px(16), bottom - top - px(40))
        body_request = width
        arrange_navigation(body_request)
        arrange(viewport.winfo_pixels(viewport.cget("width")))
        arrange_actions(width - 2)
        viewport.bind("<Configure>", lambda event: arrange(event.width))
        settings_body.bind("<Configure>", lambda event: arrange_navigation(event.width))
        footer.bind("<Configure>", arrange_footer)
        dialog.update_idletasks()
        x = (left + right - dialog.winfo_reqwidth()) // 2
        y = (top + bottom - min(bottom - top, dialog.winfo_reqheight() + px(38))) // 2
        dialog.geometry(f"+{x}+{y}")
        dialog.deiconify()
        dialog.update_idletasks()
        plan["looks"].dress(dialog, caption=plan["palette"].bar)
        if self.native and hasattr(self.native, "repaint_changed_only"):
            # Each Tk widget redraws itself on a size change; Windows need not repaint the whole dialog as well.
            try:
                self.native.repaint_changed_only(dialog)
            except Exception:
                pass
        dialog.lift()
        dialog.focus_force()
        guide._schedule_targets()
