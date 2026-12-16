"""Schmiedeplan layout of the Build Import Interface: toolbar, page row, values sidebar and overview.

Order and areas follow the website's Schmiedeplan editor (modules/editor/ of the plugin). Colours and fonts
come from the Runbook theme, derived like the options window and the second-monitor mode.
"""

from copy import deepcopy
import tkinter as tk
from tkinter import font as tkfont, ttk
from typing import NamedTuple

from poe2_blueprint_calc import STAT_NAMES, STATUS_LABELS, reason_text
from poe2_build_import_interface_controls import DANGER, WARNING, Pill, RoundCard
from poe2_build_import_interface_rail import tree_nodes
from poe2_build_loadout import slot_label
from poe2_build_values_ui import STAT_COLORS, number, phase_reading
from poe2_overlay_controls import AutoHideScrollbar
from poe2_overlay_theme_art import mix_color, theme_family as chrome_family


class PlanPalette(NamedTuple):
    """Surfaces of the interface chrome for one Runbook theme."""
    shell: str      # pages, like the second-monitor window
    bar: str        # toolbar, like the title bar of the options window
    rail: str       # page row and values column, like the page list of the options window
    card: str
    field: str
    line: str
    text: str
    muted: str
    accent: str
    disabled: str
    # Fill, border, text and hover of each button kind.
    tones: dict


def plan_palette(theme):
    shell = getattr(theme, "desktop_panel", "") or theme.panel
    rail = mix_color(shell, "#000000", .14)
    card, field, edge, active = theme.control, theme.field_color, theme.edge, theme.active
    text, accent = theme.text, theme.accent
    muted = mix_color(text, shell, .24)
    # Soft one-pixel edges; the theme's edge colour at full strength reads as an old 3D frame.
    soft, field_edge = mix_color(edge, card, .35), mix_color(edge, field, .35)
    danger = mix_color(card, DANGER, .78)
    return PlanPalette(
        shell=shell, bar=mix_color(shell, "#000000", .24), rail=rail, card=card, field=field, line=edge,
        text=text, muted=muted, accent=accent, disabled=mix_color(text, card, .62),
        tones={
            "plain": (card, soft, text, active),
            "page": (rail, rail, muted, mix_color(rail, text, .07)),
            "selected": (active, mix_color(active, accent, .45), accent, mix_color(active, accent, .14)),
            "manage": (card, mix_color(soft, accent, .3), text, active),
            "primary": (accent, accent, mix_color(shell, "#000000", .2), mix_color(accent, "#ffffff", .16)),
            "screen": (card, soft, text, active),
            "card": (field, field_edge, text, active),
            "danger": (danger, mix_color(card, DANGER, .9), "#ffffff", mix_color(card, DANGER, .9)),
            "warning": (mix_color(card, WARNING, .82), WARNING, mix_color(shell, "#000000", .2),
                        mix_color(WARNING, "#ffffff", .14)),
        })
SHORT_NAMES = {"physical": ("Physisch", "Physical"), "fire": ("Feuer", "Fire"), "cold": ("Kälte", "Cold"),
               "lightning": ("Blitz", "Lightning"), "chaos": ("Chaos", "Chaos")}
SIDEBAR_GROUPS = (
    ("Ressourcen", "Resources", ("life", "mana", "spirit", "energyShield")),
    ("Attribute", "Attributes", ("strength", "dexterity", "intelligence")),
    ("Maximaler Treffer", "Maximum hit", ("max-physical", "max-fire", "max-cold", "max-lightning", "max-chaos")),
    ("Verteidigung", "Defences", ("armour", "evasion")),
    ("Minderung", "Mitigation", ("physicalReduction", "deflection")),
    ("Widerstände", "Resistances", ("fire", "cold", "lightning", "chaos")),
)
OVERVIEW_STATS = ("life", "mana", "spirit", "energyShield", "fire", "cold", "lightning", "chaos")
# Notebook page per entry of the page row: Übersicht, Passivbaum, Inventar, Fertigkeiten, Hinweise.
OVERVIEW = 4
PAGE_ROW = ((OVERVIEW, "Übersicht", "Overview"), (2, "Passivbaum", "Passive Tree"), (0, "Inventar", "Inventory"),
            (1, "Fertigkeiten", "Skills"), (3, "Hinweise", "Guide notes"))
SIDEBAR_WIDTH = 264


def fitted_width(values, least, most):
    """Combobox width in characters for its longest entry, within bounds."""
    return max(least, min(most, max(map(len, values), default=0) + 1))


def schmiedeplan_theme(theme):
    """The HUD theme on the window surface of the second-monitor mode, so every page sits on the same ground."""
    replace = getattr(theme, "_replace", None)
    if replace is None:
        return theme
    return replace(panel=plan_palette(theme).shell)


def stat_name(key, language):
    ident = key[4:] if key.startswith("max-") else key
    if ident in SHORT_NAMES:
        return SHORT_NAMES[ident][language == "en"]
    return STAT_NAMES[key][language == "en"]


class PlanningDialog:
    """Phasen verwalten: every phase with its level range and passives, as the website's Planung lists them."""

    def __init__(self, interface):
        self.interface = interface
        text, app, colors, looks = interface.text, interface.app, interface.palette, interface.looks
        parent = interface.window
        win = self.window = tk.Toplevel(parent)
        win.withdraw()
        win.title(text("Phasen verwalten", "Manage phases"))
        win.transient(parent)
        win.attributes("-topmost", True)  # in front of the HUD and the game, like every popup
        win.configure(bg=colors.shell)
        width, height = 560, 470
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 3)
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.minsize(420, 320)
        win.bind("<Escape>", lambda _event: win.destroy())
        body = tk.Frame(win, bg=colors.shell, padx=16, pady=14)
        body.pack(fill="both", expand=True)
        family = chrome_family(app)
        tk.Label(body, text=text("Phasen verwalten", "Manage phases"), bg=colors.shell, fg=colors.accent, anchor="w",
                 font=(chrome_family(app, heading=True), 15, "bold")).pack(fill="x")
        note = tk.Label(body, bg=colors.shell, fg=colors.muted, anchor="w", justify="left", font=(family, 9), text=text(
            "Jede Phase hält ein eigenes Setup. „Aktuelles Setup“ ist der Grundzustand ohne Phase. Im Runbook folgt "
            "die Phase deiner Charakterstufe.",
            "Each phase holds its own setup. “Current setup” is the base state without a phase. In the Runbook the "
            "phase follows your character level."))
        note.pack(fill="x", pady=(2, 10))
        note.bind("<Configure>", lambda event: note.configure(wraplength=max(1, event.width)))
        buttons = tk.Frame(body, bg=colors.shell)
        buttons.pack(side="bottom", fill="x", pady=(10, 0))
        card = RoundCard(body, looks, fill=colors.card, padx=6, pady=6)
        card.pack(fill="both", expand=True)
        frame = card.body
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.rows = tk.Listbox(frame, activestyle="none", exportselection=False, relief="flat", bd=0,
                               highlightthickness=0, bg=colors.card, fg=colors.text,
                               selectbackground=colors.tones["selected"][0], selectforeground=colors.accent,
                               font=(family, 11), selectborderwidth=0)
        self.rows.build_import_colors = True
        scroll = AutoHideScrollbar(frame, orient="vertical", command=self.rows.yview)
        self.rows.configure(yscrollcommand=scroll.set)
        self.rows.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=4)
        scroll.grid(row=0, column=1, sticky="ns")
        self.rows.bind("<<ListboxSelect>>", self.pick)
        self.rows.bind("<Double-Button-1>", lambda _event: self.act(interface.rename_phase))
        self.new = Pill(buttons, text("Neue Phase", "New phase"), lambda: self.act(interface.add_phase),
                        looks=looks, size=9)
        self.rename = Pill(buttons, text("Umbenennen …", "Rename …"), lambda: self.act(interface.rename_phase),
                           looks=looks, size=9)
        self.up = Pill(buttons, "↑", lambda: self.act(lambda: interface.move_phase(-1)), looks=looks, size=10,
                       padx=6, segment="start")
        self.down = Pill(buttons, "↓", lambda: self.act(lambda: interface.move_phase(1)), looks=looks, size=10,
                         padx=6, segment="end")
        self.remove = Pill(buttons, text("Entfernen …", "Remove …"), lambda: self.act(interface.remove_phase),
                           looks=looks, size=9)
        self.new.pack(side="left", padx=(0, 6))
        self.rename.pack(side="left", padx=(0, 6))
        self.up.pack(side="left", fill="y")
        self.down.pack(side="left", fill="y", padx=(0, 6))
        self.remove.pack(side="left")
        Pill(buttons, text("Schließen", "Close"), win.destroy, tone="primary", looks=looks, size=9).pack(side="right")
        interface.apply_palette(win)
        self.refresh()
        win.deiconify()
        looks.dress(win)
        self.rows.focus_set()

    def act(self, action):
        action()
        if self.window.winfo_exists():
            self.refresh()
            self.window.lift()

    def pick(self, _event=None):
        chosen = self.rows.curselection()
        if chosen:
            self.interface.select_phase(chosen[0] - 1)

    def refresh(self):
        interface = self.interface
        titles = interface.phase_titles()
        self.rows.delete(0, "end")
        for index, title in enumerate(titles, -1):
            detail = interface.phase_detail(index)
            self.rows.insert("end", f"  {title}" + (f"   ·   {detail}" if detail else ""))
            self.rows.itemconfigure("end", foreground=self.interface.palette.muted if index < 0 else
                                    self.interface.palette.text)
        current = interface.phase + 1
        self.rows.selection_clear(0, "end")
        self.rows.selection_set(current)
        self.rows.see(current)
        phase, last = interface.phase, len(interface.build["phases"]) - 1
        for pill, active in ((self.rename, phase >= 0), (self.remove, phase >= 0), (self.up, phase > 0),
                             (self.down, 0 <= phase < last)):
            pill.button.configure(state="normal" if active else "disabled")


class BuildImportWorkspaceMixin:
    def pill(self, parent, text, command=None, *, side="left", padx=(0, 6), inner=None, **options):
        if inner is not None:
            options["padx"] = inner
        pill = Pill(parent, text, command, looks=self.looks, **options)
        pill.pack(side=side, padx=padx, fill="y")
        return pill

    def make_toolbar(self, content):
        """Build öffnen, Speichern, Charakter, Planung and the phase on the left; managing and sharing on the right."""
        colors = self.palette
        bar = tk.Frame(content, bg=colors.bar, padx=10, pady=7)
        bar.pack(fill="x")
        tk.Frame(content, bg=colors.line, height=1).pack(fill="x")
        bar.columnconfigure(1, weight=1)
        left = self.toolbar_left = tk.Frame(bar, bg=colors.bar)
        right = self.toolbar_right = tk.Frame(bar, bg=colors.bar)
        left.grid(row=0, column=0, sticky="w")
        right.grid(row=0, column=1, sticky="e")
        self.toolbar_wide = True
        bar.bind("<Configure>", self.fit_toolbar)

        self.saved_label = self.text("Build öffnen …", "Open build …")
        self.saved = ttk.Combobox(left, state="readonly", width=20, style=self.looks.combobox(colors.bar),
                                  font=(chrome_family(self.app), 10))
        self.looks.dropdown(self.saved)
        self.saved.pack(side="left", padx=(0, 8), fill="y")
        self.saved.bind("<<ComboboxSelected>>", self.open_saved)
        menu = self.menu(left)
        menu.add_command(label=self.text("Build-Datei importieren …", "Import build file …"), command=self.import_build)
        menu.add_command(label=self.text("PoB2-Code einfügen …", "Paste PoB2 code …"), command=self.import_pob_code)
        menu.add_command(label=self.text("Blueprint-Code oder Kurzlink einfügen …",
                                         "Paste Blueprint code or short link …"), command=self.import_blueprint_code)
        menu.add_separator()
        menu.add_command(label=self.text("Web-Planer öffnen ↗", "Open web planner ↗"), command=self.open_website)
        self.pill(left, self.text("Importieren ▾", "Import ▾"), menu=menu)
        self.save_label = self.text("Speichern", "Save")
        self.save_button = self.pill(left, self.save_label, self.save).button
        self.pill(left, self.text("Charakter", "Character"), self.show_values)
        self.pill(left, self.text("Planung", "Planning"), self.open_planning)
        self.make_phase_picker(left)

        self.plan_menu = self.menu(right)
        self.plan_menu.add_command(label=self.text("Neuer leerer Plan", "New blank plan"), command=self.new)
        self.plan_menu.add_command(label=self.text("Build duplizieren", "Duplicate build"), command=self.duplicate)
        self.plan_menu.add_separator()
        self.plan_menu.add_command(label=self.text("Lokalen Plan löschen …", "Delete local plan …"),
                                   command=self.delete_saved)
        self.delete_entry = self.plan_menu.index("end")
        self.pill(right, self.text("Build verwalten ▾", "Manage build ▾"), menu=self.plan_menu, tone="manage")
        menu = self.share_menu = self.menu(right)
        menu.add_command(label=self.text("Plan als JSON exportieren …", "Export plan as JSON …"),
                         command=self.export_build)
        menu.add_command(label=self.text("Blueprint-Code kopieren", "Copy Blueprint code"), command=self.copy_code)
        menu.add_separator()
        menu.add_command(label=self.text("PoB2-Code kopieren", "Copy PoB2 code"), command=self.copy_pob_code)
        menu.add_command(label=self.text("Als PoB2-Datei speichern …", "Save as PoB2 file …"),
                         command=self.export_pob_file)
        self.pill(right, self.text("Teilen und exportieren ▾", "Share and export ▾"), menu=menu)
        self.use_button = self.pill(right, self.text("Im Runbook verwenden →", "Use in Runbook →"), self.use_in_hud,
                                    tone="primary", padx=0).button

    def fit_toolbar(self, event):
        """Below the toolbar's left group once both no longer fit in one row, as the website wraps them."""
        room = event.width - 20
        wide = self.toolbar_left.winfo_reqwidth() + self.toolbar_right.winfo_reqwidth() + 16 <= room
        if wide != self.toolbar_wide:
            self.toolbar_wide = wide
            if wide:
                self.toolbar_right.grid(row=0, column=1, columnspan=1, sticky="e", pady=0)
            else:
                self.toolbar_right.grid(row=1, column=0, columnspan=2, sticky="e", pady=(6, 0))

    def make_phase_picker(self, parent):
        """One stepper for the phase: back, the phase list and forward, joined like a segmented control."""
        stepper = tk.Frame(parent, bg=self.palette.bar)
        stepper.pack(side="left", fill="y", padx=(2, 6))
        self.phase_back = self.pill(stepper, "‹", lambda: self.step_phase(-1), padx=(0, 0), size=12, pady=0,
                                    inner=4, segment="start")
        self.phase_picker = ttk.Combobox(stepper, state="readonly", width=20, font=(chrome_family(self.app), 10),
                                         style=self.looks.combobox(self.palette.bar, segment="middle"))
        self.looks.dropdown(self.phase_picker)
        self.phase_picker.pack(side="left", fill="y")
        self.phase_picker.bind("<<ComboboxSelected>>", lambda _event: self.select_phase(self.phase_picker.current() - 1))
        self.phase_picker.bind("<Button-3>", lambda event: self.phase_context(event, self.phase))
        self.phase_next = self.pill(stepper, "›", lambda: self.step_phase(1), padx=(0, 0), size=12, pady=0,
                                    inner=4, segment="end")
        self.more_menu = menu = self.menu(parent)
        menu.add_command(label=self.text("Neue Phase aus diesem Setup", "New phase from this setup"),
                         command=self.add_phase)
        menu.add_command(label=self.text("Phase umbenennen …", "Rename phase …"), command=self.rename_phase)
        menu.add_command(label=self.text("Phase entfernen …", "Remove phase …"), command=self.remove_phase)
        menu.add_separator()
        menu.add_command(label=self.text("Phasen verwalten …", "Manage phases …"), command=self.open_planning)
        menu.add_command(label=self.text("Web-Planer öffnen ↗", "Open web planner ↗"), command=self.open_website)
        self.more_button = self.pill(parent, "", menu=menu, padx=(0, 0), size=11, inner=6,
                                     image=self.looks.glyph("more", self.palette.text))
        self.phase_menu = self.menu(self.window)
        self.window.bind("<Control-Prior>", lambda _event: self.step_phase(-1))
        self.window.bind("<Control-Next>", lambda _event: self.step_phase(1))

    def refresh_phase_picker(self):
        titles = self.phase_titles()
        self.phase_picker.configure(values=titles, width=fitted_width(titles, 16, 22))
        self.phase_picker.current(self.phase + 1)
        last = len(self.build["phases"]) - 1
        self.phase_back.button.configure(state="normal" if self.phase > -1 else "disabled")
        self.phase_next.button.configure(state="normal" if self.phase < last else "disabled")
        for index in (1, 2):
            self.more_menu.entryconfigure(index, state="normal" if self.phase >= 0 else "disabled")
        planning = getattr(self, "planning", None)
        if planning is not None and planning.window.winfo_exists():
            planning.refresh()
        self.show_portrait()

    def open_planning(self):
        planning = getattr(self, "planning", None)
        if planning is not None and planning.window.winfo_exists():
            planning.window.deiconify()
            planning.window.lift()
            return
        self.planning = PlanningDialog(self)

    def make_page_row(self, content):
        colors = self.palette
        row = tk.Frame(content, bg=colors.rail, padx=10, pady=6)
        row.pack(fill="x")
        tk.Frame(content, bg=colors.line, height=1).pack(fill="x")
        self.page_pills = {}
        for index, de, en in PAGE_ROW:
            self.page_pills[index] = self.pill(row, self.text(de, en), lambda i=index: self.select_page(i),
                                               tone="page", padx=(0, 4))
        self.screen_button = self.pill(row, "⛶  " + self.text("Im Vollbild öffnen", "Open full screen"),
                                       self.toggle_full_screen, side="right", padx=0, tone="screen", size=9).button
        self.window.bind("<F11>", lambda _event: self.toggle_full_screen())

    def select_page(self, index):
        self.tabs.select(index)

    def mark_page(self):
        current = self.tabs.index("current")
        for index, pill in self.page_pills.items():
            pill.set_tone("selected" if index == current else "page")

    def toggle_full_screen(self, leave=False):
        full = bool(int(self.window.attributes("-fullscreen")))
        if leave and not full:
            return
        self.window.attributes("-fullscreen", not full)
        self.screen_button.configure(text="⛶  " + (self.text("Im Vollbild öffnen", "Open full screen") if full else
                                                   self.text("Vollbild beenden", "Leave full screen")))

    def make_sidebar(self, parent):
        """Character card and the Rechenkern's values of the open phase, as the Schmiedeplan's left column."""
        scale = getattr(self, "ui_scale", 1.0)
        app, family = self.app, chrome_family(self.app)
        colors = self.palette
        side = tk.Frame(parent, bg=colors.rail, width=round(SIDEBAR_WIDTH * scale))
        side.grid_propagate(False)
        side.columnconfigure(0, weight=1)
        side.rowconfigure(0, weight=1)
        canvas = self.sidebar_canvas = tk.Canvas(side, bg=colors.rail, highlightthickness=0, bd=0, width=1, height=1)
        scroll = AutoHideScrollbar(side, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        inner = tk.Frame(canvas, bg=colors.rail, padx=12, pady=12)
        item = canvas.create_window(0, 0, window=inner, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        inner.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        inner.columnconfigure(0, weight=1)

        head = tk.Frame(inner, bg=colors.rail)
        head.grid(row=0, column=0, sticky="ew")
        mark = app.brand_mark(22)
        self.images.append(mark)
        tk.Label(head, image=mark, bg=colors.rail).pack(side="left", padx=(0, 6))
        tk.Label(head, text=self.text("Blueprint-Planer", "Blueprint planner"), bg=colors.rail, fg=colors.text,
                 font=(family, 10, "bold")).pack(side="left")

        self.portrait_size = round(44 * scale)
        card = tk.Frame(inner, bg=colors.rail)
        card.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        self.portrait = tk.Label(card, bg=colors.rail, width=self.portrait_size, height=self.portrait_size)
        self.portrait.pack(side="left", padx=(0, 8), anchor="n")
        who = tk.Frame(card, bg=colors.rail)
        who.pack(side="left", fill="x", expand=True)
        self.name = tk.StringVar(self.window)
        # The name gets the full width: imported builds bring long names like "Pathfinder · Level 100".
        self.name_entry = ttk.Entry(who, textvariable=self.name, width=10, style=self.looks.entry(colors.rail, quiet=True),
                                    font=(chrome_family(app, heading=True), 12, "bold"))
        self.name_entry.pack(fill="x")
        self.name_fonts = {}
        self.name_entry.bind("<Configure>", lambda _event: self.fit_name(), add="+")
        self.name.trace_add("write", lambda *_args: self.fit_name())
        self.identity = tk.Label(who, bg=colors.rail, fg=colors.muted, anchor="w", justify="left", font=(family, 9))
        self.identity.pack(fill="x", padx=(3, 0))
        pickers = tk.Frame(inner, bg=colors.rail)
        pickers.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.class_picker = ttk.Combobox(pickers, state="readonly", width=10, style=self.looks.combobox(colors.rail),
                                         font=(family, 10))
        self.class_picker.pack(fill="x", pady=(0, 6))
        self.class_picker.bind("<<ComboboxSelected>>", self.pick_class)
        self.asc_picker = ttk.Combobox(pickers, state="readonly", width=10, style=self.looks.combobox(colors.rail),
                                       font=(family, 10))
        for picker in (self.class_picker, self.asc_picker):
            self.looks.dropdown(picker)
        self.asc_picker.pack(fill="x")
        self.asc_picker.bind("<<ComboboxSelected>>", self.pick_asc)
        self.saved_state = tk.Label(inner, bg=colors.rail, fg=colors.muted, anchor="e", font=(family, 8))
        self.saved_state.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        tk.Frame(inner, bg=colors.line, height=1).grid(row=4, column=0, sticky="ew", pady=(8, 10))

        ehp = tk.Frame(inner, bg=colors.rail)
        ehp.grid(row=5, column=0, sticky="ew")
        tk.Label(ehp, text=self.text("Effektive HP", "Effective HP"), bg=colors.rail, fg=colors.text, anchor="w",
                 font=(family, 10, "bold")).pack(fill="x")
        self.ehp_value = tk.Label(ehp, bg=colors.rail, fg=colors.text, anchor="w", font=(family, 19, "bold"))
        self.ehp_value.pack(fill="x")
        self.phase_heading = tk.Label(ehp, bg=colors.rail, fg=colors.muted, anchor="w", justify="left", font=(family, 9))
        self.phase_heading.pack(fill="x")
        self.set_line = tk.Label(ehp, bg=colors.rail, fg=colors.muted, anchor="w", justify="left", font=(family, 8))
        self.set_line.pack(fill="x")
        for label in (self.phase_heading, self.set_line, self.identity):
            label.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width)))

        self.stat_values = {}
        row = 6
        for group_de, group_en, keys in SIDEBAR_GROUPS:
            tk.Label(inner, text=self.text(group_de, group_en), bg=colors.rail, fg=colors.accent, anchor="w",
                     font=(family, 10, "bold")).grid(row=row, column=0, sticky="ew", pady=(12, 2))
            row += 1
            for key in keys:
                line = tk.Frame(inner, bg=colors.rail)
                line.grid(row=row, column=0, sticky="ew")
                tk.Label(line, text=stat_name(key, self.language), bg=colors.rail, fg=STAT_COLORS.get(key, colors.text),
                         anchor="w", font=(family, 9, "bold")).pack(side="left")
                value = tk.Label(line, bg=colors.rail, fg=colors.text, anchor="e", font=(family, 9, "bold"))
                value.pack(side="right")
                self.stat_values[key] = value
                row += 1
        link = tk.Label(inner, text="+ " + self.text("Alle Charakterwerte", "All character values"), bg=colors.rail,
                        fg=colors.accent, cursor="hand2", anchor="w", font=(family, 9, "bold"))
        link.grid(row=row, column=0, sticky="ew", pady=(14, 4))
        link.bind("<Button-1>", lambda _event: self.show_values())
        self.sidebar_scroll = scroll
        self.bind_sidebar_wheel(inner)
        self.values_job, self.values_state = None, None
        return side

    def fit_name(self):
        """Show the whole plan name: a long name steps down in size until it fits its field."""
        entry = self.name_entry
        if not entry.winfo_exists():
            return
        room, text = entry.winfo_width() - 8, self.name.get()
        family = chrome_family(self.app, heading=True)
        for size in (12, 11, 10, 9):
            if size not in self.name_fonts:
                self.name_fonts[size] = tkfont.Font(root=self.window, family=family, size=size, weight="bold")
            font = self.name_fonts[size]
            if room <= 1 or font.measure(text) <= room:
                break
        if str(entry.cget("font")) != str(font):
            entry.configure(font=font)

    def bind_sidebar_wheel(self, widget):
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(sequence, self.scroll_sidebar, add="+")
        for child in widget.winfo_children():
            if not isinstance(child, ttk.Combobox):
                self.bind_sidebar_wheel(child)

    def scroll_sidebar(self, event):
        if self.sidebar_scroll.winfo_ismapped():
            down = event.num == 5 or getattr(event, "delta", 0) < 0
            self.sidebar_canvas.yview_scroll(1 if down else -1, "units")
        return "break"

    def make_overview(self, page):
        """Übersicht: the three areas of the build, its core values and the way to the phase plan."""
        app, family = self.app, chrome_family(self.app)
        colors, heading = self.palette, chrome_family(self.app, heading=True)
        head = tk.Frame(page, bg=colors.shell)
        head.pack(fill="x")
        tk.Label(head, text=self.text("Übersicht", "Overview"), bg=colors.shell, fg=colors.accent, anchor="w",
                 font=(heading, 19, "bold")).pack(fill="x")
        self.overview_meta = tk.Label(head, bg=colors.shell, fg=colors.muted, anchor="w", font=(family, 10))
        self.overview_meta.pack(fill="x", pady=(2, 0))
        cards = tk.Frame(page, bg=colors.shell)
        cards.pack(fill="x", pady=(14, 0))
        self.overview_cards = {}
        specs = (("gear", "Ausrüstung", "Equipment", "inventory", "#e8c68f", "Inventar öffnen", "Open inventory", 0),
                 ("gems", "Fertigkeiten", "Skills", "gem", "#86d6ca", "Skill-Setup öffnen", "Open skill setup", 1),
                 ("tree", "Passivbaum", "Passive tree", "build", "#c3ace5", "Passivbaum öffnen", "Open passive tree",
                  2))
        for column, (key, de, en, glyph, color, open_de, open_en, target) in enumerate(specs):
            cards.columnconfigure(column, weight=1, uniform="cards")
            edge = RoundCard(cards, self.looks, fill=colors.card, padx=16, pady=14)
            edge.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 10, 0))
            box = edge.body
            tk.Label(box, text=" " + self.text(de, en), image=self.icon(glyph, color, 18), compound="left", bg=colors.card,
                     fg=colors.text, anchor="w", padx=0, font=(heading, 12, "bold")).pack(fill="x")
            summary = tk.Label(box, bg=colors.card, fg=colors.muted, anchor="w", justify="left", font=(family, 9))
            summary.pack(fill="x", pady=(4, 0))
            lines = tk.Label(box, bg=colors.card, fg=colors.text, anchor="nw", justify="left", font=(family, 9), height=4)
            lines.pack(fill="both", expand=True, pady=(6, 8))
            for label in (summary, lines):
                label.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width)))
            Pill(box, self.text(open_de, open_en) + "  →", lambda i=target: self.select_page(i), tone="card",
                 looks=self.looks, size=9).pack(anchor="w")
            self.overview_cards[key] = (summary, lines)

        edge = RoundCard(page, self.looks, fill=colors.card, ground=colors.shell, padx=16, pady=12)
        edge.pack(fill="x", pady=(12, 0))
        strip = edge.body
        self.overview_values, tiles = {}, []
        for key in OVERVIEW_STATS:
            tile = tk.Frame(strip, bg=colors.card)
            tiles.append(tile)
            name = STAT_NAMES[key][self.language == "en"]
            tk.Label(tile, text=name, bg=colors.card, fg=STAT_COLORS.get(key, colors.text), anchor="w",
                     font=(family, 8, "bold")).pack(anchor="w")
            value = tk.Label(tile, bg=colors.card, fg=colors.text, anchor="w", font=(family, 13, "bold"))
            value.pack(anchor="w")
            self.overview_values[key] = value
        self.overview_tiles, self.overview_columns = tiles, 0
        strip.bind("<Configure>", self.arrange_overview_values)
        self.arrange_overview_values()

        actions = tk.Frame(page, bg=colors.shell)
        actions.pack(fill="x", pady=(12, 0))
        Pill(actions, "+ " + self.text("Alle Charakterwerte", "All character values"), self.show_values,
             tone="plain", looks=self.looks, size=9).pack(side="left", padx=(0, 8))
        Pill(actions, self.text("Phasenplan öffnen", "Open phase plan"), self.open_planning, tone="plain",
             looks=self.looks, size=9).pack(side="left", padx=(0, 8))
        Pill(actions, self.text("Phasenhinweise", "Phase notes"), lambda: self.select_page(3), tone="plain",
             looks=self.looks, size=9).pack(side="left")
        self.overview_note = tk.Label(page, bg=colors.shell, fg=colors.muted, anchor="w", justify="left", font=(family, 9))
        self.overview_note.pack(fill="x", pady=(14, 0))
        self.overview_note.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width)))

    def arrange_overview_values(self, event=None):
        """The eight core values in one row, or in two rows of four once their text no longer fits."""
        tiles = self.overview_tiles
        strip = tiles[0].master
        width = event.width if event is not None else strip.winfo_width()
        need = max(tile.winfo_reqwidth() for tile in tiles) + 12
        columns = len(tiles) if width <= 1 or need * len(tiles) <= width - 24 else len(tiles) // 2
        if columns == self.overview_columns:
            return
        self.overview_columns = columns
        for column in range(len(tiles)):
            strip.columnconfigure(column, weight=1 if column < columns else 0, uniform="values" if column < columns else "")
        for index, tile in enumerate(tiles):
            row, column = divmod(index, columns)
            tile.grid(row=row, column=column, sticky="w", pady=(8 if row else 0, 0))

    def schedule_values(self, _event=None):
        if self.values_job is None and self.window.winfo_exists():
            self.values_job = self.window.after(60, self.refresh_values)

    def values_changed(self):
        """Gear, gems, passives and the base state all feed the values, so any change of the setup counts."""
        state = (self.phase, str(getattr(self, "weapon_set", "1") or "1"), self.setup)
        if state != self.values_state:
            self.schedule_values()

    def value_text(self, key, result):
        value = result["display"].get(key)
        if value is None:
            return STATUS_LABELS["pending"][self.language == "en"]
        unit = STAT_NAMES[key][2]
        text = number(value, self.language) + unit.replace("%", " %" if self.language == "de" else "%")
        resist = result["resists"].get(key)
        if resist and resist.get("cap") is not None:
            text += f" / {resist['cap']}" + (" %" if self.language == "de" else "%")
        if result["status"].get(key) == "partial":
            text = "≈ " + text
        return text

    def refresh_values(self):
        self.values_job = None
        if not self.window.winfo_exists():
            return
        weapon = str(getattr(self, "weapon_set", "1") or "1")
        self.values_state = (self.phase, weapon, deepcopy(self.setup))
        result = phase_reading(self, int(weapon) if weapon in ("1", "2") else 1)
        en = self.language == "en"
        for key, label in self.stat_values.items():
            label.configure(text=self.value_text(key, result))
        ehp = result["display"].get("ehp")
        self.ehp_value.configure(text=number(ehp, self.language) if ehp is not None else
                                 STATUS_LABELS["pending"][en])
        detail = self.phase_detail(self.phase)
        self.set_line.configure(text=" · ".join(filter(None, (
            self.text("Waffenset ", "Weapon set ") + ("II" if result["set"] == 2 else "I"), detail))))
        level = (self.setup.get("blueprintPlan") or {}).get("calculation", {}).get("level") \
            if isinstance(self.setup.get("blueprintPlan"), dict) else None
        class_name, asc = self.setup.get("className", ""), self.setup.get("ascendancy", "")
        self.identity.configure(text=" · ".join(filter(None, (
            self.class_labels.get(class_name, class_name) or self.text("Keine Klasse", "No class"),
            self.asc_labels.get(asc, asc),
            self.text(f"Stufe {level}", f"Level {level}") if type(level) is int else self.text("Stufe offen",
                                                                                               "Level pending")))))
        for key, label in self.overview_values.items():
            label.configure(text=self.value_text(key, result))
        self.refresh_overview(result)

    def refresh_overview(self, result):
        setup, en = self.setup, self.language == "en"
        class_name = setup.get("className", "")
        self.overview_meta.configure(text=" · ".join(filter(None, (
            self.phase_caption(), f"PoE 2 {result['patch']}", self.class_labels.get(class_name, class_name)))))
        gear = {slot: item for slot, item in setup.get("gear", {}).items() if item}
        summary, lines = self.overview_cards["gear"]
        summary.configure(text=self.text(f"{len(gear)} Plätze belegt", f"{len(gear)} slots filled") if gear else
                          self.text("Noch keine Ausrüstung.", "No equipment yet."))
        rows = [f"{slot_label(slot, self.language)}: {item.get('name') or item.get('base') or '—'}"
                for slot, item in gear.items() if isinstance(item, dict)]
        lines.configure(text="\n".join(rows[:4]) + ("\n…" if len(rows) > 4 else ""))
        groups = setup.get("gems", [])
        summary, lines = self.overview_cards["gems"]
        summary.configure(text=self.text(f"{len(groups)} Fertigkeiten", f"{len(groups)} skills") if groups else
                          self.text("Fertigkeiten für diese Phase offen.", "Skills for this phase pending."))
        names = [self.reference(group, "skills")[1] for group in groups[:5]]
        lines.configure(text="\n".join(names[:4]) + ("\n…" if len(groups) > 4 else ""))
        nodes = tree_nodes(setup)
        tree = setup.get("tree", {}) if isinstance(setup.get("tree"), dict) else {}
        summary, lines = self.overview_cards["tree"]
        summary.configure(text=self.text(f"{len(nodes)} Knoten", f"{len(nodes)} nodes") if nodes else
                          self.text("Noch keine Passivpunkte.", "No passives yet."))
        asc = setup.get("ascendancy", "")
        counts = [(self.text("Gemeinsam", "Shared"), len(tree.get("main", []) or [])),
                  (self.text("Waffenset I", "Weapon set I"), len(tree.get("I", []) or [])),
                  (self.text("Waffenset II", "Weapon set II"), len(tree.get("II", []) or [])),
                  (self.asc_labels.get(asc, asc) or self.text("Aszendenz", "Ascendancy"), len(tree.get("asc", []) or []))]
        detail = self.phase_detail(self.phase) if self.phase > 0 else ""
        lines.configure(text="\n".join(f"{label} · {count}" for label, count in counts) +
                        (f"\n{detail}" if "+" in detail else ""))
        # What still keeps values open, in the player's words.
        reasons = list(dict.fromkeys(reason_text(entry, self.language) for entry in result["open"]))
        self.overview_note.configure(text=(self.text("Noch offen: ", "Still open: ") + " ".join(reasons[:2]) +
                                           (" …" if len(reasons) > 2 else "")) if reasons else "")

    def show_saved_state(self):
        if self.dirty:
            text = self.text("Ungespeicherte Änderungen", "Unsaved changes")
        elif self.key in self.store.plans:
            text = self.text("Lokal gespeichert", "Saved locally")
        elif self.hud_source_key in getattr(self.app, "bundled_plans", {}):
            text = self.text("Guide als Entwurf", "Guide as draft")
        else:
            text = self.text("Neuer Plan", "New plan")
        self.saved_state.configure(text=text)

    def duplicate(self):
        name = self.name.get().strip()
        if not name:
            self.prepare_save()
            return
        self.name.set(self.text(f"{name} (Kopie)", f"{name} (copy)"))
        self.key = None
        if self.save():
            self.give_status("Kopie lokal gespeichert.", "Copy saved locally.")
