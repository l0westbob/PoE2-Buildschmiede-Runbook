"""The price check views the options offer. All share TradeDialog's search state; each lays it out differently.

classic  everything by section (TradeDialog itself)
compact  one card for item and modifiers, folds for free affixes and filters, the listings below
columns  modifiers left, listings right, searching again by itself after a change
price    the cheapest price first, the search folded below the listings
tabs     listings, modifiers and filters as tabs, the chosen modifiers as chips
quick    a small window beside the mouse, the full view on request
table    the listings as a table of the chosen modifiers' values
compare  each listing's values against the item's own
verdict  a selling range in one sentence, listings and search folded
sidebar  a strip at the screen edge that keeps every check of the session
toast    one line beside the mouse that closes by itself
"""

import math
import time
import tkinter as tk
from tkinter import ttk

from poe2_build_import_interface_controls import RoundCard, ground_of
from poe2_build_art import build_icon
from poe2_build_items import rarity_color
from poe2_item_actions import listing_age, trade_league_name
from poe2_item_actions_ui import TradeDialog
from poe2_market import market_unit_art
from poe2_overlay_controls import FlowRow
from poe2_overlay_theme_art import mix_color
from poe2_price_summary import (modifier_values, price_text, row_value, short_label, summarize_prices, unit_label,
                                value_of)

DEFAULT_VIEW = "classic"
# Opened without a copied item, a small view opens this full one instead; "Full view" opens it, too.
# Every other view hands over to the detailed one: all modifiers, filters and ways to refine the search.
FULL_VIEW = "classic"
# A change of the search runs it again after this pause, so typing a bound does not search on every key.
AUTO_DELAY = 700
# Columns of the chosen modifiers in the table and comparison; more would not fit the window.
VALUE_COLUMNS = 4
TOAST_SECONDS = 4
HISTORY_LIMIT = 20


class _Fold:
    """A bar that opens and closes a part of a view; the part is built on its first opening."""

    def __init__(self, dialog, parent, caption, summary, build, *, shown=False, eager=False, pady=(4, 0)):
        self.dialog, self.parent, self.caption, self.summary, self.build = dialog, parent, caption, summary, build
        px = dialog.px
        self.bar = tk.Frame(parent, bg=dialog.panel)
        self.bar.pack(fill="x", pady=tuple(px(value) for value in pady))
        self.button = ttk.Button(self.bar, command=self.toggle, style=dialog._link(dialog.panel), cursor="hand2",
                                 takefocus=False)
        self.button.pack(side="left")
        self.note = dialog._label(self.bar, color=dialog.colors.muted, points=9)
        self.note.pack(side="left", fill="x", expand=True, padx=(px(10), 0))
        dialog._wrap(self.note)
        self.body = None
        self.shown = False
        if eager:
            self._build()
        self.show(shown)
        dialog.folds.append(self)

    def _build(self):
        self.body = tk.Frame(self.parent, bg=self.dialog.panel)
        self.build(self.body)

    def show(self, shown):
        self.shown = shown
        if shown and self.body is None:
            self._build()
        if self.body is not None:
            if shown:
                self.body.pack(fill="x", after=self.bar)
            else:
                self.body.pack_forget()
        self.refresh()

    def toggle(self):
        self.show(not self.shown)

    def refresh(self):
        if not self.button.winfo_exists():
            return
        caption = self.caption() if callable(self.caption) else self.dialog.text(*self.caption)
        self.button.configure(text=f"{caption}  {'▾' if self.shown else '▸'}")
        self.note.configure(text="" if self.shown else self.summary())


class CompactView(TradeDialog):
    """One card for item and modifiers without section captions; free affixes and filters fold away."""
    VIEW = "compact"
    WIDTH = 600
    MORE_CAPTION = ("Filter", "Filters")
    # Search again by itself once a search ran and the search changed.
    AUTO_SEARCH = False

    def __init__(self, *args, **options):
        self.folds = []
        self.auto_job = None
        self.searched = False
        super().__init__(*args, **options)

    # ---- layout pieces shared by the views

    def _compose(self):
        self.folds = []
        item = self._card(self.form)
        self._item_header(item.body, tolerance=False, icon=40, points=15)
        self._compact_mods(item.body)
        self._more_filters(item.body, prices=True, tolerance=True)
        offers = self._card(self.form, pady=(0, 0))
        self._offer_panel(offers.body, title=self._offers_caption(), prices=False)
        self._small_caption(self.offer_title)
        self._compact_footer()

    def _compact_footer(self):
        footer = self._footer(search=self.text("Neu suchen", "Search again"), trade=self.text("Trade ↗", "Trade ↗"),
                              crafter=self.text("Crafter ↗", "Crafter ↗"))
        self._detailed_button(footer).pack(side="right", padx=(0, self.px(8)))
        return footer

    def _detailed_button(self, parent, *, primary=False, close=True):
        """The way into the detailed view, with this item and the modifiers chosen here."""
        px = self.px
        self.detailed_button = ttk.Button(
            parent, text=self.text("Ausführlich", "Detailed"), command=lambda: self._open_full(close=close),
            style="Primary.Trade.TButton" if primary else "Outline.Trade.TButton", cursor="hand2",
            padding=(px(12), px(4)) if primary else (px(14), px(5)))
        return self.detailed_button

    def _small_caption(self, label):
        label.configure(font=(self.family, 8, "bold"), fg=self.colors.muted)

    def _offers_caption(self):
        order = self.price_order.get().upper()
        return f"{self.text('ANGEBOTE', 'LISTINGS')} · {order}"

    def _compact_mods(self, parent):
        """The modifier rows without captions and the free affixes behind "+ Add modifier"."""
        self._filters(parent, compact=True)
        if not self.listing.unique:
            self.slot_fold = _Fold(self, parent, ("+ Mod hinzufügen", "+ Add modifier"), self._slot_summary,
                                   lambda _: None)
            self.slot_fold.button.configure(command=self._toggle_slots)
            # The free slots stay open for the next item of the same window.
            self.slot_fold.shown = self.show_empty.get()
            self.slot_fold.refresh()
        else:
            self.slot_fold = None

    def _toggle_slots(self):
        self.show_empty.set(not self.show_empty.get())
        self.slot_fold.shown = self.show_empty.get()
        self._render_empty_slots()

    def _slot_summary(self):
        free = self._free_slots()
        parts = []
        for side, one, many, one_en, many_en in (("Prefix", "freies Präfix", "freie Präfixe", "open prefix",
                                                  "open prefixes"),
                                                 ("Suffix", "freies Suffix", "freie Suffixe", "open suffix",
                                                  "open suffixes")):
            if count := free.get(side):
                parts.append(f"{count} " + self.text(one if count == 1 else many, one_en if count == 1 else many_en))
        return " · ".join(parts) or self.text("Kein Slot frei", "No open slot")

    def _slots_changed(self):
        fold = getattr(self, "slot_fold", None)
        if fold is not None:
            fold.refresh()

    def _more_filter_parts(self):
        """The fold names rarity and status, and everything else that differs from the defaults."""
        parts = [self.rarity.get(), self.availability.get()]
        if self._choice_key(self.LISTED, self.listed):
            parts.append(self.listed.get())
        if self._base_value():
            parts.append(self.base_choice.get())
        for choices, ranges in ((self.LEVELS, self.level_filters), (self.TRAITS, self.trait_filters)):
            for key, german, english in choices:
                checked, lower, upper = ranges[key]
                if checked.get():
                    parts.append(f"{self.text(german, english)} {lower.get().strip() or '…'}–{upper.get().strip() or '…'}")
        if not self._corruption_shown():
            parts.append(self._corruption_scope())
        parts.extend(self.text(german, english) for key, german, english in self.STATES
                     if key in self.state_filters and self.state_filters[key].get())
        if self.tolerance.get().strip() not in ("10", ""):
            parts.append(f"± {self.tolerance.get().strip()} %")
        if self.currency:
            parts.append(self.text(*next((german, unit) for ident, unit, german in self.CURRENCIES
                                         if ident == self.currency)))
        if self.price_minimum.get().strip() or self.price_maximum.get().strip():
            parts.append(f"{self.text('Preis', 'Price')} {self.price_minimum.get().strip() or '…'}–"
                         f"{self.price_maximum.get().strip() or '…'}")
        return parts

    def _filters_refreshed(self):
        title = getattr(self, "offer_title", None)
        if title is not None and title.winfo_exists():
            title.configure(text=self._offers_caption())
        for fold in self.folds:
            fold.refresh()

    def _mod_chips(self, parent, *, chosen_only=False, add=None):
        """The modifiers as chips; `chosen_only` lists only those in the search, `add` ends with "+ Mod"."""
        for child in parent.winfo_children():
            child.destroy()
        for controls in self.filter_rows:
            # A total the search leaves out would repeat its lines as a chip of its own.
            if not controls.checked.get() and (chosen_only or controls.total):
                continue
            label = short_label(self._row_text(controls.modifier))
            self._chip(parent, controls, f"Σ {label}" if controls.total else label)
        if add:
            more = tk.Label(parent, text=self.text("+ Mod", "+ Mod"), bd=0, padx=self.px(8), pady=self.px(2),
                            font=(self.family, 9), cursor="hand2", bg=self.panel, fg=self.colors.accent)
            more.bind("<Button-1>", lambda _: add())
        parent.reflow()

    # ---- prices

    def _summary(self):
        rates = self.offer_rates or self._exchange_rates(trade_league_name(self.league.get()))
        return summarize_prices(((offer.amount, offer.currency) for offer, _, _ in self.offers), rates)

    def _price_line(self, parent, *, points=26, wrap=True):
        """"ab 1 ⬤ Exalted · 7 ähnliche Angebote" with the cheapest listing's currency icon. `wrap` breaks the note
        to the width it gets; a line in a row of its own (the notice) keeps it on one line, as breaking it there
        would change the row's width again and again."""
        line = tk.Frame(parent, bg=ground_of(parent))
        self.price_big = tk.Label(line, text="…", bg=line.cget("bg"), fg=self.colors.text, bd=0,
                                  font=(self.heading_family, points, "bold"))
        self.price_big.pack(side="left")
        self.price_icon = tk.Label(line, bg=line.cget("bg"), bd=0)
        self.price_icon.pack(side="left", padx=(self.px(5), self.px(8)))
        self.price_note = self._label(line, "", color=self.colors.muted, points=9)
        self.price_note.pack(side="left", fill="x", expand=True)
        if wrap:
            self._wrap(self.price_note)
        return line

    def _show_price(self, summary, *, icon=22):
        if summary is None:
            self.price_big.configure(text="–" if self.searched and self.request_job is None else "…")
            self.price_icon.configure(image="")
            self.price_note.configure(text=self.message.cget("text"))
            return
        amount = price_text(summary.amount, self.language)
        self.price_big.configure(text=f"{self.text('ab', 'from')} {amount}")
        art = build_icon(self.price_icon, market_unit_art(summary.currency), self.px(icon))
        self.price_icon.configure(image=art or "")
        self.price_icon.image = art
        note = [unit_label(summary.currency, self.language),
                self.text(f"{summary.count} ähnliche Angebote" if summary.count != 1 else "1 ähnliches Angebot",
                          f"{summary.count} similar listings" if summary.count != 1 else "1 similar listing")]
        if summary.alike > 1:
            note.append(self.text(f"{summary.alike} davon für {amount}", f"{summary.alike} of them at {amount}"))
        note.append(self._corruption_scope())
        self.price_note.configure(text=" · ".join(note))

    def _status(self, message):
        super()._status(message)
        if getattr(self, "price_note", None) is not None and self.price_note.winfo_exists() and not self.offers:
            self._show_price(None)

    # ---- searching again by itself

    def _search_offers(self, cursor=None):
        self.searched = True
        if self.auto_job is not None:
            self.window.after_cancel(self.auto_job)
            self.auto_job = None
        super()._search_offers(cursor)

    def _query_changed(self, *_):
        super()._query_changed()
        if self.AUTO_SEARCH and self.searched and self.listing:
            if self.auto_job is not None:
                self.window.after_cancel(self.auto_job)
            self.auto_job = self.window.after(AUTO_DELAY, self._auto_search)

    def _auto_search(self):
        self.auto_job = None
        if self.request_job is not None:
            self.auto_job = self.window.after(AUTO_DELAY // 2, self._auto_search)
            return
        self._search_offers()

    def _on_destroy(self, event):
        if event.widget is self.window and self.auto_job is not None:
            self.window.after_cancel(self.auto_job)
            self.auto_job = None
        super()._on_destroy(event)

    def _open_full(self, view=FULL_VIEW, *, close=True):
        """The full window with this item and the modifiers chosen here; returns it."""
        from poe2_item_actions_ui import open_trade_dialog

        raw, selection = self.raw, self.selected_modifiers()
        if not raw:
            return
        parent, theme, language, px, app = self.parent, self.theme, self.language, self.px, self.app
        if close:
            self.window.destroy()
            return open_trade_dialog(parent, theme, language, px, app, item_text=raw, view=view, selection=selection)
        # Beside a window that stays (the sidebar): its own window, not the one the hotkey fills.
        copied = self._copied_gear(raw)
        from poe2_item_actions import trade_item
        from poe2_build_items import item_card

        listing = trade_item(copied) if copied else None
        if listing is None:
            return
        dialog = view_class(app, view, small=False)(parent, listing, theme, language, px, app,
                                                    item_card(copied, language), gear=copied, checked=True, raw=raw,
                                                    selection=selection)
        dialog.window.attributes("-topmost", True)
        dialog.search_button.invoke()
        return dialog.window


class ColumnsView(CompactView):
    """Modifiers and filters on the left, the listings on the right; every change searches again by itself."""
    VIEW = "columns"
    WIDTH = 1000
    AUTO_SEARCH = True

    def _compose(self):
        self.folds = []
        px = self.px
        grid = tk.Frame(self.form, bg=self.shell)
        grid.pack(fill="both", expand=True)
        for column in (0, 1):
            grid.columnconfigure(column, weight=1, uniform="half")
        left = RoundCard(grid, self.looks, fill=self.colors.card, ground=self.colors.shell, padx=16, pady=13)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, px(5)))
        right = RoundCard(grid, self.looks, fill=self.colors.card, ground=self.colors.shell, padx=16, pady=13)
        right.grid(row=0, column=1, sticky="nsew", padx=(px(5), 0))
        self._item_header(left.body, tolerance=False, icon=40, points=15)
        self._compact_mods(left.body)
        self._more_filters(left.body, prices=True, tolerance=True)
        self._offer_panel(right.body, title=self._offers_caption(), prices=False)
        self._small_caption(self.offer_title)
        self._compact_footer()

    def _offers_caption(self):
        caption = super()._offers_caption()
        return caption + (self.text(" · SUCHT NACH JEDER ÄNDERUNG NEU", " · SEARCHES AGAIN ON EVERY CHANGE")
                          if self.searched else "")


class PriceFirstView(CompactView):
    """The cheapest price large at the top, the listings below it and the search folded at the bottom."""
    VIEW = "price"
    WIDTH = 560

    def _compose(self):
        self.folds = []
        px = self.px
        item = self._card(self.form)
        self._item_header(item.body, tolerance=False, icon=40, points=15)
        self._price_line(item.body).pack(fill="x", pady=(px(10), 0))
        self.strip = tk.Canvas(item.body, bg=self.panel, height=px(30), bd=0, highlightthickness=0)
        self.strip.pack(fill="x", pady=(px(6), 0))
        self.strip.bind("<Configure>", lambda _: self._draw_strip())
        self.strip_hint = self._label(item.body, "", color=self.colors.muted, points=8)
        self.strip_hint.pack(fill="x", pady=(px(2), 0))
        offers = self._card(self.form)
        self._offer_panel(offers.body, title="", prices=False)
        refine = self._card(self.form, pady=(0, 0))
        self.refine = _Fold(self, refine.body, ("Suche verfeinern", "Refine search"), self._refine_summary,
                            self._build_refine, pady=(0, 0))
        self._compact_footer()
        self._show_price(None)

    def _build_refine(self, body):
        self._compact_mods(body)
        self._more_filters(body, prices=True, tolerance=True)
        self._refresh_filters()

    def _refine_summary(self):
        chosen = sum(controls.checked.get() for controls in self.filter_rows)
        mods = self.text(f"{chosen} von {len(self.filter_rows)} Mods", f"{chosen} of {len(self.filter_rows)} mods")
        return " · ".join([mods, *self._more_filter_parts()])

    def _reveal_filters(self):
        if not self.refine.shown:
            self.refine.show(True)
        if self.more_summary is not None and not self.more_shown:
            self._toggle_more_filters()

    def _offers_changed(self):
        summary = self._summary()
        self._show_price(summary)
        self._draw_strip(summary)

    def _draw_strip(self, summary=None):
        """One bar per listing, its height the price; gold where it matches the cheapest."""
        canvas = getattr(self, "strip", None)
        if canvas is None or not canvas.winfo_exists():
            return
        summary = summary if summary is not None else self._summary()
        canvas.delete("all")
        known = [value for value in summary.values] if summary else []
        if not known or not any(value is not None for value in known):
            self.strip_hint.configure(text="")
            return
        width, height, px = max(1, canvas.winfo_width()), int(canvas.cget("height")), self.px
        top = max(value for value in known if value is not None)
        low = min(value for value in known if value is not None)
        # On a log scale one Divine among Exalted listings leaves the others readable.
        spread = math.log(top / low) if top > low * 1.01 else 0
        gap = px(3)
        bar = max(px(4), (width - gap * (len(known) - 1)) // max(1, len(known)))
        for index, value in enumerate(known):
            x = index * (bar + gap)
            if value is None:
                canvas.create_rectangle(x, height - px(3), x + bar, height, fill=self.edge, width=0)
                continue
            share = math.log(value / low) / spread if spread else 1
            tall = px(5) + round((height - px(5)) * share)
            cheap = value <= summary.amount * 1.01
            canvas.create_rectangle(x, height - tall, x + bar, height, width=0,
                                    fill=self.colors.accent if cheap else mix_color(self.colors.muted, self.panel, .35))
        self.strip_hint.configure(text=self.text("Jeder Balken ist ein Angebot, höher heißt teurer.",
                                                 "Each bar is a listing; taller means more expensive."))


class TabsView(CompactView):
    """Listings, modifiers and filters as tabs; the chosen modifiers stay visible as chips."""
    VIEW = "tabs"
    WIDTH = 600

    def _compose(self):
        self.folds = []
        px = self.px
        item = self._card(self.form)
        self._item_header(item.body, tolerance=False, icon=40, points=15)
        self.chip_row = FlowRow(item.body, bg=self.panel, gap=px(5))
        self.chip_row.pack(fill="x", pady=(px(8), 0))
        card = self._card(self.form, pady=(0, 0))
        bar = tk.Frame(card.body, bg=self.panel)
        bar.pack(fill="x")
        tk.Frame(card.body, bg=self.edge, height=max(1, px(1))).pack(fill="x", pady=(0, px(8)))
        self.tab_pages, self.tab_buttons, self.tab_lines = {}, {}, {}
        for key, german, english in (("offers", "Angebote", "Listings"), ("mods", "Mods", "Mods"),
                                     ("filters", "Filter", "Filters")):
            cell = tk.Frame(bar, bg=self.panel)
            cell.pack(side="left", padx=(0, px(14)))
            button = ttk.Button(cell, text=self.text(german, english), command=lambda key=key: self._show_tab(key),
                                style=self._link(self.panel), cursor="hand2", takefocus=False)
            button.pack(pady=(0, px(5)))
            line = tk.Frame(cell, bg=self.panel, height=max(2, px(2)))
            line.pack(fill="x")
            self.tab_buttons[key], self.tab_lines[key] = button, line
            self.tab_pages[key] = tk.Frame(card.body, bg=self.panel)
        self.tab_built = {"offers"}
        self._offer_panel(self.tab_pages["offers"], title="", prices=False)
        self._compact_footer()
        self._show_tab("offers")

    def _show_tab(self, key):
        page = self.tab_pages[key]
        if key not in self.tab_built:
            self.tab_built.add(key)
            if key == "mods":
                self._compact_mods(page)
            else:
                self.more_extras = (True, True)
                self.more_summary = None
                self._fill_more_filters(page)
            self._refresh_filters()
        for other, frame in self.tab_pages.items():
            frame.pack_forget()
            self.tab_lines[other].configure(bg=self.colors.accent if other == key else self.panel)
            self.tab_buttons[other].configure(style=self._link(self.panel, None if other == key else self.colors.muted))
        page.pack(fill="x")
        self.tab = key

    def _reveal_filters(self):
        self._show_tab("filters")

    def _filters_refreshed(self):
        super()._filters_refreshed()
        if getattr(self, "chip_row", None) is not None and self.chip_row.winfo_exists():
            self._mod_chips(self.chip_row, chosen_only=True, add=lambda: self._show_tab("mods"))

    def _offers_changed(self):
        button = getattr(self, "tab_buttons", {}).get("offers")
        if button is not None and button.winfo_exists():
            count = len(self.offers)
            button.configure(text=self.text("Angebote", "Listings") + (f" ({count})" if count else ""))


class TableView(CompactView):
    """The listings as a table: one column per chosen modifier with each listing's value, the item's own on top."""
    VIEW = "table"
    WIDTH = 680

    def _draw_offer(self, offer, gear, card, status, **_):
        """Drawn as a whole in _offers_changed, so the columns follow the chosen modifiers."""

    def _columns(self):
        return [controls for controls in self.filter_rows if controls.checked.get()][:VALUE_COLUMNS]

    def _filters_refreshed(self):
        """A modifier taken out of the search or added to it changes the columns at once."""
        super()._filters_refreshed()
        if self.offers and self._columns() != getattr(self, "drawn_columns", None):
            self._offers_changed()

    def _offers_changed(self):
        results = self.results
        for child in results.winfo_children():
            child.destroy()
        self.drawn_columns = self._columns()
        if not self.offers:
            return
        px, muted = self.px, self.colors.muted
        columns = self._columns()
        status = self._choice_key(self.STATUSES, self.availability)
        results.columnconfigure(0, weight=1)
        heading = self._label(results, self.text("Angebot", "Listing"), color=muted, points=8, bold=True)
        heading.grid(row=0, column=0, sticky="w", pady=(0, px(4)))
        for index, controls in enumerate(columns, 1):
            # Wide enough for one long German word ("Elementarwiderstand"); Tk breaks a word that is wider.
            label = self._label(results, short_label(self._row_text(controls.modifier), 30), color=self.colors.accent,
                                points=8, bold=True)
            label.configure(cursor="hand2", anchor="e", justify="right", wraplength=px(135))
            label.bind("<Button-1>", lambda _, controls=controls: self._flip(controls))
            label.grid(row=0, column=index, sticky="e", padx=(px(10), 0), pady=(0, px(4)))
        self._label(results, self.text("Preis", "Price"), color=muted, points=8,
                    bold=True).grid(row=0, column=len(columns) + 1, sticky="e", padx=(px(10), 0), pady=(0, px(4)))
        # The item itself first, as the line to compare with.
        self._label(results, self.text("Dein Item", "Your item"), color=self.theme.accent, points=9,
                    bold=True).grid(row=1, column=0, sticky="w")
        for index, controls in enumerate(columns, 1):
            own = row_value(controls.modifier)
            self._label(results, "" if own is None else f"{own:g}", color=self.theme.accent,
                        points=9).grid(row=1, column=index, sticky="e", padx=(px(10), 0))
        for position, (offer, gear, card) in enumerate(self.offers, 2):
            values = self._values(offer, gear)
            cell = tk.Frame(results, bg=self.panel)
            cell.grid(row=position, column=0, sticky="ew", pady=(px(5), 0))
            name = ttk.Button(cell, text=card.title or card.base, style=self._link(self.panel, rarity_color(card.rarity)),
                              command=lambda cell=cell, card=card, offer=offer: self._inspect_offer(cell, card, offer),
                              cursor="hand2", takefocus=False)
            name.pack(anchor="w")
            name.trade_card, name.trade_offer, name.trade_row = card, offer, cell
            self._label(cell, self._offer_details(offer, card, status), color=muted, points=8).pack(anchor="w")
            self._hover_target(cell, card, offer)
            for index, controls in enumerate(columns, 1):
                found = value_of(values, controls.modifier.id)
                self._label(results, found[1] if found else "–", color=self.colors.text if found else muted,
                            points=9).grid(row=position, column=index, sticky="e", padx=(px(10), 0), pady=(px(5), 0))
            self._price_label(results, offer, points=9, icon=16).grid(row=position, column=len(columns) + 1,
                                                                     sticky="e", padx=(px(10), 0), pady=(px(5), 0))

    def _values(self, offer, gear):
        cache = self.__dict__.setdefault("value_cache", {})
        if offer.id not in cache:
            cache[offer.id] = modifier_values(gear)
        return cache[offer.id]


class CompareView(TableView):
    """Each listing with green and red marks: how its values of the chosen modifiers compare with the item's."""
    VIEW = "compare"
    WIDTH = 620

    def _offers_changed(self):
        results = self.results
        for child in results.winfo_children():
            child.destroy()
        self.drawn_columns = self._columns()
        status = self._choice_key(self.STATUSES, self.availability)
        for offer, gear, card in self.offers:
            row = TradeDialog._draw_offer(self, offer, gear, card, status, compact=True)
            marks = FlowRow(row, bg=self.panel, gap=self.px(4))
            marks.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(self.px(3), 0))
            self._marks(marks, self._values(offer, gear))
            marks.reflow()

    def _marks(self, parent, values):
        good, bad = "#6fd07a", "#ff8f80"
        for controls in self._columns():
            own = row_value(controls.modifier)
            found = value_of(values, controls.modifier.id)
            name = short_label(self._row_text(controls.modifier), 24)
            if found is None:
                text, color = f"{name} " + self.text("fehlt", "missing"), bad
            elif own is None:
                text, color = f"{name} {found[1]}", self.colors.muted
            else:
                delta = found[0] - own
                if abs(delta) < 1e-9:
                    shown = self.text("gleich", "equal")
                else:
                    shown = f"{round(delta, 2):+g}"
                    shown = shown if self.language == "en" else shown.replace(".", ",")
                text, color = f"{name} {shown}", good if delta >= 0 else bad
            tk.Label(parent, text=text, bg=mix_color(color, self.panel, .82), fg=color, bd=0, padx=self.px(6),
                     pady=0, font=(self.family, 8, "bold"))


class VerdictView(CompactView):
    """A selling range in one sentence; the listings and the search wait in folds."""
    VIEW = "verdict"
    WIDTH = 560

    def _compose(self):
        self.folds = []
        px = self.px
        item = self._card(self.form)
        self._item_header(item.body, tolerance=False, icon=40, points=15)
        box = RoundCard(item.body, self.looks, fill=mix_color(self.colors.accent, self.panel, .86), ground=self.panel,
                        padx=12, pady=10)
        box.pack(fill="x", pady=(px(10), 0))
        self.verdict_ground = box.body.cget("bg")
        caption = tk.Label(box.body, text=self.text("VERKAUFEN FÜR", "SELL FOR"), bg=self.verdict_ground,
                           fg=self.colors.accent, bd=0, font=(self.family, 8, "bold"), anchor="w")
        caption.pack(fill="x")
        self._price_line(box.body, points=24).pack(fill="x", pady=(px(2), 0))
        self.verdict_text = tk.Label(box.body, bg=self.verdict_ground, fg=self.colors.text, bd=0, anchor="w",
                                     justify="left", font=(self.family, 9))
        self.verdict_text.pack(fill="x", pady=(px(4), 0))
        self._wrap(self.verdict_text)
        self.chip_row = FlowRow(item.body, bg=self.panel, gap=px(5))
        self.chip_row.pack(fill="x", pady=(px(8), 0))
        offers = self._card(self.form)
        self.offer_fold = _Fold(self, offers.body, self._offers_fold_caption, self._offers_fold_summary,
                                lambda body: self._offer_panel(body, title="", prices=False), eager=True, pady=(0, 0))
        refine = self._card(self.form, pady=(0, 0))
        self.refine = _Fold(self, refine.body, ("Suche verfeinern", "Refine search"), self._refine_summary,
                            self._build_refine, pady=(0, 0))
        self._compact_footer()
        self._offers_changed()

    _build_refine = PriceFirstView._build_refine
    _refine_summary = PriceFirstView._refine_summary
    _reveal_filters = PriceFirstView._reveal_filters

    def _offers_fold_caption(self):
        count = len(self.offers)
        return self.text(f"{count} Angebote" if count != 1 else "1 Angebot",
                         f"{count} listings" if count != 1 else "1 listing") if count else self.text("Angebote", "Listings")

    def _offers_fold_summary(self):
        summary = self._summary()
        if summary is None:
            return ""
        cheapest = f"{price_text(summary.amount, self.language)} {unit_label(summary.currency, self.language)}"
        return self.text(f"günstigstes {cheapest}", f"cheapest {cheapest}")

    def _filters_refreshed(self):
        super()._filters_refreshed()
        if getattr(self, "chip_row", None) is not None and self.chip_row.winfo_exists():
            self._mod_chips(self.chip_row, chosen_only=True, add=lambda: self._reveal_mods())

    def _reveal_mods(self):
        if not self.refine.shown:
            self.refine.show(True)

    def _offers_changed(self):
        summary = self._summary()
        self._show_price(summary, icon=20)
        if summary is not None:
            low, high = summary.sell_range()
            unit = unit_label(summary.currency, self.language)
            low_text, high_text = price_text(low, self.language), price_text(high, self.language)
            if high > low * 1.01:
                self.price_big.configure(text=f"{low_text}–{high_text}")
            else:
                self.price_big.configure(text=low_text)
            self.price_note.configure(text=f"{unit} · {self._corruption_scope()}")
            self.verdict_text.configure(text=self._verdict(summary, low_text, high_text, unit))
        else:
            self.verdict_text.configure(text="")
        for fold in self.folds:
            fold.refresh()

    def _verdict(self, summary, low, high, unit):
        count = summary.count
        if count < 3:
            return self.text(f"Nur {count} ähnliche{'s' if count == 1 else ''} Angebot{'e' if count != 1 else ''}: "
                             "Die Spanne ist unsicher. Lockere die Mods für mehr Vergleich.",
                             f"Only {count} similar listing{'s' if count != 1 else ''}: the range is uncertain. "
                             "Loosen the modifiers to compare more.")
        alike = summary.alike
        following = summary.next_price()
        first = self.text(f"{alike} ähnliche Items stehen für {low} {unit}" if alike != 1
                          else f"Das günstigste ähnliche Item steht für {low} {unit}",
                          f"{alike} similar items are listed at {low} {unit}" if alike != 1
                          else f"The cheapest similar item is listed at {low} {unit}")
        if following is not None:
            first += self.text(f", die nächsten für {price_text(following, 'de')}.",
                               f", the next ones at {price_text(following, 'en')}.")
        else:
            first += "."
        if high != low:
            return first + self.text(f" Für {low} geht es schnell weg, für {high} brauchst du Geduld.",
                                     f" At {low} it sells fast, at {high} it takes patience.")
        return first + self.text(f" Für {low} geht es schnell weg.", f" At {low} it sells fast.")

    def _status(self, message):
        super()._status(message)
        text = getattr(self, "verdict_text", None)
        if text is not None and text.winfo_exists() and not self.offers:
            text.configure(text=message)


class _SmallWindow(CompactView):
    """A view that opens beside the mouse instead of in the middle of the screen and lists only the cheapest few."""
    SHOW_MORE = False

    def _place(self, width, height):
        window, px = self.window, self.px
        x, y = window.winfo_pointerxy()
        left, top, right, bottom = self._work_area(window)
        native = getattr(self.app, "native", None)
        if native is not None:
            area = native.work_area(point=(x, y))
            if area:
                left, top, right, bottom = area
        place_x = x + px(24) if x + px(24) + width <= right else x - px(24) - width
        place_y = min(max(top, y - px(40)), bottom - height - px(8))
        return max(left, place_x), max(top, place_y)

    def _show(self, owner):
        window, px = self.window, self.px
        width = px(self.WIDTH)
        self.canvas.itemconfigure(self.contents, width=max(1, width - 2))
        window.update_idletasks()
        self.canvas.configure(height=self.body.winfo_reqheight())
        window.update_idletasks()
        _, top, _, bottom = self._work_area(window)
        height = min(self.content.winfo_reqheight(), max(1, bottom - top - px(52)))
        x, y = self._place(width, height)
        self.centered_at = None
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.deiconify()
        self.looks.dress(window, caption=self.colors.bar)


class QuickView(_SmallWindow):
    """A small card beside the mouse: chips to choose the modifiers, the price and the cheapest listings."""
    VIEW = "quick"
    WIDTH = 400
    AUTO_SEARCH = True
    SHOWN_OFFERS = 4

    def _compose(self):
        self.folds = []
        px = self.px
        self.window_title.configure(text=self._item_title(), fg=self._title_color())
        self.change_item.pack_forget()
        self.body.configure(padx=px(10), pady=px(10))
        card = self._card(self.form, pady=(0, 0))
        self.chip_row = FlowRow(card.body, bg=self.panel, gap=px(5))
        self.chip_row.pack(fill="x")
        self._price_line(card.body, points=20).pack(fill="x", pady=(px(10), px(2)))
        self._offer_panel(card.body, title="", prices=False)
        footer = self._footer_bar()
        self.search_button = ttk.Button(footer, text=self.text("Neu suchen", "Search again"),
                                        command=self._search_offers)
        self._detailed_button(footer, primary=True).pack(side="right")
        ttk.Button(footer, text="Trade ↗", command=self._open_trade, style="Outline.Trade.TButton", cursor="hand2",
                   padding=(px(12), px(4))).pack(side="right", padx=(0, px(8)))
        self._show_price(None)

    def _filters_refreshed(self):
        super()._filters_refreshed()
        if getattr(self, "chip_row", None) is not None and self.chip_row.winfo_exists() and not self.chip_row.winfo_children():
            self._mod_chips(self.chip_row)

    def _draw_offer(self, offer, gear, card, status, **_):
        if len(self.offers) <= self.SHOWN_OFFERS:
            TradeDialog._draw_offer(self, offer, gear, card, status, compact=True)

    def _offers_changed(self):
        self._show_price(self._summary(), icon=20)


class SidebarView(_SmallWindow):
    """A strip at the edge of the screen that keeps the checks of this session: the newest on top."""
    VIEW = "sidebar"
    WIDTH = 360
    SHOWN_OFFERS = 3
    # The checks of this session, newest first: (time, name, rarity colour, price text, item text, base).
    # A subclass may keep its own list, such as the tutorial's example.
    history = []

    def _compose(self):
        self.folds = []
        px = self.px
        self.window_title.configure(text=self.text("Preis-Verlauf", "Price history"))
        self.change_item.pack_forget()
        self.body.configure(padx=px(10), pady=px(10))
        card = self._card(self.form)
        self._item_header(card.body, tolerance=False, icon=34, points=13)
        self._price_line(card.body, points=18).pack(fill="x", pady=(px(8), px(2)))
        self._offer_panel(card.body, title="", prices=False)
        # The sidebar stays: the detailed view opens as a window of its own.
        self._detailed_button(card.body, close=False).pack(anchor="e", pady=(px(6), 0))
        self.history_box = tk.Frame(self.form, bg=self.shell)
        self.history_box.pack(fill="x")
        footer = self._footer_bar()
        self.search_button = ttk.Button(footer, text=self.text("Neu suchen", "Search again"),
                                        command=self._search_offers)
        ttk.Button(footer, text=self.text("Verlauf leeren", "Clear history"), command=self._clear_history,
                   style="Outline.Trade.TButton", cursor="hand2", padding=(px(12), px(4))).pack(side="right")
        self.count = None
        self._show_price(None)
        self._draw_history()

    def _draw_offer(self, offer, gear, card, status, **_):
        if len(self.offers) <= self.SHOWN_OFFERS:
            TradeDialog._draw_offer(self, offer, gear, card, status, compact=True)

    def _offers_changed(self):
        self._show_price(self._summary(), icon=18)

    def _on_destroy(self, event):
        if event.widget is self.window:
            # Closing keeps the last check in the history of the session.
            self._item_changed()
        super()._on_destroy(event)

    def _item_changed(self):
        """The item shown so far moves into the history with its price."""
        if not self.listing or not self.raw:
            return
        summary = self._summary()
        price = (f"{self.text('ab', 'from')} {price_text(summary.amount, self.language)} "
                 f"{unit_label(summary.currency, self.language)}") if summary else self.text("kein Angebot", "no listing")
        base = self._item_title()
        entry = (time.time(), self.card.title or base if self.card else base, self._title_color(), price, self.raw, base)
        history = [old for old in self.history if old[4] != self.raw]
        self.history[:] = [entry, *history][:HISTORY_LIMIT]

    def _draw_history(self):
        box = getattr(self, "history_box", None)
        if box is None or not box.winfo_exists():
            return
        for child in box.winfo_children():
            child.destroy()
        px = self.px
        entries = [entry for entry in self.history if entry[4] != self.raw]
        if not entries:
            return
        self._label(box, self.text("FRÜHER GEPRÜFT", "CHECKED BEFORE"), color=self.colors.muted, points=8,
                    bold=True).pack(fill="x", pady=(px(4), px(4)), padx=px(4))
        for when, title, color, price, raw, base in entries:
            row = tk.Frame(box, bg=self.shell, cursor="hand2")
            row.pack(fill="x", pady=(0, px(2)))
            row.columnconfigure(0, weight=1)
            name = self._label(row, title, color=color, points=10, bold=True)
            name.grid(row=0, column=0, sticky="w", padx=(px(4), 0))
            age = listing_age(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when)), self.language)
            # A rare's name tells two rings apart, its base what it is.
            line = age if base == title else f"{base} · {age}"
            self._label(row, line, color=self.colors.muted, points=8).grid(row=1, column=0, sticky="w",
                                                                           padx=(px(4), 0))
            self._label(row, price, points=9).grid(row=0, column=1, rowspan=2, sticky="e", padx=(0, px(4)))
            for widget in (row, *row.winfo_children()):
                widget.configure(cursor="hand2")
                widget.bind("<Button-1>", lambda _, raw=raw: self.load_item_text(raw))
            tk.Frame(box, bg=self.edge, height=max(1, px(1))).pack(fill="x", pady=(px(2), px(4)))

    def _clear_history(self):
        self.history.clear()
        self._draw_history()

    def _show(self, owner):
        window, px = self.window, self.px
        width = px(self.WIDTH)
        self.canvas.itemconfigure(self.contents, width=max(1, width - 2))
        x, y = window.winfo_pointerxy()
        native = getattr(self.app, "native", None)
        area = native.work_area(point=(x, y)) if native is not None else None
        left, top, right, bottom = area or self._work_area(owner)
        height = max(px(300), bottom - top - px(120))
        self.canvas.configure(height=max(1, height - px(110)))
        self.centered_at = None
        window.geometry(f"{width}x{height}+{right - width - px(16)}+{top + px(60)}")
        window.deiconify()
        self.looks.dress(window, caption=self.colors.bar)

    def _fit_height(self):
        """The strip keeps its height; its content scrolls."""
        self.fit_job = None


class ToastView(_SmallWindow):
    """One line beside the mouse: name, cheapest price and number of listings. It closes by itself."""
    VIEW = "toast"
    WIDTH = 440
    TAKES_FOCUS = False
    NAME_LENGTH = 28

    def _compose(self):
        self.folds = []
        px = self.px
        # A new item in an open notice: the countdown of the previous one stops, the new one starts after its search.
        if getattr(self, "timer_job", None) is not None:
            self.window.after_cancel(self.timer_job)
        self.timer_job = None
        self.counting = False
        self.window.overrideredirect(True)
        self.header.pack_forget()
        self.header_line.pack_forget()
        self.body.configure(padx=0, pady=0, bg=self.colors.bar)
        self.form.configure(bg=self.colors.bar)
        line = tk.Frame(self.form, bg=self.colors.bar, padx=px(12), pady=px(8),
                        highlightthickness=1, highlightbackground=self.colors.accent)
        line.pack(fill="x")
        self.panel_backup = self.panel
        self.panel = self.colors.bar
        # The packer squeezes what it packs last: the buttons go first, so a long name or note never hides them.
        self.toast_close = close = tk.Label(line, text="✕", bg=self.colors.bar, fg=self.colors.muted,
                                            cursor="hand2", bd=0, font=(self.family, 9))
        close.pack(side="right")
        close.bind("<Button-1>", lambda _: self.window.destroy())
        self.toast_more = more = ttk.Button(line, text=self.text("mehr", "more"), command=self._open_full,
                                            style=self.looks.button("card", self.colors.bar, size=9),
                                            cursor="hand2", padding=(px(8), px(2)))
        more.pack(side="right", padx=(px(8), px(8)))
        title = self._item_title()
        if len(title) > self.NAME_LENGTH:
            title = title[:self.NAME_LENGTH - 1].rstrip() + "…"
        name = self._label(line, title, color=self._title_color(), points=10, bold=True)
        name.pack(side="left")
        self._price_line(line, points=12, wrap=False).pack(side="left", padx=(px(10), 0))
        self.timer = tk.Canvas(self.form, bg=self.colors.bar, height=max(2, px(2)), bd=0, highlightthickness=0)
        self.timer.pack(fill="x")
        hidden = tk.Frame(self.form, bg=self.colors.bar)
        self._offer_panel(hidden, title="", prices=False)
        self.search_button = ttk.Button(hidden, command=self._search_offers)
        # The mouse on the notice holds the countdown; leaving it starts it again once the price is there.
        self.window.bind("<Enter>", lambda _: self._pause())
        self.window.bind("<Leave>", lambda _: self._countdown() if self.counting else None)
        self._show_price(None)
        self.panel = self.panel_backup

    def _draw_offer(self, offer, gear, card, status, **_):
        """The notice names only the price; the full view lists the offers."""

    def _show_price(self, summary, *, icon=22):
        """One line has room for the unit and the number of listings: "ab 1 ⬤ Erhabene · 8 Angebote"."""
        super()._show_price(summary, icon=icon)
        if summary is not None:
            count = self.text(f"{summary.count} Angebote" if summary.count != 1 else "1 Angebot",
                              f"{summary.count} listings" if summary.count != 1 else "1 listing")
            self.price_note.configure(text=f"{unit_label(summary.currency, self.language)} · {count}")

    def _offers_changed(self):
        self._show_price(self._summary(), icon=16)
        if self.offers:
            self._countdown()

    def _status(self, message):
        super()._status(message)
        # A search that ended without listings: the notice names the reason and closes, too. While the search
        # runs its button is disabled; the message a new search starts with is no result either.
        if (not self.offers and message and self.searched and message != self._initial_message()
                and str(self.search_button.cget("state")) == "normal"):
            self._countdown()

    def _pause(self):
        if getattr(self, "timer_job", None) is not None:
            self.window.after_cancel(self.timer_job)
            self.timer_job = None
        if self.timer.winfo_exists():
            self.timer.delete("all")

    def _countdown(self, started=None):
        """A gold line that shrinks over TOAST_SECONDS; the mouse on the notice holds it."""
        if not self.timer.winfo_exists():
            return
        if started is None:
            self._pause()
            self.counting = True
            started = time.monotonic()
        left = 1 - (time.monotonic() - started) / TOAST_SECONDS
        if left <= 0:
            self.window.destroy()
            return
        width = max(1, self.timer.winfo_width())
        self.timer.delete("all")
        self.timer.create_rectangle(0, 0, width * left, self.timer.winfo_height(), fill=self.colors.accent, width=0)
        self.timer_job = self.window.after(50, lambda: self._countdown(started))

    def _on_destroy(self, event):
        if event.widget is self.window and getattr(self, "timer_job", None) is not None:
            self.window.after_cancel(self.timer_job)
            self.timer_job = None
        super()._on_destroy(event)

    def _show(self, owner):
        window = self.window
        window.update_idletasks()
        width = max(self.px(260), self.form.winfo_reqwidth())
        self.canvas.itemconfigure(self.contents, width=width)
        window.update_idletasks()
        height = self.form.winfo_reqheight()
        self.canvas.configure(height=height, width=width)
        x, y = self._place(width, height)
        self.centered_at = None
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.attributes("-topmost", True)
        window.deiconify()

    def _fit_height(self):
        self.fit_job = None


# key: (class, German name, English name, German description, English description)
VIEWS = {
    "classic": (TradeDialog, "Ausführlich", "Detailed",
                "Alle Mods nach Abschnitten, darunter Filter und Angebote. Die bisherige Ansicht.",
                "Every modifier by section, filters and listings below. The previous view."),
    "compact": (CompactView, "Kompakt", "Compact",
                "Item und Mods in einer Karte, Filter und freie Affixe eingeklappt, die Angebote darunter.",
                "Item and modifiers in one card, filters and open affixes folded, the listings below."),
    "columns": (ColumnsView, "Zwei Spalten", "Two columns",
                "Mods links, Angebote rechts. Jede Änderung sucht nach kurzer Pause von selbst neu.",
                "Modifiers left, listings right. Every change searches again after a short pause."),
    "price": (PriceFirstView, "Preis zuerst", "Price first",
              "Der günstigste Preis groß oben, die Suche zum Aufklappen unten.",
              "The cheapest price large at the top, the search folded at the bottom."),
    "tabs": (TabsView, "Reiter", "Tabs",
             "Angebote, Mods und Filter als Reiter, die gewählten Mods als Chips.",
             "Listings, modifiers and filters as tabs, the chosen modifiers as chips."),
    "quick": (QuickView, "Schnellblick", "Quick look",
              "Kleine Karte neben der Maus mit Preis und den günstigsten Angeboten. „Ausführlich“ öffnet alle "
              "Mods und Filter.", "A small card beside the mouse with the price and the cheapest listings. "
              "“Detailed” opens every modifier and filter."),
    "table": (TableView, "Tabelle", "Table",
              "Die Angebote als Tabelle: je gewähltem Mod eine Spalte mit den Werten der Angebote.",
              "The listings as a table: a column with the listings' values per chosen modifier."),
    "compare": (CompareView, "Vergleich", "Comparison",
                "Jedes Angebot zeigt grün oder rot, ob seine Werte besser oder schlechter sind als deine.",
                "Each listing shows in green or red whether its values beat yours."),
    "verdict": (VerdictView, "Verdikt", "Verdict",
                "Ein Verkaufsvorschlag in einem Satz. Angebote und Suche sind eingeklappt.",
                "A selling suggestion in one sentence. Listings and search are folded."),
    "sidebar": (SidebarView, "Seitenleiste", "Sidebar",
                "Bleibt am Bildschirmrand offen und sammelt alle Checks dieser Sitzung mit Preis.",
                "Stays open at the screen edge and keeps every check of this session with its price."),
    "toast": (ToastView, "Mini-Hinweis", "Mini notice",
              "Eine Zeile neben der Maus mit Name und Preis. Schließt sich nach 4 Sekunden von selbst, „mehr“ "
              "zeigt alle Details.", "One line beside the mouse with name and price. Closes by itself after "
              "4 seconds, “more” shows every detail."),
}
SMALL_VIEWS = {"quick", "sidebar", "toast"}


def view_key(app, view=None):
    key = view or getattr(app, "prefs", {}).get("item_check_view") or DEFAULT_VIEW
    return key if key in VIEWS else DEFAULT_VIEW


def view_class(app, view=None, *, small=False):
    """The class of the chosen view. Without an item copied in game a small view gives way to the full one."""
    key = view_key(app, view)
    if key in SMALL_VIEWS and not small:
        key = FULL_VIEW
    return VIEWS[key][0]


def view_choices(language):
    """(key, name, description) of each view for the options."""
    english = language == "en"
    return tuple((key, entry[1 + english], entry[3 + english]) for key, entry in VIEWS.items())
