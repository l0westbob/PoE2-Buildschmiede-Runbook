"""Clipboard and price-check controls shared by the item cards."""

import math
import tkinter as tk
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from queue import Empty, SimpleQueue
from threading import Thread
from tkinter import ttk
from types import SimpleNamespace
import webbrowser

from poe2_build_art import build_icon, socket_icon
from poe2_build_import_interface_controls import (PlanLooks, PlanMenu, RoundCard, SteadyLayout, Switch, ground_of,
                                                  photo, surface_grid)
from poe2_build_import_interface_workspace import plan_palette
from poe2_build_interchange import _pob_item
from poe2_build_items import RARITY_HEADER, _display_line, item_card, rarity_color, render_item_card
from poe2_hud_icons import hud_icon
from poe2_item_actions import (AFFIX_LIMITS, CORRUPTION_STATES, TradeFilter, TradeOfferError, crafter_url,
                               fetch_trade_offers, market_corruption_scope,
                               item_clipboard_text, listing_age, listing_time,
                               market_affix_choices, market_affix_details, market_affix_slots,
                               market_default_filters, market_dps_covers, market_key_rows, market_preselected_totals, market_pseudo_totals, market_row_lines, market_search_payload,
                               market_summed_parts, market_summed_slots, market_total_label, market_weapon_filters, market_map_filters,
                               market_trade_bases, market_trade_bounds, market_trade_filters, market_trade_unmatched,
                               market_level_bounds, market_runes, market_sockets, market_trade_url,
                               item_levels, trade_item, trade_league_name, trade_leagues)
from poe2_market import market_exchange_rates, market_unit_art
from poe2_overlay_controls import AutoHideScrollbar, FlowRow
from poe2_overlay_theme_art import mix_color, theme_family
from poe2_well_of_souls import reveal_outlook, tier_values, veiled_side, veiled_sides
from plattform import place_window, window_origin

SAMPLES = tuple((step + .5) / 4 for step in range(4))


def _plan_theme(theme):
    """The HUD theme with the surfaces the planner's palette reads; older themes lack some of them."""
    field = getattr(theme, "field_color", theme.control)
    return SimpleNamespace(panel=theme.panel, desktop_panel=getattr(theme, "desktop_panel", ""), control=theme.control,
                           field_color=field, edge=getattr(theme, "edge", field),
                           active=getattr(theme, "active", theme.control), text=theme.text, accent=theme.accent)


def _family(app, *, heading=False):
    """The theme's font, as in the Blueprint planner; without a Runbook the neutral sans-serif font."""
    try:
        return theme_family(app, heading=heading) or "Segoe UI"
    except AttributeError:
        return "Segoe UI"


def _distance(x, y, start, end):
    (ax, ay), (bx, by) = start, end
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


@lru_cache(maxsize=None)
def _tick_cover(size):
    """How much of each pixel the tick of a checked box covers."""
    first, middle, last = ((x * size, y * size) for x, y in ((.27, .52), (.44, .69), (.75, .32)))
    half = max(.75, size * .08)
    return tuple(tuple(sum(min(_distance(x + dx, y + dy, first, middle), _distance(x + dx, y + dy, middle, last)) <= half
                           for dx in SAMPLES for dy in SAMPLES) / 16 for x in range(size)) for y in range(size))


def _box_photo(master, size, radius, fill, edge, ground, *, tick=None, gap=0):
    """A rounded check box, ticked in the given colour, with room for its caption on the right."""
    grid = surface_grid(size, size, radius, fill, edge, ground)
    if tick:
        grid = tuple(tuple(mix_color(color, tick, hit) if hit else color for color, hit in zip(row, hits))
                     for row, hits in zip(grid, _tick_cover(size)))
    if gap:
        grid = tuple(row + (ground,) * gap for row in grid)
    return photo(master, grid)


class _LeagueMenu(PlanMenu):
    """The league menu in the planner's look; closing it like a tk.Menu."""

    def destroy(self):
        self.unpost()


def open_trade_dialog(parent, theme, language, px, app=None, *, listing=None, card=None, existing=None,
                      item_text=None, gear=None, view=None, selection=None):
    """Open the price check in the view chosen in the options. An item copied in game may open a small view
    (quick look, sidebar, notice); a check without one, or of an item from a card, opens a full window.
    `selection` carries the checked modifiers over from a small view to the full one."""
    from poe2_price_views import view_class

    kind = view_class(app, view, small=bool(item_text))
    guide = getattr(app, "current", None)
    if getattr(guide, "window", None) is not parent.winfo_toplevel():
        guide = None
    active = guide.lookup_dialog if guide else existing
    if active and active.winfo_exists():
        current = getattr(active, "trade_dialog", None)
        if not (item_text and current is not None and type(current) is not kind):
            if current is None or current.TAKES_FOCUS:
                active.lift()
                active.focus_force()
            if item_text and current is not None:
                current.load_item_text(item_text)
            return active
        # The view changed in the options since this window opened: the next item opens in the new one.
        active.destroy()
    if item_text and not listing and (copied := TradeDialog._copied_gear(item_text)) and (found := trade_item(copied)):
        # The copied item is laid out before the window shows: it opens complete instead of filling in on screen.
        dialog = kind(parent, found, theme, language, px, app, item_card(copied, language), guide=guide,
                      gear=copied, checked=True, raw=item_text, selection=selection)
        dialog.search_button.invoke()
        return dialog.window
    dialog = kind(parent, listing, theme, language, px, app, card, guide=guide, gear=gear)
    if item_text:
        dialog.load_item_text(item_text)
    return dialog.window


# A rare weapon with prefixes, suffixes and damage lines: checking it reads every table "Item prüfen" needs.
WARM_ITEM = """Item Class: Daggers
Rarity: Rare
Gloom Sliver
Parrying Dagger
--------
Physical Damage: 59-102 (augmented)
Elemental Damage: 22-43 (lightning)
Critical Hit Chance: 6.50%
Attacks per Second: 1.45
--------
Item Level: 79
--------
120% increased Physical Damage
Adds 22 to 43 Lightning Damage
+24% to Cold Resistance
+60 to maximum Life"""


def warm_item_check(language):
    """Read the lexicon, the affix database and the trade tables ahead of the first item check, so the first
    copied item opens as fast as the ones after it. Touches no widget: it may run off the Tk thread."""
    gear = TradeDialog._copied_gear(WARM_ITEM)
    listing = trade_item(gear) if gear else None
    if not listing:
        return
    item_card(gear, language)
    market_trade_bases(listing, language)
    market_default_filters(listing)
    market_key_rows(listing)
    market_pseudo_totals(listing)
    for side in ("Prefix", "Suffix"):
        market_affix_slots(listing, side)
        market_affix_choices(listing, side, language)


def render_item_actions(parent, gear, theme, language, px, app=None, *, card=None, footer=False):
    """Copy and trade for an item. footer=True draws them as the website card's footer: small coloured words."""
    def text(de, en):
        return en if language == "en" else de

    clipboard_text = item_clipboard_text(gear)
    listing = trade_item(gear)
    if not clipboard_text and listing is None:
        return None

    if footer:
        from poe2_item_frame import ACTION_COLORS, CARD

        ground = CARD["footer"]
        actions = FlowRow(parent, bg=ground, gap=px(1))
    else:
        actions = FlowRow(parent, bg=theme.control, gap=px(4))
    field = getattr(theme, "field_color", theme.control)
    active = getattr(theme, "active", theme.control)

    def button(label, command, role="copy"):
        if footer:
            ink = ACTION_COLORS[role]
            return tk.Button(actions, text=label, command=command, bg=ground, fg=ink, bd=0, pady=px(4),
                             activebackground=CARD["hover"], activeforeground=ink, relief="flat",
                             highlightthickness=0, cursor="hand2", padx=px(8),
                             font=(getattr(app, "neutral_family", None) or "TkDefaultFont", -px(12), "bold"))
        return tk.Button(actions, text=label, command=command, bg=field, fg=theme.text, bd=0, pady=px(3),
                         activebackground=active, activeforeground=theme.text, relief="flat",
                         highlightthickness=1, highlightbackground=theme.control, highlightcolor=theme.accent,
                         cursor="hand2", padx=px(8))

    if clipboard_text:
        copy_label = text("Item kopieren", "Copy item")
        notice = None

        def reset_caption():
            nonlocal notice
            notice = None
            copied.config(text=copy_label)
            actions.reflow()

        def copy():
            nonlocal notice
            try:
                actions.clipboard_clear()
                actions.clipboard_append(clipboard_text)
            except tk.TclError:
                copied.config(text=text("Kopieren fehlgeschlagen", "Copy failed"))
            else:
                copied.config(text=text("Für PoB kopiert", "Copied for PoB"))
            actions.reflow()
            if notice:
                copied.after_cancel(notice)
            notice = copied.after(1400, reset_caption)

        copied = button(copy_label, copy)
        copied.bind("<Destroy>", lambda _: copied.after_cancel(notice) if notice else None)
    if listing:
        def open_dialog():
            actions.trade_dialog = open_trade_dialog(parent, theme, language, px, app, listing=listing, card=card,
                                                     existing=getattr(actions, "trade_dialog", None), gear=gear)

        button(text("Handel …", "Trade …"), open_dialog, "trade")
    actions.reflow()
    return actions


@dataclass
class _ModifierControls:
    """The search state of one modifier. Its widgets appear only where a view draws the row: the adjust button,
    the Min/Max panel (on its first opening), the lock and a chip."""
    modifier: TradeFilter
    checked: tk.BooleanVar
    minimum: tk.StringVar
    maximum: tk.StringVar
    tolerance: tk.StringVar
    details: ttk.Button | None = None
    inputs: list = field(default_factory=list)
    lock: ttk.Button | None = None
    roll: int | float | None = None
    saved_bounds: tuple[str, str] | None = None
    manual_bounds: bool = False
    updating: bool = False
    side: str = ""
    added: bool = False
    holder: tk.Frame | None = None
    # A pseudo total: the filter ids of the lines it stands in for, and those it unchecked when it was checked.
    covers: tuple[str, ...] = ()
    replaced: tuple = ()
    # Tier column ("T3", "Impl.", "Σ" …), the pseudo total it shows and whether the roll can be locked.
    tier: object = None
    total: object = None
    bounds: object = None
    tile: object = None
    chips: list = field(default_factory=list)


class TradeDialog:
    """The detailed price check: every modifier with its section, the further filters and the listings below.
    poe2_price_views builds the other views on the same search state."""
    VIEW = "classic"
    WIDTH = 710
    MIN_VIEWPORT_HEIGHT = 520
    # A small notice over the game takes no keyboard focus away from it.
    TAKES_FOCUS = True
    # "Show more listings" below the list; a small view shows only the cheapest few.
    SHOW_MORE = True
    # Section captions above the modifier rows; a compact view sets it False in _filters.
    section_headings = True
    MORE_CAPTION = ("Weitere Filter", "More filters")
    CURRENCIES = (("exalted", "Exalted Orb", "Erhabene Sphäre"),
                  ("divine", "Divine Orb", "Göttliche Sphäre"),
                  ("chaos", "Chaos Orb", "Chaossphäre"),
                  ("annul", "Orb of Annulment", "Sphäre der Annullierung"))
    # Seller status as on the Trade site; Instant Buyout is what most listings use.
    STATUSES = (("securable", "Sofortkauf", "Instant Buyout"),
                ("available", "Sofortkauf & persönlich", "Instant Buyout and In Person"),
                ("onlineleague", "Persönlich (online in Liga)", "In Person (Online in League)"),
                ("online", "Persönlich (online)", "In Person (Online)"),
                ("any", "Beliebig", "Any"))
    LISTED = (("", "Gelistet: jederzeit", "Listed: any time"),
              ("1hour", "Gelistet: letzte Stunde", "Listed: last hour"),
              ("3hours", "Gelistet: letzte 3 Stunden", "Listed: last 3 hours"),
              ("12hours", "Gelistet: letzte 12 Stunden", "Listed: last 12 hours"),
              ("1day", "Gelistet: letzter Tag", "Listed: last day"),
              ("3days", "Gelistet: letzte 3 Tage", "Listed: last 3 days"),
              ("1week", "Gelistet: letzte Woche", "Listed: last week"),
              ("2weeks", "Gelistet: letzte 2 Wochen", "Listed: last 2 weeks"),
              ("1month", "Gelistet: letzter Monat", "Listed: last month"),
              ("2months", "Gelistet: letzte 2 Monate", "Listed: last 2 months"))
    RARITIES = (("normal", "Normal", "Normal"), ("magic", "Magisch", "Magic"), ("rare", "Selten", "Rare"),
                ("unique", "Einzigartig", "Unique"), ("nonunique", "Beliebig", "Any"))
    # Waystone properties, weapon DPS and pseudo totals come first, as in Exiled Exchange 2: each can stand in for
    # several lines below.
    SECTIONS = (("map", "Wegstein", "Waystone"), ("weapon", "Waffen-DPS", "Weapon DPS"),
                ("pseudo", "Summen (Pseudo)", "Totals (pseudo)"),
                ("implicit", "Implizit", "Implicit"), ("Prefix", "Präfixe", "Prefixes"),
                ("Suffix", "Suffixe", "Suffixes"), ("rune", "Runen", "Runes"),
                ("other", "Weitere Mods", "Other modifiers"))
    # Rune sockets and quality of the item; each range filters once it is turned on or edited.
    TRAITS = (("sockets", "Sockel", "Sockets"), ("quality", "Qualität", "Quality"))
    # Item states as the game prints them; each narrows the search to listings in the same state.
    STATES = (("corrupted", "Verderbt", "Corrupted"), ("twice_corrupted", "Doppelt verderbt", "Twice Corrupted"),
              ("sanctified", "Geheiligt", "Sanctified"), ("fractured_item", "Brüchig", "Fractured"))
    CORRUPTED = "#e04848"
    # The game's colour of fractured modifiers; their tier shows in it.
    FRACTURED = "#e4c782"
    # Tier column for rows the affix database does not rank.
    TIERS = {"implicit": ("Impl.", "Impl."), "corrupted": ("Verd.", "Corr."), "sanctified": ("Heil.", "Sanct."),
             "pseudo": ("Σ", "Σ")}

    def __init__(self, parent, listing, theme, language, px, app, card, *, guide=None, gear=None, checked=False,
                 raw=None, selection=None):
        self.listing, self.card = listing, card
        # The copied item text, for a view that hands the item on, and modifiers checked in a previous view.
        self.raw = raw
        self.selection = selection or {}
        self.parent, self.guide = parent, guide
        # The item as imported; the website's crafting workbench takes its text.
        self.gear = gear
        self.theme, self.language, self.px, self.app = theme, language, px, app
        # The Blueprint planner's look: its palette, rounded controls and the theme's font.
        self.colors = colors = plan_palette(_plan_theme(theme))
        self.field, self.active, self.edge = colors.field, colors.tones["selected"][0], colors.line
        # Everything sits on cards; the window itself shows the planner's page colour.
        self.panel, self.shell = colors.card, colors.shell
        self.family, self.heading_family = _family(app), _family(app, heading=True)
        prefs = getattr(app, "prefs", {})
        self.previous_league = trade_league_name(prefs.get("item_trade_league"))
        # The first league of GGG's list when the league was saved; a new season puts its own league first.
        self.previous_season = trade_league_name(prefs.get("item_trade_season"))
        self.league_job = None
        self.request_job = None
        self.fit_job = None
        self.centered_at = None
        self.generation = 0
        self.league_touched = False
        self.next_cursor = None
        self.preview = None
        self.preview_card = None
        self.preview_pinned = False
        self.hover_job = None
        self.filter_rows = []
        # Every check starts folded: free affixes and further filters open on request, the listings get the room.
        self.show_empty = tk.BooleanVar(parent, value=False)
        self.affix_sections = None
        self.offers = []
        self.offer_rates = None

        owner = parent.winfo_toplevel()
        window = self.window = tk.Toplevel(parent)
        window.trade_dialog = self
        window.withdraw()
        window.title(self.text("Ähnliches Item finden", "Find a similar item") if listing and not checked else
                     self.text("Item prüfen", "Check item"))
        if owner.winfo_viewable():
            window.transient(owner)
        if guide:
            window.attributes("-topmost", True)
        window.bind("<Escape>", lambda _: self.close())
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.bind("<Destroy>", self._on_destroy, add="+")
        window.configure(bg=colors.shell)
        self.looks = PlanLooks.of(window, colors, self.family, max(1.0, px(100) / 100),
                                  heading_family=self.heading_family, native=getattr(app, "native", None))
        self._styles()

        self.available, pending = trade_leagues.snapshot(refresh=bool(getattr(app, "website_enabled", True)))
        season_league = None if pending else self._retire_previous_league()
        item_league = trade_league_name(listing.league) if listing else None
        default = item_league or self.previous_league or season_league or (self.available or ("Standard",))[0]
        self.league = tk.StringVar(window, value=default)
        self.league_draft = tk.StringVar(window)

        content = self.content = tk.Frame(window, bg=colors.shell)
        header = self.header = tk.Frame(content, bg=colors.bar, padx=px(16), pady=px(9))
        header.pack(fill="x")
        self.header_line = tk.Frame(content, bg=self.looks.edge_soft(colors.bar), height=max(1, px(1)))
        self.header_line.pack(fill="x")
        title = self.window_title = self._label(header, self.text("Item prüfen", "Check item"), bold=True, points=12)
        title.configure(font=(self.heading_family, 12, "bold"))
        title.pack(side="left")
        self._league_link(header)
        self.change_item = self._button(header, self.text("Item wechseln", "Change item"), self._toggle_import)

        self.actions = tk.Frame(content, bg=colors.bar)
        viewport = self.viewport = tk.Frame(content, bg=colors.shell)
        viewport.pack(fill="both", expand=True)
        viewport.columnconfigure(0, weight=1)
        viewport.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(viewport, bg=colors.shell, width=1, height=1, bd=0, highlightthickness=0,
                                yscrollincrement=px(18))
        self.canvas.grid(sticky="nsew")
        scroll = AutoHideScrollbar(viewport, orient="vertical", command=self.canvas.yview,
                                   style=self.looks.scrollbar(colors.shell))
        scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.body = tk.Frame(self.canvas, bg=colors.shell, padx=px(12), pady=px(12))
        self.contents = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._body_configured)
        self.canvas.bind("<Configure>", self._canvas_configured)
        window.bind("<MouseWheel>", lambda e: self._scroll(e, -1 if e.delta > 0 else 1))
        window.bind("<Button-4>", lambda e: self._scroll(e, -1))
        window.bind("<Button-5>", lambda e: self._scroll(e, 1))
        window.bind("<KeyPress-Alt_L>", self._inspect_hovered, add="+")
        window.bind("<KeyPress-Alt_R>", self._inspect_hovered, add="+")

        self._item_import()
        self.form = tk.Frame(self.body, bg=colors.shell)
        self.form.pack(fill="x")
        # Dragging or resizing with the mouse lays the content out once on release.
        self.steady = SteadyLayout(window, content, getattr(app, "native", None))
        window.bind("<Configure>", self._moved_by_hand, add="+")
        if listing:
            self._render_item()
            focus = self.search_button
        else:
            self._toggle_import()
            focus = self.paste
        if pending:
            self.league_job = window.after(150, self._update_league_choices)
        self._show(owner)
        if guide:
            guide.track_lookup_dialog(window, keep_hud_for_item_check=True)
            if self.TAKES_FOCUS:
                focus.focus_force()
        elif self.TAKES_FOCUS:
            focus.focus_set()
        track = getattr(app, "track_price_window", None)
        if callable(track):
            track(window)

    def text(self, de, en):
        return en if self.language == "en" else de

    def close(self):
        """Escape, the close button or B on a controller. A window that held the keyboard tells the Runbook, which
        hands it back to the game the item came from."""
        window = self.window
        if not window.winfo_exists():
            return
        try:
            focus = window.focus_get()
        except (KeyError, tk.TclError):
            focus = None
        held = focus is not None and str(focus.winfo_toplevel()) == str(window)
        window.destroy()
        closed = getattr(self.app, "price_window_closed", None)
        if held and callable(closed):
            closed()

    def _styles(self):
        """Footer buttons under their own names; everything else takes the planner's styles."""
        bar = self.colors.bar
        self._alias("Primary.Trade.TButton", self.looks.button("primary", bar, size=10))
        self._alias("Outline.Trade.TButton", self.looks.button("manage", bar, size=10))
        self.styles = self.looks.__dict__.setdefault("_trade_styles", {})

    def _alias(self, alias, source):
        style = self.looks.style
        style.layout(alias, style.layout(source))
        style.configure(alias, **style.configure(source))
        for option, states in style.map(source).items():
            style.map(alias, **{option: states})
        return alias

    def _named(self, key, kind):
        name = self.styles.get(key)
        return name, name is None and self.styles.setdefault(key, f"{self.looks.prefix}Trade{len(self.styles)}.{kind}")

    def _check(self, ground, color=None, *, points=10, bold=False, gap=True):
        """A check button with a rounded box that ticks in the accent colour."""
        colors, px = self.colors, self.px
        known, name = self._named(("check", ground, color, points, bold, gap), "TCheckbutton")
        if known:
            return known
        style, root = self.looks.style, self.looks.root
        size, radius, room = max(12, px(16)), max(3, px(4)), px(8) if gap else 0
        edge = mix_color(colors.line, colors.field, .35)
        hover = mix_color(edge, colors.accent, .55)
        ink = colors.tones["primary"][2]
        images = self.styles.setdefault("images", [])
        empty = _box_photo(root, size, radius, colors.field, edge, ground, gap=room)
        lit = _box_photo(root, size, radius, colors.field, hover, ground, gap=room)
        ticked = _box_photo(root, size, radius, colors.accent, colors.accent, ground, tick=ink, gap=room)
        ticked_lit = _box_photo(root, size, radius, mix_color(colors.accent, "#ffffff", .14),
                                mix_color(colors.accent, "#ffffff", .14), ground, tick=ink, gap=room)
        quiet = _box_photo(root, size, radius, mix_color(colors.field, ground, .5), mix_color(edge, ground, .5),
                           ground, gap=room)
        quiet_ticked = _box_photo(root, size, radius, mix_color(colors.accent, ground, .55),
                                  mix_color(colors.accent, ground, .55), ground, tick=mix_color(ink, ground, .3),
                                  gap=room)
        images.extend((empty, lit, ticked, ticked_lit, quiet, quiet_ticked))
        base = name.rsplit(".", 1)[0]
        style.element_create(f"{base}.box", "image", empty, ("disabled", "selected", quiet_ticked),
                             ("disabled", quiet), ("selected", "active", ticked_lit), ("selected", ticked),
                             ("active", lit), sticky="")
        flat, border = self.looks.image(ground, ground, ground, radius=0)
        style.element_create(f"{base}.ground", "image", flat, border=border, sticky="nsew", width=2, height=2)
        style.layout(name, [(f"{base}.ground", {"sticky": "nsew", "children": [
            ("Checkbutton.padding", {"sticky": "nsew", "children": [
                (f"{base}.box", {"side": "left", "sticky": ""}),
                ("Checkbutton.label", {"side": "left", "sticky": "nsew"})]})]})])
        color = color or colors.text
        style.configure(name, background=ground, foreground=color, padding=(0, px(2)),
                        font=(self.family, points, "bold" if bold else "normal"))
        style.map(name, foreground=[("disabled", colors.disabled), ("!disabled", color)],
                  background=[("!disabled", ground)])
        return name

    def _link(self, ground, color=None, *, points=10, bold=True):
        """Text that acts as a button: folding bars and listing titles."""
        colors = self.colors
        known, name = self._named(("link", ground, color, points, bold), "TButton")
        if known:
            return known
        style = self.looks.style
        flat, border = self.looks.image(ground, ground, ground, radius=0)
        base = name.rsplit(".", 1)[0]
        style.element_create(f"{base}.ground", "image", flat, border=border, sticky="nsew", width=2, height=2)
        style.layout(name, [(f"{base}.ground", {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
        color = color or colors.text
        style.configure(name, background=ground, foreground=color, padding=0, anchor="w", relief="flat",
                        borderwidth=0, font=(self.family, points, "bold" if bold else "normal"))
        style.map(name, foreground=[("disabled", colors.disabled), ("active", colors.accent), ("!disabled", color)],
                  background=[("!disabled", ground)])
        return name

    def _caret(self, color=None):
        return self.looks.glyph("caret", color or self.colors.text)

    def _label(self, parent, value="", *, color=None, points=10, bold=False):
        return tk.Label(parent, text=value, anchor="w", justify="left", bg=parent.cget("bg"),
                        fg=color or self.theme.text, bd=0, padx=0, pady=0,
                        font=(self.family, points, "bold" if bold else "normal"))

    def _wrap(self, widget, reserve=0):
        def resize(event):
            width = max(1, event.width - reserve)
            if widget.winfo_pixels(widget["wraplength"]) != width:
                widget.configure(wraplength=width)
        widget.bind("<Configure>", resize)

    def _button(self, parent, title, action, *, role="", tone=None, points=9):
        """A rounded button of the planner: plain on the bars, a field-coloured one on cards."""
        ground = ground_of(parent)
        if tone is None:
            tone = {"Primary": "primary", "Outline": "manage"}.get(role) or (
                "plain" if ground in (self.colors.bar, self.colors.shell) else "card")
        return ttk.Button(parent, text=title, command=action, cursor="hand2",
                          style=self.looks.button(tone, ground, size=points),
                          padding=(self.px(10), self.px(3)))

    def _card(self, parent, *, pady=(0, 10)):
        """A section of the dialog: a rounded card on the page colour."""
        card = RoundCard(parent, self.looks, fill=self.colors.card, ground=self.colors.shell, padx=16, pady=13)
        card.pack(fill="x", pady=tuple(self.px(value) for value in pady))
        return card

    def _rule(self, parent, *, pady=0):
        tk.Frame(parent, bg=self.looks.edge_soft(ground_of(parent)), height=max(1, self.px(1))).pack(fill="x", pady=pady)

    def _combo(self, parent, values, *, variable=None, width=10, readonly=True):
        field = ttk.Combobox(parent, textvariable=variable, values=values, width=width,
                             state="readonly" if readonly else "normal", style=self.looks.combobox(ground_of(parent)),
                             font=(self.family, 10))
        if readonly:
            # Choices open the planner's own menu.
            self.looks.dropdown(field)
        else:
            # Typed suggestions stay; the arrow lists every choice in the dialog's colours.
            colors = self.colors
            dropdown = field.tk.call("ttk::combobox::PopdownWindow", field)
            field.tk.call(dropdown + ".f.l", "configure", "-background", colors.card, "-foreground", colors.text,
                          "-selectbackground", self.active, "-selectforeground", colors.accent,
                          "-highlightthickness", 0, "-borderwidth", 0, "-font", (self.family, 10))
        # The wheel scrolls the dialog, never the choice: passing over the sort order would search on every notch.
        field.bind("<MouseWheel>", lambda event: self._wheel_past(-1 if event.delta > 0 else 1))
        field.bind("<Button-4>", lambda _: self._wheel_past(-1))
        field.bind("<Button-5>", lambda _: self._wheel_past(1))
        return field

    def _wheel_past(self, direction):
        self.canvas.yview_scroll(direction, "units")
        return "break"

    def _entry(self, parent, variable, *, width=8):
        return ttk.Entry(parent, textvariable=variable, width=width, style=self.looks.entry(ground_of(parent)),
                         font=(self.family, 10))

    def _field(self, label, widget):
        self._label(widget.master, label, color=self.colors.muted, points=9).pack(anchor="w")
        widget.pack(fill="x", pady=(self.px(3), 0))

    def _league_link(self, header):
        """The league reads like a link beside the title; leagues rarely change, so a click opens a short menu."""
        px, muted = self.px, getattr(self.theme, "muted", "#929292")
        self.league_dot = self._label(header, "·", color=muted, points=11)
        self.league_dot.pack(side="left", padx=px(7))
        link = self.league_link = self._label(header, color=self.theme.accent)
        link.configure(cursor="hand2", takefocus=True)
        link.pack(side="left")
        link.bind("<Enter>", lambda _: link.configure(font=(self.family, 10, "underline")))
        link.bind("<Leave>", lambda _: link.configure(font=(self.family, 10)))
        link.bind("<Button-1>", self._choose_league)
        link.bind("<Return>", self._choose_league)
        link.bind("<space>", self._choose_league)
        self.league_entry = self._entry(header, self.league_draft, width=22)
        self.league_entry.bind("<Return>", lambda _: self._finish_league(True))
        self.league_entry.bind("<Escape>", lambda _: self._finish_league(False))
        self.league_entry.bind("<FocusOut>", lambda _: self._finish_league(True))
        self.league.trace_add("write", self._show_league)
        self._show_league()

    def _show_league(self, *_):
        self.league_link.configure(text=self.league.get() or self.text("Liga wählen", "Choose league"))

    def _league_menu(self):
        menu = _LeagueMenu(self.window, self.looks, max_rows=12)
        choices = self._league_choices()
        for name in choices:
            menu.add_command(label=name, command=lambda name=name: self._pick_league(name))
        menu.current = choices.index(self.league.get()) if self.league.get() in choices else None
        menu.add_separator()
        menu.add_command(label=self.text("Andere Liga eingeben …", "Enter another league …"), command=self._edit_league)
        return menu

    def _pick_league(self, name):
        self.league.set(name)
        self._league_changed()

    def _choose_league(self, _=None):
        menu = self._league_menu()
        link = self.league_link
        try:
            menu.tk_popup(link.winfo_rootx(), link.winfo_rooty() + link.winfo_height() + self.px(4))
        finally:
            menu.grab_release()
        return "break"

    def _edit_league(self):
        self.league_draft.set(self.league.get())
        self.league_link.pack_forget()
        self.league_entry.pack(side="left", after=self.league_dot)
        self.league_entry.focus_set()
        self.league_entry.select_range(0, "end")

    def _finish_league(self, keep):
        if not self.league_entry.winfo_manager():
            return "break"
        name = trade_league_name(self.league_draft.get())
        self.league_entry.pack_forget()
        self.league_link.pack(side="left", after=self.league_dot)
        if keep and name and name != self.league.get():
            self.league.set(name)
            self._league_changed()
        return "break"

    def _league_changed(self):
        self.league_touched = True
        if self.listing and getattr(self, "results", None) is not None:
            self._invalidate_results()

    def _item_import(self):
        px, colors = self.px, self.colors
        self.importbox = RoundCard(self.body, self.looks, fill=colors.card, ground=colors.shell, padx=16, pady=13)
        box = self.importbox.body
        self._label(box, self.text("Gegenstand aus dem Spiel", "Item from game"), bold=True).pack(anchor="w")
        well = RoundCard(box, self.looks, fill=colors.field, ground=colors.card, padx=8, pady=6)
        well.pack(fill="x", pady=(px(6), 0))
        self.paste = tk.Text(well.body, bg=colors.field, fg=colors.text, insertbackground=colors.text,
                             height=3, width=1, wrap="word", highlightthickness=0, bd=0, relief="flat",
                             selectbackground=mix_color(colors.field, colors.accent, .35),
                             selectforeground=colors.text, font=(self.family, 9), padx=0, pady=0)
        self.paste.pack(fill="x")
        self._button(box, self.text("Aus Zwischenablage einfügen", "Paste from clipboard"),
                     self._paste_item).pack(anchor="w", pady=(px(8), 0))
        self.import_message = self._label(box, color=colors.muted, points=9)
        self.import_message.pack(fill="x", pady=(px(6), 0))
        self._wrap(self.import_message)
        self.paste.bind("<<Modified>>", self._accept_item)
        self.paste.bind("<<Paste>>", self._paste_item)

    def _paste_item(self, _=None):
        try:
            raw = self.paste.clipboard_get()
        except tk.TclError:
            self.import_message.configure(text=self.text("Die Zwischenablage enthält keinen Itemtext.",
                                                           "There is no item text on the clipboard."))
        else:
            self.paste.delete("1.0", "end")
            self.paste.insert("1.0", raw)
        return "break"

    def _toggle_import(self):
        if self.importbox.winfo_manager():
            self.importbox.pack_forget()
            return
        self.import_message.configure(text=self.text("Item im Spiel mit Strg+C kopieren und hier mit Strg+V einfügen.",
                                                       "Copy the item in game and paste it here."))
        self.paste.delete("1.0", "end")
        self.paste.edit_modified(False)
        self.importbox.pack(fill="x", before=self.form, pady=(0, self.px(10)))
        self.paste.focus_set()

    def _accept_item(self, _):
        if not self.paste.edit_modified():
            return
        self.paste.edit_modified(False)
        raw = self.paste.get("1.0", "end-1c").strip()
        if not raw:
            return
        gear = self._copied_gear(raw)
        listing = trade_item(gear) if gear else None
        if not listing:
            self.import_message.configure(text=self.text("Itemtext nicht erkannt. Kopiere das vollständige Item im Spiel.",
                                                           "Item text not recognized. Copy the full item in game."))
            return
        self._item_changed()
        self.listing, self.gear, self.raw = listing, gear, raw
        self.selection = {}
        self.card = item_card(gear, self.language)
        if league := trade_league_name(listing.league):
            self.league.set(league)
        self.importbox.pack_forget()
        self._render_item()
        self.canvas.yview_moveto(0)

    def _item_changed(self):
        """A view notes the item it showed before the next one replaces it."""

    def load_item_text(self, raw):
        """Take an item the game just copied, as if it had been pasted, and search its price right away."""
        if not self.importbox.winfo_manager():
            self._toggle_import()
        self.paste.delete("1.0", "end")
        self.paste.insert("1.0", raw)
        self._accept_item(None)
        if not self.importbox.winfo_manager():
            self.search_button.invoke()

    @staticmethod
    def _copied_gear(raw):
        raw = raw.strip().lstrip("\ufeff").strip()
        if not raw or len(raw) > 32000 or not RARITY_HEADER.search(raw):
            return None
        return _pob_item(SimpleNamespace(text=raw))

    def _render_item(self):
        self.change_item.pack(side="right")
        self.generation += 1
        self._close_preview()
        for child in self.form.winfo_children():
            child.destroy()
        for child in self.actions.winfo_children():
            child.destroy()
        self.filter_rows.clear()
        self.open_bounds = None
        self.affix_sections = None
        self.more_summary = None
        self.unit_buttons = {}
        self.price_box = self.limits = None
        self.count = self.title_label = None
        self.offers.clear()
        self.seen_offers = set()
        self.next_cursor = None
        self.base_values = market_trade_bases(self.listing, self.language)
        self.availability = tk.StringVar(self.window, value=self._choice_label(self.STATUSES[0]))
        # A unique whose name the catalogue does not know (unidentified, new in a patch) searches its base as unique.
        rarity = {"relic": "unique"}.get(self.listing.rarity, self.listing.rarity)
        rarity = rarity if rarity in ("normal", "magic", "rare", "unique") else "nonunique"
        self.rarity = tk.StringVar(self.window, value=self._choice_label(dict((row[0], row) for row in self.RARITIES)[rarity]))
        self.listed = tk.StringVar(self.window, value=self._choice_label(self.LISTED[0]))
        self.tolerance = tk.StringVar(self.window, value="10")
        self.currency = ""
        self.price_minimum = tk.StringVar(self.window)
        self.price_maximum = tk.StringVar(self.window)
        self.price_order = tk.StringVar(self.window, value=self.text("Günstigste zuerst", "Cheapest first"))
        self._filter_state()
        self._build_controls()
        self._compose()
        self._refresh_filters()
        self._summarize_more_filters()
        # Starts loading the league's exchange rates while the player picks filters.
        self._exchange_rates(trade_league_name(self.league.get()))
        self.tolerance.trace_add("write", self._update_tolerance)
        for variable in (self.price_minimum, self.price_maximum, self.price_order, self.availability, self.listed,
                         self.base_choice):
            variable.trace_add("write", self._query_changed)
        self.rarity.trace_add("write", self._rarity_changed)

    def _compose(self):
        """The detailed view: item and modifiers, the folded further filters, then the listings."""
        item = self._card(self.form)
        self._item_header(item.body)
        self._filters(item.body)
        self._more_filters(self._card(self.form).body)
        self._offer_panel(self._card(self.form, pady=(0, 0)).body)
        self._footer()

    def _choice_label(self, choice):
        return self.text(choice[1], choice[2])

    def _choice_key(self, choices, variable):
        label = variable.get()
        return next((choice[0] for choice in choices if label in choice[1:]), choices[0][0])

    def _rarity_key(self):
        return "" if self.listing.unique else self._choice_key(self.RARITIES, self.rarity)

    def _title_color(self):
        rarity = self._rarity_key()
        return rarity_color(rarity if rarity in ("normal", "magic", "rare", "unique") else self.listing.rarity or "normal")

    def _rarity_changed(self, *_):
        if self.title_label is not None:
            self.title_label.configure(fg=self._title_color())
        self._render_empty_slots()
        self._query_changed()

    def _item_title(self):
        card = self.card
        title = card.base if card and card.base else self.listing.base
        if self.listing.unique and card and card.title and card.title != title:
            title = f"{card.title} · {title}"
        return title

    def _item_header(self, parent, *, tolerance=True, icon=46, points=16):
        px = self.px
        hero = tk.Frame(parent, bg=self.panel)
        hero.pack(fill="x", pady=(0, px(8)))
        upper = tk.Frame(hero, bg=self.panel)
        upper.pack(fill="x")
        upper.columnconfigure(1, weight=1)
        card = self.card
        if card and card.icon and (art := build_icon(upper, card.icon, px(icon))):
            picture = tk.Label(upper, bg=self.field, image=art, bd=0, padx=px(3), pady=px(3),
                               highlightbackground=self.looks.edge_soft(self.field), highlightthickness=1)
            picture.image = art
            picture.grid(row=0, column=0, rowspan=2, padx=(0, px(9)))
        heading = self.title_label = self._label(upper, self._item_title(), points=points)
        heading.configure(fg=self._title_color(), font=(self.heading_family, points, "bold"))
        heading.grid(row=0, column=1, sticky="ew")
        self._wrap(heading)
        self._item_traits(upper)
        if tolerance:
            # The tolerance applies to every selected modifier; it sits beside the name as in the website's price
            # check.
            cell = tk.Frame(upper, bg=self.panel)
            cell.grid(row=0, column=2, sticky="e", padx=(px(12), 0))
            self._field(self.text("Toleranz ± %", "Tolerance ± %"), self._entry(cell, self.tolerance, width=6))
        return hero

    def _item_traits(self, parent):
        """Rune sockets as the game draws them, with the socketed art, and the item's quality."""
        px = self.px
        sockets, quality = market_sockets(self.listing), self.listing.quality
        self.socket_images = []
        if not sockets and not quality:
            return
        strip = self.traits_strip = tk.Frame(parent, bg=self.panel, cursor="hand2")
        strip.grid(row=1, column=1, sticky="w", pady=(px(4), 0))
        ring = mix_color(self.theme.accent, self.colors.muted, .45)
        for art in sockets:
            image = socket_icon(strip, art, px(26), ring=ring, hollow=mix_color(self.field, "#000000", .55))
            if image is None:
                continue
            picture = tk.Label(strip, image=image, bg=self.panel, bd=0, padx=0, pady=0, cursor="hand2")
            picture.image = image
            picture.pack(side="left", padx=(0, px(3)))
            self.socket_images.append(picture)
        parts = []
        if sockets:
            filled = sum(art != "" for art in sockets)
            parts.append(self.text(f"{len(sockets)} Sockel" + (f", {filled} belegt" if filled else ""),
                                   f"{len(sockets)} socket{'s' if len(sockets) != 1 else ''}"
                                   + (f", {filled} filled" if filled else "")))
        if quality:
            parts.append(self.text(f"Qualität +{quality} %", f"Quality +{quality}%"))
        self.traits_label = self._label(strip, " · ".join(parts), color=self.colors.muted, points=9)
        self.traits_label.configure(cursor="hand2")
        self.traits_label.pack(side="left", padx=(px(4) if self.socket_images else 0, 0))
        # A click opens the socket and quality filters below.
        for widget in (strip, *strip.winfo_children()):
            widget.bind("<Button-1>", lambda _: self._open_traits())

    def _open_traits(self):
        self._reveal_filters()

    def _reveal_filters(self):
        """Open the further filters and bring them into view: a click on sockets or quality goes there."""
        if self.more_summary is None:
            return
        if not self.more_shown:
            self._toggle_more_filters()
        self.window.update_idletasks()
        offset = self.more_bar.winfo_rooty() - self.body.winfo_rooty()
        self.canvas.yview_moveto(max(0.0, offset / max(1, self.body.winfo_height())))

    def _filter_state(self):
        """Base, rarity, levels, sockets, quality and item states as search state; the widgets for them appear
        when the further filters open."""
        if self.listing.unique:
            # A unique is searched by its name; its rarity stays as it is.
            self.rarity.set(self.text("Relikt", "Relic") if self.listing.rarity == "relic"
                            else self.text("Einzigartig", "Unique"))
        self.initial_rarity = self.rarity.get()
        self.base_choice = tk.StringVar(self.window, value=self.base_values[0][1] if self.base_values else "")
        self.base_field = None
        self.detected_ranges = {}
        detected = {"item_level": self.listing.item_level, "required_level": self.listing.required_level}
        # Comparable listings: at least this item level, equippable no later than this item.
        self.level_filters = self._range_vars(self.LEVELS, detected, lower=("item_level",))
        detected = {"sockets": self.listing.sockets, "quality": self.listing.quality}
        self.trait_filters = self._range_vars(self.TRAITS, detected, lower=("sockets", "quality"))
        # Sanctified or fractured, only when the item says so; checked, the search keeps to that state.
        self.state_filters = {key: tk.BooleanVar(self.window, value=True) for key, _, _ in self.STATES
                              if key in self.listing.states and key not in CORRUPTION_STATES}
        # A corrupted item compares with corrupted listings, any other with uncorrupted ones; checked, with both.
        self.corrupted_item = any(state in CORRUPTION_STATES for state in self.listing.states)
        self.both_corruptions = tk.BooleanVar(self.window, value=False)
        self.corruption_toggle = None
        self.more_shown = False
        self.more_box = None

    def _base_value(self):
        labels = [label for _, label in self.base_values]
        index = labels.index(self.base_choice.get()) if self.base_choice.get() in labels else 0
        return self.base_values[index][0] if self.base_values else None

    def _corruption_check(self, parent):
        """"Auch verderbte" for an uncorrupted item, "Auch unverderbte" for a corrupted one; it stays in sight, as it
        decides which listings the price compares with."""
        label = (("Auch unverderbte", "Also uncorrupted") if self.corrupted_item else
                 ("Auch verderbte", "Also corrupted"))
        color = self.CORRUPTED if self.corrupted_item else self.colors.muted
        self.corruption_toggle = ttk.Checkbutton(parent, text=self.text(*label), variable=self.both_corruptions,
                                                 command=self._query_changed,
                                                 style=self._check(self.panel, color, points=9,
                                                                   bold=self.corrupted_item),
                                                 cursor="hand2", takefocus=False)
        return self.corruption_toggle

    def _corruption_shown(self):
        return self.corruption_toggle is not None and self.corruption_toggle.winfo_exists()

    def _corruption_scope(self):
        """"unverderbt", "verderbt" or both: which listings the price compares with."""
        if self.both_corruptions.get():
            return self.text("verderbt und unverderbt", "corrupted or not")
        return self.text("verderbt", "corrupted") if self.corrupted_item else self.text("unverderbt", "uncorrupted")

    def _item_states(self, parent):
        """Sanctified or fractured, only when the item says so; checked, the search keeps to the same state. The
        corruption check stands here, too, when the view has no bar for it."""
        px, theme = self.px, self.theme
        corruption = not self._corruption_shown()
        if not self.state_filters and not corruption:
            return
        badges = tk.Frame(parent, bg=self.panel)
        badges.pack(fill="x", pady=(px(2), 0))
        if corruption:
            self._corruption_check(badges).pack(side="left", padx=(0, px(14)))
        for key, german, english in self.STATES:
            if key not in self.state_filters:
                continue
            color = (theme.accent if key == "sanctified" else self.FRACTURED if key == "fractured_item" else
                     self.CORRUPTED)
            ttk.Checkbutton(badges, text=self.text(german, english), variable=self.state_filters[key],
                            command=self._query_changed,
                            style=self._check(self.panel, color, points=9, bold=True), cursor="hand2",
                            takefocus=False).pack(side="left", padx=(0, px(14)))

    def _more_filters(self, parent, *, prices=False, tolerance=False):
        """Base, rarity, status, listing age, levels and item state stay folded, as in the website's price check.
        `prices` adds currency, order and price limits to the fold, `tolerance` the tolerance field; their
        widgets appear on the first opening."""
        px = self.px
        bar = tk.Frame(parent, bg=self.panel)
        bar.pack(fill="x")
        self.more_toggle = ttk.Button(bar, command=self._toggle_more_filters, style=self._link(self.panel),
                                      cursor="hand2", takefocus=False)
        self.more_toggle.pack(side="left")
        self._corruption_check(bar).pack(side="right", padx=(px(10), 0))
        self.more_summary = self._label(bar, color=self.colors.muted, points=9)
        self.more_summary.pack(side="left", fill="x", expand=True, padx=(px(10), 0))
        self._wrap(self.more_summary)
        self.more_bar = bar
        self.more_parent = parent
        self.more_extras = (prices, tolerance)
        self.more_box = None
        self._show_more_filters(False)

    def _fill_more_filters(self, box):
        px = self.px
        prices, tolerance = self.more_extras
        if tolerance or (prices and len(self.base_values) > 1):
            top = tk.Frame(box, bg=self.panel)
            top.pack(fill="x", pady=(px(10), 0))
            if tolerance:
                cell = tk.Frame(top, bg=self.panel)
                cell.pack(side="left", padx=(0, px(10)))
                self._field(self.text("Toleranz ± %", "Tolerance ± %"), self._entry(cell, self.tolerance, width=6))
            if len(self.base_values) > 1:
                cell = tk.Frame(top, bg=self.panel)
                cell.pack(side="left", fill="x", expand=True)
                self._base_combo(cell)
        elif len(self.base_values) > 1:
            cell = tk.Frame(box, bg=self.panel)
            cell.pack(fill="x", pady=(px(10), 0))
            self._base_combo(cell)
        self._scope(box)
        # Levels, sockets and quality side by side; a narrow window wraps them into two rows.
        ranges = self.range_row = FlowRow(box, bg=self.panel, gap=px(10), distribute=True, max_columns=4,
                                          balance=True)
        ranges.pack(fill="x", pady=(0, px(8)))
        self._draw_ranges(ranges, self.LEVELS, self.level_filters)
        self._draw_ranges(ranges, self.TRAITS, self.trait_filters)
        self._item_states(box)
        if prices:
            self._price_controls(box)

    def _base_combo(self, cell):
        self.base_field = self._combo(cell, tuple(label for _, label in self.base_values), variable=self.base_choice,
                                      width=19)
        self._field(self.text("Basis", "Base"), self.base_field)

    def _show_more_filters(self, shown):
        self.more_shown = shown
        caption = self.text(*self.MORE_CAPTION)
        self.more_toggle.configure(text=f"{caption}  {'▾' if shown else '▸'}")
        if shown:
            if self.more_box is None:
                self.more_box = tk.Frame(self.more_parent, bg=self.panel)
                self._fill_more_filters(self.more_box)
            self.more_box.pack(fill="x", after=self.more_bar)
        elif self.more_box is not None:
            self.more_box.pack_forget()
        self._summarize_more_filters()

    def _toggle_more_filters(self):
        self._show_more_filters(not self.more_shown)

    def _more_filter_parts(self):
        """The filters besides the modifiers that still narrow the search."""
        parts = []
        if self._base_value():
            parts.append(self.base_choice.get())
        if not self.listing.unique and self.rarity.get() != self.initial_rarity:
            parts.append(self.rarity.get())
        if self._choice_key(self.STATUSES, self.availability) != self.STATUSES[0][0]:
            parts.append(self.availability.get())
        if self._choice_key(self.LISTED, self.listed):
            parts.append(self.listed.get())
        for choices, ranges in ((self.LEVELS, self.level_filters), (self.TRAITS, self.trait_filters)):
            for key, german, english in choices:
                checked, lower, upper = ranges[key]
                if checked.get():
                    bounds = f"{lower.get().strip() or '…'}–{upper.get().strip() or '…'}"
                    parts.append(f"{self.text(german, english)} {bounds}")
        parts.extend(self.text(german, english) for key, german, english in self.STATES
                     if key in self.state_filters and self.state_filters[key].get())
        return parts

    def _summarize_more_filters(self):
        """While folded, the bar names the filters that still narrow the search."""
        summary = getattr(self, "more_summary", None)
        if summary is None:
            return
        summary.configure(text="" if self.more_shown else " · ".join(self._more_filter_parts()))

    def _scope(self, parent):
        px = self.px
        scope = tk.Frame(parent, bg=self.panel)
        scope.pack(fill="x", pady=(px(10), px(10)))
        for column, label in enumerate((self.text("Seltenheit", "Rarity"), "Status",
                                        self.text("Gelistet", "Listed"))):
            scope.columnconfigure(column, weight=1, uniform="scope")
            cell = tk.Frame(scope, bg=self.panel)
            cell.grid(row=0, column=column, sticky="new", padx=(0 if column == 0 else px(10), 0))
            if column == 0:
                if self.listing.unique:
                    fixed = self.rarity.get()
                    widget = self.rarity_field = self._combo(cell, (fixed,), variable=self.rarity, width=12)
                    widget.configure(state="disabled")
                else:
                    widget = self.rarity_field = self._combo(cell, tuple(map(self._choice_label, self.RARITIES)),
                                                             variable=self.rarity, width=12)
            elif column == 1:
                widget = self._combo(cell, tuple(map(self._choice_label, self.STATUSES)),
                                     variable=self.availability, width=16)
            else:
                widget = self._combo(cell, tuple(map(self._choice_label, self.LISTED)), variable=self.listed,
                                     width=16)
            self._field(label, widget)

    LEVELS = (("item_level", "Gegenstandsstufe", "Item level"),
              ("required_level", "Benötigte Stufe", "Required level"))

    def _range_vars(self, choices, detected, *, lower):
        """A checked state with Min and Max per choice, prefilled from the item: `lower` keys as minimum, others as
        maximum; each range filters the search once it is turned on or edited. {key: (checked, minimum, maximum)}."""
        filters = {}
        self.detected_ranges.update(detected)
        for key, _, _ in choices:
            value = detected[key]
            checked = tk.BooleanVar(self.window, value=False)
            minimum = tk.StringVar(self.window, value=str(value) if value and key in lower else "")
            maximum = tk.StringVar(self.window, value=str(value) if value and key not in lower else "")
            for variable in (minimum, maximum):
                variable.trace_add("write", lambda *_, checked=checked: self._level_edited(checked))
            filters[key] = (checked, minimum, maximum)
        return filters

    def _draw_ranges(self, parent, choices, filters):
        """A checkbox with Min and Max per choice; the caption names the item's own value in brackets."""
        px = self.px
        for key, german, english in choices:
            tile = tk.Frame(parent, bg=self.panel)
            value = self.detected_ranges.get(key)
            shown = self.text(f"{value} %", f"{value}%") if key == "quality" and value else value
            caption = self.text(german, english) + (f" ({shown})" if value else "")
            checked, minimum, maximum = filters[key]
            ttk.Checkbutton(tile, text=caption, variable=checked, command=self._query_changed,
                            style=self._check(self.panel, points=9), cursor="hand2",
                            takefocus=False).pack(fill="x", pady=(0, px(3)))
            fields = tk.Frame(tile, bg=self.panel)
            fields.pack(fill="x")
            for label, variable in (("Min", minimum), ("Max", maximum)):
                cell = tk.Frame(fields, bg=self.panel)
                cell.pack(side="left", padx=(0, px(6)))
                self._field(label, self._entry(cell, variable, width=6))

    def _level_edited(self, checked):
        checked.set(True)
        self._query_changed()

    def _level_ranges(self):
        ranges = {key: (lower.get().strip(), upper.get().strip())
                  for key, (checked, lower, upper) in self.level_filters.items() if checked.get()}
        try:
            for levels in ranges.values():
                market_level_bounds(levels)
        except ValueError:
            raise ValueError(self.text("Stufen sind ganze Zahlen von 1 bis 100, Min nicht über Max.",
                                       "Levels are whole numbers from 1 to 100, with min not above max.")) from None
        traits = {key: (lower.get().strip(), upper.get().strip())
                  for key, (checked, lower, upper) in self.trait_filters.items() if checked.get()}
        try:
            market_level_bounds(traits.get("sockets"), 0, 6)
            market_level_bounds(traits.get("quality"), 0, 100)
        except ValueError:
            raise ValueError(self.text("Sockel sind ganze Zahlen von 0 bis 6, Qualität von 0 bis 100, Min nicht über Max.",
                                       "Sockets are whole numbers from 0 to 6, quality from 0 to 100, with min not "
                                       "above max.")) from None
        return {**ranges, **traits}

    def _league_choices(self):
        saved = (self.listing.league, self.previous_league, self.league.get())
        names = [name for value in saved if (name := trade_league_name(value))]
        return tuple(dict.fromkeys((*self.available, *names)))

    def _retire_previous_league(self):
        """The saved league gives way to the new season's league once GGG's live list is in: when the saved
        league has ended, or a new league leads the list since it was saved. Hardcore stays Hardcore."""
        previous, available = self.previous_league, self.available
        if not previous or not available or not trade_leagues.live:
            return None
        if previous in available and self.previous_season in ("", available[0]):
            return None
        self.previous_league = None
        hardcore = tuple(name for name in available if name.casefold().startswith(("hc ", "hardcore")))
        return hardcore[0] if hardcore and previous.casefold().startswith(("hc ", "hardcore")) else available[0]

    def _update_league_choices(self):
        self.available, pending = trade_leagues.snapshot()
        self.league_job = self.window.after(150, self._update_league_choices) if pending else None
        if pending:
            return
        season_league = self._retire_previous_league()
        item_league = self.listing.league if self.listing else None
        if not self.previous_league and not item_league and not self.league_touched and self.available:
            self.league.set(season_league or self.available[0])
            if self.listing:
                self._invalidate_results()


    def _build_controls(self):
        """The search state of every modifier of the item, in the order the rows list them."""
        rows = self.item_rows = market_default_filters(self.listing)
        self.affix_details = market_affix_details(self.listing)
        self.key_rows = market_key_rows(self.listing)
        # {rune line: (rune, whether it is the rune's first line)}; the first line names the rune.
        self.rune_lines = {line: (rune, index == 0) for rune in market_runes(self.listing)
                           for index, line in enumerate(rune.lines)}
        for row in rows:
            self._new_controls(row, side=self._section_of(row))
        # Computed from the item; created last, so the modifier rows keep their order. As in Exiled Exchange 2,
        # total elemental resistance, total life and total DPS start checked and stand in for their lines.
        preset = market_preselected_totals(self.listing)
        for row in market_map_filters(self.listing):
            self._new_controls(replace(row, selected=row.id in preset), side="map", tier="")
        for row in market_weapon_filters(self.listing):
            covers = market_dps_covers(self.listing) if row.id == "dps" else ()
            controls = self._new_controls(replace(row, selected=row.id in preset), side="weapon", tier="",
                                          covers=covers)
            if controls.checked.get():
                self._stand_in(controls)
        for total in market_pseudo_totals(self.listing):
            controls = self._new_controls(replace(total.row, selected=total.row.id in preset), side="pseudo",
                                          tier="pseudo", total=total)
            if controls.checked.get():
                self._stand_in(controls)
        # Opened from a smaller view: the modifiers stay as they were chosen there.
        for controls in self.filter_rows:
            if controls.modifier.id in self.selection:
                controls.checked.set(self.selection[controls.modifier.id])

    def selected_modifiers(self):
        return {controls.modifier.id: controls.checked.get() for controls in self.filter_rows}

    def _filters(self, parent, *, compact=False):
        """The modifier rows by section. `compact` leaves out the heading and the section captions: the tier
        column names each row's kind, and a view offers the free affixes in a fold of its own."""
        px = self.px
        self.section_headings = not compact
        if not compact:
            self._rule(parent, pady=(px(10), px(10)))
            heading = tk.Frame(parent, bg=self.panel)
            heading.pack(fill="x")
            self._label(heading, self.text("Modifikatoren", "Modifiers"), bold=True).pack(side="left")
            if not self.listing.unique:
                Switch(heading, self.looks, self.text("Leere Affixe einblenden", "Show empty affixes"),
                       self.show_empty, self._toggle_empty).pack(side="right")
        self.mod_box = tk.Frame(parent, bg=self.panel)
        self.mod_box.pack(fill="x", pady=(0 if compact else px(3), 0))
        self.affix_sections = {}
        for key, german, english in self.SECTIONS:
            section = tk.Frame(self.mod_box, bg=self.panel)
            # Each group opens with a labelled divider; the implicit only below DPS or totals (_arrange_sections).
            section.heading = tk.Frame(section, bg=self.panel)
            self._rule(section.heading, pady=(px(7), px(5)))
            self._label(section.heading, self.text(german, english).upper(), bold=True, points=8,
                        color=self.colors.muted).pack(anchor="w", pady=(0, px(2)))
            if key != "implicit" and not compact:
                section.heading.pack(fill="x")
            section.rows = tk.Frame(section, bg=self.panel)
            section.rows.pack(fill="x")
            section.empty = tk.Frame(section, bg=self.panel)
            section.empty.pack(fill="x")
            self.affix_sections[key] = section
        computed = ("map", "weapon", "pseudo")
        for controls in self.filter_rows:
            if controls.side not in computed:
                self._draw_row(controls, self.affix_sections[controls.side].rows)
        self.veiled_pools = {}
        for side in dict.fromkeys(veiled_sides(self.listing)):
            self._veiled_row(self.affix_sections[side.capitalize()].rows, side)
        for controls in self.filter_rows:
            if controls.side in computed:
                self._draw_row(controls, self.affix_sections[controls.side].rows)
        self._render_empty_slots()
        self._refresh_filters()
        rows = self.item_rows
        # The placeholder of a hidden desecrated modifier has its own row above.
        count = market_trade_unmatched(self.listing) - len(veiled_sides(self.listing))
        if count:
            unknown = tk.Frame(parent, bg=self.panel)
            unknown.pack(fill="x", pady=(px(8), 0))
            content = tk.Frame(unknown, bg=self.panel)
            toggle = self._button(unknown, self.text(f"Ohne eindeutigen Handelsfilter ({count})",
                                                     f"No verified trade filter ({count})"),
                                  lambda: content.pack_forget() if content.winfo_manager() else content.pack(fill="x"))
            toggle.configure(image=self._caret(), compound="right")
            toggle.pack(anchor="w")
            matched = Counter(line for row in rows for line in market_row_lines(row))
            for _, line in self.listing.market_modifiers or ():
                if matched[line]:
                    matched[line] -= 1
                elif not veiled_side(line):
                    label = self._label(content, _display_line(line, self.language), points=9)
                    label.pack(fill="x")
                    self._wrap(label)

    def _section_of(self, row):
        return self.affix_details.get(row.id, ("other", ""))[0]

    def _tier_text(self, tier):
        muted = self.colors.muted
        if type(tier) is int:
            return f"T{tier}", self.theme.text
        if tier in self.TIERS:
            color = self.CORRUPTED if tier == "corrupted" else self.theme.accent if tier == "sanctified" else muted
            return self.text(*self.TIERS[tier]), color
        return ("–" if tier is None else ""), muted

    def _row_start(self, tile, checked, tier, art=None, *, fractured=False):
        """Checkbox and tier column, shared by modifier rows and free slots so their texts line up.

        A rune row shows the rune's art in the tier column, a fractured modifier its tier in the fractured colour."""
        px = self.px
        tile.columnconfigure(1, minsize=px(42))
        tile.columnconfigure(2, weight=1)
        toggle = ttk.Checkbutton(tile, variable=checked, command=self._query_changed,
                                 style=self._check(self.panel, gap=False), cursor="hand2" if checked else "",
                                 state="normal" if checked else "disabled", takefocus=False)
        toggle.grid(row=0, column=0, sticky="w", pady=px(3))
        text, color = self._tier_text(tier)
        column = tk.Label(tile, text=text, anchor="w", bg=self.panel, fg=self.FRACTURED if fractured else color, bd=0, padx=0, pady=0,
                          font=(self.family, 9, "bold"))
        if art:
            column.configure(image=art, text="")
            column.image = art
        column.grid(row=0, column=1, sticky="w", padx=(px(5), px(4)))
        return toggle

    def _arrange_sections(self):
        above = False
        for key, _, _ in self.SECTIONS:
            section = self.affix_sections[key]
            section.pack_forget()
            if section.rows.winfo_children() or section.empty.winfo_children():
                if key == "implicit" and self.section_headings:
                    # Right below the heading the implicit needs no caption; below DPS or totals it does.
                    if above:
                        section.heading.pack(fill="x", before=section.rows)
                    else:
                        section.heading.pack_forget()
                section.pack(fill="x")
                above = True

    def _toggle_empty(self):
        self._render_empty_slots()

    def _free_slots(self):
        """Free prefix and suffix slots up to the chosen rarity: {side: count}, only sides with affix choices."""
        rarity = self._rarity_key()
        limit = AFFIX_LIMITS.get(rarity, 3) if rarity else 0
        free = {}
        for side in ("Prefix", "Suffix"):
            # Advanced text names each affix: a hybrid of two lines takes one slot, rarity as prefix and suffix two.
            own = market_affix_slots(self.listing, side)
            if own is None:
                own = (sum(controls.side == side and not controls.added for controls in self.filter_rows)
                       + market_summed_slots(self.listing).count(side)
                       + veiled_sides(self.listing).count(side.casefold()))
            used = own + sum(controls.side == side and controls.added for controls in self.filter_rows)
            if market_affix_choices(self.listing, side, self.language):
                free[side] = max(0, limit - used)
        return free

    def _render_empty_slots(self):
        """Free prefix and suffix slots up to the chosen rarity, each ready for a modifier from the affix database."""
        if not self.affix_sections:
            return
        free = self._free_slots() if self.show_empty.get() else {}
        for side in ("Prefix", "Suffix"):
            box = self.affix_sections[side].empty
            for child in box.winfo_children():
                child.destroy()
            if free.get(side):
                choices = market_affix_choices(self.listing, side, self.language)
                for _ in range(free[side]):
                    self._empty_slot(box, side, choices)
        self._arrange_sections()
        self._slots_changed()

    def _slots_changed(self):
        """A view names the free affixes in its fold."""

    def _empty_slot(self, parent, side, choices):
        px, theme = self.px, self.theme
        muted = self.colors.muted
        holder = tk.Frame(parent, bg=self.panel)
        holder.pack(fill="x")
        tile = tk.Frame(holder, bg=self.panel)
        tile.pack(fill="x", pady=px(1))
        self._row_start(tile, None, "")
        caption = self.text("Freies Präfix", "Open prefix") if side == "Prefix" else self.text("Freies Suffix", "Open suffix")
        self._label(tile, caption, color=muted).grid(row=0, column=2, sticky="w")
        labels = tuple(row.text for row in choices)
        hint = self.text("+ Mod hinzufügen …", "+ Add modifier …")
        field = holder.field = self._combo(tile, labels, width=38, readonly=False)
        field.set(hint)
        field.configure(foreground=muted)
        field.grid(row=0, column=3, columnspan=3, sticky="e")
        # Suggestions while typing; the arrow still lists every modifier of this side.
        hints = holder.hints = tk.Frame(tile, bg=self.field, highlightthickness=1,
                                        highlightbackground=self.looks.edge_soft(self.field))
        shown = SimpleNamespace(rows=(), index=0)

        def matching(text):
            words = text.casefold().split()
            rows = [row for row in choices if words and all(word in row.text.casefold() for word in words)]
            # Whole words first, then the shortest text: "leben" lists "+# zu maximalem Leben" before longer lines.
            return sorted(rows, key=lambda row: (sum(f" {word}" not in f" {row.text.casefold()}" for word in words),
                                                 len(row.text)))

        def mark(position):
            shown.index = position
            for index, label in enumerate(hints.winfo_children()):
                label.configure(bg=self.active if index == position else self.field)

        def show(rows):
            if not hints.winfo_exists():
                return
            for child in hints.winfo_children():
                child.destroy()
            shown.rows, shown.index = tuple(rows[:8]), 0
            if not shown.rows:
                hints.grid_remove()
                return
            for position, row in enumerate(shown.rows):
                label = tk.Label(hints, text=row.text, anchor="w", bg=self.field, fg=theme.text, bd=0,
                                 padx=px(7), pady=px(3), font=(self.family, 10), cursor="hand2")
                label.pack(fill="x")
                label.bind("<Button-1>", lambda _, row=row: choose(row))
                label.bind("<Enter>", lambda _, position=position: mark(position))
            mark(0)
            hints.grid(row=1, column=3, columnspan=3, sticky="ew", pady=(px(2), 0))

        def choose(row):
            self.window.after_idle(lambda: self._add_affix(side, row))

        def focus_in(_):
            if field.get() == hint:
                field.set("")
                field.configure(foreground=theme.text)

        def focus_out(_):
            show(())
            if field.winfo_exists() and not field.get().strip():
                field.set(hint)
                field.configure(foreground=muted)

        def typed(event):
            if event.keysym not in ("Up", "Down", "Return", "KP_Enter", "Escape", "Tab"):
                show(matching(field.get()))

        def move(step):
            if not shown.rows:
                return None  # The combobox opens its full list instead.
            mark((shown.index + step) % len(shown.rows))
            return "break"

        def pick(_=None):
            text = field.get().strip()
            row = shown.rows[shown.index] if shown.rows else next(
                (row for row in choices if row.text == text), None) or next(iter(matching(text)), None)
            if row:
                choose(row)
            return "break"

        def close(_):
            if shown.rows:
                show(())
                return "break"
            return None

        field.bind("<FocusIn>", focus_in, add="+")
        field.bind("<FocusOut>", focus_out, add="+")
        field.bind("<KeyRelease>", typed, add="+")
        field.bind("<Down>", lambda _: move(1))
        field.bind("<Up>", lambda _: move(-1))
        field.bind("<Escape>", close)
        field.bind("<<ComboboxSelected>>", pick, add="+")
        field.bind("<Return>", pick, add="+")
        field.bind("<KP_Enter>", pick, add="+")

    def _veiled_row(self, parent, side):
        """A hidden desecrated modifier: the pool the Well of Souls draws its three offers from, likeliest first.

        The game shows the offers only in its own window, so they cannot be copied; the list can be narrowed by
        typing a word of an offer, and + takes a modifier over as a trade filter.
        """
        px, muted = self.px, self.colors.muted
        outlook = reveal_outlook(self.listing, side, self.language)
        holder = tk.Frame(parent, bg=self.panel)
        holder.pack(fill="x")
        tile = tk.Frame(holder, bg=self.panel)
        tile.pack(fill="x", pady=px(1))
        self._row_start(tile, None, "")
        caption = (self.text("Entweihtes Präfix", "Desecrated prefix") if side == "prefix"
                   else self.text("Entweihtes Suffix", "Desecrated suffix"))
        self._label(tile, caption).grid(row=0, column=2, sticky="w")
        pool = tk.Frame(holder, bg=self.panel)
        self.veiled_pools[side] = state = SimpleNamespace(outlook=outlook, pool=pool, rows=[],
                                                          query=tk.StringVar(self.window))
        if not outlook:
            self._label(tile, self.text("Pool unbekannt", "Pool unknown"), color=muted,
                        points=9).grid(row=0, column=3, sticky="e")
            return

        def toggle():
            if pool.winfo_manager():
                pool.pack_forget()
            else:
                pool.pack(fill="x", pady=(px(2), px(6)))

        state.toggle = self._button(tile, self.text(f"Brunnen der Seelen ({len(outlook)})",
                                                    f"Well of Souls ({len(outlook)})"), toggle)
        state.toggle.configure(image=self._caret(), compound="right", padding=(px(8), px(2)))
        state.toggle.grid(row=0, column=3, sticky="e", padx=(px(6), 0))
        pool.pack(fill="x", pady=(px(2), px(6)))
        hint = self._label(pool, self.text(
            "Der Brunnen bietet 3 dieser Mods an. % ist die Chance, unter den 3 Angeboten zu sein "
            "(normaler Knochen, ohne Omen). „Begehrt“ heißt: Käufer dieser Itemklasse suchen danach. "
            "+ übernimmt den Mod als Handelsfilter.",
            "The well offers 3 of these modifiers. % is the chance to be among the 3 offers "
            "(ordinary bone, no omen). “Sought after”: buyers of this item class look for it. "
            "+ adds the modifier as a trade filter."), color=muted, points=9)
        hint.pack(fill="x")
        self._wrap(hint)
        search = tk.Frame(pool, bg=self.panel)
        search.pack(fill="x", pady=(px(4), px(2)))
        self._label(search, self.text("Angebot suchen", "Find an offer"), color=muted,
                    points=9).pack(side="left", padx=(0, px(6)))
        state.field = self._entry(search, state.query, width=28)
        state.field.pack(side="left", fill="x", expand=True)
        rows = tk.Frame(pool, bg=self.panel)
        rows.pack(fill="x")
        for entry in outlook:
            line = tk.Frame(rows, bg=self.panel)
            line.columnconfigure(1, weight=1)
            chance = entry["chance"]
            share = "?" if chance is None else "<1" if chance < .005 else f"{chance * 100:.0f}"
            unit = "" if chance is None else " %" if self.language != "en" else "%"
            tk.Label(line, text=share + unit, anchor="w", bg=self.panel, fg=self.theme.text, bd=0, padx=0, pady=0,
                     width=5, font=(self.family, 9, "bold")).grid(row=0, column=0, rowspan=2, sticky="nw")
            title = self._label(line, entry["label"], color=self.theme.accent if entry.get("desirable") else None)
            title.grid(row=0, column=1, sticky="ew", padx=(px(4), 0))
            self._wrap(title)
            details = " · ".join(f"T{tier['t']} {tier_values(tier['lines'])}".rstrip() for tier in entry["tiers"])
            if entry.get("desirable"):
                details = self.text("Begehrt", "Sought after") + " · " + details
            if entry["desecrated"]:
                details = self.text("Entweiht", "Desecrated") + " · " + details
            if chance is None:
                details += " · " + self.text("Gewicht unbekannt", "weight unknown")
            note = self._label(line, details, color=muted, points=9)
            note.grid(row=1, column=1, sticky="ew", padx=(px(4), 0))
            self._wrap(note)
            if entry["trade"]:
                add = self._button(line, "+", lambda row=entry["trade"]: self._add_affix(side.capitalize(), row))
                add.configure(width=0, padding=(px(8), px(2)))
                add.grid(row=0, column=2, rowspan=2, sticky="ne", padx=(px(6), 0))
                line.add = add
            line.pack(fill="x", pady=(px(3), 0))
            state.rows.append((line, entry))

        def narrow(*_):
            words = state.query.get().casefold().split()
            for line, _ in state.rows:
                line.pack_forget()
            for line, entry in state.rows:
                found = entry["search"] + (" begehrt sought after desirable" if entry.get("desirable") else "")
                if all(word in found for word in words):
                    line.pack(fill="x", pady=(px(3), 0))

        state.query.trace_add("write", narrow)

    def _add_affix(self, side, row):
        known = next((controls for controls in self.filter_rows if controls.modifier.id == row.id), None)
        if known:
            known.checked.set(True)
        else:
            controls = self._new_controls(row, side=side, added=True)
            if self.affix_sections:
                self._draw_row(controls, self.affix_sections[side].rows)
        self._render_empty_slots()
        self._query_changed()

    def _remove_affix(self, controls):
        if self.open_bounds and self.open_bounds is controls.bounds:
            self.open_bounds = None
        self.filter_rows.remove(controls)
        if controls.holder is not None:
            controls.holder.destroy()
        for chip in controls.chips:
            if chip.winfo_exists():
                chip.destroy()
        self._render_empty_slots()
        self._query_changed()

    def _new_controls(self, row, *, side="", added=False, tier=None, total=None, covers=()):
        """The search state of a modifier: checked, its bounds from the tolerance, a lockable roll. `total` is a
        pseudo total, which names its lines and stands in for them; `covers` names the lines another computed
        filter (total DPS) stands in for."""
        checked = tk.BooleanVar(self.window, value=row.selected)
        lo, hi, override = (tk.StringVar(self.window) for _ in range(3))
        if tier is None:
            tier = "" if added else "pseudo" if row.sources else self.affix_details.get(row.id, ("other", ""))[1]
        controls = _ModifierControls(row, checked, lo, hi, override, side=side, added=added, tier=tier, total=total,
                                     covers=total.covers if total else tuple(covers))
        exact_low, exact_high = market_trade_bounds(row, 0)
        if exact_low is not None and exact_low == exact_high:
            controls.roll = exact_low
        self.filter_rows.append(controls)
        self._set_bounds(controls)
        override.trace_add("write", lambda *_: self._update_row_tolerance(controls))
        for value in (lo, hi):
            value.trace_add("write", lambda *_: self._bounds_edited(controls))
        return controls

    def _checked_changed(self, controls):
        """A row's box was clicked: a total stands in for its lines, any other row just changes the search."""
        if controls.covers:
            self._total_toggled(controls)
        else:
            self._query_changed()

    def _flip(self, controls):
        """Toggle a modifier from a chip or a table heading."""
        controls.checked.set(not controls.checked.get())
        self._checked_changed(controls)

    def _row_text(self, row):
        return (market_total_label(row, self.language) if row.group in ("pseudo", "weapon", "map")
                else _display_line(row.text, self.language))

    def _draw_row(self, controls, parent):
        """A filter row: box, tier, text, the bounds button and, for an exact roll, the lock."""
        theme, px = self.theme, self.px
        row, side, checked = controls.modifier, controls.side, controls.checked
        holder = controls.holder = tk.Frame(parent, bg=self.panel)
        holder.pack(fill="x")
        tile = tk.Frame(holder, bg=self.panel)
        tile.pack(fill="x", pady=px(1))
        rune, first = self.rune_lines.get(" ".join(row.text.split()), (None, False)) if side == "rune" else (None, False)
        art = build_icon(tile, rune.icon, self.px(22)) if rune and rune.icon else None
        toggle = self._row_start(tile, checked, controls.tier, art, fractured=row.id.startswith("fractured."))
        toggle.configure(command=lambda: self._checked_changed(controls))
        shown = self._row_text(row)
        key = row.id in self.key_rows
        cell = tk.Frame(tile, bg=self.panel) if key else tile
        caption = self._label(cell, shown)
        caption.configure(cursor="hand2")
        caption.bind("<Button-1>", lambda _: toggle.invoke())
        if key:
            # A modifier buyers pay extra for (poe2_trade_interest.KEY_MODIFIERS): a filled gold "TOP" tag right after
            # its text. A tag, not a star, so it does not read as a favourite to click.
            tag = cell.key_tag = tk.Label(cell, text="TOP", bg=mix_color(theme.accent, self.panel, .62),
                                          fg=mix_color(theme.accent, "#ffffff", .3), bd=0, padx=px(4), pady=0,
                                          font=(self.family, 7, "bold"), cursor="hand2")
            tag.bind("<Button-1>", lambda _: toggle.invoke())
            caption.pack(side="left", anchor="n")
            tag.pack(side="left", anchor="n", padx=(px(6), 0), pady=(px(2), 0))
            cell.grid(row=0, column=2, sticky="ew")

            def fit(event, room=tag.winfo_reqwidth() + px(6)):
                width = max(1, event.width - room)
                if caption.winfo_pixels(caption["wraplength"]) != width:
                    caption.configure(wraplength=width)
            cell.bind("<Configure>", fit)
        else:
            caption.grid(row=0, column=2, sticky="ew")
            self._wrap(caption)
        if rune and rune.ident and first:
            name = self.text(rune.german or rune.name, rune.name)
            note = self._label(tile, f"{rune.count}× {name}" if rune.count > 1 else name, color=self.colors.muted,
                               points=8)
            note.grid(row=1, column=2, sticky="ew")
        total = controls.total
        if total and self.section_headings:
            # What the total sums, e.g. "3 × +16% to all Elemental Resistances · +12% to Lightning Resistance".
            # A compact view names a total by its Σ alone.
            parts = " · ".join((f"{factor} × " if factor > 1 else "") + _display_line(line, self.language)
                               for _, line, factor in total.sources)
            note = self._label(tile, self.text("Summe aus: ", "Sum of: ") + parts, color=self.colors.muted, points=8)
            note.grid(row=1, column=2, sticky="ew")
            self._wrap(note)
        elif not total and row.sources and (summed := market_summed_parts(self.listing).get(row.id)):
            # Several affixes of one stat, which the game and GGG add up: "Präfix T2 12% … · Suffix T3 15% …".
            parts = " · ".join(" ".join(part for part in (self._part_side(section), self._part_tier(tier),
                                                          _display_line(line, self.language)) if part)
                               for section, tier, line in summed)
            note = self._label(tile, self.text("Summe aus: ", "Sum of: ") + parts, color=self.colors.muted, points=8)
            note.grid(row=1, column=2, sticky="ew")
            self._wrap(note)
        controls.tile = tile
        controls.bounds = None
        controls.inputs = []
        controls.details = adjust = self._button(tile, "", lambda: self._toggle_bounds(controls))
        adjust.configure(width=0, image=self._caret(), compound="right", padding=(px(8), px(2)))
        adjust.grid(row=0, column=3, sticky="e", padx=(px(6), 0))
        if controls.added:
            # Added from the affix database: no roll of this item to lock, but it can go again.
            remove = self._button(tile, "", lambda: self._remove_affix(controls))
            remove.image = hud_icon(remove, "close", px(12), self.colors.text)
            remove.configure(image=remove.image, padding=(px(6), px(4)))
            remove.grid(row=0, column=5, sticky="e", padx=(px(4), 0))
        controls.lock = None
        if controls.roll is not None and "|" not in row.id:
            controls.lock = self._button(tile, "", lambda: self._toggle_lock(controls))
            controls.lock.configure(padding=(px(9), px(4)))
            controls.lock.grid(row=0, column=4, sticky="e", padx=(px(4), 0))
        return holder

    def _bounds_panel(self, controls):
        """Min, Max and the row's own tolerance, built on the first opening: most checks never open them."""
        px, row = self.px, controls.modifier
        lo, hi, override = controls.minimum, controls.maximum, controls.tolerance
        bounds = RoundCard(controls.tile, self.looks, fill=self.colors.rail, ground=self.panel, padx=10, pady=9)
        if "|" not in row.id:
            for label, variable in (("Min", lo), ("Max", hi), ("± %", override)):
                if variable is override and not (lo.get() or hi.get()):
                    continue
                cell = tk.Frame(bounds.body, bg=self.colors.rail)
                cell.pack(side="left", anchor="s", padx=(0, px(8)))
                entry = self._entry(cell, variable, width=7)
                self._field(label, entry)
                controls.inputs.append(entry)
            reset = self._button(bounds.body, self.text("Standard", "Default"), lambda: controls.tolerance.set(""))
            reset.pack(side="left", anchor="s")
            controls.inputs.append(reset)
        only = self._button(bounds.body, self.text("Nur diesen Mod", "Only this modifier"),
                            lambda: self._only_filter(controls.checked))
        only.pack(side="left", anchor="s", padx=(px(6), 0))
        return bounds

    def _part_side(self, section):
        return {"Prefix": self.text("Präfix", "Prefix"), "Suffix": self.text("Suffix", "Suffix"),
                "implicit": self.text("Impl.", "Impl.")}.get(section, "")

    def _part_tier(self, tier):
        return f"T{tier}" if type(tier) is int else self.text(*self.TIERS[tier]) if tier in self.TIERS else ""

    def _total_toggled(self, controls):
        """Checked, a pseudo total stands in for the lines it sums; unchecked, the lines it unchecked come back
        unless another checked total still stands in for them."""
        if controls.checked.get():
            self._stand_in(controls)
        else:
            kept = {ident for other in self.filter_rows if other is not controls and other.checked.get()
                    for ident in other.covers}
            for other in controls.replaced:
                if other in self.filter_rows and other.modifier.id not in kept:
                    other.checked.set(True)
            controls.replaced = ()
        self._query_changed()

    def _stand_in(self, controls):
        """A checked total unchecks the checked lines it stands in for and remembers them."""
        controls.replaced = tuple(other for other in self.filter_rows if other is not controls
                                  and other.modifier.id in controls.covers and other.checked.get())
        for other in controls.replaced:
            other.checked.set(False)

    def _toggle_bounds(self, controls):
        if controls.bounds is None:
            controls.bounds = self._bounds_panel(controls)
            self._refresh_filters()
        bounds = controls.bounds
        if self.open_bounds and self.open_bounds.winfo_exists():
            self.open_bounds.grid_remove()
        self.open_bounds = None if bounds is self.open_bounds else bounds
        if self.open_bounds:
            # Below the caption and a rune row's name.
            self.open_bounds.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(self.px(5), self.px(4)))

    def _only_filter(self, chosen):
        for controls in self.filter_rows:
            controls.checked.set(controls.checked is chosen)
        self._query_changed()

    def _number(self, number):
        if number is None:
            return ""
        value = f"{number:g}"
        return value.replace(".", ",") if self.language != "en" else value

    def _write_bounds(self, controls, lower, upper):
        controls.updating = True
        try:
            controls.minimum.set(lower)
            controls.maximum.set(upper)
        finally:
            controls.updating = False

    def _set_bounds(self, controls):
        percent = controls.tolerance.get().strip() or self.tolerance.get()
        try:
            lower, upper = market_trade_bounds(controls.modifier, percent)
        except ValueError:
            return False
        self._write_bounds(controls, self._number(lower), self._number(upper))
        return True

    def _update_tolerance(self, *_):
        for controls in self.filter_rows:
            if controls.saved_bounds is None and not controls.manual_bounds and not controls.tolerance.get().strip():
                self._set_bounds(controls)
        self._query_changed()

    def _update_row_tolerance(self, controls):
        if controls.updating:
            return
        if self._set_bounds(controls):
            controls.manual_bounds = False
        self._query_changed()

    def _bounds_edited(self, controls):
        if not controls.updating:
            controls.manual_bounds = True
            if controls.tolerance.get():
                controls.updating = True
                try:
                    controls.tolerance.set("")
                finally:
                    controls.updating = False
            self._query_changed()

    def _toggle_lock(self, controls):
        saved = controls.saved_bounds
        if saved is not None:
            controls.saved_bounds = None
            if controls.manual_bounds or not self._set_bounds(controls):
                self._write_bounds(controls, *saved)
        else:
            controls.saved_bounds = controls.minimum.get(), controls.maximum.get()
            roll = self._number(controls.roll)
            self._write_bounds(controls, roll, roll)
        self._query_changed()

    def _bounds_text(self, controls):
        lower, upper = controls.minimum.get(), controls.maximum.get()
        return lower if lower == upper else f"{lower or '…'}–{upper or '…'}"

    def _refresh_filters(self):
        for controls in self.filter_rows:
            locked = controls.saved_bounds is not None
            checked = controls.checked.get()
            controls.chips[:] = [chip for chip in controls.chips if chip.winfo_exists()]
            for chip in controls.chips:
                self._paint_chip(chip, checked)
            if controls.details is None or not controls.details.winfo_exists():
                continue
            controls.details.configure(text=self._bounds_text(controls) or self.text("Optionen", "Options"))
            if lock := controls.lock:
                # The padlock alone says it: open to fix the roll, closed while fixed.
                symbol = "locked" if locked else "unlocked"
                if getattr(lock, "symbol", "") != symbol:
                    lock.symbol = symbol
                    lock.image = hud_icon(lock, symbol, self.px(14), self.theme.accent if locked else self.theme.text)
                lock.configure(text="", image=lock.image, compound="image",
                               style=self.looks.button("selected" if locked else "card", self.panel, size=9),
                               state="normal" if checked else "disabled")
            for entry in controls.inputs:
                entry.configure(state="normal" if checked and not locked else "disabled")
        if self.count is not None:
            selected = sum(controls.checked.get() for controls in self.filter_rows)
            count = f"{selected} / {len(self.filter_rows)}"
            self.count.configure(text=f"{count} " + self.text("Mods gewählt", "mods selected"))
        self._filters_refreshed()

    def _filters_refreshed(self):
        """A view updates what names the chosen modifiers: chips, fold summaries, table headings."""

    def _chip(self, parent, controls, text=None):
        """A modifier as a small toggle: gold when it is part of the search."""
        px = self.px
        chip = tk.Label(parent, text=text or self._row_text(controls.modifier), bd=0, padx=px(8), pady=px(2),
                        font=(self.family, 9), cursor="hand2", highlightthickness=1)
        chip.bind("<Button-1>", lambda _: self._flip(controls))
        controls.chips.append(chip)
        self._paint_chip(chip, controls.checked.get())
        return chip

    def _paint_chip(self, chip, checked):
        if not chip.winfo_exists():
            return
        colors = self.colors
        ground = ground_of(chip.master)
        if checked:
            chip.configure(bg=mix_color(colors.accent, ground, .78), fg=colors.text,
                           highlightbackground=colors.accent, highlightcolor=colors.accent)
        else:
            chip.configure(bg=colors.field, fg=colors.muted, highlightbackground=self.looks.edge_soft(colors.field),
                           highlightcolor=self.looks.edge_soft(colors.field))

    def _offer_panel(self, parent, *, title=None, prices=True):
        """The listings with their status line and "show more". `prices` puts currency, order and price limits
        above them; a view without them offers these in its filter fold."""
        px = self.px
        if title is None:
            title = self.text("Passende Angebote", "Matching listings")
        if title:
            self.offer_title = self._label(parent, title, bold=True)
            self.offer_title.pack(anchor="w")
        if prices:
            self._price_controls(parent)
        status_area = self.status_area = tk.Frame(parent, bg=self.panel)
        status_area.pack(fill="x", pady=(px(10) if title or prices else 0, 0))
        self.results = tk.Frame(status_area, bg=self.panel)
        self.results.pack(fill="x")
        self.message = self._label(status_area, self._initial_message(), color=self.colors.muted)
        self.message.pack(fill="x")
        self._wrap(self.message)
        self.more = self._button(status_area, self.text("Weitere Angebote anzeigen", "Show more listings"),
                                 lambda: self._search_offers(self.next_cursor))

    def _price_controls(self, parent):
        """Currency segments and order in one line; a chosen currency adds Min and Max price below."""
        px = self.px
        box = self.price_box = tk.Frame(parent, bg=self.panel)
        box.pack(fill="x")
        controls = tk.Frame(box, bg=self.panel)
        controls.pack(fill="x", pady=(px(9), 0))
        units = tk.Frame(controls, bg=self.panel)
        units.pack(side="left", fill="y")
        self.unit_buttons = {}
        kinds = (("", "", ""), *self.CURRENCIES)
        for position, (ident, unit, german) in enumerate(kinds):
            art = build_icon(units, market_unit_art(unit), px(22)) if ident else None
            title = self.text(german, unit) if ident else self.text("Alle", "All")
            segment = "start" if position == 0 else "end" if position == len(kinds) - 1 else "middle"
            button = ttk.Button(units, text=title, image=art or "", compound="image" if art else "text",
                                command=lambda ident=ident: self._pick_currency(ident), cursor="hand2",
                                takefocus=False, style=self._unit_style(ident == self.currency, segment),
                                padding=(px(9), px(3)) if art else (px(12), px(3)))
            button.image, button.segment = art, segment
            button.pack(side="left", fill="y")
            self.unit_buttons[ident] = button
        self._combo(controls, (self.text("Günstigste zuerst", "Cheapest first"),
                               self.text("Teuerste zuerst", "Most expensive first")),
                    variable=self.price_order, width=17).pack(side="right")

        self.limits = tk.Frame(box, bg=self.panel)
        for label, variable in ((self.text("Min. Preis", "Min. price"), self.price_minimum),
                                (self.text("Max. Preis", "Max. price"), self.price_maximum)):
            cell = tk.Frame(self.limits, bg=self.panel)
            cell.pack(side="left", padx=(0, px(10)))
            self._field(label, self._entry(cell, variable))
        if self.currency:
            self.limits.pack(fill="x", pady=(px(8), 0))

    def _unit_style(self, chosen, segment):
        return self.looks.button("selected" if chosen else "card", self.panel, size=9, segment=segment)

    def _initial_message(self):
        return self.text("Starte die Suche, um Angebote zu laden.", "Start a search to load listings.")

    def _pick_currency(self, ident):
        if ident == self.currency:
            return
        self.currency = ident
        for key, button in self.unit_buttons.items():
            button.configure(style=self._unit_style(key == ident, button.segment))
        if self.limits is not None:
            if ident:
                self.limits.pack(fill="x", pady=(self.px(8), 0))
            else:
                self.limits.pack_forget()
        self.price_minimum.set("")
        self.price_maximum.set("")
        self._query_changed()

    def _footer_bar(self):
        px = self.px
        self.actions.pack(side="bottom", fill="x", before=self.viewport)
        tk.Frame(self.actions, bg=self.looks.edge_soft(self.colors.bar), height=max(1, px(1))).pack(fill="x")
        footer = tk.Frame(self.actions, bg=self.colors.bar, padx=px(16), pady=px(9))
        footer.pack(fill="x")
        return footer

    def _footer(self, *, search=None, trade=None, crafter=None, count=True):
        """Search, Trade and crafter on the right, the number of chosen modifiers on the left. A view passes
        shorter captions; crafter=False leaves the crafter out."""
        px = self.px
        footer = self._footer_bar()
        padding = (px(14), px(5))
        self.search_button = ttk.Button(footer, text=search or self.text("Angebote suchen", "Search listings"),
                                        command=self._search_offers, style="Primary.Trade.TButton", cursor="hand2",
                                        padding=padding)
        self.search_button.pack(side="right")
        if self.request_job is not None:
            self.search_button.configure(state="disabled")
        ttk.Button(footer, text=trade or self.text("PoE2 Trade öffnen ↗", "Open PoE2 Trade ↗"), command=self._open_trade,
                   style="Outline.Trade.TButton", cursor="hand2", padding=padding).pack(side="right", padx=(0, px(8)))
        self.crafter_button = None
        if crafter is not False and self.gear and crafter_url(self.gear, self.language):
            self.crafter_button = ttk.Button(footer, text=crafter or self.text("Im Crafter öffnen ↗", "Open in crafter ↗"),
                                             command=self._open_crafter, style="Outline.Trade.TButton", cursor="hand2",
                                             padding=padding)
            self.crafter_button.pack(side="right", padx=(0, px(8)))
        if count:
            self.count = self._label(footer, color=self.colors.muted)
            self.count.pack(side="left")
        return footer

    def _query_changed(self, *_):
        self._refresh_filters()
        self._summarize_more_filters()
        self._invalidate_results()

    def _invalidate_results(self):
        self.generation += 1
        self.next_cursor = None
        self.seen_offers.clear()
        self.offers.clear()
        self._close_preview()
        for child in self.results.winfo_children():
            child.destroy()
        self.more.pack_forget()
        self._status(self._initial_message())
        self._offers_changed()

    def _offers_changed(self):
        """A view updates what it derives from the listings: price, verdict, counts."""

    def _criteria(self):
        league = trade_league_name(self.league.get())
        if not league:
            self._edit_league()
            raise ValueError(self.text("Gib den Namen deiner Liga ein.", "Enter the name of your league."))
        enabled = [controls for controls in self.filter_rows if controls.checked.get()]
        if any(controls.saved_bounds is None and not controls.manual_bounds and controls.tolerance.get().strip()
               and not self._valid_tolerance(controls.tolerance.get()) for controls in enabled):
            raise ValueError(self.text("Die Toleranz muss zwischen 0 und 100 liegen.", "Tolerance must be between 0 and 100."))
        selected = {controls.modifier.id for controls in enabled}
        bounds = {controls.modifier.id: (controls.minimum.get(), controls.maximum.get()) for controls in enabled}
        base = self._base_value()
        levels = self._level_ranges()
        corruption, uncorrupted = market_corruption_scope(self.listing, self.both_corruptions.get())
        try:
            query = market_search_payload(self.listing, selected, self.tolerance.get(), base=base,
                                          status=self._choice_key(self.STATUSES, self.availability), bounds=bounds,
                                          rarity=self._rarity_key(), listed=self._choice_key(self.LISTED, self.listed),
                                          extra=tuple(controls.modifier for controls in enabled if controls.added),
                                          states=(*corruption, *(key for key, checked in self.state_filters.items()
                                                                 if checked.get())),
                                          uncorrupted=uncorrupted,
                                          currency=self.currency, minimum=self.price_minimum.get(),
                                          maximum=self.price_maximum.get(),
                                          sort="asc" if self.price_order.get() == self.text("Günstigste zuerst",
                                              "Cheapest first") else "desc",
                                          item_level=levels.get("item_level"),
                                          required_level=levels.get("required_level"),
                                          sockets=levels.get("sockets"), quality=levels.get("quality"))
        except ValueError:
            raise ValueError(self.text("Prüfe Toleranz, Suchfilter und Preisgrenzen.",
                                       "Check tolerance, filters and price limits.")) from None
        return league, query

    @staticmethod
    def _valid_tolerance(value):
        try:
            return 0 <= float(value.replace(",", ".")) <= 100
        except ValueError:
            return False

    def _status(self, message):
        self.message.configure(text=message)
        if message:
            if not self.message.winfo_manager():
                self.message.pack(fill="x", after=self.results)
        else:
            self.message.pack_forget()

    def _open_trade(self):
        try:
            league, query = self._criteria()
            uri = market_trade_url(league, query)
        except ValueError as error:
            self._status(str(error))
            return
        if not self._open_browser(uri):
            return
        season = self.available[0] if trade_leagues.live and self.available else self.previous_season
        if hasattr(self.app, "save_preferences") and (self.previous_league, self.previous_season) != (league, season):
            try:
                self.app.save_preferences(item_trade_league=league, **({"item_trade_season": season} if season else {}))
            except OSError:
                self._status(self.text("Die Liga konnte nicht gespeichert werden.", "Could not save the league."))
            else:
                self.previous_league, self.previous_season = league, season

    def _open_crafter(self):
        """The item in the crafting workbench on buildschmiede.de, as pasted there."""
        if uri := crafter_url(self.gear or {}, self.language):
            self._open_browser(uri)

    def _open_browser(self, uri):
        try:
            opened = webbrowser.open(uri)
        except webbrowser.Error:
            opened = False
        if not opened:
            self._status(self.text("Der Browser konnte nicht geöffnet werden.", "Could not open the browser."))
        return opened


    def _search_offers(self, cursor=None):
        if self.request_job is not None:
            return
        if not getattr(self.app, "website_enabled", True):
            self._status(self.text("Website-Inhalte sind in den Optionen ausgeschaltet.",
                                   "Website content is turned off in settings."))
            return
        try:
            league, query = self._criteria()
        except ValueError as error:
            self._status(str(error))
            return
        if cursor is None:
            self._invalidate_results()
        generation = self.generation
        outcome = SimpleQueue()
        rates = None if cursor else self._exchange_rates(league)
        if cursor is None:
            self.offer_rates = rates
        # Without rates GGG orders mixed currencies by its own, which ranked Chaos below Exalted at 1.0 launch.
        unranked = (cursor is None and rates is None and not self.currency
                    and getattr(self.app, "market", None) is not None)
        self.more.configure(state="disabled")
        self.search_button.configure(state="disabled")
        self._status(self.text("Angebote werden gesucht …", "Searching listings …"))

        def load():
            # GGG's Trade API, asked from this computer; the website gives only the exchange rates.
            try:
                outcome.put((fetch_trade_offers(league, query, cursor=cursor, rates=rates), None))
            except TradeOfferError as error:
                outcome.put((None, error))
            except (OSError, ValueError):
                outcome.put((None, TradeOfferError("source_unavailable")))

        def poll():
            try:
                result, error = outcome.get_nowait()
            except Empty:
                self.request_job = self.window.after(80, poll)
                return
            self.request_job = None
            self.search_button.configure(state="normal")
            self.more.configure(state="normal")
            if generation != self.generation:
                return
            if error:
                self._offer_error(error.code, error.retry_after)
                return
            page = result
            outside = self._publish_offers(page, self._offer_levels(query),
                                           query["query"].get("status", {}).get("option", ""))
            self.next_cursor = page.next_cursor if page.next_cursor != cursor else None
            if self.next_cursor and self.SHOW_MORE:
                self.more.pack(fill="x", pady=(self.px(5), 0))
            else:
                self.more.pack_forget()
            notes = []
            if outside:
                notes.append(self.text(f"{outside} Angebote liegen außerhalb der gewählten Stufen und sind ausgeblendet.",
                                       f"{outside} listings fall outside the chosen levels and are hidden."))
            if not notes and not self.offers:
                notes.append(self.text("Die Angebote enthalten keinen lesbaren Itemtext.",
                                       "The listings contain no readable item text.") if page.offers else
                             self.text("Keine Angebote für diese Filter.", "No listings match these filters."))
            if unranked and self.offers:
                notes.append(self.text("Ohne Marktkurse für diese Liga sortiert GGG die Währungen nach eigenen Kursen.",
                                       "Without market rates for this league, GGG orders currencies by its own rates."))
            self._status(" ".join(notes))

        Thread(target=load, daemon=True, name="item-market-offers").start()
        self.request_job = self.window.after(80, poll)

    def _exchange_rates(self, league):
        """Buildschmiede's exchange rates of the league, so all currencies list by value; None while unknown."""
        market = getattr(self.app, "market", None)
        if market is None or self.currency or not league:
            return None
        try:
            state = market.get("Currency", online=getattr(self.app, "website_enabled", True), league=league)
        except ValueError:
            return None
        return market_exchange_rates(state.snapshot, league) or None

    def _offer_error(self, code, wait=None):
        if code == "expired":
            self.next_cursor = None
            self.more.pack_forget()
        if code == "busy" and wait:
            busy = self.text(f"GGG lässt gerade keine weitere Suche zu. Versuche es in {wait} s erneut.",
                             f"GGG allows no further search right now. Try again in {wait} s.")
        else:
            busy = self.text("GGG lässt gerade keine weitere Suche zu. Versuche es gleich erneut.",
                             "GGG allows no further search right now. Please try again shortly.")
        messages = {
            "busy": busy,
            "expired": self.text("Die Suche ist abgelaufen. Starte sie erneut.",
                                 "This search expired. Start a new search."),
            "query": self.text("Die Trade-Seite konnte diese Filter nicht verarbeiten.",
                               "The trade site could not process these filters."),
        }
        self._status(messages.get(code, self.text("Angebote konnten nicht geladen werden.",
                                                  "Could not load listings.")))

    @staticmethod
    def _offer_levels(query):
        """Level ranges sent with the search; listings outside them are not shown."""
        filters = query["query"].get("filters", {})
        return (filters.get("type_filters", {}).get("filters", {}).get("ilvl", {}),
                filters.get("req_filters", {}).get("filters", {}).get("lvl", {}))

    def _publish_offers(self, page, levels=({}, {}), status="securable"):
        """Show new listings; returns how many fall outside the levels."""
        hidden = 0
        for offer in page.offers:
            if offer.id in self.seen_offers:
                continue
            gear = self._copied_gear(offer.text)
            if not gear:
                continue
            self.seen_offers.add(offer.id)
            if any(levels):
                # Kept even where the listing source ignores level filters.
                values = item_levels(gear)
                if any(value is not None and not limits.get("min", value) <= value <= limits.get("max", value)
                       for value, limits in zip(values, levels)):
                    hidden += 1
                    continue
            if offer.sockets:
                gear["socketed"] = [{"name": name} if name else None for name in offer.sockets]
            card = item_card(gear, self.language)
            self.offers.append((offer, gear, card))
            self._draw_offer(offer, gear, card, status)
        self._offers_changed()
        return hidden

    def _offer_details(self, offer, card, status):
        details = [card.base] if card.base and card.base != card.title else []
        if age := listing_age(offer.listed, self.language):
            details.append(age)
        if not offer.instant and status != "securable":
            # Only a trade in person needs the seller online; Instant Buyout works either way.
            details.append("Online" if offer.online else "Offline")
        return " · ".join(details)

    def _price_label(self, parent, offer, *, points=10, icon=19):
        amount = self._label(parent, self._number(offer.amount), bold=True, points=points)
        if art := build_icon(parent, market_unit_art(offer.currency), self.px(icon)):
            amount.configure(image=art, compound="right", padx=self.px(4))
            amount.image = art
        else:
            amount.configure(text=f"{self._number(offer.amount)} {offer.currency}")
        return amount

    def _hover_target(self, row, card, offer):
        """Resting the mouse on a listing row shows its item card; a click on the title keeps it open."""
        for widget in (row, *row.winfo_children()):
            widget.bind("<Enter>", lambda _, row=row, card=card, offer=offer: self._hover_offer(row, card, offer),
                        add="+")
            widget.bind("<Leave>", lambda _, row=row: self._leave_offer(row), add="+")

    def _draw_offer(self, offer, gear, card, status, *, parent=None, compact=False):
        """A listing: icon, title, base and age, price and the Trade button. `compact` leaves out the button."""
        px = self.px
        parent = parent or self.results
        self._rule(parent, pady=(px(6), px(6)))
        row = tk.Frame(parent, bg=self.panel)
        row.pack(fill="x")
        row.columnconfigure(1, weight=1)
        size = 28 if compact else 36
        if card.icon and (art := build_icon(row, card.icon, px(size))):
            picture = tk.Label(row, bg=self.field, image=art, bd=0, padx=px(2), pady=px(2))
            picture.image = art
            picture.grid(row=0, column=0, rowspan=2, padx=(0, px(8 if compact else 10)))
        label = ttk.Button(row, text=card.title or card.base, style=self._link(self.panel, rarity_color(card.rarity)),
                           command=lambda row=row, card=card, offer=offer: self._inspect_offer(row, card, offer),
                           cursor="hand2", takefocus=False)
        label.grid(row=0, column=1, sticky="ew")
        label.trade_card, label.trade_offer, label.trade_row = card, offer, row
        self._label(row, self._offer_details(offer, card, status), color=self.colors.muted,
                    points=8).grid(row=1, column=1, sticky="ew")
        self._price_label(row, offer).grid(row=0, column=2, rowspan=2, padx=(px(8), 0 if compact else px(8)),
                                           sticky="e")
        if offer.trade_url and not compact:
            self._button(row, self.text("Zum Trade", "Trade"),
                         lambda url=offer.trade_url: self._open_browser(url)).grid(row=0, column=3, rowspan=2,
                                                                                   sticky="e")
        self._hover_target(row, card, offer)
        return row

    def _inspect_hovered(self, _):
        widget = self.window.winfo_containing(*self.window.winfo_pointerxy())
        if widget and hasattr(widget, "trade_card"):
            self._inspect_offer(getattr(widget, "trade_row", widget), widget.trade_card,
                                getattr(widget, "trade_offer", None))
            return "break"

    # Resting the mouse on a listing shows its item; a click keeps the card open.
    HOVER_DELAY = 250

    def _hover_offer(self, row, card, offer):
        self._cancel_hover()
        if self.preview_pinned or self.preview_card is card and self.preview and self.preview.winfo_exists():
            return
        self.hover_job = self.window.after(self.HOVER_DELAY,
                                           lambda: self._show_offer(row, card, offer, pinned=False))

    def _leave_offer(self, row):
        self._cancel_hover()
        self.hover_job = self.window.after(120, lambda: self._hover_ended(row))

    def _hover_ended(self, row):
        self.hover_job = None
        if self.preview_pinned or not row.winfo_exists():
            return
        widget = self.window.winfo_containing(*self.window.winfo_pointerxy())
        if widget is None or not str(widget).startswith(str(row)):
            self._close_preview()

    def _cancel_hover(self):
        if self.hover_job is not None:
            self.window.after_cancel(self.hover_job)
            self.hover_job = None

    def _inspect_offer(self, row, card, offer=None):
        self._cancel_hover()
        if self.preview_pinned and self.preview and self.preview.winfo_exists() and self.preview_card is card:
            self._close_preview()
            return
        self._show_offer(row, card, offer, pinned=True)

    def _offer_notes(self, offer):
        """Captions over the listed modifiers: side, tier, affix name and roll range, as GGG names them."""
        notes = {}
        sides = {"P": self.text("Präfix", "Prefix"), "S": self.text("Suffix", "Suffix")}
        for line, tier, name, ranges in getattr(offer, "affixes", ()):
            letter, number = (tier[:1].upper(), tier[1:]) if tier[:1].isalpha() else ("", tier)
            parts = [" ".join(part for part in (sides.get(letter, ""), f"T{number}" if number else "") if part)]
            parts += [name, ranges]
            note = " · ".join(part for part in parts if part)
            if note:
                notes[_display_line(line, self.language)] = note
        return notes

    def _show_offer(self, row, card, offer, *, pinned):
        self._cancel_hover()
        if not row.winfo_exists():
            return
        self._close_preview()
        popup = self.preview = tk.Toplevel(self.window)
        self.preview_card, self.preview_pinned = card, pinned
        popup.transient(self.window)
        if not pinned:
            # A hover card takes no focus and has no title bar; it closes when the mouse leaves the listing.
            popup.overrideredirect(True)
        popup.attributes("-topmost", True)  # the trade window it belongs to stays on top, too
        popup.title(card.title)
        popup.bind("<Escape>", lambda _: self._close_preview())
        popup.configure(bg=self.shell)
        rendered = render_item_card(popup, card, self.theme, px=self.px,
                                    font=lambda size, weight: (self.family, size, weight),
                                    notes=self._offer_notes(offer))
        inset = self.px(8)
        footer = None
        if offer and (when := listing_time(offer.listed, self.language)):
            listed = self.text(f"Eingestellt {listing_age(offer.listed, 'de')} · {when}",
                               f"Listed {listing_age(offer.listed, 'en')} · {when}")
            # Packed first at the bottom, so a card taller than measured cannot push it out.
            footer = self._label(popup, listed, color=self.colors.muted, points=8)
            footer.pack(side="bottom", fill="x", padx=inset, pady=(self.px(5), inset))
        rendered.pack(fill="both", expand=True, padx=inset, pady=(inset, 0 if footer else inset))
        width = self.px(310)
        # The card wraps its lines to its width; tell it that width before measuring its height.
        # Tk delivers the event only to a window that exists, so create it first.
        rendered.winfo_id()
        rendered.event_generate("<Configure>", width=width - 2 * inset)
        popup.update_idletasks()
        height = popup.winfo_reqheight()
        left = row.winfo_rootx() - width - self.px(7)
        if left < 0:
            # Beside the window on the right; the card must not cover the listing the mouse rests on.
            right = self.window.winfo_rootx() + self.window.winfo_width() + self.px(7)
            left = right if right + width <= popup.winfo_screenwidth() else row.winfo_rootx()
        top = min(row.winfo_rooty(), popup.winfo_screenheight() - height - self.px(42))
        popup.geometry(f"{width}x{height}{left:+d}{max(0, top):+d}")
        # At its real width the card can wrap a line more than measured; then it grows to fit.
        popup.update_idletasks()
        if (needed := popup.winfo_reqheight()) > height:
            top = min(row.winfo_rooty(), popup.winfo_screenheight() - needed - self.px(42))
            popup.geometry(f"{width}x{needed}{left:+d}{max(0, top):+d}")
        if pinned:
            self.looks.dress(popup, caption=self.colors.bar)

    def _close_preview(self):
        self._cancel_hover()
        if self.preview and self.preview.winfo_exists():
            self.preview.destroy()
        self.preview, self.preview_card, self.preview_pinned = None, None, False

    def _scroll(self, event, direction):
        if isinstance(event.widget, (ttk.Combobox, tk.Text)):
            return
        self.canvas.yview_scroll(direction, "units")
        return "break"

    def _canvas_configured(self, event):
        self.canvas.itemconfigure(self.contents, width=event.width)
        self._update_region()

    def _update_region(self):
        """The scroll region is never shorter than the view. A shorter one lets Tk scroll the content down and
        leaves an empty band above it."""
        canvas = self.canvas
        bottom = (canvas.bbox(self.contents) or (0, 0, 0, 0))[3]
        canvas.configure(scrollregion=(0, 0, max(1, canvas.winfo_width()), max(bottom, canvas.winfo_height(), 1)))

    def _body_configured(self, _):
        self._update_region()
        if self.fit_job is None and self.window.winfo_ismapped():
            self.fit_job = self.window.after_idle(self._fit_height)

    def _fit_height(self):
        self.fit_job = None
        window, px = self.window, self.px
        extra = self.body.winfo_reqheight() - self.canvas.winfo_height()
        if extra <= 0:
            return
        x, y = window_origin(window)
        width, height = window.winfo_width(), window.winfo_height()
        _, top, _, bottom = self._work_area(window)
        fitted = min(height + extra, bottom - top - px(52))
        if fitted > height:
            if self.centered_at is not None:
                # A window the player has not moved stays in the middle of the screen as it grows.
                x, y = self.centered_at[0], self._centered_top(top, bottom, fitted)
                self.centered_at = (x, y)
            else:
                y = max(top, min(y, bottom - fitted - px(40)))
            place_window(window, x, y, width, fitted)

    def _centered_top(self, top, bottom, height):
        # Centred, but never closer to the bottom than the actions need to stay clear of the taskbar.
        return max(top, min(top + (bottom - top - height) // 2, bottom - height - self.px(40)))

    def _moved_by_hand(self, event):
        # Moving or resizing happens with a mouse button held; from then on the window stays where it was put.
        if event.widget is self.window and self.centered_at is not None and self.steady.held():
            self.centered_at = None

    def _on_destroy(self, event):
        if event.widget is not self.window:
            return
        for job in (self.league_job, self.request_job, self.fit_job):
            if job is not None:
                self.window.after_cancel(job)

    def _work_area(self, anchor):
        native = getattr(self.app, "native", None)
        if native and not anchor.winfo_viewable():
            # A hidden HUD ("Nur Preis-Check") has no place of its own: the check opens where the mouse is, in game.
            return native.work_area(point=anchor.winfo_pointerxy()) or (
                0, 0, anchor.winfo_screenwidth(), anchor.winfo_screenheight())
        x, y = anchor.winfo_rootx(), anchor.winfo_rooty()
        w, h = anchor.winfo_width(), anchor.winfo_height()
        workarea = native.work_area(rect=(x, y, x + w, y + h)) if native else None
        return workarea or (0, 0, anchor.winfo_screenwidth(), anchor.winfo_screenheight())

    def _show(self, owner):
        window, px = self.window, self.px
        left, top, right, bottom = self._work_area(owner)
        width = min(px(self.WIDTH), max(1, right - left - px(20)))
        self.canvas.itemconfigure(self.contents, width=max(1, width - 2))
        window.update_idletasks()
        self.canvas.configure(height=max(px(self.MIN_VIEWPORT_HEIGHT), self.body.winfo_reqheight()))
        window.update_idletasks()
        # The content is placed, so the window takes its height from it rather than from Tk's request.
        height = min(self.content.winfo_reqheight(), max(1, bottom - top - px(52)))
        # Always in the middle of the screen the HUD is on, wherever the HUD itself sits.
        x = left + max(0, right - left - width) // 2
        y = self._centered_top(top, bottom, height)
        self.centered_at = (x, y)
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.minsize(min(px(420), width), min(px(305), height))
        window.deiconify()
        self.looks.dress(window, caption=self.colors.bar)
