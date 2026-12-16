"""Example windows of the price check views for the tutorial. They check the ring of the price check note against
made-up listings: no search at GGG, no browser and no changed setting."""

import time
from datetime import datetime, timedelta, timezone

from poe2_build_items import item_card, rarity_color
from poe2_item_actions import TradeOffer, TradeOfferPage, trade_item
from poe2_item_actions_ui import TradeDialog
from poe2_item_check_intro import SAMPLE_ITEM
from poe2_price_summary import price_text, unit_label
from poe2_price_views import FULL_VIEW, VIEWS, SidebarView, ToastView
from plattform import place_window

# (name, maximum Mana, all Elemental Resistances, Lightning Resistance, price, currency, hours ago)
EXAMPLE_LISTINGS = (
    ("Gale Loop", 141, 14, 12, 2, "Exalted Orb", 2),
    ("Rune Band", 150, 16, 9, 3, "Exalted Orb", 30),
    ("Woe Circle", 153, 15, 14, 3, "Exalted Orb", 5),
    ("Grim Spiral", 160, 16, 12, 4, "Exalted Orb", 50),
    ("Plague Hoop", 148, 17, 15, 6, "Exalted Orb", 1),
    ("Doom Coil", 170, 17, 16, 1, "Divine Orb", 3),
)
# Divine Orbs per unit: the listings rank by value, as with the market's rates.
EXAMPLE_RATES = {"Divine Orb": 1, "Exalted Orb": 0.0157}
# Items checked before, for the sidebar's history: (item text, price, currency, minutes ago).
EXAMPLE_HISTORY = (
    ("""Item Class: Rings
Rarity: Rare
Storm Band
Sapphire Ring
--------
Item Level: 79
--------
+61 to maximum Life
+31% to Fire Resistance""", 1, "Exalted Orb", 4),
    ("""Item Class: Amulets
Rarity: Rare
Sol Beads
Lapis Amulet
--------
Item Level: 78
--------
+74 to maximum Life
+28% to Cold Resistance""", 1, "Divine Orb", 12),
)
# Listings link to the trade site, so the detailed view shows its "Trade" buttons; the example opens none.
TRADE_SITE = "https://www.pathofexile.com/trade2"


def example_offers(now=None):
    """The made-up listings of the example ring, cheapest first."""
    now = now or datetime.now(timezone.utc)
    offers = []
    for index, (name, mana, resistances, lightning, amount, currency, hours) in enumerate(EXAMPLE_LISTINGS):
        text = (SAMPLE_ITEM.replace("Doom Loop", name).replace("+153 to maximum Mana", f"+{mana} to maximum Mana")
                .replace("+16% to all", f"+{resistances}% to all")
                .replace("+12% to Lightning", f"+{lightning}% to Lightning"))
        listed = (now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        offers.append(TradeOffer(f"example-{index}", text, (), amount, currency, index % 3 != 1, TRADE_SITE, listed,
                                 index % 2 == 0))
    return tuple(offers)


def example_history(language):
    """The sidebar's history of the example: two items checked a few minutes before."""
    entries = []
    for raw, amount, currency, minutes in EXAMPLE_HISTORY:
        card = item_card(TradeDialog._copied_gear(raw), language)
        price = (f"{'from' if language == 'en' else 'ab'} {price_text(amount, language)} "
                 f"{unit_label(currency, language)}")
        entries.append((time.time() - 60 * minutes, card.title or card.base, rarity_color("rare"), price, raw,
                        card.base))
    return entries


class _ExampleApp:
    """The Runbook as an example sees it: its look and settings, but no website, market or saving."""
    website_enabled = False
    market = None

    def __init__(self, app):
        self._app = app

    def __getattr__(self, name):
        return getattr(self._app, name)

    def save_preferences(self, **_):
        """An example keeps the league and every other setting as they are."""

    def track_price_window(self, window):
        """An example is no price check: Escape and the controller's B leave it to the tutorial."""

    def price_window_closed(self):
        """Closing an example hands the keyboard to no game."""


class _Example:
    """Mixed into a view: the example ring against the made-up listings, placed beside the tutorial."""
    TAKES_FOCUS = False
    # Called by the view's "Ausführlich" button: the tutorial shows the detailed view in its place.
    on_detailed = None
    fitted = None

    def _search_offers(self, cursor=None):
        self.searched = True
        if getattr(self, "auto_job", None) is not None:
            self.window.after_cancel(self.auto_job)
            self.auto_job = None
        self._invalidate_results()
        self.offer_rates = EXAMPLE_RATES
        self._publish_offers(TradeOfferPage(example_offers(), None))
        self._status(self.text("Beispiel mit erfundenen Angeboten.", "Example with made-up listings."))

    def _open_browser(self, uri):
        self._status(self.text("Im Beispiel öffnen Trade und Crafter keine Website.",
                               "In the example, Trade and Crafter open no website."))
        return False

    def _open_full(self, view=FULL_VIEW, *, close=True):
        if self.on_detailed is not None:
            # After the click, from the tutorial: the handler closes this window, whose button is still running.
            self.parent.after_idle(self.on_detailed)

    def _countdown(self, started=None):
        """The example notice stays while the tutorial shows it."""

    def _fit_height(self):
        """The tutorial sizes the example."""
        self.fit_job = None

    def _show(self, owner):
        """The tutorial lays the example out and places it beside itself."""
        self.centered_at = None

    @property
    def widest(self):
        """The width of the widest view, which the tutorial keeps free beside itself."""
        return max(self.px(entry[0].WIDTH) for entry in VIEWS.values())

    def fit(self, room=None):
        """Lay the example out for `room` pixels of width; returns the (width, height) it takes."""
        window, px = self.window, self.px
        if isinstance(self, ToastView):
            if self.fitted is None:
                window.update_idletasks()
                width = max(px(260), self.form.winfo_reqwidth())
                self.canvas.itemconfigure(self.contents, width=width)
                window.update_idletasks()
                self.canvas.configure(height=self.form.winfo_reqheight(), width=width)
                self.fitted = (width, self.form.winfo_reqheight())
            return self.fitted
        width = px(self.WIDTH)
        if room is not None:
            # Narrower beside a tutorial on a small screen, but never squeezed below a usable width.
            width = min(width, max(room, px(380)))
        if self.fitted is None or self.fitted[0] != width:
            self.canvas.itemconfigure(self.contents, width=max(1, width - 2))
            window.update_idletasks()
            self.canvas.configure(height=max(1, self.body.winfo_reqheight()))
            window.update_idletasks()
            self.fitted = (width, self.content.winfo_reqheight())
        return self.fitted

    def place(self, x, y, width, height):
        window = self.window
        place_window(window, x, y, width, height)
        window.attributes("-topmost", True)
        if window.state() == "withdrawn":
            window.deiconify()
            if not isinstance(self, ToastView):
                self.looks.dress(window, caption=self.colors.bar)


def example_class(view, language):
    """The class of the view, searching the made-up listings."""
    base = VIEWS[view][0]
    namespace = {}
    if issubclass(base, SidebarView):
        # Its own history: the example adds nothing to the checks of the session.
        namespace["history"] = example_history(language)
    return type(f"{base.__name__}Example", (_Example, base), namespace)


def open_example(parent, theme, language, px, app, view, *, on_detailed=None):
    """The window of the view with the example ring and its listings, still hidden; returns its dialog.
    fit() lays it out, place() shows it."""
    gear = TradeDialog._copied_gear(SAMPLE_ITEM)
    dialog = example_class(view, language)(parent, trade_item(gear), theme, language, px, _ExampleApp(app),
                                           item_card(gear, language), gear=gear, checked=True, raw=SAMPLE_ITEM)
    dialog.on_detailed = on_detailed
    dialog.window.title("Example · Check item" if language == "en" else "Beispiel · Item prüfen")
    dialog.search_button.invoke()
    return dialog
