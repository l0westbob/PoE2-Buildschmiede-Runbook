"""What the price check views derive from the listings: the cheapest price, a selling range and each listing's
values of the chosen modifiers. Plain data, no Tk."""

from dataclasses import dataclass
import re

from poe2_item_actions import (market_default_filters, market_map_filters, market_pseudo_totals, market_trade_bounds,
                               market_weapon_filters, trade_item)

# Short names of the usual price currencies; the icon beside them shows which orb it is.
SHORT_UNITS = {"Exalted Orb": ("Erhabene", "Exalted"), "Divine Orb": ("Göttliche", "Divine"),
               "Chaos Orb": ("Chaos", "Chaos"), "Orb of Annulment": ("Annullierung", "Annulment")}
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# Listings within this share of the cheapest price count as priced like it.
ALIKE = .01
# The selling range runs from the cheapest listing to the fourth cheapest, within the cheaper half of the listings.
RANGE_DEPTH = 4


# Words a short modifier name can do without, in both languages: "+26 to Strength" names "Strength".
FILLER = {"adds", "to", "total", "increased", "zu", "fügt", "angriffen", "bis", "hinzu", "erhöhte", "erhöhter",
          "erhöhtes", "erhöhten", "insgesamt", "gesamte", "gesamter", "gesamtes", "gesamten", "gesamtem"}
# German adjectives keep the case of "zu maximalem Mana"; on a chip they read as in a heading.
SHORTER = {"maximum": "max.", "maximalem": "max.", "maximalen": "max.", "maximaler": "max.", "maximales": "max.",
           "allen": "alle", "Elementarwiderständen": "Elementarwiderstände", "Widerständen": "Widerstände",
           "Attributen": "Attribute"}
SHORT_LENGTH = 26


def short_label(text, limit=SHORT_LENGTH):
    """A modifier without its numbers and filler words, cut to `limit` characters: chips and table headings."""
    words = [SHORTER.get(word, word) for word in re.sub(r"[+-]?\d+(?:[.,]\d+)?\s*%?", " ", text).split()
             if word.casefold().strip("()") not in FILLER and word not in ("%", "+", "-", "–")]
    label = " ".join(words).rstrip(":") or text
    return label if len(label) <= limit else label[:limit - 1].rstrip() + "…"


def unit_label(currency, language):
    names = SHORT_UNITS.get(currency)
    return names[language == "en"] if names else currency


def price_text(value, language):
    """A price as players write it: whole numbers from 10, one decimal below, two below 1."""
    if value >= 10:
        text = f"{round(value):d}"
    elif value >= 1:
        text = f"{round(value, 1):g}"
    else:
        text = f"{round(value, 2):g}"
    return text.replace(".", ",") if language != "en" else text


@dataclass(frozen=True)
class PriceSummary:
    """The listings' prices in the currency of the cheapest one. `values` holds each listing's price in list order,
    None where it cannot be compared (another currency without exchange rates)."""
    count: int
    amount: float
    currency: str
    alike: int
    values: tuple

    @property
    def known(self):
        return sorted(value for value in self.values if value is not None)

    def sell_range(self):
        """(low, high): quick sale at the cheapest price, patient sale at the fourth cheapest; with few listings
        within the cheaper half, so one expensive listing does not stretch the range."""
        known = self.known
        if not known:
            return None
        return known[0], known[min(RANGE_DEPTH, (len(known) + 1) // 2) - 1]

    def next_price(self):
        """The first price above the cheapest one, None if all match."""
        return next((value for value in self.known if value > self.known[0] * (1 + ALIKE)), None)


def _rate(rates, currency):
    value = (rates or {}).get(currency)
    return float(value) if type(value) in (int, float) and value > 0 else None


def summarize_prices(prices, rates=None):
    """A PriceSummary of (amount, currency) per listing, or None without a usable price.

    With exchange rates all listings in a currency with a rate compare; without them only those in the first
    listing's currency."""
    prices = [(float(amount), currency) for amount, currency in prices
              if type(amount) in (int, float) and amount > 0 and currency]
    if not prices:
        return None
    worth = [amount * rate if (rate := _rate(rates, currency)) else None for amount, currency in prices]
    if any(value is not None for value in worth):
        cheapest = min((index for index, value in enumerate(worth) if value is not None), key=worth.__getitem__)
        amount, currency = prices[cheapest]
        unit = worth[cheapest] / amount
        values = tuple(None if value is None else value / unit for value in worth)
    else:
        currency = prices[0][1]
        values = tuple(amount if unit == currency else None for amount, unit in prices)
        amount = min(value for value in values if value is not None)
    alike = sum(value is not None and value <= amount * (1 + ALIKE) for value in values)
    return PriceSummary(len(prices), amount, currency, alike, values)


def _roll(row):
    """A modifier's value as one number: the roll, or the middle of a damage range such as "Adds 4 to 7"."""
    lower, upper = market_trade_bounds(row, 0)
    if lower is None:
        return upper
    if upper is None or upper == lower:
        return lower
    return (lower + upper) / 2


def _shown(row, value):
    """The value as the line prints it: "4–7" for a damage range, the roll otherwise."""
    numbers = NUMBER.findall(row.text)
    if row.group not in ("weapon", "map") and 1 <= len(numbers) <= 2:
        return "–".join(numbers)
    return f"{value:g}"


def _stat(ident):
    """The stat of a filter id without its kind: "explicit.stat_1" and "fractured.stat_1" are the same stat."""
    return ident.split(".", 1)[-1]


def modifier_values(gear):
    """{filter id: (number, text)} for each modifier, total and weapon value of an item, as the price check
    reads its own item. Empty when the item text is not readable."""
    listing = trade_item(gear) if gear else None
    if listing is None:
        return {}
    rows = [*market_default_filters(listing), *market_map_filters(listing), *market_weapon_filters(listing),
            *(total.row for total in market_pseudo_totals(listing))]
    values = {}
    for row in rows:
        try:
            value = _roll(row)
        except ValueError:
            continue
        if value is not None:
            values.setdefault(row.id, (value, _shown(row, value)))
    return values


def value_of(values, ident):
    """The listing's value of a filter, also when the listing has the stat as another kind (fractured …)."""
    if ident in values:
        return values[ident]
    stat = _stat(ident)
    return next((found for key, found in values.items() if _stat(key) == stat and "." in key), None)


def row_value(row):
    """The item's own value of a filter row, None without a single number."""
    try:
        return _roll(row)
    except ValueError:
        return None
