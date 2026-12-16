"""The player-facing Website Lexicon and its offline game catalogues."""

from collections import Counter, defaultdict
from copy import deepcopy
from functools import lru_cache
import gc
import gzip
import json
from pathlib import Path
import re
from typing import NamedTuple
from urllib.parse import quote, unquote, urlencode, urlsplit

from poe2_ascendancies import ascendancy_terms
from poe2_game_de import apply_game_de
import poe2_shared_game_data as shared
from poe2_passive_de import apply_passive_de, keep_client_names, passive_records
from poe2_preview import apply_preview, preview, preview_changes, preview_terms, reached
from poe2_spectre import apply_spectre
from poe2_website_content import lexicon_index, validate_lexicon


LEXICON_URL = "https://buildschmiede.de/lexikon/"
DATA_DIR = Path(__file__).parent
# Game fields of every currency, written by tools/import_currency_catalog.py.
CURRENCY_CATALOG = DATA_DIR / "poe2_currency_catalog.json.gz"
GROUPS = {
    "terms": ("Begriffe", "Begriffe", "Terms"),
    "league": ("Liga-Mechaniken", "Liga-Mechaniken", "League mechanics"),
    "currency": ("Währungen & Materialien", "Währungen & Materialien", "Currencies & Materials"),
    "skills": ("Fertigkeiten", "Fertigkeiten", "Skills"),
    "supports": ("Unterstützungen", "Unterstützungen", "Support Gems"),
    "passives": ("Passive", "Passive", "Passives"),
    "items": ("Gegenstände", "Gegenstände", "Items"),
    "mods": ("Affixe", "Affixe", "Affixes"),
}
MECHANICS_LABELS = ("Spielmechaniken", "Spielmechaniken", "Game mechanics")
TOPICS = {
    "currency": ("Währung & Gemmen", "Währung & Gemmen", "Currency & Gems"),
    "normal": ("Ausrüstung", "Ausrüstung", "Equipment"),
    "gem": ("Fertigkeiten & Mechaniken", "Skills & Mechaniken", "Skills & Mechanics"),
    "support": ("Unterstützungsgemmen", "Supports", "Supports"),
    "mod": ("Werte & Schaden", "Werte & Schaden", "Stats & Damage"),
    "info": ("Orientierung & Endspiel", "Orientierung & Endgame", "Navigation & Endgame"),
    "quest": ("Aufgaben & Prüfungen", "Quest & Prüfungen", "Quests & Trials"),
}
NODE_KINDS = {
    "skill": ("Aktive Fertigkeiten", "Aktive Skills", "Active skills"),
    "support": ("Unterstützungsgemmen", "Support-Gemmen", "Support gems"),
    "small": ("Kleine passive Fertigkeiten", "Kleine Passives", "Small passives"),
    "notable": ("Bedeutende passive Fertigkeiten", "Notables", "Notables"),
    "keystone": ("Schlüsselfertigkeiten", "Keystones", "Keystones"),
    "socket": ("Juwelensockel", "Juwelensockel", "Jewel sockets"),
}
LINEAGE_GEM_LABELS = ("Abstammungsgemme", "Lineage Gem", "Lineage Gem")
ITEM_KINDS = {
    "base": ("Basisgegenstände", "Basen", "Base items"),
    "unique": ("Einzigartige Gegenstände", "Einzigartige Items", "Uniques"),
    "currency": ("Währung", "Währung", "Currency"),
    "waystone": ("Wegsteine", "Wegsteine", "Waystones"),
    "tablet": ("Tafeln", "Tablets", "Tablets"),
}
CURRENCY_FAMILIES = {
    "Currency": "Währung", "Essences": "Essenzen", "Delirium": "Delirium", "Breach": "Riss",
    "Abyss": "Abgrund", "Atziri's Temple": "Atziris Tempel", "Fragments": "Fragmente",
    "Runes": "Runen", "Ritual": "Ritual", "Soul Cores": "Seelenkerne", "Idols": "Götzen",
    "Uncut Gems": "Ungeschnittene Gemmen", "Expedition": "Expedition",
}
# Curated trade priorities shared by the market view and Companion search.
FEATURED_TRADE_ITEMS = {
    "Currency": (
        "Mirror of Kalandra", "Hinekora's Lock", "Chaos Orb", "Fracturing Orb",
        "Perfect Chaos Orb", "Perfect Exalted Orb", "Perfect Jeweller's Orb",
        "Perfect Regal Orb", "Perfect Orb of Augmentation", "Perfect Orb of Transmutation",
        "Orb of Annulment", "Divine Orb", "Exalted Orb", "Vaal Orb", "Orb of Chance",
        "Greater Chaos Orb", "Greater Exalted Orb",
    ),
    "Ritual": (
        "Omen of Whittling", "Omen of Light", "Omen of Sinistral Annulment", "Omen of Dextral Annulment",
        "Omen of Sinistral Erasure", "Omen of Dextral Erasure", "Omen of Chance", "Omen of Sanctification",
        "Omen of the Hunt", "Omen of Secret Compartments", "Omen of Answered Prayers",
        "Omen of Reinforcements", "Omen of Abyssal Echoes", "Omen of Sinistral Exaltation",
        "Omen of Dextral Exaltation", "Omen of Sinistral Crystallisation", "Omen of Dextral Crystallisation",
    ),
    "Fragments": (
        "The Arbiter's Reliquary Key", "Twilight Reliquary Key", "Xesht's Reliquary Key",
        "Breachlord Sac", "Origin Core", "Ancient Crisis Fragment", "Weathered Crisis Fragment",
        "Faded Crisis Fragment", "Deadly Fate", "Cowardly Fate", "Victorious Fate",
        "Origin Spark", "Origin Cradle", "Kulemak's Invitation", "Simulacrum Splinter",
        "An Audience with the King", "Olroth's Reliquary Key",
    ),
    "LineageSupportGems": (
        "Uul-Netol's Embrace", "Garukhan's Resolve", "Uhtred's Exodus", "Atziri's Communion",
        "Seraph's Heart", "Her Declaration", "Tul's Stillness", "Rakiata's Flow", "Rigwald's Ferocity",
        "Esh's Radiance", "Uhtred's Augury", "Xoph's Pyre", "Breachlord's Rift", "Vorana's Siege",
        "Breachlord's Amalgam", "Dialla's Desire", "Olroth's Conviction", "Uhtred's Omen",
    ),
}
GERMAN_ITEM_TYPES = {
    "Amulet": "Amulett", "Belt": "Gürtel", "Body Armour": "Körperrüstung", "Boots": "Stiefel",
    "Bow": "Bogen", "Charm": "Phiole", "Claw": "Klaue", "Crossbow": "Armbrust", "Dagger": "Dolch",
    "Fishing Rod": "Angelrute", "Flail": "Flegel", "Flask": "Fläschchen", "Focus": "Fokus",
    "Gloves": "Handschuhe", "Helmet": "Helm", "Jewel": "Juwel",
    "One Hand Axe": "Einhandaxt", "One Hand Mace": "Einhandstreitkolben", "One Hand Sword": "Einhandschwert",
    "Quarterstaff": "Kampfstab", "Quiver": "Köcher", "Ring": "Ring", "Sceptre": "Zepter", "Shield": "Schild",
    "Spear": "Speer", "Staff": "Stab", "Talisman": "Talisman", "TrapTool": "Falle",
    "Two Hand Axe": "Zweihandaxt", "Two Hand Mace": "Zweihandstreitkolben", "Two Hand Sword": "Zweihandschwert",
    "Wand": "Zauberstab",
    "Any Martial Weapon": "Beliebige Kampfwaffe", "Any Melee Martial Weapon": "Beliebige Nahkampfwaffe",
    "Any non-Talisman Martial Weapon": "Beliebige Kampfwaffe (Talisman ausgenommen)",
    "Any non-Talisman Melee Martial Weapon": "Beliebige Nahkampfwaffe (Talisman ausgenommen)",
    "Unarmed": "Unbewaffnet", "Any Shield": "Beliebiger Schild", "Armoured Shield": "Rüstungsschild",
    "Any Melee Martial Weapon or Unarmed": "Beliebige Nahkampfwaffe oder unbewaffnet",
}
AFFIX_SIDES = {
    "Prefix": ("Präfix", "Präfix", "Prefix"),
    "Suffix": ("Suffix", "Suffix", "Suffix"),
    "Other": ("Weitere Modifikatoren", "Weitere Mods", "Other modifiers"),
}
VARIANT_MARKER = re.compile(r"\{variant:[^}]+\}\s*")
ENGINE_STAT = re.compile(r"^[a-z][a-z0-9_ ]+ \[\d+\]$")
PLANNER_VARIANT_FIELD = re.compile(
    r"(?:(?:Has|Selected) Alt Variant(?: Two| Three)?|Allow Duplicate Variants): (?:true|false|\d+)$",
    re.IGNORECASE,
)
ENGINE_NAME = re.compile(r"^\w+[._:]\w+[.\w:]*$")
CAMEL_ID = re.compile(r"[a-z][A-Z]")


def public_name(value, identifier=None):
    """Discard identifiers used as stand-ins for missing player-facing names."""
    if not value or value == identifier or ENGINE_NAME.fullmatch(value):
        return ""
    if " " not in value and len(CAMEL_ID.findall(value)) >= 2:
        return ""
    return value


def public_stats(values):
    return tuple(clean for value in values if (clean := VARIANT_MARKER.sub("", value).strip())
                 and not ENGINE_STAT.fullmatch(clean) and not PLANNER_VARIANT_FIELD.fullmatch(clean))


def lexicon_prose(value, language):
    """Hybrid uses German prose; other modes only show text in the selected language."""
    if not value:
        return ""
    return value.get(language) or (value.get("de", "") if language == "hybrid" else "")


def web_url(language, fragment="", **params):
    return LEXICON_URL + "?" + urlencode({"sprache": language, **params}) + ("#" + fragment if fragment else "")


@lru_cache(maxsize=1)
def league_guides():
    with (DATA_DIR / "shared-data" / "league-mechanics.v1.json").open(encoding="utf-8") as source:
        document = json.load(source)
    return {row["id"]: {**row, "patch": row.get("patch", document["patch"]),
                        "patchStatus": row.get("patchStatus", document.get("patchStatus"))}
            for row in document["entries"]}


LEGACY_SCHEMA = "buildschmiede.lexicon-legacy-runes.v1"


@lru_cache(maxsize=1)
def lexicon_legacy():
    """Hand-kept origin unique and 1.0 status of every Aldur's Legacy rune, by currency ID."""
    try:
        document = json.loads((DATA_DIR / "poe2_lexicon_legacy.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if document.get("schema") != LEGACY_SCHEMA:
        return {}
    return {row["currencyId"]: {**row, "patch": row.get("patch", document["patch"])} for row in document["runes"]}


@lru_cache(maxsize=1)
def legacy_runes_by_unique():
    return {row["unique"]: row for row in lexicon_legacy().values()}


@lru_cache(maxsize=1)
def lexicon_choices():
    """Random choices of uniques (such as Mageblood's Mage's Legacies), by English item name."""
    try:
        document = json.loads((DATA_DIR / "poe2_lexicon_choices.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if document.get("schema") != "buildschmiede.lexicon-choices.v1":
        return {}
    return document["uniques"]


@lru_cache(maxsize=1)
def _lexicon_links():
    return json.loads((DATA_DIR / "poe2_lexicon_links.json").read_text(encoding="utf-8"))


def poe2db_item_page(name):
    """The item's own PoE2DB page, or None where PoE2DB has none.

    PoE2DB names item pages after the English name: spaces become underscores, apostrophes and commas
    drop out. poe2_lexicon_links.json lists the exceptions that tools/check_lexicon_links.py found.
    """
    links = _lexicon_links()
    if not name or name in links["withoutPoe2dbPage"]:
        return None
    slug = links["poe2dbPages"].get(name) or name.replace(" ", "_").replace("'", "").replace(",", "")
    return "https://poe2db.tw/us/" + quote(slug, safe="_-")


def is_overview_page(url):
    """True for links that only lead to an overview, or to poe2dat.com, which no longer resolves."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").removeprefix("www.")
    page = unquote(parts.path).strip("/").rpartition("/")[2]
    return any(entry in (host, f"{host}/{page}") for entry in _lexicon_links()["overviewPages"])


def item_review(record):
    """Game version and 1.0 review status an item article shows as a badge, or (None, None)."""
    if legacy := lexicon_legacy().get(record.get("currencyId")):
        return legacy["patch"], legacy["status"]
    if record.get("patch"):
        return record["patch"], record.get("patchStatus")
    return None, None


def catalogue_version(group, facet=None):
    """The game version the catalogue data of a Lexicon group stems from."""
    versions = catalogue().get("versions", {})
    if group == "nodes" and facet not in ("skill", "support"):
        return versions.get("nodes", "")
    return versions.get("items" if group == "items" else "skills") or versions.get("skills", "")


def entry_review(group, facet, record):
    """Game version and 1.0 status of a Lexicon entry's badge, or (None, None).

    Preview entries are announced for 1.0. A catalogue entry with announced 1.0 changes shows the catalogue's version
    in review until the catalogue itself stems from 1.0.
    """
    if group == "items" and (review := item_review(record))[0]:
        return review
    # Preview entries and catalogue entries new in a patch (tools/import_client_gems.py) carry their own version.
    if record.get("preview") or (group != "terms" and record.get("patch")):
        return record["patch"], record.get("patchStatus")
    if group in ("nodes", "items") and preview_changes(group, facet, record):
        version = catalogue_version(group, facet)
        return version, None if reached(version, preview()["patch"]) else "review"
    return None, None


def review_state(patch, status):
    """The 1.0 status a badge shows: an authored status wins, from 1.0 on content counts as verified."""
    if status in ("verified", "announced", "review", "legacy"):
        return status
    return "verified" if reached(str(patch or "").partition("·")[0], "1.0") else "review"


def entry_status_scopes(group, facet, record):
    """Search scopes of a Lexicon entry's 1.0 status: verified, announced, review or legacy, and patch."""
    if group == "terms":
        guide = league_guides().get(record.get("id"))
        source = guide or (record if record.get("preview") else None)
        if not source:
            return set()
        patch, status = source["patch"], source.get("patchStatus")
    else:
        patch, status = entry_review(group, facet, record)
        if not patch:
            return set()
    scopes = {review_state(patch, status)}
    if record.get("preview") or (group != "terms" and preview_changes(group, facet, record)):
        scopes.add("patch")
    return scopes


class LineageSources(NamedTuple):
    locations: dict
    by_support: dict


@lru_cache(maxsize=1)
def lineage_sources():
    path = DATA_DIR / "shared-data" / "lineage-supports.v1.json"
    try:
        with path.open(encoding="utf-8") as source:
            document = json.load(source)
    except (OSError, ValueError):
        return LineageSources({}, {})
    if not isinstance(document, dict) or document.get("schema") != "buildschmiede.lineage-supports.v1":
        return LineageSources({}, {})
    locations = {row["id"]: row for row in document["locations"]}
    by_support = defaultdict(list)
    for ident, location in locations.items():
        for drop in location["drops"]:
            by_support[drop["supportId"]].append((ident, drop))
    return LineageSources(locations, dict(by_support))


def gem_tags(record, field="tags"):
    return tuple(tag for value in (record.get(field) or "").split(",") if (tag := value.strip()))


def is_lineage_support(record):
    return any(tag.casefold() == "lineage" for tag in gem_tags(record))


@lru_cache(maxsize=1)
def _lexicon_guide_data():
    path = DATA_DIR / "shared-data" / "lexicon-guides.v1.json"
    try:
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and data.get("schema") == "buildschmiede.lexicon-guides.v1":
        return data
    return {}


def lexicon_guides():
    data = _lexicon_guide_data()
    terms, targets = data.get("terms"), data.get("targets")
    if isinstance(terms, dict) and isinstance(targets, dict):
        return terms, targets
    return {}, {}


@lru_cache(maxsize=1)
def lexicon_farming():
    return {ident: path for path in _lexicon_guide_data().get("farming", ()) for ident in path["items"]}


@lru_cache(maxsize=1)
def lexicon_practice():
    with (DATA_DIR / "poe2_lexicon_practice.json").open(encoding="utf-8") as source:
        return json.load(source)


def _join_ascendancy_term(twin, ident, entry):
    """Give an editorial term of a class or Ascendancy the links of its catalogue term instead of a second entry.

    The editorial ID, title and summary stay, so the website feed and saved favourites still find the term."""
    twin["ascendancyTerm"] = ident
    twin["topic"], twin["topicLabel"] = entry["topic"], entry["topicLabel"]
    twin["aliases"] = list(dict.fromkeys((*twin.get("aliases", ()), *entry["aliases"])))
    twin["article"] = [*twin.get("article", ()), *entry["article"]]
    twin["links"] = [*twin.get("links", ()), *(link for link in entry["links"] if link not in twin.get("links", ()))]
    if entry.get("imageLocal") and "icon" not in twin:
        twin.setdefault("imageLocal", entry["imageLocal"])


@lru_cache(maxsize=1)
def bundled_lexicon():
    doc = shared.current(shared.LEXICON)
    entries = lexicon_index(validate_lexicon(deepcopy(doc)))
    # Atlas terms, then the Atlas maps and their bosses (tools/build_map_lexicon.py).
    for name in ("lexicon-atlas.v1.json", "lexicon-maps.v1.json"):
        with (DATA_DIR / "shared-data" / name).open(encoding="utf-8") as file:
            extra = validate_lexicon(json.load(file))
        for entry in extra["entries"]:
            entries.setdefault(entry["id"], entry)
    catalogue_terms = ascendancy_terms()
    editorial = {entry["title"].get("en", "").casefold(): entry for entry in entries.values()}
    for ident, entry in catalogue_terms.items():
        if twin := editorial.get(entry["title"]["en"].casefold()):
            _join_ascendancy_term(twin, ident, entry)
        else:
            entries.setdefault(ident, entry)
    # Once the game export knows a previewed class or Ascendancy, its catalogue term replaces the preview term.
    known = {entry["title"]["en"].casefold() for entry in catalogue_terms.values()}
    for ident, entry in preview_terms().items():
        if entry["title"]["en"].casefold() not in known:
            entries.setdefault(ident, entry)
    for entry in entries.values():
        entry.setdefault("slug",entry["id"].removeprefix("website.").replace(".","-").replace("_","-"))
        entry.setdefault("topic", entry.get("role","normal"))
        if "icon" in entry:
            entry["imageLocal"] = shared.native_ref(entry)
            entry.pop("icon")
    for ident, location in lineage_sources().locations.items():
        entries[ident] = {
            **entries.get(ident, {}),
            "id": ident, "slug": location["slug"], "title": location["title"],
            "summary": location["summary"], "article": location.get("article", []),
            "aliases": location.get("aliases", []), "links": location.get("sources", []),
            "role": "info", "topic": "info", "mechanic": True,
            "url": f'{LEXICON_URL}?thema=terms#begriff-{location["slug"]}',
        }
        if tooltip := location.get("tooltipSummary"):
            entries[ident]["tooltipSummary"] = tooltip
    return entries


def merge_published_lexicon(remote):
    """Update editorial fields from the validated feed and retain offline articles by ID."""
    bundled = bundled_lexicon()
    if not remote:
        return bundled
    merged = dict(bundled)
    slugs = {entry["slug"]: ident for ident, entry in bundled.items()}
    local = shared.local_editorial_changes(shared.LEXICON,shared.current(shared.LEXICON))
    for new in remote["entries"]:
        remote_id = new["id"]
        url = urlsplit(new.get("url") or "")
        anchor = url.fragment.removeprefix("begriff-") if url.fragment.startswith("begriff-") else ""
        if not anchor and url.path.startswith(("/lexikon/", "/begriff/")):
            anchor = url.path.strip("/").rsplit("/", 1)[-1]
        ident = remote_id if remote_id in bundled else slugs.get(anchor, remote_id)
        old = merged.get(ident, {})
        if not old and not (new.get("summary") or new.get("url")):
            continue
        titles = {language: name for language, value in new["title"].items()
                  if (name := public_name(value, remote_id))}
        if not old and not titles:
            continue
        merged[ident] = {
            **old,
            "id": ident,
            "title": {**old.get("title", {}), **titles},
            "summary": {**old.get("summary", {}), **(new.get("summary") or {})},
            "aliases": tuple(dict.fromkeys((*old.get("aliases", ()), *(new.get("aliases") or ())))),
            "url": new.get("url") or old.get("url"),
        }
    for ident, fields in local.items():
        # A manually edited local field retains precedence over stale cached REST content.
        if ident in merged:
            for field in ("title","summary","aliases","url"):
                if field in fields:
                    merged[ident][field] = fields[field]
    return merged


@lru_cache(maxsize=1)
def catalogue():
    with gzip.open(DATA_DIR / "poe2_lexicon_catalog.json.gz", "rt", encoding="utf-8") as source:
        data = json.load(source)
    with gzip.open(CURRENCY_CATALOG, "rt", encoding="utf-8") as source:
        currencies = json.load(source)["items"]
    data["items"] = [row for row in data["items"] if row.get("kind") != "currency"] + shared.currency_rows(currencies)
    supplement = shared.current(shared.TRANSLATIONS)
    apply_game_de(data,{**supplement,"granted":deepcopy(supplement.get("granted",{}))})
    apply_passive_de(data)
    shared.localized_game_rows(data,supplement)
    keep_client_names(data)
    apply_spectre(data)
    apply_preview(data)
    # The catalogue adds some 350,000 objects that never change. Python's full collection walked them
    # all, 60 to 80 ms in the middle of a passive tree drag. Frozen objects are skipped from now on;
    # plain data dropped later is still freed by reference counting.
    gc.collect()
    gc.freeze()
    return data


@lru_cache(maxsize=1)
def _item_availability():
    with (DATA_DIR / "poe2_lexicon_availability.json").open(encoding="utf-8") as source:
        data = json.load(source)
    return data["excluded"], frozenset(data["verifiedReferenceCurrencies"])


def verified_reference_currencies():
    """Currencies from the reference data that the game has confirmed."""
    return _item_availability()[1]


def lexicon_item_available(row):
    if row.get("kind") == "currency" and type(row.get("visible")) is bool:
        return row["visible"]
    if row.get("previewBase"):
        # A base of a 1.0 class the switchable preview announces (poe2_preview.apply_preview).
        return True
    excluded, verified = _item_availability()
    kind = row.get("kind") or "base"
    # name05: a base renamed in 1.0 keeps its 0.5 name as the key of this list (tools/import_client_items.py)
    ident = row["currencyId"] if kind == "currency" else row.get("name05") or row["name"]
    return ident not in excluded.get(kind, ()) and (not row.get("referenceOnly") or ident in verified)


@lru_cache(maxsize=1)
def german_stat_translations():
    """Exact, unambiguous German stat lines shared by the offline catalogues."""
    data = catalogue()
    candidates = defaultdict(set)

    def add_pair(original, german):
        if len(original) == len(german):
            for en, de in zip(original, german):
                en_line, de_line = public_stats((en,)), public_stats((de,))
                if en_line and de_line and en_line != de_line:
                    candidates[en_line[0]].add(de_line[0])

    for row in data["mods"]:
        add_pair(row["stats"], row.get("statsDe", ()))
    for _, row in passive_records(data):
        if row.get("statsDe"):
            add_pair(row.get("stats", ()), row["statsDe"])
    for profile in data["profiles"].values():
        for _, _, families in profile[4]:
            for _, rows in families:
                for variant in rows:
                    add_pair(variant[4], variant[5])
    result = {original: next(iter(names)) for original, names in candidates.items() if len(names) == 1}
    for origin, translated in data.get("plannerStatTranslations", {}).items():
        original = public_stats((origin,))
        german = public_stats((translated,))
        if original and german and original != german:
            result[original[0]] = german[0]
    return result


def display_stats(values, language, *, german=(), hybrid=()):
    if language == "de":
        if german:
            return public_stats(german)
        translations = german_stat_translations()
        return tuple(translations.get(line, line) for line in public_stats(values))
    return public_stats((hybrid if language == "hybrid" else ()) or values)


@lru_cache(maxsize=1)
def website_bases():
    """Item base rows by the key the website's gear.json gives them: the 0.5 name of a base 1.0 renamed (name05),
    otherwise its name.

    A few bases swapped names in 1.0 (Clay Trap and Clamping Trap, Enlightened Robe and Arcane Raiment, ...). Build data
    from the website keeps the 0.5 meaning, so a key wins over a 1.0 name that another base now carries.
    """
    rows = [row for row in catalogue()["items"] if (row.get("kind") or "base") == "base"]
    keyed = {row["name05"]: row for row in rows if row.get("name05")}
    for row in rows:
        keyed.setdefault(row["name"], row)
    return keyed


@lru_cache(maxsize=1)
def base_items():
    return {row["name"]: row for row in catalogue()["items"] if "kind" not in row}


def affix_weight_rule(row, base):
    tags = base["tags"]
    return next((rule for rule in row.get("weights", ()) if rule[0] == "default" or rule[0] in tags), None)


def affix_weight(row, base):
    rule = affix_weight_rule(row, base)
    return rule[1] if rule else None


def affix_applies(row, base):
    if (kind := base.get("kind")) in {"waystone", "tablet"}:
        names = {kind.title() + "s", base["name"], base.get("modBase")}
        return row["category"] == kind + "s" and not names.isdisjoint(row["bases"])
    if row.get("weights"):
        return (affix_weight(row, base) or 0) > 0
    return base["name"] in row["bases"]


def is_unique_effect(row):
    """Identify item effects in the unweighted group of the published modifier data."""
    return (row.get("category") == "league" and not row.get("side") and not row.get("weights")
            and "Unique" in row.get("id", ""))


def node_rows(data):
    """Fold identical small-passive effects together as the website's Lexicon does."""
    for ident, row in data["skills"].items():
        yield "skill", ident, row, None
    for ident, row in data.get("supports", {}).items():
        yield "support", ident, row, None
    for kind in ("skill", "support"):
        for ident, row in data.get(f"preview{kind.title()}s", {}).items():
            yield kind, ident, row, None
    families = {}
    for ident, row in data["nodes"].items():
        kind, stats = row["type"], row.get("stats")
        if kind != "small" or not stats:
            yield kind, ident, row, None
            continue
        key = (row["name"], tuple(stats))
        if key not in families:
            families[key] = (ident, row.copy(), Counter())
        _, representative, positions = families[key]
        for field in ("de", "statsDe", "statsHybrid"):
            if row.get(field) and not representative.get(field):
                representative[field] = row[field]
        if row.get("aliases"):
            representative["aliases"] = list(dict.fromkeys((*representative.get("aliases", ()), *row["aliases"])))
        positions[row.get("class") or ""] += 1
    for ident, row, positions in families.values():
        yield "small", ident, row, positions
    for ident, row in data.get("previewNodes", {}).items():
        yield row.get("type") or "notable", ident, row, None


def affix_rows(data):
    groups = defaultdict(list)
    # The 1.0 affixes carry family keys of their own, so they never join a 0.5 family.
    for row in (*data["mods"], *data.get("previewMods", ())):
        groups[row["category"], row["side"], row["group"] or row["id"]].append(row)
    for rows in groups.values():
        yield sorted(rows, key=lambda row: -row["level"])


class ProfileVariant(NamedTuple):
    tier: int | str | None
    level: int
    names_en: tuple[str, ...]
    names_de: tuple[str, ...]
    stats_en: tuple[str, ...]
    stats_de: tuple[str, ...]
    weight: int | None
    ident: str
    tags: tuple[str, ...]


def profile_rows(data, profile_ids):
    for profile_id in profile_ids:
        profile = data["profiles"][profile_id]
        de, en, url_de, url_en, sections = profile[:5]
        for section_de, section_en, families in sections:
            for family, rows in families:
                variants = []
                for tier, level, names_en, names_de, stats_en, stats_de, tags, weight, ident, *rest in rows:
                    en_names = tuple(name for label in names_en if (name := public_name(label, ident)))
                    de_names = tuple(name for label in names_de if (name := public_name(label, ident)))
                    en_stats, de_stats = public_stats(stats_en), public_stats(stats_de)
                    if en_names or de_names or en_stats or de_stats:
                        public_tags = tuple(dict.fromkeys(tag for tag in tags if tag != "default"))
                        variants.append(ProfileVariant(tier, level, en_names, de_names, en_stats, de_stats,
                                                       weight, ident, public_tags))
                if variants:
                    yield family, (de, en), (url_de, url_en), (section_de, section_en), variants
