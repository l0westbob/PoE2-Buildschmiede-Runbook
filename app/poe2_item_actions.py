"""Item clipboard interoperability and official Path of Exile 2 trade searches."""

from collections import defaultdict
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from functools import lru_cache
import base64
import gzip
from http.client import HTTPSConnection, HTTPException
import json
from math import ceil, isfinite
from pathlib import Path
import re
from threading import Lock, Thread
from time import monotonic, sleep
from urllib.parse import quote, urlencode

from poe2_affix_catalog import AffixFilters, profile_keys
from poe2_build_items import (NUMBERS, RANGE, RARITY_HEADER, RUNE_LINE, SECTIONS, SOCKET_LINE,
                              _gear_data, _items, _parsed_source, _socketed_lines, canonical_base, game_base, imported_runes,
                              item_card)
from poe2_item_craft import english_imported_stats
from poe2_lexicon import catalogue, german_stat_translations
from poe2_overlay_version import BUILD_LABEL
from poe2_trade_interest import key_modifier, preselected


TRADE_HOST = "www.pathofexile.com"
TRADE_SITE = f"https://{TRADE_HOST}/trade2/search/poe2"
TRADE_LEAGUE_PATH = "/api/trade2/data/leagues"
TRADE_SEARCH_PATH = "/api/trade2/search/poe2"
TRADE_FETCH_PATH = "/api/trade2/fetch"
MARKET_PRICE_UNITS = ("exalted", "divine", "chaos", "annul")
# Official Trade options: seller status, listing age and rarity.
MARKET_STATUSES = ("securable", "available", "onlineleague", "online", "any")
MARKET_LISTED = ("1hour", "3hours", "12hours", "1day", "3days", "1week", "2weeks", "1month", "2months")
MARKET_RARITIES = ("normal", "magic", "rare", "unique", "nonunique")
# Prefixes and suffixes each rarity can hold.
AFFIX_LIMITS = {"normal": 0, "magic": 1, "rare": 3}
# Item states the game prints on their own line; each is also a Trade filter (misc_filters).
# "Fractured Item" closes an item with fractured modifiers (ClientStrings ItemPopupFracturedItem).
MARKET_STATES = {"corrupted": ("Corrupted", "Verderbt"), "twice_corrupted": ("Twice Corrupted", "Doppelt verderbt"),
                 "sanctified": ("Sanctified", "Geheiligt"),
                 "fractured_item": ("Fractured Item", "Brüchiger Gegenstand")}
STATE_LINES = {name.casefold(): key for key, names in MARKET_STATES.items() for name in names}
# A corrupted item is searched among corrupted listings, any other among uncorrupted ones: a corrupted listing has
# had its gamble and sells for less (or more) than an item that still has it ahead.
CORRUPTION_STATES = ("corrupted", "twice_corrupted")
# Modifier headers of advanced item text (Ctrl+Alt+C), e.g. { Präfix-Modifikator "Blauer" (Level: 4) — Mana }.
ADVANCED_HEADER = re.compile(r'^\{\s*(?P<kind>[^"{}()—]+?)\s*(?:"(?P<name>[^"{}]*)"\s*)?'
                             r'(?:\((?:Level|Tier|Stufe):\s*\d+\)\s*)?(?:\((?:Rang|Rank):\s*\d+\)\s*)?(?:—[^{}]*)?\}$')
ROLL = re.compile(r"(?P<value>[+-]?\d+(?:\.\d+)?)(?:\((?P<low>[+-]?\d+(?:\.\d+)?)\s*[-–—]\s*(?P<high>[+-]?\d+(?:\.\d+)?)\))?")
MAX_OFFER_BYTES = 2_000_000
# GGG's search returns up to 100 listing IDs; one fetch reads ten of them.
OFFER_PAGE_SIZE = 10
MAX_OFFER_IDS = 100
# With exchange rates, "all currencies" lists by value. GGG's own Exalted equivalent ranked 1 Chaos before every
# Exalted listing on 13.12.2026 while 1 Chaos was worth about four Exalted Orbs, so a second search for Exalted and
# Divine prices brings the listings GGG ranks too far back. A search that returns at most two pages is read whole.
RANKED_EXTRA = "exalted_divine"
RANKED_WHOLE = 2 * OFFER_PAGE_SIZE
# Search IDs are base64 text since 1.0 (H4sI…), listing IDs 64 hex digits.
TRADE_SEARCH_ID = re.compile(r"[A-Za-z0-9+/=_-]{1,2048}")
TRADE_LISTED = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z")
TRADE_LISTING_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
# Longest pause before a request that GGG's limits still allow; a longer one answers "busy".
TRADE_WAIT = 2.0
# Share of each GGG limit the Runbook uses. Four fifths, Fabi's choice of 13.12.2026: a check over all currencies
# costs two searches, so 24 of GGG's 30 searches in five minutes allow 12 checks and leave 6 for the trade site in
# the browser. GGG's answers count the browser's searches too, and a window GGG counted full is waited out, which
# keeps its penalties (30 minutes for 30 searches in 5 minutes) away.
TRADE_BUDGET = 0.8
# Added to every window: GGG counts a request when it arrives, a little after it left here.
TRADE_LATENCY = 1.0
# Pause after a failed answer without Retry-After: 401/403 can mean a block, 5xx maintenance or overload.
TRADE_BACKOFF = {401: 300, 403: 300}
TRADE_SERVER_BACKOFF = 60
# Price IDs of the Trade API and the names the market art knows them by.
TRADE_CURRENCIES = {
    "exalted": "Exalted Orb", "divine": "Divine Orb", "chaos": "Chaos Orb", "annul": "Orb of Annulment",
    "alch": "Orb of Alchemy", "regal": "Regal Orb", "vaal": "Vaal Orb", "mirror": "Mirror of Kalandra",
    "chance": "Orb of Chance", "artificers": "Artificer's Orb", "transmute": "Orb of Transmutation",
    "aug": "Orb of Augmentation",
}
# Keyword markup of the Trade API: [Resistances|Cold Resistance] reads "Cold Resistance", [Quality] "Quality".
TRADE_MARKUP = re.compile(r"\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]|<<[^<>]*>>")
TRADE_FRAMES = {0: "Normal", 1: "Magic", 2: "Rare", 3: "Unique", 9: "Relic"}
# Without GGG's live list: the 1.0 launch league from 11 December 2026. The live list replaces it once it loads.
OFFLINE_TRADE_LEAGUES = ("Conquerors of Wraeclast", "HC Conquerors of Wraeclast", "Standard", "Hardcore")
TRADE_STATS = Path(__file__).with_name("poe2_trade_stats.json.gz")
# GGG's German Trade texts under the same ids (tools/import_trade_stats.py --language de).
TRADE_STATS_DE = Path(__file__).with_name("poe2_trade_stats_de.json.gz")
RARITIES = {"normal": "Normal", "magic": "Magic", "rare": "Rare", "unique": "Unique", "relic": "Relic"}
GAME_TAG = re.compile(r" (?P<tag>\((?:implicit|enchant|rune|fractured|crafted|desecrated|mutated)\))$")
NUMERIC = re.compile(r"[+-]?\d+(?:\.\d+)?")
LOCAL_NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)?")
DECIMAL_COMMA = re.compile(r"\d,\d")
ADVANCED_ROLL = re.compile(r"(?<=\d)" + RANGE.pattern)
TRADE_CATEGORY = {
    "Amulet": "accessory.amulet", "Belt": "accessory.belt", "Ring": "accessory.ring",
    "Body Armour": "armour.chest", "Helmet": "armour.helmet", "Gloves": "armour.gloves",
    "Boots": "armour.boots", "Shield": "armour.shield", "Focus": "armour.focus",
    "Buckler": "armour.buckler", "Quiver": "armour.quiver",
    "Bow": "weapon.bow", "Crossbow": "weapon.crossbow", "Claw": "weapon.claw",
    "Dagger": "weapon.dagger", "Spear": "weapon.spear", "Flail": "weapon.flail",
    "Talisman": "weapon.talisman", "Staff": "weapon.staff", "Quarterstaff": "weapon.warstaff",
    "Warstaff": "weapon.warstaff", "Wand": "weapon.wand", "Sceptre": "weapon.sceptre",
    "One Hand Sword": "weapon.onesword", "One Hand Axe": "weapon.oneaxe", "One Hand Mace": "weapon.onemace",
    "Two Hand Sword": "weapon.twosword", "Two Hand Axe": "weapon.twoaxe", "Two Hand Mace": "weapon.twomace",
    "Charm": "flask.charm", "Life Flask": "flask.life", "Mana Flask": "flask.mana", "Jewel": "jewel",
}
# Endgame items by the kind of their base record (poe2_build_items.ENDGAME_BASES and the catalogue). Keys, coins and
# fragments keep no category: their Trade search goes by the exact base.
ENDGAME_CATEGORY = {"tablet": "map.tablet", "waystone": "map.waystone", "relic": "sanctum.relic", "barya": "map.barya"}
# Categories whose search starts on the item's own base rather than on every base of its class.
OWN_BASE_FIRST = frozenset({"map.tablet", "map.waystone", "map.barya"})
MARKET_CLASS_NAMES = {
    "accessory.amulet": ("Amulette", "amulets"), "accessory.belt": ("Gürtel", "belts"),
    "accessory.ring": ("Ringe", "rings"), "armour.chest": ("Körperrüstungen", "body armours"),
    "armour.helmet": ("Helme", "helmets"), "armour.gloves": ("Handschuhe", "gloves"),
    "armour.boots": ("Stiefel", "boots"), "armour.shield": ("Schilde", "shields"),
    "armour.focus": ("Fokusse", "foci"), "armour.buckler": ("Faustschilde", "bucklers"),
    "armour.quiver": ("Köcher", "quivers"), "weapon.bow": ("Bögen", "bows"),
    "weapon.crossbow": ("Armbrüste", "crossbows"), "weapon.claw": ("Klauen", "claws"),
    "weapon.dagger": ("Dolche", "daggers"), "weapon.spear": ("Speere", "spears"),
    "weapon.flail": ("Flegel", "flails"), "weapon.talisman": ("Talismane", "talismans"),
    "weapon.staff": ("Stäbe", "staves"), "weapon.warstaff": ("Kampfstäbe", "quarterstaves"),
    "weapon.wand": ("Zauberstäbe", "wands"), "weapon.sceptre": ("Zepter", "sceptres"),
    "weapon.onesword": ("Einhandschwerter", "one hand swords"), "weapon.oneaxe": ("Einhandäxte", "one hand axes"),
    "weapon.onemace": ("Einhandstreitkolben", "one hand maces"),
    "weapon.twosword": ("Zweihandschwerter", "two hand swords"), "weapon.twoaxe": ("Zweihandäxte", "two hand axes"),
    "weapon.twomace": ("Zweihandstreitkolben", "two hand maces"), "flask.charm": ("Phiolen", "charms"),
    "flask.life": ("Lebensfläschchen", "life flasks"), "flask.mana": ("Manafläschchen", "mana flasks"),
    "jewel": ("Juwelen", "jewels"), "map.tablet": ("Tafeln", "tablets"), "map.waystone": ("Wegsteine", "waystones"),
    "sanctum.relic": ("Relikte", "relics"), "map.barya": ("Barya", "barya"),
}
EQUIPMENT_FILTERS = {"Armour": "ar", "Evasion Rating": "ev", "Evasion": "ev", "Energy Shield": "es",
                     "Spirit": "spirit", "Block Chance": "block"}
PSEUDO_PATTERNS = {
    "# to maximum life": "+# total maximum Life",
    "# to maximum mana": "+# total maximum Mana",
    "# to strength": "+# total Strength",
    "# to dexterity": "+# total Dexterity",
    "# to intelligence": "+# total Intelligence",
    "#% to fire resistance": "+#% total Elemental Resistance",
    "#% to cold resistance": "+#% total Elemental Resistance",
    "#% to lightning resistance": "+#% total Elemental Resistance",
    "#% to all elemental resistances": "+#% total Elemental Resistance",
}


def trade_league_name(value):
    name = value.strip() if isinstance(value, str) else ""
    return name if len(name) <= 100 and name.isprintable() else ""


def _download_trade_leagues():
    """Read public trade league IDs in the order shown by the PoE2 trade site."""
    limit = 64 * 1024
    try:
        with closing(HTTPSConnection(TRADE_HOST, timeout=4)) as connection:
            connection.request("GET", TRADE_LEAGUE_PATH, headers={
                "Accept": "application/json", "User-Agent": f"Buildschmiede Runbook/{BUILD_LABEL}",
            })
            response = connection.getresponse()
            if response.status != 200:
                return ()
            body = response.read(limit + 1)
        if len(body) > limit:
            return ()
        data = json.loads(body)
    except (OSError, HTTPException, ValueError, RecursionError):
        return ()
    if not isinstance(data, dict) or not isinstance(data.get("result"), list):
        return ()
    return tuple(dict.fromkeys(name for row in data["result"]
                               if isinstance(row, dict) and row.get("realm") == "poe2"
                               and (name := trade_league_name(row.get("id")))))


class TradeLeagues:
    """Refresh once in the background and reuse the last list for every dialog."""

    def __init__(self):
        self._leagues = OFFLINE_TRADE_LEAGUES
        self.live = False  # True once GGG's list arrived: then a missing league has really ended
        self._refresh_at = 0
        self._pending = False
        self._lock = Lock()

    def snapshot(self, *, refresh=False):
        with self._lock:
            start = refresh and not self._pending and monotonic() >= self._refresh_at
            self._pending = self._pending or start
            result = self._leagues, self._pending
        if start:
            Thread(target=self._refresh, daemon=True).start()
        return result

    def _refresh(self):
        leagues = _download_trade_leagues()
        with self._lock:
            if leagues:
                self._leagues = leagues
                self.live = True
            self._refresh_at = monotonic() + (3600 if leagues else 900)
            self._pending = False


trade_leagues = TradeLeagues()


def _raw_item(gear):
    raw = gear.get("sourceText")
    return raw.strip().replace("\r\n", "\n") if isinstance(raw, str) else ""


@lru_cache(maxsize=1)
def _english_stat_patterns():
    reverse = defaultdict(dict)
    general = catalogue()["germanRollPatterns"]
    for english, german in general.items():
        if english.count("#") == german.count("#"):
            reverse[_comparison_text(german)][_comparison_text(english)] = english
    for english, german in german_stat_translations().items():
        if RANGE.search(english) and RANGE.search(german):
            if len(RANGE.findall(english)) != len(RANGE.findall(german)):
                continue
            english, german = RANGE.sub("#", english), RANGE.sub("#", german)
        if english.count("#") == german.count("#"):
            reverse[_comparison_text(german)][_comparison_text(english)] = english
    return {german: next(iter(options.values())) for german, options in reverse.items() if len(options) == 1}


def _known_english_stat(line, patterns):
    if RANGE.search(line):
        return line
    if known := patterns.get(_comparison_text(line)):
        return known
    template = patterns.get(_comparison_text(LOCAL_NUMBER.sub("#", line)))
    rolls = LOCAL_NUMBER.findall(line)
    if not template or template.count("#") != len(rolls):
        return line
    values = iter(rolls)

    def substitute(match):
        value = next(values).replace(",", ".")
        return "+" + value if match[0].startswith("+") and value[0] not in "+-" else value

    return re.sub(r"\+?#", substitute, template)


def _english_sections(gear, card, base):
    raw = _raw_item(gear)
    if not raw:
        sections = dict(card.sections)
        return {key: list(sections.get(labels[1], ())) for key, labels in SECTIONS.items()}
    lines = []
    header_group = ""
    for line in raw.splitlines():
        plain = line.strip()
        if header := ADVANCED_HEADER.match(plain):
            header_group = _header_traits(header["kind"])[1]
        elif not plain or plain.startswith(("--", "{")):
            header_group = ""
        state = STATE_LINES.get(plain.casefold())
        if re.fullmatch(r"[^{}:]+:", plain) or state in ("sanctified", "fractured_item"):
            # Section captions such as "Anforderungen:" and states the item card does not list are no modifiers.
            continue
        if state == "twice_corrupted":
            line = "Corrupted"
        elif match := GAME_TAG.search(line):
            # The older PoB exporter uses braces; character clipboard text uses suffixes.
            line = "{" + match["tag"][1:-1] + "}" + line[:match.start()]
        elif header_group in ("implicit", "enchant", "rune") and not header:
            # Advanced item text names the kind in the header above the line.
            line = "{" + header_group + "}" + line
        lines.append(line)
    normalized = {**gear, "sourceText": "\n".join(lines)}
    affixes = []
    groups = _parsed_source(normalized, card.title, base, affix_rows=affixes)
    german = re.search(r"^Seltenheit:", raw, re.M | re.I)
    verified = english_imported_stats(normalized, affixes) if german else {}
    if german:
        patterns = _english_stat_patterns()
        for key in ("explicit", "desecrated", "implicit", "rune", "enchant"):
            for line in groups[key]:
                # Lines the affix import did not see go through the roll patterns. A recognised affix can come
                # back in German with a decimal comma ("+3,05% zu kritischer Trefferchance"); the patterns
                # translate it too. Other recognised German lines, such as tablet mods, keep their text and find
                # GGG's German stat later.
                known = verified.get((key, line))
                if known is None or (known == line and DECIMAL_COMMA.search(line)):
                    verified[(key, line)] = _known_english_stat(line, patterns)
            groups[key] = [verified.get((key, line), line) for line in groups[key]]
    for _, group, line, tags in affixes:
        flag = next((tag for tag in tags if tag in ("crafted", "fractured", "mutated")), None)
        canonical = verified.get((group, line), line)
        if flag and group == "explicit" and canonical in groups[group]:
            groups[group].remove(canonical)
            groups[flag].append(canonical)
    groups["rune"].extend(_socketed_lines(gear, imported_runes(gear)))
    return groups


def item_clipboard_text(gear):
    """Keep original English item text when available, or emit a PoB clipboard item."""
    raw = _raw_item(gear)
    header = RARITY_HEADER.search(raw)
    if header and header[0].startswith("Rarity:") and header[1].casefold() in RARITIES and (
            not gear.get("editedImport") and not gear.get("socketed")):
        prefix = raw[:header.start()].strip()
        if not prefix or (prefix.startswith("Item Class:") and "\n" not in prefix):
            return raw

    card = item_card(gear, "en")
    base = game_base(card.base or card.title)
    base_record = _gear_data()["bases"].get(base, {})
    if not base or (not base_record and base not in _items()):
        return ""

    groups = _english_sections(gear, card, base)
    modifier_groups = ("explicit", "implicit", "enchant", "rune", "desecrated", "crafted", "fractured", "mutated")
    lines = [line for group in modifier_groups for line in groups.get(group, ()) if not RUNE_LINE.match(line)]
    if any(RANGE.search(line) or "#" in line for line in lines):
        return ""  # A catalogue roll range is insufficient to export a concrete item.
    rarity = card.rarity
    if rarity == "unknown" and raw and not header and not gear.get("rarity"):
        first_line = raw.split("\n", 1)[0].strip()
        if canonical_base(first_line) == base and lines and all(_known_guide_stat(line) for line in lines):
            # Game build exports give the base and exact mod values but omit the original rarity.
            rarity = base_record.get("rarity")
    if rarity not in RARITIES:
        return ""
    result = [f"Rarity: {RARITIES[rarity]}"]
    if rarity in ("rare", "unique", "relic"):
        result.extend([card.title, base])
    else:
        result.append(base)

    properties = []
    for line in groups.get("properties", ()):
        if not line.startswith(("Item Level:", "Rune:")) and (
                not gear.get("editedImport") or line.startswith("Quality:")):
            properties.append(line)
    if properties:
        result.extend(["--------", *properties])
    requirements = []
    attributes = []
    for line in groups.get("requirements", ()):
        for word, internal, short in (("Level", "LevelReq", "Level"), ("Strength", "StrReq", "Str"),
                                      ("Dexterity", "DexReq", "Dex"), ("Intelligence", "IntReq", "Int")):
            if re.fullmatch(rf"(?:{word} |{internal}: )\d+", line):
                amount = line.rsplit(" ", 1)[1]
                attributes.append(f"Level {amount}" if short == "Level" else f"{amount} {short}")
                break
        else:
            if line.startswith(("Requires ", "Requires:")):
                requirements.append(line.replace("Requires ", "Requires: ", 1))
    if attributes and not requirements:
        requirements.append("Requires: " + ", ".join(attributes))
    if requirements:
        result.extend(["--------", *requirements])

    runes = imported_runes(gear)
    socketed = gear.get("socketed")
    socketed = socketed if isinstance(socketed, (list, tuple)) else ()
    sockets = SOCKET_LINE.search(raw)
    socket_values = sockets[1] if sockets else ""
    socket_count = max(socket_values.count("S"), len(runes), len(socketed))
    if socket_count > socket_values.count("S"):
        socket_values = " ".join("S" for _ in range(socket_count))
    if socket_values:
        result.extend(["--------", f"Sockets: {socket_values}"])
        for index in range(socket_values.count("S")):
            name = runes[index] if index < len(runes) else ""
            selected = socketed[index] if index < len(socketed) and isinstance(socketed[index], dict) else {}
            if name != "?":
                result.append(f"Rune: {name or selected.get('name') or 'None'}")
    level = next((line for line in groups.get("properties", ()) if line.startswith("Item Level: ")), "")
    if not level and type(gear.get("level")) is int:
        level = f"Item Level: {gear['level']}"
    if level:
        result.extend(["--------", level])
    for group, suffix in (("enchant", " (enchant)"), ("rune", " (rune)"), ("implicit", " (implicit)")):
        modifiers = [line + suffix for line in groups.get(group, ()) if not RUNE_LINE.match(line)]
        if modifiers:
            result.extend(["--------", *modifiers])
    modifiers = [line + (f" ({group})" if group != "explicit" else "")
                 for group in ("explicit", "desecrated", "crafted", "fractured", "mutated")
                 for line in groups.get(group, ())]
    if modifiers:
        result.extend(["--------", *modifiers])
    if groups.get("status"):
        result.extend(["--------", *groups["status"]])
    return "\n".join(result)


def _stat_template(value):
    return " ".join(NUMBERS.sub("#", value).casefold().replace("+#", "#").split())


@lru_cache(maxsize=1)
def _gear_stat_templates():
    return {_stat_template(line) for family in _gear_data()["tiers"].values()
            for tier in family.values() for line in tier}


def _known_guide_stat(line):
    template = _stat_template(line)
    return template in _gear_stat_templates() or template in _trade_stats()


def _comparison_text(value):
    return re.sub(r"\+(?=[#\d])", "", " ".join(value.casefold().split()))


@lru_cache(maxsize=2048)
def _trade_matcher(template):
    return re.compile(re.escape(_comparison_text(template)).replace(r"\#", NUMERIC.pattern))


@lru_cache(maxsize=1)
def _trade_stats():
    index = defaultdict(dict)
    try:
        with gzip.open(TRADE_STATS, "rt", encoding="utf-8") as file:
            stats = json.load(file)["stats"]
    except (OSError, ValueError, KeyError):
        return index
    for ident, name in stats:
        entries = index[_stat_template(name)]
        group = ident.split(".", 1)[0]
        entries[group] = (*entries.get(group, ()), (ident, name))
    return index


@lru_cache(maxsize=1)
def _trade_stat_names():
    try:
        with gzip.open(TRADE_STATS, "rt", encoding="utf-8") as file:
            return {ident: name for ident, name in json.load(file)["stats"]}
    except (OSError, ValueError, KeyError):
        return {}


def trade_stat_name(ident):
    """English Trade text of a filter id such as explicit.stat_3372524247, or "" if unknown."""
    return _trade_stat_names().get(ident.partition("|")[0], "")


@dataclass(frozen=True)
class TradeFilter:
    id: str
    text: str
    value: str = ""
    group: str = "stat"
    selected: bool = False
    alternatives: tuple[str, ...] = ()
    inverted: bool = False
    # The printed lines a row sums when several modifiers give the same stat (rarity as prefix and suffix).
    sources: tuple[str, ...] = ()
    # Search only a minimum: on tablets, waystones and relics more is always better (AT_LEAST_CATEGORIES).
    at_least: bool = False


@dataclass(frozen=True)
class TradeItem:
    title: str
    base: str
    category: str
    unique: str
    filters: tuple[TradeFilter, ...]
    unmatched: int
    league: str
    market_modifiers: tuple[tuple[str, str], ...] | None = None
    item_level: int | None = None
    required_level: int | None = None
    rarity: str = ""
    # "corrupted", "twice_corrupted", "sanctified" and "fractured_item" as the item text states them.
    states: tuple[str, ...] = ()
    # (group, side, affix name, corrupted, line) for each modifier line below an advanced header.
    headers: tuple[tuple[str, str, str, bool, str], ...] = ()
    # "Prefix" or "Suffix" once per affix header of advanced text: a hybrid affix of two lines is one affix.
    affixes: tuple[str, ...] = ()
    # Rune sockets, quality in percent (None without a quality line) and rune names an imported item states.
    sockets: int = 0
    quality: int | None = None
    rune_names: tuple[str, ...] = ()
    # Weapon DPS as GGG's Trade API indexes it, ((filter, value), ...) for "dps", "pdps" and "edps"; see _weapon_dps.
    dps: tuple[tuple[str, str], ...] = ()
    # A waystone's properties as GGG's map filters, ((filter, value), ...); see MAP_FILTERS.
    map_values: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class SocketedRune:
    """A rune, soul core or idol in the item's sockets and the rune lines it gives; ident "" if no single one fits."""
    ident: str
    name: str
    german: str
    icon: str
    lines: tuple[str, ...]
    count: int = 1


def _header_traits(kind):
    """Side, modifier group and corruption named by an advanced modifier header."""
    text = kind.casefold()
    side = "Prefix" if "präfix" in text or "prefix" in text else "Suffix" if "suffix" in text else ""
    group = ("implicit" if "implizit" in text or "implicit" in text else
             "enchant" if any(word in text for word in ("verstärkung", "enhancement", "verzauber", "enchant")) else
             "rune" if "rune" in text else "explicit")
    return side, group, "verderb" in text or "corrupt" in text


def market_item_states(text):
    """Trade states of an item text: twice corrupted stands in for corrupted."""
    found = {STATE_LINES[line.strip().casefold()] for line in text.splitlines() if line.strip().casefold() in STATE_LINES}
    if "twice_corrupted" in found:
        found.discard("corrupted")
    return tuple(state for state in MARKET_STATES if state in found)


def market_corruption_scope(item, both=False):
    """(states, uncorrupted) for market_search_payload: a corrupted item's state, or uncorrupted listings only.

    `both` widens the search to corrupted and uncorrupted listings alike."""
    if both:
        return (), False
    states = tuple(state for state in item.states if state in CORRUPTION_STATES)
    return states, not states


def _advanced_headers(raw):
    """(group, side, affix name, corrupted, line) for the modifier lines of advanced item text."""
    rows, current = [], None
    for line in raw.splitlines():
        line = line.strip()
        if header := ADVANCED_HEADER.match(line):
            current = (*_header_traits(header["kind"]), (header["name"] or "").strip())
        elif not line or line.startswith(("--", "{")):
            current = None
        elif current:
            side, group, corrupted, name = current
            rows.append((group, side, name, corrupted, GAME_TAG.sub("", line)))
    return tuple(rows)


def _advanced_affixes(raw):
    """The side of each prefix and suffix header of advanced item text, in order."""
    return tuple(side for line in raw.splitlines() if (header := ADVANCED_HEADER.match(line.strip()))
                 and (side := _header_traits(header["kind"])[0]))


def _trade_category(base):
    record = _items().get(base, {})
    base_record = record.get("item", {})
    kind = base_record.get("type") or _gear_data()["bases"].get(base, {}).get("type")
    if kind == "Staff" and base_record.get("subType") == "Warstaff":
        kind = "Warstaff"
    return TRADE_CATEGORY.get(kind, "") or ENDGAME_CATEGORY.get(record.get("kind"), "")


def _item_levels(gear, groups):
    """Item level and level requirement from game, website or Path of Building item text."""
    item_level = next((int(match[1]) for line in groups.get("properties", ())
                       if (match := re.fullmatch(r"Item Level: (\d+)", line))), None)
    if item_level is None and type(gear.get("level")) is int:
        item_level = gear["level"]
    required = None
    for line in groups.get("requirements", ()):
        if match := re.fullmatch(r"(?:LevelReq: |Level:? )(\d+)", line) or re.match(
                r"Requir(?:es|ements):? (?:Level|Stufe):? (\d+)\b", line):
            required = int(match[1])
            break
    return item_level, required


def item_levels(gear):
    """Levels of a listed item; unknown values are None."""
    card = item_card(gear, "en")
    base = game_base(card.base or card.title)
    return _item_levels(gear, _english_sections(gear, card, base)) if base else (None, None)


def trade_item(gear):
    card = item_card(gear, "en")
    base = game_base(card.base or card.title)
    if not base or (base not in _gear_data()["bases"] and base not in _items()):
        return None
    category = _trade_category(base)
    unique = card.title if card.rarity in ("unique", "relic") else ""
    if unique and card.title not in _gear_data()["uniques"] and _items().get(card.title, {}).get("kind") != "unique":
        unique = ""
    groups = _english_sections(gear, card, base)
    filters = []
    seen = set()
    if _raw_item(gear) and not gear.get("editedImport"):
        for line in groups.get("properties", ()):
            prop, sep, value = line.partition(": ")
            filter_id = EQUIPMENT_FILTERS.get(prop)
            match = NUMERIC.match(value)
            if sep and filter_id and match and filter_id not in seen:
                filters.append(TradeFilter(filter_id, line, match[0], "equipment", True))
                seen.add(filter_id)

    defined = _trade_stats()
    unmatched = 0
    pseudo_totals = defaultdict(Decimal)
    matched = []
    market_modifiers = []
    for group in ("explicit", "implicit", "enchant", "rune", "desecrated", "crafted", "fractured", "mutated"):
        for line in groups.get(group, ()):
            if RUNE_LINE.match(line) or _comparison_text(line) in ITEM_DESCRIPTIONS:
                continue
            market_modifiers.append((group, line))
            if RANGE.search(line):
                unmatched += 1
                continue
            key = _stat_template(line)
            candidates = defined.get(key, {})
            text = _comparison_text(line)
            ids = {ident for ident, name in candidates.get("explicit" if group == "mutated" else group, ())
                   if _trade_matcher(name).fullmatch(text)}
            values = NUMERIC.findall(line)
            value = values[0] if len(values) == 1 and Decimal(values[0]) > 0 else ""
            pseudo = PSEUDO_PATTERNS.get(key)
            if pseudo and value and group in ("explicit", "implicit", "desecrated", "crafted", "fractured", "mutated"):
                pseudo_totals[pseudo] += Decimal(value) * (3 if key == "#% to all elemental resistances" else 1)
            if len(ids) != 1:
                unmatched += 1
                continue
            ident = ids.pop()
            if ident not in seen:
                matched.append((TradeFilter(ident, line, value), pseudo))
                seen.add(ident)

    pseudo_enabled = set()
    for name, value in pseudo_totals.items():
        ids = [ident for ident, template in defined.get(_stat_template(name), {}).get("pseudo", ())
               if _comparison_text(template) == _comparison_text(name)]
        if len(ids) == 1:
            sign = "%" if "%" in name else ""
            display = name.replace("#" + sign, f"{value:f}{sign}")
            filters.append(TradeFilter(ids[0], display, str(value), selected=True))
            pseudo_enabled.add(name)
    for row, pseudo in matched:
        # Prefer aggregate targets where available, with a few distinct modifiers as defaults.
        selected = not unique and pseudo not in pseudo_enabled and sum(f.selected for f in filters) < 8
        filters.append(TradeFilter(row.id, row.text, row.value, selected=selected))

    raw = _raw_item(gear)
    league = re.search(r"^League: ([^\r\n]+)", raw, re.M)
    # Catalogue and PoB items carry their state among the status lines of the card.
    states = market_item_states(raw or "\n".join(groups.get("status", ())))
    sockets = _item_sockets(gear, groups)
    # Only the game's own copy states the weapon's damage with its modifiers; catalogue and PoB items name the base's.
    # A fractured item still takes quality; corrupted, sanctified and mirrored ones no longer change.
    fixed = any(state != "fractured_item" for state in states) or "Mirrored" in groups.get("status", ())
    dps = (_weapon_dps(groups, sockets["quality"], fixed)
           if raw and not gear.get("editedImport") and category.startswith("weapon.") else ())
    return TradeItem(card.title, base, category, unique, tuple(filters), unmatched,
                     league[1].strip() if league else "", tuple(market_modifiers), *_item_levels(gear, groups),
                     rarity=card.rarity if card.rarity in RARITIES else "", states=states,
                     headers=_advanced_headers(raw), affixes=_advanced_affixes(raw), **sockets, dps=dps,
                     map_values=_map_values(groups) if category == "map.waystone" else ())


def _map_values(groups):
    """((filter, value), ...) of a waystone's properties ("Waystone Drop Chance: +75% (augmented)")."""
    labels = {english.casefold(): key for key, english, _ in MAP_FILTERS}
    values = {}
    for line in groups.get("properties", ()):
        label, _, value = line.partition(": ")
        if (key := labels.get(label.casefold())) and key not in values and (match := NUMERIC.search(value)):
            values[key] = match[0].lstrip("+")
    return tuple((key, values[key]) for key, _, _ in MAP_FILTERS if key in values)


# Weapon damage lines of the item text; elemental damage reads "27-36 (fire), 9-13 (cold)", large rolls "414-1,043".
WEAPON_ELEMENTS = ("Elemental Damage", "Fire Damage", "Cold Damage", "Lightning Damage")
DAMAGE_RANGE = re.compile(r"(\d[\d,.]*)\s*[-–—]\s*(\d[\d,.]*)")
CENT = Decimal("0.01")


def _damage_ranges(value):
    """(low, high) of each damage range in a property value; thousands separators of either language drop out."""
    ranges = []
    for part in re.split(r",\s+", value):
        if match := DAMAGE_RANGE.search(part):
            ranges.append(tuple(Decimal(re.sub(r"[,.]", "", number)) for number in match.groups()))
    return ranges


def _weapon_dps(groups, quality, fixed):
    """((filter, value), ...) of total, physical and elemental DPS as GGG's Trade API indexes them.

    Checked against ten listings on 13.12.2026: GGG counts physical damage at 20% quality unless the item has more or
    can no longer change (corrupted, sanctified, mirrored), uniques included. Quality multiplies the damage on its own;
    GGG rounds low and high damage to whole numbers first. Elemental damage takes no quality. Chaos damage is left out:
    whether GGG's total counts it is unchecked, and leaving it out keeps the item's own peers in the search."""
    properties = {}
    for line in groups.get("properties", ()):
        key, separator, value = line.partition(": ")
        if separator:
            properties.setdefault(key, value)
    speed = LOCAL_NUMBER.search(properties.get("Attacks per Second", ""))
    if not speed:
        return ()
    speed = Decimal(speed[0].replace(",", "."))
    physical = _damage_ranges(properties.get("Physical Damage", ""))
    current = Decimal(quality or 0)
    target = current if fixed else max(Decimal(20), current)
    if target != current:
        scale = (100 + target) / (100 + current)
        physical = [tuple((value * scale).quantize(Decimal(1), ROUND_HALF_UP) for value in pair) for pair in physical]
    elemental = [pair for key in WEAPON_ELEMENTS for pair in _damage_ranges(properties.get(key, ""))]
    pdps, edps = (sum(((low + high) / 2 for low, high in pairs), Decimal(0)) * speed for pairs in (physical, elemental))
    rows = (("dps", pdps + edps if pdps and edps else 0), ("pdps", pdps), ("edps", edps))
    return tuple((key, format(value.quantize(CENT, ROUND_HALF_UP).normalize(), "f")) for key, value in rows if value > 0)


def _item_sockets(gear, groups):
    """Rune sockets, quality and stated rune names of game, website or Path of Building item text."""
    raw = _raw_item(gear)
    socket_line = SOCKET_LINE.search(raw)
    socketed = gear.get("socketed") if isinstance(gear.get("socketed"), (list, tuple)) else ()
    names = [name for name in imported_runes(gear) if name and name != "?"]
    names += [rune["name"] for rune in socketed if isinstance(rune, dict) and isinstance(rune.get("name"), str)
              and rune["name"] not in ("", "None")][len(names):]
    sockets = max(len(re.findall(r"[A-Za-z]", socket_line[1])) if socket_line else 0, len(imported_runes(gear)),
                  len(socketed))
    quality = next((int(match[1]) for line in groups.get("properties", ())
                    if (match := re.match(r"Quality(?: \([^)]*\))?: \+?(\d+)%", line))), None)
    if quality is None and type(gear.get("quality")) is int and gear["quality"] > 0:
        quality = gear["quality"]
    return {"sockets": min(sockets, 6), "quality": quality, "rune_names": tuple(names)}


def minimum_roll(value, percentage):
    """Return the minimum sent to Trade, or None if the filter has no minimum."""
    if not value or not percentage:
        return None
    precision = Decimal("0.01") if "." in value else Decimal("1")
    roll = Decimal(value)
    minimum = (roll * percentage / 100).quantize(precision, rounding=ROUND_FLOOR)
    if not minimum and roll > 0:
        minimum = min(roll, precision)
    return int(minimum) if precision == 1 else float(minimum)


def trade_url(item, league, selected, percentage=80, *, exact_base=True):
    """Build the percent-encoded search URL used by the official website."""
    league = trade_league_name(league)
    if not league:
        raise ValueError("invalid_league")
    if not 0 <= percentage <= 100:
        raise ValueError("invalid_percentage")
    query = {"status": {"option": "securable"}, "stats": [{"type": "and", "filters": []}], "filters": {}}
    if exact_base or not item.category or item.unique:
        query["type"] = item.base
    else:
        query["filters"]["type_filters"] = {"filters": {"category": {"option": item.category}}}
    if item.unique:
        query["name"] = item.unique
    equipment = {}
    for row in item.filters:
        if row.id not in selected:
            continue
        minimum = minimum_roll(row.value, percentage)
        limit = {"min": minimum} if minimum is not None else {}
        if row.group == "equipment":
            if limit:
                equipment[row.id] = limit
        else:
            ident, separator, option = row.id.partition("|")
            if separator:
                limit = {"option": int(option) if option.isdecimal() else option}
            query["stats"][0]["filters"].append({"id": ident, **({"value": limit} if limit else {})})
    if equipment:
        query["filters"]["equipment_filters"] = {"filters": equipment}
    payload = {"query": query, "sort": {"price": "asc"}}
    return f"{TRADE_SITE}/{quote(league, safe='')}?{urlencode({'q': json.dumps(payload, separators=(',', ':'))})}"


def _market_base_name(name):
    plain = re.sub(r" \([^()]+\)$", "", name)
    if plain != name and plain in _gear_data()["bases"] and _trade_category(plain) == _trade_category(name):
        return plain
    return name


@lru_cache(maxsize=128)
def market_trade_bases(item, language):
    """Return selectable Trade bases and their display labels for the item's class."""
    names = _gear_data()["deNames"] if language == "de" else {}
    def label(base):
        return names.get(base) or (_items().get(base, {}).get("de") if language == "de" else "") or base

    if not item.category or item.unique:
        return ((item.base, label(item.base)),)
    bases = {_market_base_name(base) for base, record in _gear_data()["bases"].items()
             if record.get("release") != "unreleased" and _trade_category(base) == item.category}
    # Tablets, waystones and relics are no gear bases; their records name them.
    bases.update(key for key, record in _items().items() if key == record.get("name")
                 and record.get("kind") in ENDGAME_CATEGORY and _trade_category(key) == item.category)
    bases.add(_market_base_name(item.base))
    # Waystones by tier, the rest by name.
    labels = sorted(((base, label(base)) for base in bases),
                    key=lambda option: (_items().get(option[0], {}).get("mapTier", 0), option[1].casefold(), option[0]))
    german, english = MARKET_CLASS_NAMES[item.category]
    everything = ("", f"Alle {german}" if language != "en" else f"All {english}")
    if item.category in OWN_BASE_FIRST or item.rarity in ("unique", "relic"):
        # A Delirium Tablet sells unlike a Ritual Tablet and a waystone by its tier: the search starts on the base.
        # So does a unique whose name is unknown (unidentified): its base tells which uniques it can be.
        own = next(option for option in labels if option[0] == _market_base_name(item.base))
        return (own, everything, *(option for option in labels if option is not own))
    return (everything, *labels)


@lru_cache(maxsize=1)
def _market_stat_patterns():
    index = defaultdict(list)
    for row in _gear_data().get("marketStatPatterns", ()):
        english, german, references, option, inverted = row
        for spelling in dict.fromkeys((english, german)):
            if spelling:
                index[_stat_template(spelling)].append((spelling, references, option, bool(inverted)))
    return index


# GGG lists these texts under two stats each; only one of them is on listings outside sceptres (checked
# against live listings on 13.12.2026). Sceptres keep either "% increased Spirit" stat, see _market_modifier.
LISTED_STATS = {"# to spirit": "stat_3981240776", "# zu wille": "stat_3981240776",
                "#% increased spirit": "stat_1416406066", "#% erhöhter wille": "stat_1416406066"}


def _market_roll_text(line):
    return ADVANCED_ROLL.sub("", line.replace("−", "-"))


# GGG lists many endgame lines in their form for one: "Map contains an additional Rare Chest" for a tablet's "Map
# contains 3 additional Rare Chests", "Adds Abysses to a Map # use remaining" for "10 uses remaining" (listings of
# 13.12.2026). Lines of these categories also compare without numbers, articles and plurals.
LOOSE_CATEGORIES = frozenset({"map.tablet", "map.waystone", "sanctum.relic", "map.barya", ""})
# Categories whose modifiers GGG keeps apart as "sanctum.stat_…": relics and a Barya with Trials in progress.
SANCTUM_CATEGORIES = frozenset({"sanctum.relic", "map.barya"})
# More rerolls, uses, chests or honour is always better: these rows search from the rolled value down, without a
# maximum. Small counts would else search exactly ("2 additional times" ±10% is 2 to 2) and miss better listings: a
# Ritual Tablet with 2 rerolls and 7 uses found 0 of 172 listings (13.12.2026). Barya keep both ends; their trial
# modifiers include drawbacks.
AT_LEAST_CATEGORIES = frozenset({"map.tablet", "map.waystone", "sanctum.relic"})
# Closing descriptions of items, no modifiers (descrText of GGG's listings, 13.12.2026; English and German).
ITEM_DESCRIPTIONS = frozenset(_comparison_text(text) for text in (
    "Can be used in a personal Map Device to add modifiers to a Map.",
    "Can be used in a Map Device, allowing you to enter a Map. Waystones can only be used once.",
    "Place this item on the Relic Altar at the start of the Trial of the Sekhemas",
    "Take this item to the Relic Altar at the Trial of the Sekhemas.",
    "Take this item to The Temple of Chaos to participate in a Trial of Chaos.",
    # German: GGG's listings and the client's ClientStrings 1.0.0.3 (two wordings for the Trial of Chaos).
    "Kann in einem persönlichen Kartenapparat verwendet werden, um einer Karte Modifikatoren hinzuzufügen.",
    "Kann in einem Kartenapparat verwendet werden und gewährt dir Zutritt zu einer Karte. Wegsteine können nur einmal "
    "verwendet werden.",
    "Platziere diesen Gegenstand beim Start jeder Prüfung der Sekhemas auf dem Reliktaltar",
    "Bringe diesen Gegenstand zum Reliktaltar in der Prüfung der Sekhemas.",
    "Bringe diesen Gegenstand zum Tempel des Chaos, um an der Prüfung des Chaos teilzunehmen.",
    "Bringt diesen Gegenstand zum Tempel des Chaos, um an einer Prüfung des Chaos teilzunehmen.",
    # Fragments and logbooks (CurrencyItems 1.0.0.3, Directions; German in two wordings).
    "Can be placed in the door at the end of the Trial of Chaos to challenge the Trialmaster.",
    "Kann in die Tür am Ende der Prüfung des Chaos platziert werden, um den Prüfungsmeister herauszufordern.",
    "Travel to the Ruins of Kingsmarch and speak to Makoru to reach the Fallen Star where this item can be used.",
    'Reist zu den Ruinen von Königsmark und sprecht mit Makoru, um zum "Gefallenen Stern" zu gelangen, wo ihr diesen '
    "Gegenstand einsetzen könnt.",
    'Reise zu den Ruinen von Königsmark und sprich mit Makoru, um zum "Gefallenen Stern" zu gelangen, wo du diesen '
    "Gegenstand einsetzen kannst.",
    "Required to reveal the Crux of Nothingness on the Atlas.",
    "Erforderlich, um den Kern des Nichts im Atlas zu enthüllen.",
    "Erforderlich zur Enthüllung des Kerns des Nichts auf dem Atlas.",
    "Consumed via the Atlas at a Logbook Expedition node.",
    "Wird über den Atlas bei einem Knotenpunkt einer Logbuch-Expedition verbraucht.",
))
# Endgame lines GGG words otherwise, by the line's template: {template: stat}, checked against live listings.
ENDGAME_STAT_ALIASES = {
    "#% increased gold found in map": "stat_1276056105",  # Trade: "#% increased Gold found in this Area (Gold Piles)"
    "#% erhöhtes gefundenes gold in der karte": "stat_1276056105",  # "… in der Karte (Goldhaufen)"
    # Trade has only the form for one: "Das erste freigelegte Runenmonster in der Karte wird ein seltenes Monster sein".
    "die ersten # freigelegten runenmonster in der karte werden seltene monster sein": "stat_3963944561",
}


def _plain_word(word):
    """A word without its plural ending: "abysses", "chests" and "uses" read as "abyss", "chest" and "use"."""
    if len(word) > 4 and word.endswith(("sses", "xes", "ches", "shes")):
        return word[:-2]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def _loose_template(value):
    return " ".join(_plain_word(word) for word in _stat_template(value).split() if word not in ("#", "a", "an"))


@lru_cache(maxsize=1)
def _loose_trade_stats():
    index = defaultdict(lambda: defaultdict(set))
    for entries in _trade_stats().values():
        for group, rows in entries.items():
            for ident, name in rows:
                index[_loose_template(name)][group].add(ident)
    return index


GERMAN_FILLERS = frozenset({"#", "ein", "eine", "einen", "einem", "einer", "eines"})
GERMAN_ENDINGS = ("en", "er", "es", "em", "e", "n", "s")


def _plain_german(word):
    """A German word without its inflection: "zusätzlichen" and "zusätzliche", "Schreine" and "Schrein" agree."""
    while ending := next((ending for ending in GERMAN_ENDINGS
                          if word.endswith(ending) and len(word) - len(ending) >= 4), None):
        word = word[:-len(ending)]
    return word


def _german_template(value):
    return " ".join(_plain_german(word) for word in _stat_template(value).split() if word not in GERMAN_FILLERS)


@lru_cache(maxsize=1)
def _german_trade_stats():
    """({template: {group: ((id, German text), ...)}}, {template without inflection: {group: ids}})."""
    exact, loose = defaultdict(lambda: defaultdict(list)), defaultdict(lambda: defaultdict(set))
    try:
        with gzip.open(TRADE_STATS_DE, "rt", encoding="utf-8") as file:
            stats = json.load(file)["stats"]
    except (OSError, ValueError, KeyError):
        return exact, loose
    for ident, name in stats:
        group = ident.split(".", 1)[0]
        exact[_stat_template(name)][group].append((ident, name))
        loose[_german_template(name)][group].add(ident)
    return exact, loose


def _german_stat_ids(line, group):
    """Trade ids of a German endgame line by GGG's German texts: the exact text and the text without numbers,
    articles and inflection ("Karte enthält 2 zusätzliche Schreine", "Karte enthält einen zusätzlichen Schrein")."""
    exact, loose = _german_trade_stats()
    text = _comparison_text(line)
    entries = exact.get(_stat_template(line))
    found = ({ident for ident, name in entries.get(group, ()) if _trade_matcher(name).fullmatch(text)}
             if entries else set())
    near = loose.get(_german_template(line))
    return found | (set(near.get(group, ())) if near else set())


def _loose_stat_ids(line, group):
    """Trade ids of an endgame line GGG lists in another number form or wording (LOOSE_CATEGORIES)."""
    if stat := ENDGAME_STAT_ALIASES.get(_stat_template(line)):
        ident = f"{group}.{stat}"
        return {ident} if ident in _trade_stat_names() else set()
    loose = _loose_trade_stats().get(_loose_template(line))
    return set(loose.get(group, ())) if loose else set()


# A weapon's own attack lines and an armour piece's own defence lines are local. GGG keeps them under stats of their
# own, "(Local)" or under the same text as for critical hit chance; listings of one-handed swords and body armours
# carried only these on 13.12.2026. The item text does not tell them apart, the item class does.
# {global stat: (local stat, item class)}
LOCAL_STATS = {
    "stat_587431675": ("stat_2375316951", "weapon"),  # #% increased Critical Hit Chance
    "stat_803737631": ("stat_691932474", "weapon"),  # +# to Accuracy Rating
    "stat_681332047": ("stat_210067635", "weapon"),  # #% increased Attack Speed
    "stat_809229260": ("stat_3484657501", "armour"),  # +# to Armour
    "stat_2144192055": ("stat_53045048", "armour"),  # +# to Evasion Rating
    "stat_3489782002": ("stat_4052037485", "armour"),  # +# to maximum Energy Shield
    "stat_2866361420": ("stat_1062208444", "armour"),  # #% increased Armour
    "stat_2106365538": ("stat_124859000", "armour"),  # #% increased Evasion Rating
    "stat_4147897060": ("stat_2481353198", "shield"),  # #% increased Block chance
}


def _item_classes(category):
    """The classes whose own lines are local: "weapon", "armour" (no quiver) and "shield"."""
    classes = {"weapon"} if category.startswith("weapon.") else set()
    if category.startswith("armour.") and category != "armour.quiver":
        classes.add("armour")
    if category in ("armour.shield", "armour.buckler"):
        classes.add("shield")
    return classes


def _local_id(ident, category):
    """The local twin of a global filter id on items whose own property it changes, else the id itself."""
    group, _, stat = ident.partition(".")
    stat, bar, option = stat.partition("|")
    local, kind = LOCAL_STATS.get(stat, (None, None))
    if not local or kind not in _item_classes(category) or f"{group}.{local}" not in _trade_stat_names():
        return ident
    return f"{group}.{local}{bar}{option}"


def _market_modifier(group, printed, category):
    if not (row := _market_modifier_text(group, printed, category)):
        return None
    ident = _local_id(row.id, category)
    alternatives = tuple(_local_id(alternative, category) for alternative in row.alternatives)
    if ident == row.id and alternatives == row.alternatives:
        return row
    return replace(row, id=ident, alternatives=alternatives)


def _market_modifier_text(group, printed, category):
    """The trade filter of a printed modifier line by its text alone; _market_modifier makes it local."""
    line = RANGE.sub("1", _market_roll_text(printed))
    key = _stat_template(line)
    group = "explicit" if group == "mutated" else group
    if category in SANCTUM_CATEGORIES and group == "explicit":
        # "+10% to Honour Resistance" on a relic, "21% increased maximum Life" on a Barya in progress.
        group = "sanctum"
    text = _comparison_text(line)
    direct = {ident for ident, pattern in _trade_stats().get(key, {}).get(group, ())
              if _trade_matcher(pattern).fullmatch(text)}
    curated = {(refs[group], option, inverted) for pattern, refs, option, inverted in _market_stat_patterns().get(key, ())
               if group in refs and _trade_matcher(pattern).fullmatch(text)}
    if category in LOOSE_CATEGORIES and not any(option is not None or inverted for _, option, inverted in curated):
        # "Map contains an additional Strongbox" is the text of one stat and the form for one of "Map contains #
        # additional Strongboxes"; tablets roll both. The search counts a listing with either. A German line goes by
        # GGG's German texts, also where the catalogue does not translate it (most tablet modifiers).
        if loose := _loose_stat_ids(line, group) | _german_stat_ids(line, group):
            direct |= loose | {ident for ident, _, _ in curated}
            curated = set()
    if category == "weapon.sceptre" and key in ("#% increased spirit", "#% erhöhter wille"):
        candidates = direct | {ident for ident, _, _ in curated}
        if len(candidates) > 1:
            ids = tuple(sorted(candidates))
            return TradeFilter(ids[0], printed, selected=True, alternatives=ids)
    if len(direct) > 1 and (stat := LISTED_STATS.get(key)):
        direct = {ident for ident in direct if ident.partition(".")[2] == stat} or direct
    if len(direct) > 1 and not curated:
        # GGG keeps more texts under several stats ("+# to all Attributes", "Blood Magic" also as a keystone choice);
        # the search counts a listing that carries any of them.
        ids = tuple(sorted(direct, key=lambda ident: ("|" in ident, ident)))
        return TradeFilter(ids[0], printed, selected=True, alternatives=ids)
    if len(direct) == 1:
        ident = next(iter(direct))
        curated = {row for row in curated if row[0] == ident}
        if not curated:
            return TradeFilter(ident, printed, selected=True)
    if len(curated) > 1 and not any(inverted for _, _, inverted in curated):
        # A keystone stands as its own stat and as an option of "Allocates #" (Zealot's Oath)
        ids = tuple(sorted({f"{ident}|{option}" if option is not None else ident for ident, option, _ in curated},
                           key=lambda ident: ("|" in ident, ident)))
        return TradeFilter(ids[0], printed, selected=True, alternatives=ids)
    if len(curated) != 1:
        return None
    ident, option, inverted = next(iter(curated))
    key = f"{ident}|{option}" if option is not None else ident
    return TradeFilter(key, printed, selected=True, inverted=inverted)


@lru_cache(maxsize=128)
def market_trade_filters(item):
    """Expose the actual item modifiers supported by the marketplace proxy."""
    rows = _market_trade_rows(item)
    return tuple(replace(row, at_least=True) for row in rows) if item.category in AT_LEAST_CATEGORIES else rows


def _market_trade_rows(item):
    if item.market_modifiers is None:
        return tuple(TradeFilter(row.id, row.text, row.value, row.group, not item.unique)
                     for row in item.filters if row.group == "stat" and not row.id.startswith("pseudo."))
    filters, lines = {}, defaultdict(list)
    modifiers, index = item.market_modifiers, 0
    while index < len(modifiers):
        group, line = modifiers[index]
        row = _market_modifier(group, line, item.category)
        row, taken = (row, 1) if row else _joined_modifier(modifiers, index, item.category)
        index += taken
        if row:
            filters.setdefault(row.id, replace(row, selected=False) if item.unique else row)
            lines[row.id].append((row.text, row.inverted))
    return tuple(_summed_row(row, lines[row.id]) if len(lines[row.id]) > 1 else row for row in filters.values())


def _joined_modifier(modifiers, index, category):
    """(row, lines taken) for a stat GGG keeps as one text of several lines, such as "#% chance when collecting an
    Elemental Infusion to gain an" and "additional Elemental Infusion of the same type"; (None, 1) if none fits."""
    group = modifiers[index][0]
    for end in range(index + 2, min(index + 5, len(modifiers) + 1)):
        if modifiers[end - 1][0] != group:
            break
        if row := _market_modifier(group, "\n".join(line for _, line in modifiers[index:end]), category):
            return row, end - index
    return None, 1


def _summed_row(row, lines):
    """One row for several lines of one stat, summed as the game and GGG's index sum them: "12% increased Rarity of
    Items found" as prefix and "15%" as suffix search 27% (live listings, 13.12.2026). Lines whose numbers do not pair
    up or that mix increased and reduced keep the first line alone."""
    rolls = [NUMERIC.findall(_market_roll_text(line)) for line, _ in lines]
    if not rolls[0] or any(len(numbers) != len(rolls[0]) for numbers in rolls) or len({flag for _, flag in lines}) > 1:
        return row
    sums = iter(sum(map(Decimal, column)) for column in zip(*rolls))

    def summed(match):
        value = next(sums)
        return ("+" if match[0].startswith("+") and value >= 0 else "") + format(value, "f")

    text = NUMERIC.sub(summed, _market_roll_text(lines[0][0]))
    return replace(row, text=text, sources=tuple(line for line, _ in lines))


@lru_cache(maxsize=64)
def _affix_lines(base):
    """(side, base section, English line, German line) for each prefix and suffix the affix database lists."""
    profiles = catalogue().get("profiles", {})
    rows = []
    for key in profile_keys(AffixFilters(base=base), profiles):
        for _, section, families in profiles[key][4]:
            side = next((side for side in ("Prefix", "Suffix") if section.endswith(side)), "")
            if not side:
                continue
            for _, variants in families:
                for variant in variants:
                    english, german = variant[4], variant[5] or variant[4]
                    rows.extend((side, section.startswith("Base "), line, german[index] if index < len(german) else line)
                                for index, line in enumerate(english))
    return tuple(rows)


def _roll_bounds(line):
    """(low, high) for each number of a database line; a fixed number is its own range."""
    bounds = []
    for match in NUMBERS.finditer(line):
        if match[1] is not None:
            bounds.append(tuple(sorted((Decimal(match[1]), Decimal(match[2])))))
        else:
            bounds.append((Decimal(match[0]),) * 2)
    return tuple(bounds)


@lru_cache(maxsize=64)
def _affix_index(base):
    """{English or German stat template: [(side, ordinary pool, tier, affix names, roll bounds)]} for the base."""
    profiles = catalogue().get("profiles", {})
    index = defaultdict(list)
    for key in profile_keys(AffixFilters(base=base), profiles):
        for _, section, families in profiles[key][4]:
            side = next((side for side in ("Prefix", "Suffix") if section.endswith(side)), "")
            if not side:
                continue
            for _, variants in families:
                for variant in variants:
                    names = frozenset(name.casefold() for name in (*variant[2], *variant[3]))
                    english, german = variant[4], variant[5] or variant[4]
                    for position, line in enumerate(english):
                        entry = (side, section.startswith("Base "), variant[0], names, _roll_bounds(line))
                        spellings = {line, german[position] if position < len(german) else line}
                        for template in {_stat_template(spelling) for spelling in spellings}:
                            index[template].append(entry)
    return index


def _affix_template(line):
    return _stat_template(re.sub(r"(?<=\d),(?=\d)", ".", _market_roll_text(line)))


@lru_cache(maxsize=64)
def _affix_sides(base):
    sides = {}
    for template, entries in _affix_index(base).items():
        options = {entry[0] for entry in entries}
        if len(options) > 1:
            # The same text as prefix and suffix: the ordinary affix pool decides.
            options = {entry[0] for entry in entries if entry[1]} or options
        sides[template] = next(iter(options)) if len(options) == 1 else ""
    return sides


def market_affix_side(item, line):
    """"Prefix" or "Suffix" for an explicit modifier line of the item's base, or "" if the database cannot tell."""
    return _affix_sides(item.base).get(_affix_template(line), "")


def _affix_tier(base, line, side="", name=""):
    """The database tier (1 is best) of a rolled modifier line, or None if the roll fits no single tier."""
    entries = [entry for entry in _affix_index(base).get(_affix_template(line), ()) if not side or entry[0] == side]
    if name:
        named = {entry[2] for entry in entries if name.casefold() in entry[3]}
        if len(named) == 1:
            return named.pop()
    rolls = [(Decimal(match["value"]), (Decimal(match["low"]), Decimal(match["high"])) if match["low"] else None)
             for match in ROLL.finditer(re.sub(r"(?<=\d),(?=\d)", ".", line.replace("−", "-")))]
    fitting = [entry for entry in entries if len(entry[4]) == len(rolls) and all(
        tuple(sorted(bounds)) == limits if bounds else limits[0] <= value <= limits[1]
        for (value, bounds), limits in zip(rolls, entry[4]))]
    # The ordinary affix pool first; essences and other sources have tiers of their own.
    tiers = {entry[2] for entry in fitting if entry[1]} or {entry[2] for entry in fitting}
    return tiers.pop() if len(tiers) == 1 else None


EXPLICIT_GROUPS = ("explicit", "desecrated", "crafted", "fractured", "mutated")


@lru_cache(maxsize=128)
def market_summed_parts(item):
    """{filter id: ((section, tier, line), ...)} of the rows that sum several modifier lines, one entry per line.

    Section and tier as market_affix_details gives them for a row of one line, the line without its tier range:
    rarity as prefix and suffix gives (("Prefix", 2, "12% increased …"), ("Suffix", 3, "15% increased …"))."""
    named = defaultdict(list)
    for group, side, name, corrupted, line in item.headers:
        if row := _market_modifier(group, line, item.category):
            named[row.id].append((side, name, corrupted))
    parts = {}
    for row in market_trade_filters(item):
        if not row.sources:
            continue
        group = row.id.partition(".")[0]
        entries = []
        for index, line in enumerate(row.sources):
            side, name, corrupted = named[row.id][index] if index < len(named[row.id]) else ("", "", False)
            if group in EXPLICIT_GROUPS:
                side = side or market_affix_side(item, line)
                tier = _affix_tier(item.base, line, side, name) if side else None
                entries.append((side or "other", "corrupted" if tier is None and corrupted else tier,
                                _market_roll_text(line)))
            else:
                entries.append(("implicit" if group == "implicit" else "rune" if group == "rune" else "other",
                                "", _market_roll_text(line)))
        parts[row.id] = tuple(entries)
    return parts


def market_affix_slots(item, side):
    """How many prefix or suffix slots the item's own modifiers take, or None if the dialog has to count its rows.

    Advanced text names each affix once above its lines: a hybrid affix of two lines takes one slot, rarity as prefix
    and suffix two, and a hidden desecrated modifier its own."""
    return item.affixes.count(side) if item.affixes else None


def market_summed_slots(item):
    """Affix sides a summed row takes beyond its first line: ("Suffix",) for rarity as prefix and suffix."""
    return tuple(side for parts in market_summed_parts(item).values() for side, _, _ in parts[1:]
                 if side in ("Prefix", "Suffix"))


@lru_cache(maxsize=128)
def market_affix_details(item):
    """{filter id: (section, tier)} for the item's trade filters.

    Section is "implicit", "Prefix", "Suffix", "rune" or "other". Tier is the database tier (1 is best), "implicit",
    "corrupted" or "sanctified" for rows the database does not rank, None if it cannot tell, or "" for runes.
    """
    headers, lines = {}, {}
    for group, side, name, corrupted, line in item.headers:
        lines.setdefault(line, (side, name, corrupted, line))
        if row := _market_modifier(group, line, item.category):
            headers.setdefault(row.id, (side, name, corrupted, line))
    details = {}
    summed = market_summed_parts(item)
    for row in market_trade_filters(item):
        group = row.id.partition(".")[0]
        # A stat of several lines stands under the header of its first line.
        first = row.text.split("\n")[0]
        side, name, corrupted, line = headers.get(row.id) or lines.get(first) or ("", "", False, first)
        if parts := summed.get(row.id):
            # A summed row stands with its first line and counts as good as its best tier.
            tiers = sorted(tier for _, tier, _ in parts if type(tier) is int)
            details[row.id] = (parts[0][0], tiers[0] if tiers else parts[0][1])
        elif group == "implicit":
            details[row.id] = ("implicit", "corrupted" if corrupted else "implicit")
        elif group in ("explicit", "desecrated", "crafted", "fractured", "mutated"):
            side = side or market_affix_side(item, line)
            tier = _affix_tier(item.base, line, side, name) if side else None
            if tier is None:
                # A sanctified roll can leave every tier range.
                tier = "corrupted" if corrupted else "sanctified" if "sanctified" in item.states else None
            details[row.id] = (side or "other", tier)
        elif group == "rune":
            details[row.id] = ("rune", "")
        else:
            details[row.id] = ("other", "corrupted" if corrupted or group == "enchant" and any(
                state in item.states for state in ("corrupted", "twice_corrupted")) else "")
    return details


BONDED = "Bonded: "
RUNE_ARMOUR = {"helmet": "helmet", "chest": "body armour", "gloves": "gloves", "boots": "boots", "shield": "shield",
               "buckler": "buckler", "focus": "focus"}
RUNE_WEAPONS = {"onemace": "one hand mace", "twomace": "two hand mace", "onesword": "one hand sword",
                "twosword": "two hand sword", "warstaff": "quarterstaff", "bow": "bow", "crossbow": "crossbow",
                "spear": "spear", "dagger": "dagger", "talisman": "talisman"}


def _rune_classes(category):
    """Socket effect classes of the augment data for a trade category, the most specific first; () if unknown."""
    kind, _, name = category.partition(".")
    if kind == "armour" and name in RUNE_ARMOUR:
        return (RUNE_ARMOUR[name], *(("shield",) if name == "buckler" else ()), "armour")
    if kind == "weapon" and name in ("wand", "staff"):
        return (name, "caster", "martial weapon wand or staff", "any weapon")
    if kind == "weapon" and name == "sceptre":
        return ("sceptre", "caster", "any weapon")
    if kind == "weapon":
        return (*((RUNE_WEAPONS[name],) if name in RUNE_WEAPONS else ()), "weapon", "martial weapon wand or staff",
                "any weapon")
    return ()


@lru_cache(maxsize=32)
def _rune_effects(category):
    """(ident, rank, lines, bonded lines) for each augment and socket class that fits the category."""
    from poe2_lexicon_explain import augments

    classes = _rune_classes(category)
    result = []
    for ident, effects in augments().items():
        for kind, texts in effects.items() if isinstance(effects, dict) else ():
            if classes and kind not in classes or not isinstance(texts, dict):
                continue
            lines = tuple(" ".join(line.split()) for line in texts.get("en", ()) if isinstance(line, str))
            main = tuple(line for line in lines if not line.startswith(BONDED))
            if main:
                result.append((ident, classes.index(kind) if classes else 0, main,
                               tuple(line for line in lines if line.startswith(BONDED))))
    return tuple(result)


def _rune_record(ident):
    from poe2_lexicon_explain import currencies

    return currencies().get(ident, {})


def _rune_named(name):
    from poe2_lexicon_explain import currencies

    wanted = name.casefold()
    return next((ident for ident, row in currencies().items() if row.get("socketEffects") and wanted in (
        str(row.get("name", "")).casefold(), str(row.get("de", "")).casefold(),
        *(str(alias).casefold() for alias in row.get("aliases", ())))), "")


def _scaled(line, effect, count):
    """Whether a summed rune line is `count` times the effect line, as the game prints identical runes."""
    if _stat_template(line) != _stat_template(effect):
        return False
    values, single = NUMERIC.findall(line), NUMERIC.findall(effect)
    return len(values) == len(single) > 0 and all(Decimal(a) == Decimal(b) * count for a, b in zip(values, single))


@lru_cache(maxsize=128)
def market_runes(item):
    """The runes, soul cores and idols in the item's sockets, matched by their lines in the item text.

    The game copies only the effects, so each rune comes from the augment data: the one whose lines for this
    item class appear in the text. Identical runes print one summed line. Lines no single rune explains
    keep ident "".
    """
    lines = [" ".join(line.split()) for group, line in item.market_modifiers or () if group == "rune"]
    free = list(lines)
    effects = _rune_effects(item.category)
    found = []

    def claim(ident, claimed, count=1):
        for line in claimed:
            free.remove(line)
        found.append([ident, list(claimed), count])

    for name in item.rune_names:
        ident = _rune_named(name)
        options = [entry for entry in effects if entry[0] == ident]
        if ident and options:
            entry = min(options, key=lambda entry: entry[1])
            claimed = [line for line in entry[2] if line in free]
            if claimed:
                claim(ident, claimed)
    for line in lines:
        if line not in free or line.startswith(BONDED):
            continue
        fitting = [entry for entry in effects if line in entry[2] and all(part in free for part in entry[2])]
        count = 1
        if not fitting:
            for count in range(2, max(2, item.sockets) + 1):
                fitting = [entry for entry in effects if len(entry[2]) == 1 and _scaled(line, entry[2][0], count)]
                if fitting:
                    break
        best = min(((-len(entry[2]), entry[1]) for entry in fitting), default=None)
        idents = {entry[0] for entry in fitting if (-len(entry[2]), entry[1]) == best}
        if len(idents) == 1:
            entry = next(entry for entry in fitting if entry[0] in idents)
            claim(entry[0], [line] if count > 1 else list(entry[2]), count)
        else:
            claim("", [line])
    for line in [line for line in free if line.startswith(BONDED)]:
        owner = next((rune for rune in found if rune[0] and any(
            line in entry[3] for entry in effects if entry[0] == rune[0])), None)
        if owner:
            free.remove(line)
            owner[1].append(line)
        else:
            claim("", [line])
    result = []
    for ident, claimed, count in found:
        record = _rune_record(ident) if ident else {}
        result.append(SocketedRune(ident, str(record.get("name", "")), str(record.get("de", "")),
                                   str(record.get("imageLocal") or record.get("icon") or ""), tuple(claimed), count))
    return tuple(result)


def market_sockets(item):
    """Art per rune socket: the rune's art, None for a filled socket of unknown rune, "" for an empty one."""
    runes = market_runes(item)
    filled = [rune.icon for rune in runes if rune.ident for _ in range(rune.count)]
    filled += [None for rune in runes if not rune.ident and not all(line.startswith(BONDED) for line in rune.lines)]
    # The item text's socket count wins over lines that may belong to a rune the data does not know.
    filled = filled[:item.sockets or 6]
    return tuple(filled + [""] * max(0, item.sockets - len(filled)))


@lru_cache(maxsize=128)
def market_default_filters(item):
    """The item's trade filters with the modifiers a buyer most likely compares checked, the others not."""
    rows = market_trade_filters(item)
    if item.unique or item.market_modifiers is None:
        return rows
    details = market_affix_details(item)
    chosen = preselected(item.category, ((row.id, trade_stat_name(row.id) or row.text, row.id.partition(".")[0],
                                          *details.get(row.id, ("other", None))) for row in rows))
    return tuple(replace(row, selected=row.id in chosen) for row in rows)


@lru_cache(maxsize=128)
def market_key_rows(item):
    """Filter ids of the item's own key modifiers (poe2_trade_interest.KEY_MODIFIERS), starred in the item check.

    Implicit and enchanted lines count as well: a corrupted "+1 to Level of all Spell Skills" sells like a rolled one.
    Runes, totals and DPS stay out; they are no modifier of the item itself."""
    keys = set()
    for row in market_trade_filters(item):
        if row.id.partition(".")[0] not in (*EXPLICIT_GROUPS, "implicit", "enchant") or "|" in row.id:
            continue
        roll = market_trade_bounds(row, 0)[0]
        if key_modifier(item.category, trade_stat_name(row.id) or row.text, roll):
            keys.add(row.id)
    return frozenset(keys)


# Pseudo totals sum several modifier lines into one Trade stat, as Exiled Exchange 2 offers them. GGG's sums, checked
# with exact totals on ten listings each on 13.12.2026: life counts 2 per Strength and mana 2 per Intelligence,
# "+# to all Attributes" counts as every attribute and "all Elemental Resistances" as every element; implicit and
# rune lines count. Bonded rune lines stay out, they apply only under a condition.
PSEUDO_PARTS = {
    "# to maximum life": ("life",), "# to maximum mana": ("mana",),
    "# to strength": ("str",), "# to dexterity": ("dex",), "# to intelligence": ("int",),
    "# to all attributes": ("str", "dex", "int"), "# to strength and dexterity": ("str", "dex"),
    "# to strength and intelligence": ("str", "int"), "# to dexterity and intelligence": ("dex", "int"),
    "#% to fire resistance": ("fire",), "#% to cold resistance": ("cold",),
    "#% to lightning resistance": ("lightning",), "#% to chaos resistance": ("chaos",),
    "#% to all elemental resistances": ("fire", "cold", "lightning"),
    "#% to fire and cold resistances": ("fire", "cold"), "#% to fire and lightning resistances": ("fire", "lightning"),
    "#% to cold and lightning resistances": ("cold", "lightning"),
    "#% to fire and chaos resistances": ("fire", "chaos"), "#% to cold and chaos resistances": ("cold", "chaos"),
    "#% to lightning and chaos resistances": ("lightning", "chaos"),
}
ELEMENTS = {"fire": 1, "cold": 1, "lightning": 1}
# (key, Trade stat, English, German, weight per part, parts whose lines the total replaces, when it is shown):
# "any" with one counted line (one cold resistance searches every element), "pair" when elemental and chaos
# resistance both count, "several" from two lines on (else it equals its line), "sum" from two lines or one that
# counts several times, "own" when the item has a line of its own part (life and mana as Exiled Exchange 2).
PSEUDO_TOTALS = (
    ("elemental", "pseudo_total_elemental_resistance", "+#% total Elemental Resistance",
     "+#% gesamter Elementarwiderstand", ELEMENTS, ELEMENTS, "any"),
    ("resistance", "pseudo_total_resistance", "+#% total Resistance", "+#% gesamter Widerstand",
     {**ELEMENTS, "chaos": 1}, {**ELEMENTS, "chaos": 1}, "pair"),
    *((part, f"pseudo_total_{part}_resistance", f"+#% total to {part.capitalize()} Resistance",
       f"+#% gesamter {german}widerstand", {part: 1}, {part: 1}, "several")
      for part, german in (("fire", "Feuer"), ("cold", "Kälte"), ("lightning", "Blitz"), ("chaos", "Chaos"))),
    ("life", "pseudo_total_life", "+# total maximum Life", "+# gesamtes maximales Leben", {"life": 1, "str": 2},
     {"life": 1}, "own"),
    ("mana", "pseudo_total_mana", "+# total maximum Mana", "+# gesamtes maximales Mana", {"mana": 1, "int": 2},
     {"mana": 1}, "own"),
    ("attributes", "pseudo_total_attributes", "+# total to Attributes", "+# Attribute gesamt",
     {"str": 1, "dex": 1, "int": 1}, {"str": 1, "dex": 1, "int": 1}, "sum"),
    *((part, f"pseudo_total_{name}", f"+# total to {name.capitalize()}", f"+# {german}", {part: 1}, {part: 1},
       "several")
      for part, name, german in (("str", "strength", "gesamte Stärke"), ("dex", "dexterity", "gesamtes Geschick"),
                                 ("int", "intelligence", "gesamte Intelligenz"))),
)
# Weapon DPS filters of GGG's equipment filters, in the order the item check lists them.
WEAPON_FILTERS = (("dps", "Total DPS", "Gesamt-DPS"), ("pdps", "Physical DPS", "Physischer DPS"),
                  ("edps", "Elemental DPS", "Elementarer DPS"))
TOTAL_LABELS = {**{f"pseudo.{stat}": (english, german) for _, stat, english, german, *_ in PSEUDO_TOTALS},
                **{key: (f"{english}: #", f"{german}: #") for key, english, german in WEAPON_FILTERS}}
# Waystone properties as GGG's map filters (trade2/data/filters, 13.12.2026; GGG labels map_magic_monsters "Monster
# Effectiveness" and map_rare_monsters "Monster Rarity"): (filter, English line label, German line label).
MAP_FILTERS = (("map_bonus", "Waystone Drop Chance", "Chance auf fallen gelassene Wegsteine"),
               ("map_iir", "Item Rarity", "Gegenstandsseltenheit"), ("map_packsize", "Pack Size", "Monstergruppengröße"),
               ("map_rare_monsters", "Monster Rarity", "Monsterseltenheit"),
               ("map_magic_monsters", "Monster Effectiveness", "Monster-Schlagkraft"),
               ("map_revives", "Revives Available", "Wiederbelebungen verfügbar"))
TOTAL_LABELS.update({key: tuple(f"{label}: #" + ("" if key == "map_revives" else "%") for label in (english, german))
                     for key, english, german in MAP_FILTERS})
# Checked from the start, as in Exiled Exchange 2: total elemental resistance, total life and a weapon's total DPS;
# on a waystone its drop chance for waystones.
PRESELECTED_TOTALS = ("dps", "pseudo.pseudo_total_elemental_resistance", "pseudo.pseudo_total_life", "map_bonus")
# Weapon lines that total DPS counts (added damage, increased physical damage, attack speed); chaos damage it does not.
DPS_LINES = re.compile(r"Adds # to # (?:Physical|Fire|Cold|Lightning) Damage|#% increased (?:Physical Damage|Attack Speed)")


@dataclass(frozen=True)
class PseudoTotal:
    """A pseudo total of the item: its Trade filter, the lines it sums (group, line without tier range, factor) and
    the filter ids of the lines it replaces."""
    row: TradeFilter
    sources: tuple[tuple[str, str, int], ...]
    covers: tuple[str, ...]


@lru_cache(maxsize=1)
def _german_pseudo_parts():
    """English pattern of each pseudo part by its German pattern, for advanced text of a German client."""
    patterns = _gear_data()["patterns"]
    return {_stat_template(patterns[key]): key for key in PSEUDO_PARTS if key in patterns}


def _pseudo_line(line):
    """(parts, value) of a line a pseudo total counts, or None."""
    text = _market_roll_text(line)
    if RANGE.search(text):
        return None
    key = _stat_template(text)
    parts = PSEUDO_PARTS.get(key) or PSEUDO_PARTS.get(_german_pseudo_parts().get(key, ""))
    values = NUMERIC.findall(text)
    return (parts, Decimal(values[0])) if parts and len(values) == 1 else None


@lru_cache(maxsize=128)
def market_pseudo_totals(item):
    """Pseudo totals of the item's modifiers, each a Trade filter the player can pick instead of its lines."""
    lines = []
    # In the order of the game's item text: enchantment, runes and implicit above the other modifiers.
    order = ("enchant", "rune", "implicit")
    modifiers = sorted(item.market_modifiers or (), key=lambda row: order.index(row[0]) if row[0] in order else 3)
    for group, printed in modifiers:
        if found := _pseudo_line(printed):
            row = _market_modifier(group, printed, item.category)
            lines.append((group, printed, *found, row.id if row else ""))
    totals = []
    for _, stat, english, _, weights, covered, shown in PSEUDO_TOTALS:
        counted = [(group, printed, parts, value, ident, sum(weights.get(part, 0) for part in parts))
                   for group, printed, parts, value, ident in lines if any(part in weights for part in parts)]
        value = sum((value * factor for _, _, _, value, _, factor in counted), Decimal(0))
        found = {part for _, _, parts, *_ in counted for part in parts}
        if (value <= 0 or shown == "pair" and not (found & set(ELEMENTS) and "chaos" in found)
                or shown == "several" and len(counted) < 2 or shown == "own" and not found & set(covered)
                or shown == "sum" and len(counted) < 2 and counted[0][-1] < 2):
            continue
        value = value.quantize(Decimal(1)) if value == value.to_integral_value() else value.normalize()
        row = TradeFilter(f"pseudo.{stat}", english.replace("#", f"{value:f}"), group="pseudo")
        sources = tuple((group, _market_roll_text(printed), factor) for group, printed, _, _, _, factor in counted)
        # Checked, the total stands in for the lines that only add to it; life keeps Strength, mana Intelligence.
        covers = tuple(dict.fromkeys(ident for _, _, parts, _, ident, _ in counted
                                     if ident and all(part in covered for part in parts)))
        totals.append(PseudoTotal(row, sources, covers))
    return tuple(totals)


def market_weapon_filters(item):
    """The weapon's DPS as Trade filters of GGG's equipment filters."""
    values = dict(item.dps)
    return tuple(TradeFilter(key, f"{english}: {values[key]}", group="weapon")
                 for key, english, _ in WEAPON_FILTERS if key in values)


def market_map_filters(item):
    """The waystone's properties as Trade filters of GGG's map filters."""
    values = dict(item.map_values)
    return tuple(TradeFilter(key, f"{english}: {values[key]}" + ("" if key == "map_revives" else "%"), group="map",
                             at_least=True) for key, english, _ in MAP_FILTERS if key in values)


def market_preselected_totals(item):
    """Ids of the DPS and pseudo filters checked from the start. A unique keeps its search by name."""
    if item.unique or item.market_modifiers is None:
        return frozenset()
    return frozenset(row.id for row in (*market_total_filters(item), *market_map_filters(item))
                     if row.id in PRESELECTED_TOTALS)


def market_dps_covers(item):
    """Filter ids of the weapon's lines that its total DPS already counts; checked, the DPS stands in for them."""
    if not item.dps:
        return ()
    return tuple(row.id for row in market_trade_filters(item)
                 if DPS_LINES.match(trade_stat_name(row.id) or "") and row.id.partition(".")[0] != "implicit")


def market_total_filters(item):
    """Weapon DPS and pseudo totals: filters computed from the item rather than read from one of its lines."""
    return (*market_weapon_filters(item), *(total.row for total in market_pseudo_totals(item)))


def market_total_label(row, language):
    """A DPS or pseudo filter as the item check shows it: German for "de", else as GGG writes it."""
    if language != "de" or row.id not in TOTAL_LABELS or not (numbers := NUMERIC.findall(row.text)):
        return row.text
    return TOTAL_LABELS[row.id][1].replace("#", numbers[0].lstrip("+").replace(".", ","))


@lru_cache(maxsize=64)
def market_affix_choices(item, side, language):
    """Trade filters for the modifiers the affix database lists for the item's base on one side."""
    lines = {}
    for row_side, _, english, german in _affix_lines(item.base):
        if row_side == side:
            lines.setdefault(_stat_template(english), (english, german))
    choices = {}
    for english, german in lines.values():
        row = _market_modifier("explicit", english, item.category)
        if row is None or "|" in row.id or row.alternatives or row.id in choices:
            continue
        label = " ".join(RANGE.sub("#", english if language == "en" else german).split())
        choices[row.id] = TradeFilter(row.id, label, selected=True)
    # Sorted by their words, so "+# to maximum Life" stands among the other "maximum" lines.
    return tuple(sorted(choices.values(), key=lambda row: re.sub(r"^[^a-zäöü]+", "", row.text.casefold())))


def market_trade_unmatched(item):
    return (len(item.market_modifiers) - sum(len(market_row_lines(row)) for row in market_trade_filters(item))
            if item.market_modifiers is not None else item.unmatched)


def market_row_lines(row):
    """The item's printed lines behind a filter row: the summed ones, or the lines of a stat of several lines."""
    return row.sources or tuple(row.text.split("\n"))


def _market_number(value):
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value).replace(",", "."))
        if not number.is_finite() or not isfinite(float(number)):
            raise ValueError("invalid_value")
    except (InvalidOperation, OverflowError) as error:
        raise ValueError("invalid_value") from error
    return number


def _market_json_number(value):
    return int(value) if value == value.to_integral_value() else float(value)


def market_trade_bounds(row, tolerance=10):
    """Apply the website's symmetric tolerance, rounded inward to the displayed precision."""
    if "|" in row.id:
        return None, None
    percent = _market_number(tolerance)
    if percent is None or not 0 <= percent <= 100:
        raise ValueError("invalid_percentage")
    # Advanced clipboard text can attach the tier bounds to an already rolled value.
    printed = _market_roll_text(row.text)
    ranges = RANGE.findall(printed)
    if len(ranges) == 1:
        lower, upper = map(Decimal, ranges[0])
        if row.inverted:
            lower, upper = -upper, -lower
        return _market_json_number(lower), None if row.at_least else _market_json_number(upper)
    numbers = NUMERIC.findall(printed)
    if ranges or not numbers:
        return None, None
    roll = sum(map(Decimal, numbers)) / len(numbers)
    if row.inverted:
        roll = -roll
    places = 2 if len(numbers) > 1 else len(numbers[0].partition(".")[2])
    precision = Decimal(1).scaleb(-places)
    delta = abs(roll) * percent / 100
    minimum = (roll - delta).quantize(precision, rounding=ROUND_CEILING)
    if row.at_least:
        return _market_json_number(minimum), None
    maximum = (roll + delta).quantize(precision, rounding=ROUND_FLOOR)
    return _market_json_number(minimum), _market_json_number(maximum)


def _market_bounds(minimum, maximum):
    lower, upper = _market_number(minimum), _market_number(maximum)
    if lower is not None and upper is not None and lower > upper:
        raise ValueError("invalid_bounds")
    return {key: _market_json_number(value) for key, value in (("min", lower), ("max", upper)) if value is not None}


def market_level_bounds(levels, lowest=1, highest=100):
    """Trade bounds for an optional (minimum, maximum) range of whole numbers: levels, sockets or quality."""
    lower, upper = levels or (None, None)
    bounds = _market_bounds(lower, upper)
    if any(value != int(value) or not lowest <= value <= highest for value in bounds.values()):
        raise ValueError("invalid_level")
    return bounds


def market_search_payload(item, selected, tolerance=10, *, base=None, status="any", bounds=None,
                          currency="", minimum=None, maximum=None, sort="asc", item_level=None,
                          required_level=None, rarity="", listed="", extra=(), states=(), sockets=None,
                          quality=None, uncorrupted=False):
    """Build the same trade query for marketplace results and the official Trade link.

    `extra` holds filters the player added from the affix database; they are always selected.
    `states` asks for listings that are corrupted, twice corrupted or sanctified like the item.
    `uncorrupted` leaves corrupted listings out (market_corruption_scope).
    `sockets` and `quality` are optional (minimum, maximum) ranges of rune sockets and quality in percent.
    Selected weapon DPS (market_weapon_filters) goes to GGG's equipment filters, selected pseudo totals
    (market_pseudo_totals) to the stats like modifiers.
    """
    if (status not in MARKET_STATUSES or sort not in ("asc", "desc") or rarity and rarity not in MARKET_RARITIES
            or listed and listed not in MARKET_LISTED or any(state not in MARKET_STATES for state in states)
            or uncorrupted and any(state in CORRUPTION_STATES for state in states)):
        raise ValueError("invalid_search")
    percent = _market_number(tolerance)
    if percent is None or not 0 <= percent <= 100:
        raise ValueError("invalid_percentage")
    query = {"status": {"option": status}, "stats": [{"type": "and", "filters": []}]}
    names = dict(market_trade_bases(item, "en"))
    exact = next(iter(names)) if base is None else base
    if exact not in names:
        raise ValueError("invalid_base")
    if exact:
        query["type"] = _market_base_name(exact)
    if item.unique:
        query["name"] = item.unique
    filters = {}
    type_filters = {}
    if item.category and not item.unique:
        type_filters["category"] = {"option": item.category}
    if rarity and not item.unique:
        type_filters["rarity"] = {"option": rarity}
    if item_level := market_level_bounds(item_level):
        type_filters["ilvl"] = item_level
    if quality := market_level_bounds(quality, 0, 100):
        type_filters["quality"] = quality
    if type_filters:
        filters["type_filters"] = {"filters": type_filters}
    equipment = {}
    if sockets := market_level_bounds(sockets, 0, 6):
        # Rune sockets count filled and empty sockets alike.
        equipment["rune_sockets"] = sockets
    for row in market_weapon_filters(item):
        if row.id in selected:
            override = bounds.get(row.id) if bounds else None
            if value := _market_bounds(*(override if override is not None else market_trade_bounds(row, percent))):
                equipment[row.id] = value
    if equipment:
        filters["equipment_filters"] = {"filters": equipment}
    waystone = {}
    for row in market_map_filters(item):
        if row.id in selected:
            override = bounds.get(row.id) if bounds else None
            if value := _market_bounds(*(override if override is not None else market_trade_bounds(row, percent))):
                waystone[row.id] = value
    if waystone:
        filters["map_filters"] = {"filters": waystone}
    if required_level := market_level_bounds(required_level):
        filters["req_filters"] = {"filters": {"lvl": required_level}}
    trade_filters = {}
    if currency:
        if currency not in MARKET_PRICE_UNITS:
            raise ValueError("invalid_currency")
        price = _market_bounds(minimum, maximum)
        if any(value < 0 for value in price.values()):
            raise ValueError("invalid_price")
        trade_filters["price"] = {"option": currency, **price}
    if listed:
        trade_filters["indexed"] = {"option": listed}
    if trade_filters:
        filters["trade_filters"] = {"filters": trade_filters}
    misc = {state: {"option": "true"} for state in states}
    if uncorrupted:
        misc["corrupted"] = {"option": "false"}
    if misc:
        filters["misc_filters"] = {"filters": misc}
    if filters:
        query["filters"] = filters
    added = {row.id for row in extra}
    pseudo = (total.row for total in market_pseudo_totals(item))
    for row in (*(row for row in market_trade_filters(item) if row.id not in added), *extra, *pseudo):
        if row.id not in selected and row.id not in added:
            continue
        ident, separator, option = row.id.partition("|")
        if separator:
            value = {"option": int(option) if option.isdecimal() else option}
        else:
            override = bounds.get(row.id) if bounds else None
            limits = override if override is not None else market_trade_bounds(row, percent)
            value = _market_bounds(*limits)
        if row.alternatives:
            query["stats"].append({"type": "count", "value": {"min": 1}, "filters": [
                _alternative_filter(alternative, value) for alternative in row.alternatives
            ]})
        else:
            query["stats"][0]["filters"].append({"id": ident, **({"value": value} if value else {})})
    return {"query": query, "sort": {"price": sort}}


def _alternative_filter(alternative, value):
    ident, separator, option = alternative.partition("|")
    if separator:
        return {"id": ident, "value": {"option": int(option) if option.isdecimal() else option}}
    return {"id": ident, **({"value": value} if value else {})}


def _market_league(value):
    name = trade_league_name(value)
    if not name or len(name.encode("utf-8")) > 90 or "/" in name or "\\" in name:
        raise ValueError("invalid_league")
    return name


# The website's crafting workbench takes the copied item from the fragment (modules/crafting/editor.js, openRunbookItem).
CRAFTER_PAGE = "https://buildschmiede.de/grundlagen/crafting-basis-itemlevel-affixe/"
CRAFTER_ITEM = "BSIT1."
CRAFTER_LIMIT = 8000


def crafter_language(language):
    return language if language in ("en", "hybrid") else "de"


def crafter_page(language="de"):
    """The website's crafting workbench without an item."""
    return f"{CRAFTER_PAGE}?{urlencode({'sprache': crafter_language(language)})}#crafting-helfer"


def crafter_url(gear, language="de"):
    """The website's crafting workbench with this item, or "" without a known base or item text.

    The item text travels gzip-packed in the fragment, so it stays in the browser and the cached page serves.
    bs_item, basis and ilvl start a workbench without that import at least on the base and item level."""
    raw = _raw_item(gear)
    text = raw if RARITY_HEADER.search(raw) and not gear.get("editedImport") and not gear.get("socketed") else (
        item_clipboard_text(gear))
    card = item_card(gear, "en")
    base = game_base(card.base or card.title)
    if not text or not base:
        return ""
    query = {"sprache": crafter_language(language), "bs_item": "1", "basis": base}
    if level := item_levels(gear)[0]:
        query["ilvl"] = str(level)
    packed = base64.urlsafe_b64encode(gzip.compress(text.encode("utf-8"), mtime=0)).decode("ascii").rstrip("=")
    fragment = f"crafting-helfer&item={CRAFTER_ITEM}{packed}" if len(packed) <= CRAFTER_LIMIT else "crafting-helfer"
    return f"{CRAFTER_PAGE}?{urlencode(query)}#{fragment}"


def market_trade_url(league, payload):
    query = urlencode({"q": json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))})
    return f"{TRADE_SITE}/{quote(_market_league(league), safe='')}?{query}"


@dataclass(frozen=True)
class TradeOffer:
    id: str
    text: str
    sockets: tuple[str | None, ...]
    amount: float
    currency: str
    online: bool
    trade_url: str
    # When GGG indexed the listing, as UTC ISO text such as "2026-12-12T19:50:32Z"; empty if unknown.
    listed: str = ""
    # An Instant Buyout listing charges a gold fee and needs no seller online.
    instant: bool = False
    # (line as in text without its kind, tier such as "P7", affix name, roll ranges such as "11–18") per modifier.
    affixes: tuple[tuple[str, str, str, str], ...] = ()


def listing_age(listed, language, now=None):
    """How long ago GGG indexed a listing, e.g. "vor 3 Std." or "3 h ago"; "" if unknown."""
    moment = _listing_moment(listed)
    if moment is None:
        return ""
    seconds = max(0, ((now or datetime.now(timezone.utc)) - moment).total_seconds())
    german = language == "de"
    for limit, size, de_unit, en_unit in ((3600, 60, "Min.", "min"), (86400, 3600, "Std.", "h"),
                                          (14 * 86400, 86400, ("Tag", "Tagen"), ("day", "days")),
                                          (61 * 86400, 7 * 86400, ("Woche", "Wochen"), ("week", "weeks"))):
        if seconds < limit:
            count = int(seconds // size)
            if count < 1:
                return "gerade eben" if german else "just now"
            unit = de_unit if german else en_unit
            if isinstance(unit, tuple):
                unit = unit[count != 1]
            return f"vor {count} {unit}" if german else f"{count} {unit} ago"
    months = int(seconds // (30 * 86400))
    return f"vor {months} Monaten" if german else f"{months} months ago"


def listing_time(listed, language):
    """Local date and time of a listing, e.g. "12.12.2026, 20:13"; "" if unknown."""
    moment = _listing_moment(listed)
    if moment is None:
        return ""
    local = moment.astimezone()
    return local.strftime("%d.%m.%Y, %H:%M" if language == "de" else "%Y-%m-%d %H:%M")


def _listing_moment(listed):
    if not isinstance(listed, str) or not TRADE_LISTED.fullmatch(listed):
        return None
    try:
        return datetime.fromisoformat(listed.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(frozen=True)
class TradeOfferCursor:
    """The next page of a GGG search: its ID and the listing IDs it found, read ten at a time."""
    league: str
    search_id: str
    ids: tuple[str, ...]
    offset: int


@dataclass(frozen=True)
class RankedSource:
    """One search behind a list ordered by value: what is left to read and what was read but not shown."""
    cursor: TradeOfferCursor | None
    # GGG returned every listing of the search, so nothing follows its last ID.
    complete: bool
    waiting: tuple[TradeOffer, ...] = ()


@dataclass(frozen=True)
class RankedOfferCursor:
    """The next page of listings ordered by value across currencies, from one or two searches."""
    league: str
    descending: bool
    rates: tuple[tuple[str, float], ...]
    sources: tuple[RankedSource, ...]
    shown: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TradeOfferPage:
    offers: tuple[TradeOffer, ...]
    next_cursor: TradeOfferCursor | RankedOfferCursor | None


class TradeOfferError(ValueError):
    """Service error suitable for a localized message at the existing Trade button."""

    def __init__(self, code, retry_after=None):
        self.code = code
        # Whole seconds until GGG accepts the next request, where known.
        self.retry_after = retry_after
        super().__init__(code)


def _rate_triples(value):
    """Read "5:10:60,15:60:300" from an X-Rate-Limit header as (hits, seconds, penalty) triples."""
    triples = []
    for part in value.split(",") if isinstance(value, str) else ():
        numbers = part.strip().split(":")
        if len(numbers) == 3 and all(number.isdecimal() for number in numbers):
            triples.append(tuple(int(number) for number in numbers))
    return triples


class TradeRateLimit:
    """Keep one of GGG's request policies well below its published limits and honour its penalties.

    Every request is counted here before it leaves. The answer's X-Rate-Limit headers then replace the
    limits and report the hits GGG counted for this IP, including those of other tools and the browser.
    The Runbook uses only TRADE_BUDGET of each limit and pads each window by TRADE_LATENCY.
    """

    def __init__(self, rules):
        self.rules = tuple(rules)
        self._sent = []
        self._blocked_until = 0.0
        self._lock = Lock()

    @staticmethod
    def _allowed(hits):
        return max(1, int(hits * TRADE_BUDGET))

    def reserve(self):
        """Count a request and return 0 when it may go now, else the seconds until it may."""
        with self._lock:
            now = monotonic()
            if now < self._blocked_until:
                return self._blocked_until - now
            longest = max((seconds for _, seconds in self.rules), default=0) + TRADE_LATENCY
            self._sent = [moment for moment in self._sent if moment > now - longest]
            wait = 0.0
            for hits, seconds in self.rules:
                allowed, window = self._allowed(hits), seconds + TRADE_LATENCY
                recent = [moment for moment in self._sent if moment > now - window]
                if len(recent) >= allowed:
                    wait = max(wait, recent[-allowed] + window - now)
            if not wait:
                self._sent.append(now)
            return wait

    def update(self, header):
        """Read the answer's limits, GGG's own count and any restriction or Retry-After."""
        names = header("X-Rate-Limit-Rules")
        rules, wait = [], 0
        for name in names.split(",") if isinstance(names, str) else ():
            name = name.strip()
            if not name.isalnum():
                continue
            limits = _rate_triples(header(f"X-Rate-Limit-{name}"))
            rules += [(hits, seconds) for hits, seconds, _ in limits if hits and seconds]
            allowed = {seconds: self._allowed(hits) for hits, seconds, _ in limits if hits}
            for hits, seconds, restricted in _rate_triples(header(f"X-Rate-Limit-{name}-State")):
                wait = max(wait, restricted)
                # GGG counted this window full: wait it out rather than guess when its hits expire.
                if seconds in allowed and hits >= allowed[seconds]:
                    wait = max(wait, seconds + TRADE_LATENCY)
        retry = header("Retry-After")
        if isinstance(retry, str) and retry.strip().isdecimal():
            wait = max(wait, int(retry.strip()))
        with self._lock:
            if rules:
                self.rules = tuple(rules)
        if wait:
            self.hold(wait)

    def hold(self, seconds):
        """Send nothing for the given seconds."""
        with self._lock:
            self._blocked_until = max(self._blocked_until, monotonic() + seconds)

    def blocked(self):
        """Seconds until GGG accepts requests again after a restriction."""
        with self._lock:
            return max(0.0, self._blocked_until - monotonic())


# Starting limits as GGG published them for the 1.0 launch; every answer brings the current ones.
TRADE_SEARCH_LIMIT = TradeRateLimit(((5, 10), (15, 60), (30, 300), (600, 21600)))
TRADE_FETCH_LIMIT = TradeRateLimit(((12, 4), (16, 12), (50, 300), (1000, 21600)))


def _trade_request(limit, method, path, body=None, errors=None):
    """Send one request to the Trade API from this computer and return its JSON object."""
    wait = limit.reserve()
    if 0 < wait <= TRADE_WAIT:
        sleep(wait)
        wait = limit.reserve()
    if wait:
        raise TradeOfferError("busy", ceil(wait))
    headers = {"Accept": "application/json", "User-Agent": f"Buildschmiede Runbook/{BUILD_LABEL}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    try:
        with closing(HTTPSConnection(TRADE_HOST, timeout=15)) as connection:
            connection.request(method, path, body=None if body is None else body.encode("utf-8"), headers=headers)
            response = connection.getresponse()
            status = response.status
            limit.update(response.getheader)
            raw = response.read(MAX_OFFER_BYTES + 1)
        if status == 429:
            raise TradeOfferError("busy", ceil(limit.blocked()) or None)
        if status in TRADE_BACKOFF or status >= 500:
            limit.hold(TRADE_BACKOFF.get(status, TRADE_SERVER_BACKOFF))
        if status != 200:
            raise TradeOfferError((errors or {}).get(status, "source_unavailable"))
        if len(raw) > MAX_OFFER_BYTES:
            raise TradeOfferError("source_unavailable")
        data = json.loads(raw)
    except TradeOfferError:
        raise
    except (OSError, HTTPException, ValueError, RecursionError) as error:
        raise TradeOfferError("source_unavailable") from error
    if not isinstance(data, dict) or "error" in data or not isinstance(data.get("result"), list):
        raise TradeOfferError("source_unavailable")
    return data


def _offer_label(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()


def _trade_plain(value):
    """Text of a Trade API string without its keyword markup."""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    return TRADE_MARKUP.sub(lambda match: match.group(1) or "", str(value)).strip()


def _trade_list(record, field):
    value = record.get(field) if isinstance(record, dict) else None
    return value if isinstance(value, list) else []


def _trade_values(row):
    return [(_trade_plain(value[0]), value[1] if len(value) > 1 else 0)
            for value in _trade_list(row, "values") if isinstance(value, list) and value and _trade_plain(value[0])]


def _trade_property(row):
    """One property line as the game copies it, e.g. "Quality: +20% (augmented)"."""
    if not isinstance(row, dict):
        return ""
    name, values = _trade_plain(row.get("name")), _trade_values(row)
    if re.search(r"\{\d+\}|%\d+", name):
        return re.sub(r"\{(\d+)\}|%(\d+)",
                      lambda match: (values[int(match.group(1) or match.group(2))][0]
                                     if int(match.group(1) or match.group(2)) < len(values) else ""), name)
    shown = ", ".join(text + (" (augmented)" if kind == 1 else "") for text, kind in values)
    return f"{name}: {shown}" if name and shown else name or shown


def _trade_requirement(row):
    """One requirement as the game copies it: "Level 65" or, for attributes, "107 Int"."""
    if not isinstance(row, dict):
        return ""
    name, values = _trade_plain(row.get("name")), _trade_values(row)
    if not name or not values:
        return name
    return f"{values[0][0]} {name}" if row.get("displayMode") == 1 else f"{name} {values[0][0]}"


def _trade_mod_text(mod):
    """A modifier of GGG's fetch: plain text, or an object with its description since December 2026."""
    if isinstance(mod, dict):
        mod = mod.get("description")
    return _trade_plain(mod) if isinstance(mod, str) else ""


def _trade_mods(item, field, tag=""):
    lines = []
    for mod in _trade_list(item, field):
        for line in _trade_mod_text(mod).splitlines():
            if line.strip():
                lines.append(f"{line.strip()} ({tag})" if tag else line.strip())
    return lines


def _offer_text(item):
    """The listed item as Ctrl+C text: GGG's own copy where it sends one, else built from its fields."""
    extended = item.get("extended")
    encoded = extended.get("text") if isinstance(extended, dict) else None
    if isinstance(encoded, str) and len(encoded) <= 48_000:
        try:
            text = base64.b64decode(encoded, validate=True).decode("utf-8").replace("\r\n", "\n")
        except ValueError:
            text = ""
        if RARITY_HEADER.search(text):
            return text
    base = _trade_plain(item.get("typeLine")) or _trade_plain(item.get("baseType"))
    if not base:
        return ""
    rarity = _trade_plain(item.get("rarity")) or TRADE_FRAMES.get(item.get("frameType"), "Normal")
    name = _trade_plain(item.get("name"))
    blocks = [[f"Rarity: {rarity}", *([name] if name and name != base else []), base]]
    properties = [_trade_property(row) for field in ("properties", "additionalProperties")
                  for row in _trade_list(item, field)]
    for row in _trade_list(item, "grantedSkills"):
        if line := _trade_property(row):
            properties.append(line if line.startswith("Grants Skill:") else f"Grants Skill: {line}")
    blocks.append([line for line in properties if line])
    if requirements := [line for row in _trade_list(item, "requirements") if (line := _trade_requirement(row))]:
        blocks.append([f"Requires: {', '.join(requirements)}"])
    if sockets := _trade_list(item, "sockets"):
        blocks.append([f"Sockets: {' '.join('S' for _ in sockets[:6])}"])
    if type(item.get("ilvl")) is int and item["ilvl"] > 0:
        blocks.append([f"Item Level: {item['ilvl']}"])
    blocks += [_trade_mods(item, "enchantMods", "enchant"), _trade_mods(item, "runeMods", "rune"),
               _trade_mods(item, "implicitMods", "implicit")]
    # Fractured, desecrated and crafted lines stand among the explicit mods, as the game copies them.
    blocks.append([*_trade_mods(item, "fracturedMods", "fractured"), *_trade_mods(item, "explicitMods"),
                   *_trade_mods(item, "desecratedMods", "desecrated"), *_trade_mods(item, "craftedMods", "crafted"),
                   *_trade_mods(item, "mutatedMods", "mutated")])
    if item.get("identified") is False:
        blocks.append(["Unidentified"])
    for flag, line in (("corrupted", "Corrupted"), ("sanctified", "Sanctified"), ("mirrored", "Mirrored")):
        if item.get(flag) is True:
            blocks.append([line])
    return "\n--------\n".join("\n".join(lines) for lines in blocks if lines)


OFFER_MOD_FIELDS = ("enchantMods", "runeMods", "implicitMods", "fracturedMods", "explicitMods", "desecratedMods",
                    "craftedMods", "mutatedMods")
TRADE_TIER = re.compile(r"([A-Za-z]*)(\d{1,3})")


def _offer_range(magnitude):
    if not isinstance(magnitude, dict):
        return ""
    low, high = (_trade_plain(magnitude.get(key)) for key in ("min", "max"))
    if not (NUMERIC.fullmatch(low) and NUMERIC.fullmatch(high)):
        return ""
    return low if low == high else f"{low}–{high}"


def _offer_affixes(item):
    """(line, tier, affix name, roll ranges) of the modifiers GGG describes with their tiers."""
    rows = {}
    for field in OFFER_MOD_FIELDS:
        for mod in _trade_list(item, field):
            sources = [source for source in _trade_list(mod, "mods") if isinstance(source, dict)]
            if not sources:
                continue
            tiers = [_trade_plain(source.get("tier")) for source in sources]
            tier = next((value for value in tiers if TRADE_TIER.fullmatch(value)), "")
            name = " / ".join(dict.fromkeys(value for source in sources
                                            if _offer_label(value := _trade_plain(source.get("name")), 80)))
            ranges = " / ".join(value for source in sources[:1] for magnitude in _trade_list(source, "magnitudes")
                                if (value := _offer_range(magnitude)))
            for line in _trade_mod_text(mod).splitlines():
                if line.strip() and (tier or name or ranges):
                    rows.setdefault(line.strip(), (line.strip(), tier, name, ranges[:80]))
    return tuple(rows.values())


def _offer_sockets(item):
    """Rune names by socket; an empty socket stays None."""
    names = [None] * min(len(_trade_list(item, "sockets")), 6)
    for rune in _trade_list(item, "socketedItems"):
        if not isinstance(rune, dict):
            continue
        index, name = rune.get("socket"), _trade_plain(rune.get("typeLine")) or _trade_plain(rune.get("baseType"))
        if type(index) is int and 0 <= index < len(names) and _offer_label(name, 180):
            names[index] = name
    return tuple(names)


def _offer_record(record, trade_url):
    """Map one result of GGG's fetch to a TradeOffer; listings without a price or readable item drop out."""
    if not isinstance(record, dict) or not isinstance(record.get("item"), dict):
        return None
    ident, item = record.get("id"), record["item"]
    listing = record.get("listing") if isinstance(record.get("listing"), dict) else {}
    price = listing.get("price") if isinstance(listing.get("price"), dict) else {}
    amount, currency = price.get("amount"), price.get("currency")
    if (not isinstance(ident, str) or not TRADE_LISTING_ID.fullmatch(ident)
            or type(amount) not in (int, float) or not 0 < amount < float("inf") or not _offer_label(currency, 128)):
        return None
    text = _offer_text(item)
    if not (0 < len(text) <= 32_000 and RARITY_HEADER.search(text)):
        return None
    account = listing.get("account") if isinstance(listing.get("account"), dict) else {}
    online = account.get("online") not in (None, False)
    listed = listing.get("indexed")
    listed = listed if isinstance(listed, str) and TRADE_LISTED.fullmatch(listed) else ""
    instant = type(listing.get("fee")) in (int, float)
    return TradeOffer(ident, text, _offer_sockets(item), amount, TRADE_CURRENCIES.get(currency, currency), online,
                      trade_url, listed, instant, _offer_affixes(item))


def _trade_search(league, payload):
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(body.encode("utf-8")) > 16_000:
        raise TradeOfferError("query")
    data = _trade_request(TRADE_SEARCH_LIMIT, "POST", f"{TRADE_SEARCH_PATH}/{quote(league, safe='')}", body,
                          {400: "query"})
    search_id, found = data.get("id"), data["result"]
    if not isinstance(search_id, str) or not TRADE_SEARCH_ID.fullmatch(search_id):
        raise TradeOfferError("source_unavailable")
    ids = tuple(dict.fromkeys(ident for ident in found[:MAX_OFFER_IDS]
                              if isinstance(ident, str) and TRADE_LISTING_ID.fullmatch(ident)))
    if found and not ids:
        raise TradeOfferError("source_unavailable")
    total = data.get("total")
    complete = type(total) is int and total <= len(ids) and len(found) <= MAX_OFFER_IDS
    return TradeOfferCursor(league, search_id, ids, 0), complete


def fetch_trade_offers(league, payload, cursor=None, rates=None):
    """Search GGG's official Trade API from this computer and read one page of up to ten listings.

    Without a cursor this runs the search; the page's next_cursor reads the next ten of its listing IDs.
    `rates` gives the value of each currency by name, such as {"Exalted Orb": 0.0157, "Divine Orb": 1}. With them
    and no currency chosen in the query, listings of every currency come ordered by that value.
    """
    league = _market_league(league)
    if isinstance(cursor, RankedOfferCursor):
        if cursor.league != league:
            raise TradeOfferError("query")
        return _ranked_page(cursor)
    if cursor is None and (ranked := _ranked_rates(rates)) and _rankable(payload):
        return _ranked_offers(league, payload, ranked)
    if cursor is None:
        cursor, _ = _trade_search(league, payload)
    elif (not isinstance(cursor, TradeOfferCursor) or cursor.league != league
          or not 0 <= cursor.offset < len(cursor.ids)):
        raise TradeOfferError("query")
    offers, following = _read_page(cursor)
    return TradeOfferPage(offers, following)


def _read_page(cursor):
    """The listings of the cursor's next ten IDs in search order, and the cursor after them (None at the end)."""
    page = cursor.ids[cursor.offset:cursor.offset + OFFER_PAGE_SIZE]
    offers = ()
    if page:
        # A later page can outlive its search on GGG's side; then a new search helps.
        errors = {400: "query"} if cursor.offset == 0 else {400: "expired", 404: "expired"}
        path = f"{TRADE_FETCH_PATH}/{','.join(page)}?{urlencode({'query': cursor.search_id})}"
        records = _trade_request(TRADE_FETCH_LIMIT, "GET", path, errors=errors)["result"]
        if len(records) > OFFER_PAGE_SIZE:
            raise TradeOfferError("source_unavailable")
        trade_url = f"{TRADE_SITE}/{quote(cursor.league, safe='')}/{quote(cursor.search_id, safe='')}"
        found = {}
        for record in records:
            if (offer := _offer_record(record, trade_url)) and offer.id in page:
                found.setdefault(offer.id, offer)
        # Sold listings come back as null; listings GGG sends but nobody can read point to a changed format.
        if not found and any(isinstance(record, dict) for record in records):
            raise TradeOfferError("source_unavailable")
        offers = tuple(found[ident] for ident in page if ident in found)
    following = cursor.offset + OFFER_PAGE_SIZE
    return offers, replace(cursor, offset=following) if following < len(cursor.ids) else None


def _ranked_rates(rates):
    """Positive values per currency name, sorted; None without both Exalted and Divine Orb."""
    if not isinstance(rates, dict):
        return None
    known = tuple(sorted((name, float(value)) for name, value in rates.items()
                         if isinstance(name, str) and type(value) in (int, float) and 0 < value < float("inf")))
    return known if {"Exalted Orb", "Divine Orb"} <= {name for name, _ in known} else None


def _rankable(payload):
    """A price order over all currencies: the query names no price currency of its own."""
    query = payload.get("query") if isinstance(payload, dict) else None
    if not isinstance(query, dict) or payload.get("sort") not in ({"price": "asc"}, {"price": "desc"}):
        return False
    filters = query.get("filters", {}).get("trade_filters", {}).get("filters", {})
    return "price" not in filters


def _ranked_offers(league, payload, rates):
    first, complete = _trade_search(league, payload)
    sources = [RankedSource(first, complete)]
    if not (complete and len(first.ids) <= RANKED_WHOLE):
        extra = deepcopy(payload)
        filters = extra["query"].setdefault("filters", {}).setdefault("trade_filters", {}).setdefault("filters", {})
        filters["price"] = {"option": RANKED_EXTRA}
        sources.append(RankedSource(*_trade_search(league, extra)))
    return _ranked_page(RankedOfferCursor(league, payload["sort"]["price"] == "desc", rates, tuple(sources)))


def _ranked_page(cursor):
    """The next ten listings by value. Within one currency GGG's order is the price order, so each source is read
    a page at a time once all it gave is shown. The list ends where a search ends before GGG's listings do,
    because listings past it could undercut those still waiting."""
    rates = dict(cursor.rates)

    def worth(offer):
        rate = rates.get(offer.currency)
        if rate is None:
            return (1, 0.0)
        value = offer.amount * rate
        return (0, -value if cursor.descending else value)

    sources, shown, offers, ended = list(cursor.sources), set(cursor.shown), [], False
    while len(offers) < OFFER_PAGE_SIZE:
        for index, source in enumerate(sources):
            whole = source.complete and source.cursor is not None and len(source.cursor.ids) <= RANKED_WHOLE
            while source.cursor and (whole or not source.waiting):
                read, following = _read_page(source.cursor)
                waiting = sorted((*source.waiting, *(offer for offer in read if offer.id not in shown)), key=worth)
                source = sources[index] = replace(source, cursor=following, waiting=tuple(waiting))
        if any(not source.waiting and not source.cursor and not source.complete for source in sources):
            ended = True
            break
        heads = [(worth(source.waiting[0]), index) for index, source in enumerate(sources) if source.waiting]
        if not heads:
            break
        index = min(heads)[1]
        offer, *rest = sources[index].waiting
        sources[index] = replace(sources[index], waiting=tuple(rest))
        if offer.id not in shown:
            shown.add(offer.id)
            offers.append(offer)
    more = not ended and any(source.waiting or source.cursor for source in sources)
    return TradeOfferPage(tuple(offers), replace(cursor, sources=tuple(sources), shown=frozenset(shown)) if more else None)
