from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import chain
import re
import unicodedata
from urllib.parse import quote, unquote, urlencode

from poe2_affix_catalog import AffixFilters, CATEGORIES as AFFIX_CATEGORIES, POOLS, profile_keys
from poe2_language import CATALOG, LANGUAGES, boss_text, display_label, ui_text
from poe2_build_editorial import BUILD_TOPICS, editorial_lines, plain_guide_text, stage_view
from poe2_lexicon_explain import term_summary
from poe2_lexicon import (AFFIX_SIDES, CURRENCY_FAMILIES, FEATURED_TRADE_ITEMS, GERMAN_ITEM_TYPES, GROUPS,
                          ITEM_KINDS, LINEAGE_GEM_LABELS, MECHANICS_LABELS, NODE_KINDS, TOPICS,
                          affix_applies, affix_rows, affix_weight_rule, bundled_lexicon, catalogue,
                          gem_tags, german_stat_translations, is_lineage_support, league_guides, lexicon_item_available, lineage_sources,
                          entry_status_scopes, node_rows, profile_rows, public_name, public_stats)
from poe2_r18_features import BASE_DIR, GUIDE, localized, read_json
from poe2_respec import RESPEC
from poe2_website_content import localized_text

CATEGORIES = {
    "lexicon": ("Lexikon", "Lexikon", "Glossary"),
    "campaign": ("Kampagne", "Kampagne", "Campaign"),
    "atlas": ("Endgame", "Endgame", "Endgame"),
    "boss": ("Bosse", "Bosse", "Bosses"),
    "shortcuts": ("Tastenkürzel", "Shortcuts", "Shortcuts"),
    "tips": ("Tipps", "Tipps", "Tips"),
    "faq": ("Liga-FAQ", "Liga-FAQ", "League FAQ"),
    "constructs": ("Konstrukt-Fundorte", "Construct Maps", "Construct maps"),
    "tools": ("Werkzeuge", "Tools", "Tools"),
    "builds": ("Builds", "Builds", "Builds"),
    "build-section": ("Build-Guide", "Build-Guide", "Build guide"),
    "market": ("Marktpreise", "Marktpreise", "Market prices"),
    "overlay-menu": ("Runbook-Menü", "Runbook-Menü", "Runbook menu"),
}
GAME_SETTINGS_GUIDE = "game-settings-guide"
SHORTCUT_TOPICS = {
    "hud": (("Runbook", "Runbook", "Runbook"), "brand", "#a0ee7d"),
    "game": (("Im Spiel", "Ingame", "In game"), "quest", "#8eb6ff"),
}
FAQ_TOPICS = {
    "basics": (("Einstieg & Bedienung", "Einstieg & Bedienung", "Getting started"), "learn", "#ebc674"),
    "tools": (("Werkzeuge & Crafting", "Werkzeuge & Crafting", "Tools & crafting"), "settings", "#ffad75"),
    "builds": (("Build-Fragen", "Build-Fragen", "Build questions"), "build", "#98bfff"),
    "campaign": (("Kampagne", "Kampagne", "Campaign"), "quest", "#a2d397"),
    "mechanics": (("Mechaniken & Belohnungen", "Mechaniken & Belohnungen", "Mechanics & rewards"), "gem", "#d6aefa"),
    "atlas": (("Atlas & Quests", "Atlas & Quests", "Atlas & quests"), "checklist", "#88dfd7"),
}
AFFIX_TIPS = {
    "affixGuide": ("Affixe verstehen", "Affixe verstehen", "Understand affixes"),
    "itemGuide": ("Welche Gegenstände sind wertvoll?", "Welche Items sind wertvoll?", "Which drops are worth keeping?"),
    "weightGuide": ("Was bedeutet Rollgewicht?", "Was bedeutet Rollgewicht?", "How roll weights work"),
}
GUIDE_TIPS = (
    (
        ("Eigenen Beutefilter mit FilterBlade einstellen", "Eigenen Lootfilter mit FilterBlade einstellen", "Set up a loot filter with FilterBlade"),
        "/grundlagen/lootfilter-gegenstaende/", "filterblade",
        ("Auto-Adjust", "Strictness", "NeverSink", "Beutefilter", "Loot Filter"),
        (
            ("Wähle PoE 2, öffne Auto-Adjust for build und übernimm deine Charakterklasse. Für die ersten Karten ist Semi-Strict ein Ausgangspunkt.",
             "Wähle PoE 2, öffne Auto-Adjust for build und übernimm deine Charakterklasse. Für die ersten Maps ist Semi-Strict ein Ausgangspunkt.",
             "Select PoE 2, open Auto-Adjust for build and apply your character class. Semi-Strict is a starting point for early maps."),
            ("Beispiel für eine Hexe: Prüfe in Simulate auf deiner Gebietsstufe normale Gebundene Sandalen und eine Hoheitliche Sphäre. Sind die Sandalen ausgeblendet, ändere ihre Regel in Customize und prüfe beide Funde erneut.",
             "Beispiel für eine Witch: Stelle in Simulate das Area Level deiner Map ein und prüfe normale Bound Sandals und eine Regal Orb. Sind die Sandalen ausgeblendet, ändere ihre Regel in Customize und prüfe beide Drops erneut.",
             "Witch example: Use Simulate at your area level to check normal Bound Sandals and a Regal Orb. If the sandals are hidden, change their rule in Customize and test both items again."),
            ("Unter Default filter colors kannst du beispielsweise Cobalt ausprobieren. Wähle Export filter to PoE und aktiviere deinen Filter im Spiel unter Optionen → Spiel → Gegenstandsfilter.",
             "Unter Default filter colors kannst du zum Beispiel Cobalt ausprobieren. Wähle Export filter to PoE und aktiviere deinen Filter im Spiel unter Options → Game → Item Filter.",
             "Try Cobalt under Default filter colors. Use Export filter to PoE, then select your filter in-game under Options → Game → Item Filter."),
        ),
    ),
    (
        ("Aufstiegspunkte 1–8", "Aufstiegspunkte 1–8", "Ascendancy points 1–8"),
        "/grundlagen/aufstiegspunkte/", "punktestand",
        ("Ascendancy", "Sekhemas", "Trial of Chaos", "Trialmaster", "Aszendenzpunkte"),
        (
            ("Zähle alle verdienten Aufstiegspunkte mit, auch die bereits vergebenen.",
             "Zähle alle verdienten Ascendancy Points mit, auch die bereits vergebenen.",
             "Count all your earned Ascendancy points, including those already spent."),
            ("0 → 2: Besiege Balbala und absolviere mit ihrer Barya das erste Stockwerk der Prüfung der Sekhemas.",
             "0 → 2: Besiege Balbala und absolviere mit ihrer Barya den ersten Floor im Trial of the Sekhemas.",
             "0 → 2: Defeat Balbala and use her Barya to clear the first floor of the Trial of the Sekhemas."),
            ("2 → 4: Spiele die vier Räume des Quest-Ultimatums aus den Feuchtlanden der Chimären oder das zweite Stockwerk der Sekhemas mit einer Dschinn-Barya ab Gebietsstufe 45.",
             "2 → 4: Spiele die vier Trials des Quest-Ultimatums aus den Chimeral Wetlands oder den zweiten Floor der Sekhemas mit einer Djinn Barya ab Area Level 45.",
             "2 → 4: Clear the four rooms of the Chimeral quest Ultimatum, or clear Sekhemas floor two with an area-level-45+ Djinn Barya."),
            ("4 → 6: Dschinn-Barya ab Gebietsstufe 60, drei Stockwerke. 6 → 8: Dschinn-Barya ab Gebietsstufe 75, vier Stockwerke einschließlich Zarokh. Prüfe vor dem Start die Punktezeile des Schlüssels.",
             "4 → 6: Djinn Barya ab Area Level 60, drei Floors. 6 → 8: Djinn Barya ab Area Level 75, vier Floors inklusive Zarokh. Prüfe vor dem Start die Punktezeile des Schlüssels.",
             "4 → 6: Area-level-60+ Djinn Barya, three floors. 6 → 8: Area-level-75+ Djinn Barya, four floors including Zarokh. Check the key's points line before you start."),
        ),
    ),
)
QUERY_LIMIT = 96
PAGE_SIZE = 16
SEARCH_LIMIT = 8
SEARCH_SCOPES = {
    "affix": ("affixes", "affixe", "mod", "mods", "modifier", "modifiers", "modifikator", "modifikatoren"),
    "prefix": ("prefixes", "präfix", "präfixe", "praefix"),
    "suffix": ("suffixes", "suffixe"),
    "other": ("other affix", "other affixes", "other modifiers", "weitere modifikatoren", "weitere mods",
              "sonstige affixe"),
    "item": ("items", "gegenstand", "gegenstände", "gegenstaende", "ausrüstung"),
    "gear": ("equipment",),
    "base": ("bases", "basis", "basen", "basisgegenstand", "basisgegenstände"),
    "unique": ("uniques", "unique item", "unique items", "uniqueitem", "einzigartig", "einzigartige"),
    "weapon": ("weapons", "waffe", "waffen"),
    "armour": ("armor", "rüstung", "rüstungen", "ruestung"),
    "jewellery": ("jewelry", "schmuck", "accessory", "accessories"),
    "onehand": ("one hand", "one handed", "einhändig", "einhand"),
    "twohand": ("two hand", "two handed", "zweihändig", "zweihand"),
    "currency": ("currencies", "währung", "währungen", "waehrung", "waehrungen"),
    "omen": ("omens", "omen of", "ritual omen"),
    "essence": ("essences", "essenz", "essenzen"),
    "fragment": ("fragments", "fragmente", "boss fragment", "bossfragment", "endgame fragment",
                 "endgame fragments", "zugangsfragmente", "access fragments"),
    "splinter": ("splinters", "splitter"),
    "key": ("keys", "schlüssel", "schluessel"),
    "reliquary-key": ("reliquary keys", "reliquienschlüssel", "reliquienschluessel",
                     "reliquienkammer schlüssel", "schlüssel zur reliquienkammer"),
    "rune": ("runes", "runen", "run"),
    "soulcore": ("soul core", "soul cores", "soulcores", "seelenkern", "seelenkerne"),
    "idol": ("idols", "götze", "götzen", "goetze"),
    "catalyst": ("catalysts", "katalysator", "katalysatoren"),
    "liquid-emotion": ("liquid emotions", "flüssige emotion", "flüssige emotionen", "fluessige emotionen"),
    "verisium": (),
    "logbook": ("logbooks", "expedition logbook", "expedition logbooks", "logbuch", "logbücher",
                "expeditionslogbuch", "expeditionslogbücher"),
    "uncut": ("uncut gem", "uncut gems", "ungeschnittene gemme", "ungeschnittene gemmen"),
    "uncut-skill": ("uncut skill gem", "uncut skill gems", "ungeschnittene fertigkeitsgemme",
                    "ungeschnittene fertigkeitsgemmen"),
    "uncut-spirit": ("uncut spirit gem", "uncut spirit gems", "ungeschnittene willegemme",
                     "ungeschnittene willegemmen", "ungeschnittene wille gemme", "ungeschnittene wille gemmen"),
    "uncut-support": ("uncut support gem", "uncut support gems", "ungeschnittene unterstützungsgemme",
                      "ungeschnittene unterstützungsgemmen"),
    "waystone": ("waystones", "map", "maps", "wegstein", "wegsteine", "karte", "karten"),
    "tablet": ("tablets", "tafel", "tafeln"),
    "precursor-tablet": ("precursor tablets", "vorläufertafel", "vorläufertafeln", "vorlaeufertafel",
                         "vorlaeufertafeln"),
    "unique-tablet": ("unique tablets", "einzigartige tafel", "einzigartige tafeln"),
    "irradiated-tablet": ("bestrahlte tafel", "bestrahlte tafeln"),
    "overseer-tablet": ("map boss tablet", "aufseher tafel", "aufseher tafeln"),
    "skill": ("skills", "gem", "gems", "gemme", "gemmen", "fertigkeit", "fertigkeiten"),
    "active": ("active skill", "active skills", "aktive fertigkeit", "aktive fertigkeiten",
               "skill gem", "skill gems", "skillgem", "skillgems"),
    "support": ("supports", "support gem", "support gems", "supportgem", "supportgems", "supportgemmen",
                "unterstützung", "unterstützungen", "unterstützungsgemme", "unterstützungsgemmen"),
    "str": ("strength", "stärke", "staerke"),
    "dex": ("dexterity", "geschicklichkeit"),
    "int": ("intelligence", "intelligenz"),
    "lineage": ("lineage gem", "lineage gems", "lineagegem", "lineagegems", "abstammungsgemme", "abstammungsgemmen"),
    "passive": ("passives", "passiv", "passivefertigkeit", "passivefertigkeiten", "passivbaum"),
    "notable": ("notables", "bedeutende passive fertigkeit"),
    "keystone": ("keystones", "schlüsselfertigkeit", "schlüsselfertigkeiten"),
    "ascendancy": ("ascendancies", "aszendenz", "aufstieg", "aufstiegsklasse", "aufstiegsklassen"),
    "small": ("small passive", "small passives", "kleine passive", "kleine passive fertigkeit"),
    "socket": ("sockets", "jewelsocket", "juwelensockel"),
    "terms": ("term", "glossary", "begriff", "begriffe", "lexikon"),
    "mechanic": ("mechanics", "mechanik", "mechaniken", "spielmechanik", "spielmechaniken"),
    "league": ("leagues", "liga", "ligen", "league mechanic", "league mechanics", "ligamechanik", "ligamechaniken"),
    "atlas": (),
    "endgame": ("endspiel",),
    "quest": ("quests", "aufgabe", "aufgaben"),
    "atlas-quest": ("atlas quests", "atlasquest", "atlasquests"),
    "campaign": ("kampagne", "gebiet", "gebiete", "area", "areas", "zone", "zones"),
    "boss": ("bosses", "bosse", "endgegner"),
    "builds": ("build", "build guide", "build guides", "buildguide", "buildguides"),
    "faq": ("league faq", "liga faq", "ligafaq", "fragen"),
    "tools": ("tool", "werkzeug", "werkzeuge"),
    "market": ("market price", "market prices", "marketprice", "marketprices", "price", "prices",
               "markt", "markt preis", "markt preise", "marktpreis", "marktpreise", "preis", "preise"),
    "tips": ("tip", "tipp", "tipps"),
    "shortcuts": ("shortcut", "hotkey", "hotkeys", "tastenkürzel", "kurzbefehl", "kurzbefehle"),
    "overlay-menu": ("runbook", "runbookmenü", "runbook menu", "overlay", "overlaymenu", "overlaymenü", "overlay-menü", "menu", "menü", "menue"),
    "constructs": ("construct", "construct map", "construct maps", "konstrukt", "konstrukte",
                   "konstrukt fundort", "konstrukt fundorte", "konstruktfundort", "konstruktfundorte"),
    "crafting": ("craft", "herstellung"),
    "regex": ("suchregex",),
    "respec": ("umskillen",),
    "abyss": ("abgrund",),
    "breach": ("riss", "risse"),
    "delirium": ("delirium splinter",),
    "ritual": (),
    "expedition": (),
    "temple": ("tempel", "atziri", "atziri's temple", "atziris tempel"),
    # 1.0 status of Lexicon entries, as their patch badge shows it.
    "verified": ("geprüft", "geprueft", "bestätigt", "bestaetigt"),
    "announced": ("angekündigt", "angekuendigt", "ankündigung", "announcement"),
    "review": ("in review", "in prüfung", "inprüfung", "in pruefung", "prüfung"),
    "legacy": (),
    "patch": ("patchnotes", "patch notes", "vorschau", "preview"),
}
CURRENCY_SCOPES = {
    "Abyss": "abyss", "Breach": "breach", "Delirium": "delirium", "Essences": "essence",
    "Expedition": "expedition", "Fragments": "fragment", "Idols": "idol", "Ritual": "ritual",
    "Atziri's Temple": "temple",
    "Runes": "rune", "Soul Cores": "soulcore", "Uncut Gems": "uncut",
}
CURRENCY_LEAGUES = {
    **{family: CURRENCY_SCOPES[family]
       for family in ("Abyss", "Breach", "Delirium", "Essences", "Expedition", "Ritual")},
    "Atziri's Temple": "atziri",
}
ATLAS_MECHANIC_LEAGUES = {
    "abyss": "abyss", "breach": "breach", "delirium": "delirium", "expedition": "expedition",
    "ritual": "ritual", "temple": "atziri",
}
FARM_GOAL_LEAGUES = {"site-omens": "ritual", "site-depths": "abyss", "site-breach": "breach"}
ATLAS_LOOKUP_LEAGUES = {
    "tablets": ATLAS_MECHANIC_LEAGUES | FARM_GOAL_LEAGUES,
    "crafting": {"desecrated": "abyss", "perfect-essences": "essence"},
}
LEAGUE_TERMS = {
    "website.desecrated-modifier": "abyss", "website.catalysts": "breach",
    "website.liquid-emotions": "delirium",
}
COMBAT_SCOPES = {
    "attack": ("attacks", "angriff", "angriffe"),
    "caster": ("cast", "spell", "spells", "zauber"),
    "damage": ("schaden",),
    "elemental": ("element", "elements", "elementar"),
    "fire": ("feuer",),
    "cold": ("kälte", "kaelte"),
    "lightning": ("blitz",),
    "physical": ("physisch",),
    "chaos": (),
    "critical": ("crit", "krit", "kritisch"),
    "minion": ("minions", "diener"),
    "life": ("leben",),
    "mana": (),
    "energy shield": ("energyshield", "es", "energieschild"),
    "resistance": ("resistances", "widerstand", "widerstände"),
    "defences": ("defenses", "defence", "defense", "defensive"),
    "speed": ("geschwindigkeit",),
    "projectile": ("projectiles", "projektil", "projektile"),
    "area of effect": ("aoe", "area damage", "wirkungsbereich", "flächenschaden"),
    "aura": ("auras", "auren"),
    "curse": ("curses", "fluch", "flüche"),
    "totem": ("totems",),
    "trap": ("traps", "fallen"),
    "trigger": ("triggers", "auslösen"),
    "ailment": ("ailments", "beeinträchtigung", "beeinträchtigungen"),
    "poison": ("gift",),
    "bleeding": ("bleed", "blutung"),
    "ignite": ("ignition", "entzünden", "entzündung"),
    "shock": ("electrocution", "schock"),
    "freeze": ("einfrieren",),
}
GEAR_SCOPES = {"armour", "weapon", "onehand", "twohand", "mace", "axe", "sword"}
GEAR_TAG_SCOPES = {
    "warstaff": "quarterstaff", "buckler": "buckler", "life_flask": "life flask",
    "mana_flask": "mana flask", "utility_flask": "utility flask",
}
TABLET_TAG_SCOPES = {
    "Abyss": "abyss", "Breach": "breach", "Delirium": "delirium", "Expedition": "expedition",
    "Ritual": "ritual", "Vaal Beacons": "temple", "Irradiated": "irradiated-tablet",
    "Map Boss": "overseer-tablet",
}
ARMOUR_TYPES = {"body armour", "shield", "helmet", "boots", "gloves", "focus"}
WEAPON_TYPES = {
    "bow", "crossbow", "staff", "quarterstaff", "wand", "sceptre", "dagger", "claw",
    "spear", "mace", "axe", "sword", "flail", "talisman", "traptool", "fishing rod",
    "one hand mace", "two hand mace", "one hand axe", "two hand axe", "one hand sword", "two hand sword",
}
ITEM_TYPE_ALIASES = {
    "body": "body armour", "body armor": "body armour", "bodyarmor": "body armour", "chest": "body armour",
    "chestplate": "body armour",
    "scepter": "sceptre", "axe": "axe", "axes": "axe", "axt": "axe", "äxte": "axe", "mace": "mace",
    "maces": "mace", "streitkolben": "mace", "sword": "sword", "swords": "sword",
    "schwert": "sword", "schwerter": "sword",
    "flasks": "flask", "charms": "charm", "bows": "bow", "shields": "shield",
    "life flask": "life flask", "life flasks": "life flask", "lebensfläschchen": "life flask",
    "lebensflasche": "life flask", "mana flask": "mana flask", "mana flasks": "mana flask",
    "manafläschchen": "mana flask", "manaflasche": "mana flask",
    "utility flask": "utility flask", "utility flasks": "utility flask",
    "utility fläschchen": "utility flask", "hilfsfläschchen": "utility flask",
    "quarterstaff": "quarterstaff", "quarterstaves": "quarterstaff", "quarterstaffs": "quarterstaff",
    "warstaff": "quarterstaff", "warstaves": "quarterstaff", "kampfstab": "quarterstaff",
    "kampfstäbe": "quarterstaff", "kampfstaebe": "quarterstaff",
    "buckler": "buckler", "bucklers": "buckler", "faustschild": "buckler", "faustschilde": "buckler",
    "relic": "relic", "relics": "relic", "trial relic": "relic", "trial relics": "relic",
    "relikt": "relic", "relikte": "relic", "prüfungsrelikt": "relic", "prüfungsrelikte": "relic",
    "incursionlimb": "transcendent limb", "transcendent limb": "transcendent limb",
    "transcendent limbs": "transcendent limb", "gliedmaße": "transcendent limb",
    "gliedmaßen": "transcendent limb", "transzendente gliedmaße": "transcendent limb",
    "transzendente gliedmaßen": "transcendent limb",
    "rings": "ring", "amulets": "amulet", "belts": "belt", "jewels": "jewel", "wands": "wand",
    "stäbe": "staff", "staffs": "staff", "staves": "staff", "zauberstäbe": "wand",
    "helme": "helmet", "helmets": "helmet", "gürtel": "belt", "armbrüste": "crossbow",
}
FILTER_TOKEN = re.compile(r"([#!])((?:stufe|level|tier)[\s_-]*[1-9]\d?\b|[^\W_]+(?:[-_][^\W_]+)*)",
                          re.IGNORECASE)
FILTER_CONTINUATION = re.compile(r"[ \t]+[^\W_]+(?:[-_][^\W_]+)*")
_PRICE_CUE = r"(?:markt ?preise?|market ?prices?|preise?|prices?)"
PLAIN_PRICE_CUE = re.compile(rf"^{_PRICE_CUE} | {_PRICE_CUE}$")
JOINED_PRICE_CUE = re.compile(r"(?:marktpreis|preis)([^\W\d_]{3,})")
NUMBERED_SCOPE = re.compile(r"(?:stufe|level|tier) ?([1-9]\d?)")
UNCUT_CURRENCY_ID = re.compile(r"currency\.uncut-(skill|spirit|support)-gem(?:-level-([1-9]\d?))?")
ENTRY_TYPE_SCOPES = {"active", "affix", "atlas", "base", "currency", "endgame", "item",
                     "league", "lineage", "passive", "skill", "support", "tablet", "terms", "unique", "waystone"}
GEM_ATTRIBUTE_BADGES = {
    "str": ("STR", "#f18b82"),
    "dex": ("Dex", "#a0e885"),
    "int": ("Int", "#8eb6ff"),
}
CONSTRUCT_STATUS = {
    "candidate": ("Kandidat", "Kandidat", "Candidate"),
    "review": ("Prüffall", "Prüffall", "Needs review"),
    "conflicting": ("Widersprüchliche Berichte", "Widersprüchliche Berichte", "Conflicting reports"),
}


class _CombiningMarks(dict):
    """Translation table that drops combining marks. Each character is classified only once."""

    def __missing__(self, codepoint):
        value = None if unicodedata.combining(chr(codepoint)) else codepoint
        self[codepoint] = value
        return value


_STRIP_COMBINING = _CombiningMarks()
_SEARCH_WORDS = re.compile(r"[^\W_]+")


def search_text(value):
    normalized = unicodedata.normalize("NFKD", value.casefold())
    if not normalized.isascii():
        normalized = normalized.translate(_STRIP_COMBINING)
    return " ".join(_SEARCH_WORDS.findall(normalized))


def warm_search_catalogue(language, website):
    """Fill the caches behind the HUD search. The first build takes over a second."""
    from poe2_build_loadout import warm_asset_indexes

    for _ in lexicon_search_entries(language, website):
        pass
    atlas_entries(language)
    editorial_entries(language)
    warm_asset_indexes()


_FEATURED_CURRENCY_RANKS = {
    search_text(name): index for index, name in enumerate(
        chain.from_iterable(FEATURED_TRADE_ITEMS[group] for group in ("Currency", "Ritual", "Fragments"))
    )
}
_FEATURED_SUPPORT_RANKS = {
    search_text(name): index for index, name in enumerate(FEATURED_TRADE_ITEMS["LineageSupportGems"])
}
_ITEM_TYPE_SCOPES = {
    search_text(kind): search_text(kind)
    for kind in GERMAN_ITEM_TYPES if not kind.startswith("Any ") and kind != "Unarmed"
}
_ITEM_TYPE_SCOPES.update({search_text(name): scope for name, scope in ITEM_TYPE_ALIASES.items()})
SCOPE_NAMES = {
    search_text(name): scope
    for scope, names in {**SEARCH_SCOPES, **COMBAT_SCOPES}.items() for name in (scope, *names)
}
for kind, title in GERMAN_ITEM_TYPES.items():
    if (scope := _ITEM_TYPE_SCOPES.get(search_text(kind))):
        SCOPE_NAMES.update({search_text(kind): scope, search_text(title): scope,
                            search_text(kind).replace(" ", ""): scope})
SCOPE_NAMES.update({search_text(name): scope for name, scope in ITEM_TYPE_ALIASES.items()})
for tier in range(1, 6):
    for tag in ("stufe", "level", "tier"):
        SCOPE_NAMES.update({f"{tag}{tier}": f"gem-tier-{tier}", f"{tag} {tier}": f"gem-tier-{tier}"})
for tier in range(1, 17):
    SCOPE_NAMES[f"waystone tier {tier}"] = SCOPE_NAMES[f"wegstein stufe {tier}"] = f"waystone-tier-{tier}"
for level in range(1, 21):
    SCOPE_NAMES[f"uncut level {level}"] = SCOPE_NAMES[f"ungeschnitten stufe {level}"] = f"uncut-level-{level}"

LEXICON_SCOPE_NAMES = {
    "spielmechaniken": "terms", "game mechanics": "terms",
    "liga mechaniken": "league", "league mechanics": "league", "geschick": "dex",
    "kleiner passivknoten": "small", "kleine passivknoten": "small",
    "small passive node": "small", "small passive nodes": "small", "jewel sockets": "socket",
    "base items": "base", "einzigartige gegenstande": "unique",
    "runen von aldur": "aldur", "runes of aldur": "aldur", "azmeri geist": "azmeri-spirit",
    "korperrustungen": "body armour", "fokusse": "focus", "speere": "spear",
    "einhandige streitkolben": "one hand mace", "zweihandige streitkolben": "two hand mace",
    "talismane": "talisman", "ringe": "ring", "amulette": "amulet", "juwelen": "jewel", "phiolen": "charm",
    "wegbereitertafeln": "precursor-tablet", "aufsehertafeln": "overseer-tablet",
    "verderbt": "corrupted", "verteidigungen": "defences", "verteidigung": "defences",
    "ausweichen": "evasion", "attribute": "attribute",
    "schneidbar": "cuttable", "gewahrt": "granted", "gewahrte fertigkeit": "granted", "granted skill": "granted",
    "fertigkeitsgemme": "skill-gem", "fertigkeitsgemmen": "skill-gem",
    "skill gem": "skill-gem", "skill gems": "skill-gem",
    "willensgemme": "spirit-gem", "spirit gem": "spirit-gem", "meta gemme": "meta-gem",
}


@lru_cache(maxsize=512)
def _property_scope(tag):
    name = search_text(tag)
    return SCOPE_NAMES.get(name) or name.replace(" ", "-")


@lru_cache(maxsize=1)
def _gem_scope_names():
    aliases = {}
    partners = defaultdict(Counter)
    for group in ("skills", "supports"):
        for row in catalogue()[group].values():
            english = [tag.strip() for tag in (row.get("tags") or "").split(",")
                       if tag.strip() not in ("", "Support", "Lineage")]
            german = [tag.strip() for tag in (row.get("tagsDe") or "").split(",")
                      if tag.strip() not in ("", "Unterstützung", "Abstammung")]
            for tag in english:
                aliases.setdefault(search_text(tag), _property_scope(tag))
            if len(english) == len(german):
                for tag, label in zip(english, german):
                    partners[search_text(label)][tag] += 1
    # The 1.0 client lists German tags in its own order ("Wirkungsbereich, Nahkampf, Hieb" for "Melee, Slam, AoE"),
    # so a German tag takes the English tag it stands beside most often.
    for label, tags in partners.items():
        aliases.setdefault(label, _property_scope(tags.most_common(1)[0][0]))
    return aliases


@dataclass(frozen=True)
class LookupEntry:
    category: str
    title: str
    target: object
    details: tuple[str, ...]
    name: str
    keywords: str
    aliases: tuple[str, ...] = ()
    url: str = ""
    favorite_ref: tuple[str, ...] = ()
    localized_names: tuple[str, ...] = ()
    scopes: frozenset[str] = frozenset()
    artwork: str = ""
    league: str = ""


def make(category, title, target=None, details=(), aliases=(), content=(), *,
         url="", favorite_ref=(), scopes=(), artwork="", league=""):
    aliases = tuple(dict.fromkeys(alias for alias in aliases if alias))
    name = search_text(title)
    localized_names = tuple(dict.fromkeys(
        normalized for label in _lexicon_titles(category, target)
        if label and (normalized := search_text(label)) and normalized != name
    ))
    return LookupEntry(category, title, target, tuple(details), name,
                       search_text(" ".join((title, *aliases, *details, *content))),
                       tuple(search_text(alias) for alias in aliases), url, favorite_ref, localized_names,
                       frozenset(scopes), artwork, league)


def game_settings_guide(language):
    titles = ("Spieleinstellungen", "Spieleinstellungen", "Game settings")
    intro = display_label((
        "Der Grundlagen-Guide zeigt dir ausgewählte PC-Spieleinstellungen und wo du sie im Spiel findest.",
        "Der Grundlagen-Guide zeigt dir ausgewählte PC-Spieleinstellungen und wo du sie im Spiel findest.",
        "This getting-started guide shows selected PC settings and where to find them in the game.",
    ), language)
    query = urlencode({"sprache": language})
    return make("tips", display_label(titles, language), target=GAME_SETTINGS_GUIDE, details=(intro,),
                aliases=(*titles, "PoE 2 Einstellungen", "Ingame Einstellungen", "Game options", "Graphics settings",
                         "Grafikeinstellungen", "Controller-Einstellungen", "Controller settings"),
                url=f"https://buildschmiede.de/spieleinstellungen/?{query}")


def lookup_favorite_path(entry):
    """Identify a destination independently of its title and the current search."""
    if entry.favorite_ref:
        return entry.favorite_ref
    category, target = entry.category, entry.target
    if category == "lexicon":
        group = target["group"]
        row = target.get("row", {})
        if row.get("currencyId"):
            return ("lexicon", "currency", row["currencyId"])
        if group in {"affixes", "pools"}:
            modifiers = target["rows"]
            ids = sorted({mod["id"] if isinstance(mod, dict) else mod.ident for mod in modifiers})
            return ("lexicon", group, target["side"], *ids)
        return ("lexicon", group, target.get("ident") or row.get("id") or
                search_text(row.get("name") or entry.title))
    if isinstance(target, dict) and target.get("id"):
        return (category, target["id"])
    if isinstance(target, tuple):
        return (category, *target)
    if isinstance(target, str) and target:
        return (category, target)
    return (category, next(iter(entry.aliases), entry.name))


def favorite_key(path):
    """The key a favorite is stored under: its path parts, URL-quoted and joined with slashes."""
    return "/".join(quote(str(part), safe="") for part in path)


def favorite_path(key):
    return tuple(unquote(part) for part in key.split("/"))


@lru_cache(maxsize=3)
def editorial_entries(language):
    directory = BASE_DIR / "shared-data"
    faq = read_json(directory / "faq.v1.json")
    maps = construct_catalog()
    entries = []
    if faq.get("schema") == "buildschmiede.faq.v1":
        for row in faq["entries"]:
            question, answer = row["question"], row["answer"]
            query = urlencode({"ansicht": "faq", "sprache": language})
            url = f'https://buildschmiede.de/grundlagen/?{query}#faq-{row["id"]}'
            topic = FAQ_TOPICS.get(row["topic"])
            entries.append(make("faq", question[language], {**row, "url": url},
                                (answer[language], row["patch"]),
                                (*question.values(), *row["aliases"]),
                                (*answer.values(), *(topic[0] if topic else ()))))
    if maps.get("schema_version") == 2:
        query = urlencode({"fundliste": "konstrukte", "sprache": language})
        rule = maps["regel"]
        chance = f'{rule["chance_durch_passive_pro_geeignetem_gegner"]:.0%}'
        condition = display_label((
            f'Nach einem Großen Spiegel „{rule["passive_de"]}“ wählen. Bei einem einzigartigen Konstrukt im aktiven Delirium-Nebel beträgt die Chance auf Groll {chance}.',
            f'Nach einem Grand Mirror „{rule["passive_en"]}“ wählen. Ein Unique Construct im aktiven Delirium Fog hat dann {chance} Chance auf Potent Liquid Contempt.',
            f'After a Grand Mirror, allocate “{rule["passive_en"]}”. A unique Construct killed in active Delirium fog then has a {chance} chance to drop Potent Liquid Contempt.',
        ), language)
        for row in maps["karten"]:
            title = row["karte_de"] if language == "de" else row["karte_en"]
            aliases = (row["karte_de"], row["karte_en"], row["quellbezeichnung"], row["boss_en"])
            evidence = display_label(CONSTRUCT_STATUS[row["evidence_class"]], language)
            url = f'https://buildschmiede.de/lexikon/?{query}#konstrukt-{row["slug"]}'
            target = {"id": row["slug"], "url": url}
            details = (row["boss_en"], evidence, row["detail"][language], condition,
                       "0.5.x · " + maps["geprueft_am"])
            entries.append(make("constructs", title, target, details, aliases,
                                (maps["gegenstand"]["de"], maps["gegenstand"]["en"],
                                 *row["detail"].values(), "Konstrukt Construct")))
    query = urlencode({"sprache": language})
    for titles, path, anchor, aliases, rows in GUIDE_TIPS:
        entries.append(make("tips", display_label(titles, language),
                            target=anchor, url=f"https://buildschmiede.de{path}?{query}#{anchor}",
                            details=tuple(display_label(row, language) for row in rows), aliases=(*titles, *aliases),
                            content=tuple(line for row in rows for line in row)))
    entries.append(game_settings_guide(language))
    return tuple(entries)


def faq_entry(language, ident):
    return next((entry for entry in editorial_entries(language)
                 if entry.category == "faq" and entry.target["id"] == ident), None)


@lru_cache(maxsize=1)
def construct_catalog():
    return read_json(BASE_DIR / "shared-data" / "konstrukt-fundorte.json")


@lru_cache(maxsize=1)
def _item_title_visibility():
    hidden, visible = set(), set()
    for row in catalogue()["items"]:
        titles = visible if lexicon_item_available(row) else hidden
        titles.update(search_text(name) for name in (row["name"], row.get("de")) if name)
    return hidden - visible, visible


def published_terms(language, website):
    hidden, visible = _item_title_visibility()
    locations = lineage_sources().locations
    for entry in website.values():
        if search_text(entry.get("catalogueItem", "")) in visible:
            continue
        # An Atlas map is no item: "Augury" stays a map even though a retired item has that name.
        if entry.get("section") != "maps" and any(search_text(title) in hidden
                                                  for title in entry["title"].values() if title):
            continue
        title = localized_text(entry["title"], language)
        summary = term_summary(entry, language)
        topic = display_label(entry.get("topicLabel") or TOPICS.get(entry.get("topic"), GROUPS["terms"]), language)
        details = (summary, topic)
        guide = league_guides().get(entry["id"])
        guide_aliases = guide.get("aliases", ()) if guide else ()
        names = (name for value in (*entry["title"].values(), *(entry.get("aliases") or ()), *guide_aliases)
                 if (name := public_name(value, entry["id"])))
        if guide:
            content = [*guide["summary"].values(), *(target["title"] for target in guide["tooltip_targets"])]
            content.extend(text for section in guide["sections"] for text in section["text"].values())
        else:
            content = [text for paragraph in entry.get("article", ()) for text in paragraph.values()]
            content.extend((entry.get("summary") or {}).values())
            if location := locations.get(entry["id"]):
                supports = catalogue()["supports"]
                for drop in location["drops"]:
                    support = supports.get(drop["supportId"], {})
                    content.extend(filter(None, (support.get("name"), support.get("de"))))
        league = guide["slug"] if guide else LEAGUE_TERMS.get(entry["id"], "")
        yield make("lexicon", title, {"group": "terms", "row": entry}, details, names, content, league=league)


@lru_cache(maxsize=12)
def catalogue_entries(language, group):
    data = catalogue()
    german = language == "de"
    entries = []
    if group == "nodes":
        lineage = lineage_sources()
        for kind, ident, row, positions in node_rows(data):
            title = row.get("de") or row["name"] if german else row["name"]
            labels = LINEAGE_GEM_LABELS if kind == "support" and is_lineage_support(row) else NODE_KINDS[kind]
            label = display_label(labels, language)
            details = (label, "Originalname") if german and not row.get("de") else (label,)
            words = [row["name"], row.get("de") or "", row.get("weapon") or "", row.get("tags") or "",
                     row.get("family") or "", row.get("tagsDe") or ""]
            words.extend((row.get("description") or {}).values())
            for field in ("stats", "statsDe", "statsHybrid"):
                words.extend(public_stats(row.get(field, ())))
            words.extend(german_stat_translations().get(stat, "") for stat in public_stats(row.get("stats", ())))
            if kind == "support":
                for location_id, _ in lineage.by_support.get(ident, ()):
                    location = lineage.locations[location_id]
                    words.extend(location["title"].values())
                    words.extend(location.get("aliases", ()))
            aliases = (public_name(alias, ident) for alias in (row["name"], row.get("de"), *row.get("aliases", ())))
            entries.append(make("lexicon", title, {
                "group": group, "facet": kind, "ident": ident, "row": row, "positions": positions,
            }, details, aliases, words))
    elif group == "items":
        for row in (*data["items"], *data.get("previewItems", ())):
            if not lexicon_item_available(row):
                continue
            if row.get("referenceOnly"):
                row = {**row, "referenceOnly": False}
            title = row.get("de") or row["name"] if german else row["name"]
            kind = row.get("kind", "base")
            properties = row.get("item", {})
            item_type = properties.get("type")
            subtitle = (GERMAN_ITEM_TYPES.get(item_type) if german else item_type) or display_label(ITEM_KINDS[kind], language)
            stats = public_stats((*row.get("stats", ()), *row.get("variants", ()), properties.get("implicit", "")))
            content = (*stats, *(german_stat_translations().get(stat, "") for stat in stats),
                       *(row.get("description") or {}).values())
            aliases = (row["name"], row.get("de") or "", row.get("base") or "", *row.get("aliases", ()))
            details = (subtitle, "Originalname") if german and not row.get("de") else (subtitle,)
            if kind == "currency":
                family = row.get("currencyFamily")
                if family in CURRENCY_FAMILIES and family != "Currency":
                    details += (family if language == "en" else CURRENCY_FAMILIES[family],)
                    content += (family, CURRENCY_FAMILIES[family])
            entries.append(make("lexicon", title, {"group": group, "facet": kind, "row": row},
                                details, aliases, content, league=item_league(kind, row)))
    elif group == "pools":
        return tuple(_profile_entries(data, language, data["profiles"]))
    return tuple(entries)


def lineage_support_entries(language):
    ids = lineage_sources().by_support
    return {entry.target["ident"]: entry for entry in catalogue_entries(language, "nodes")
            if entry.target["facet"] == "support" and entry.target["ident"] in ids}


def lexicon_terms_and_items(language, website):
    """Merge a currency's public catalogue row with its editorial article."""
    terms = tuple(published_terms(language, website))
    articles = {search_text(entry.target["row"]["title"]["en"]): entry
                for entry in terms if entry.target["row"].get("topic") == "currency"
                and entry.target["row"]["title"].get("en")}
    article_ids = {entry.target["row"]["currencyId"]: entry for entry in terms
                   if entry.target["row"].get("currencyId")}
    used = set()
    items = []
    for entry in catalogue_entries(language, "items"):
        if entry.target["facet"] == "currency":
            row = entry.target["row"]
            article = article_ids.get(row["currencyId"]) or articles.get(search_text(row["name"]))
            if article:
                used.add(article.target["row"]["id"])
                entry = replace(entry, target={**entry.target, "article": article.target["row"]},
                                keywords=entry.keywords + " " + article.keywords,
                                aliases=tuple(dict.fromkeys((*entry.aliases, *article.aliases))))
        items.append(entry)
    return [entry for entry in terms if entry.target["row"]["id"] not in used], items


def lexicon_search_entries(language, website):
    terms, items = lexicon_terms_and_items(language, website)
    return chain(terms, items, catalogue_entries(language, "nodes"), modifier_entries(language))


def _raw_modifier_names(row):
    return (public_name(row["name"], row["id"]), public_name(row.get("de", ""), row["id"]))


@lru_cache(maxsize=1)
def _modifier_names_by_id():
    names = defaultdict(set)
    for row in catalogue()["mods"]:
        names[row["id"]].update(filter(None, _raw_modifier_names(row)))
    return {ident: tuple(sorted(labels)) for ident, labels in names.items()}


def _modifier_tags(tag_sets):
    first, *rest = tag_sets
    common = set(first).intersection(*rest)
    return tuple(tag for tag in dict.fromkeys(first) if tag != "default" and tag in common)


@lru_cache(maxsize=1)
def _affix_profile_categories():
    profiles = catalogue()["profiles"]
    return {tuple(profiles[key][:4]): category
            for category in AFFIX_CATEGORIES
            for key in profile_keys(AffixFilters(category=category), profiles)}


@lru_cache(maxsize=1)
def _affix_equipment_names():
    labels = catalogue().get("affixUi", {}).get("categoryAliases", {})
    aliases = {}
    game_names = {search_text(kind): (kind, translated) for kind, translated in GERMAN_ITEM_TYPES.items()}
    for category in dict.fromkeys(_affix_profile_categories().values()):
        german, english, *_ = AFFIX_CATEGORIES[category]
        for label in (german, english, *labels.get(category, ()), *game_names.get(search_text(english), ())):
            aliases[search_text(label)] = category
    return tuple(sorted(aliases.items(), key=lambda pair: (-len(pair[0]), pair[0])))


def _profile_entries(data, language, profile_ids, excluded_ids=()):
    german = language == "de"
    known_names = _modifier_names_by_id()
    equipment_types = set(AFFIX_CATEGORIES["equipment"][2])
    groups = {}
    for family, names, urls, section, all_variants in profile_rows(data, profile_ids):
        variants = [row for row in all_variants if row.ident not in excluded_ids]
        if not variants:
            continue
        # Keep distinct families and sections apart, even when their displayed
        # text matches. Count the entire variant payload regardless of its order.
        key = (section, family, frozenset(Counter(variants).items()))
        if key not in groups:
            groups[key] = (variants, {})
        groups[key][1][names, urls] = None

    for (section, _, _), (variants, associations) in groups.items():
        first = variants[0]
        original = first.stats_en or first.names_en
        translated = first.stats_de or first.names_de
        translation = translated if german else ()
        title = (translation or first.stats_en or first.names_en or first.names_de)[0]
        label = section[not german]
        profiles = tuple((names[not german], urls[not german]) for names, urls in associations)
        if len(profiles) == 1:
            profile, url = profiles[0]
        else:
            categories = {name.partition("(")[0].rstrip() for name, _ in profiles}
            category = categories.pop() if len(categories) == 1 else ""
            count = f"{len(profiles)} " + ("profiles" if language == "en" else "Profile")
            profile = " · ".join(filter(None, (category, count)))
            url = ""
        details = (profile, label, "Originaltext") if german and not translation else (profile, label)
        side = next((side for side in ("Prefix", "Suffix") if section[1].endswith(side)), "Other")
        categories = frozenset(category for names, urls in associations
                               if (category := _affix_profile_categories().get((*names, *urls))))
        tiers = {row.level for row in variants if row.weight is not None and row.weight > 0}
        base = section[1] in {"Base Prefix", "Base Suffix"} and bool(tiers)
        equipment = any(equipment_types.intersection(AFFIX_CATEGORIES[cat][2]) for cat in categories)
        # All rows remain searchable. Ordinary equipment rolls are the first choice
        # among equally relevant stats; a long tier ladder wins over a niche effect.
        priority = ((1 if equipment else 2), -len(tiers)) if base else (3, 0)
        words = [text for row in variants for text in
                 (*row.names_en, *row.names_de, *row.stats_en, *row.stats_de, *row.tags)]
        words.extend(name for names, _ in associations for name in names)
        words.extend(name for row in variants for name in known_names.get(row.ident, ()))
        yield make("lexicon", title, {
            "group": "pools", "facet": profile, "side": side, "rows": variants, "url": url,
            "profiles": profiles,
            "section": label, "tags": _modifier_tags(row.tags for row in variants),
            "titles": (translated[0] if translated else "", original[0] if original else ""),
            "affix_categories": categories, "affix_priority": priority,
        }, details, aliases=(*first.stats_en, *first.stats_de), content=words)


def _raw_modifier_entries(data, language, covered_ids, base=None):
    german = language == "de"
    for family in affix_rows(data):
        rows = [row for row in family if row["id"] not in covered_ids and (not base or affix_applies(row, base))]
        if not rows:
            continue
        first = rows[0]
        original = public_stats(first["stats"])
        translated = public_stats(first.get("statsDe", ())) or tuple(
            filter(None, (german_stat_translations().get(stat) for stat in original)))
        translation = translated if german else ()
        name = (first.get("de") if german else None) or first["name"]
        stats = translation or original
        title = stats[0] if stats else public_name(name, first["id"])
        if not title:
            continue
        side = first["side"] if first["side"] in AFFIX_SIDES else "Other"
        details = (display_label(AFFIX_SIDES[side], language),)
        if first.get("preview"):
            # The 1.0 affixes name the new bases they are announced for.
            details = ("/".join(first["bases"]), *details)
        elif labels := POOLS.get(first["category"]):
            details = (labels[language == "en"], *details)
        if german and not translation:
            details += ("Originaltext",)
        words = [text for row in rows for text in (*_raw_modifier_names(row), *public_stats(row["stats"]),
                                                   *public_stats(row.get("statsDe", ())), *row["tags"])]
        tiers = {row["level"] for row in rows if any(weight > 0 for _, weight in row.get("weights", ()))}
        priority = ((1 if first["category"] == "equipment" else 2), -len(tiers)) if tiers else (3, 0)
        preview = {key: first[key] for key in ("preview", "patch", "patchStatus")} if first.get("preview") else {}
        yield make("lexicon", title, {
            "group": "affixes", "facet": side, "side": side, "rows": rows, "row": preview,
            "tags": _modifier_tags(row["tags"] for row in rows),
            "titles": (translated[0] if translated else public_name(first.get("de"), first["id"]),
                       original[0] if original else public_name(first["name"], first["id"])),
            "affix_priority": priority,
        }, details, aliases=(*original, *translated), content=words)


def _profile_modifier_ids(entries):
    return {row.ident for entry in entries for row in entry.target["rows"] if row.ident}


@lru_cache(maxsize=3)
def _all_modifier_entries(language):
    profiles = catalogue_entries(language, "pools")
    return profiles + tuple(_raw_modifier_entries(catalogue(), language, _profile_modifier_ids(profiles)))


def modifier_entries(language, base=None):
    """Combine profile families with raw modifiers that have no profile result in this scope."""
    if not base:
        return _all_modifier_entries(language)
    data = catalogue()
    name = base.get("modBase") or base["name"]
    keys = profile_keys(AffixFilters(base=name), data["profiles"])
    # A selectable base must resolve to a single profile. Keep ordered item rules as
    # a fallback when the catalogue can only identify an equipment category.
    profiles = ()
    if len(keys) == 1:
        allowed, excluded = set(), set()
        for row in data["mods"]:
            if rule := affix_weight_rule(row, base):
                if rule[1] > 0:
                    allowed.add(row["id"])
                elif rule[0] != "default":
                    excluded.add(row["id"])
        profiles = tuple(_profile_entries(data, language, keys, excluded - allowed))
    return profiles + tuple(_raw_modifier_entries(data, language, _profile_modifier_ids(profiles), base))


def shortcut_entries(language, hotkeys):
    for key, label, aliases in hotkeys:
        names = tuple(aliases) if key in {"Aus", "Off"} else (*aliases, key)
        yield make("shortcuts", label, target="hud", details=(key,), aliases=names,
                   favorite_ref=("shortcuts", "hud", next(iter(aliases), label)))
    for row in GUIDE.get("hotkeys", ()):
        key = row["key"]
        yield make("shortcuts", localized(row, language), target="game", details=(ui_text(key, language),),
                   aliases=(row["de"], row["en"], key, ui_text(key, "en")),
                   favorite_ref=("shortcuts", "game", row["en"], key))


def lookup_entries(language, campaign, companion, hotkeys, mode, website=None, *, search_catalogue=False, menus=()):
    # Only the public Lexicon belongs in search. TERM_CATALOG remains the HUD's internal term registry.
    website = bundled_lexicon() if website is None else website
    if search_catalogue:
        yield from menus
        yield from lexicon_search_entries(language, website)
        yield from atlas_entries(language)
    else:
        yield from published_terms(language, website)
    yield from editorial_entries(language)

    for act, area, title, names, content in campaign:
        yield make("campaign", title, target=(act, area), aliases=names, content=content)

    for boss in companion.get("bosses", ()):
        title = boss_text(boss, language)["name"]
        variants = [boss_text(boss, lang) for lang in LANGUAGES]
        names = [name for fields in variants for name in (fields["name"], fields["zone"], fields["act"])]
        notes = [fields.get(key, "") for fields in variants for key in ("quick", "reward", "prep", "plan")]
        yield make("boss", title, target=boss, aliases=(*names, *boss.get("aliases", ())), content=notes)

    yield from shortcut_entries(language, hotkeys)

    yield make("tools", localized(RESPEC["title"], language), target="respec",
               aliases=(*RESPEC["title"].values(), *RESPEC["keywords"]))
    yield make("tools", "Crafting Helper" if language == "en" else "Crafting-Helfer",
               target="crafting-helper", aliases=("Crafting-Helfer", "Crafting Helper", "Herstellung"))
    yield make("tools", "PoE 2 Regex Tool" if language == "en" else "PoE 2 Regex-Tool", target="regex",
               aliases=("Regex", "Regex-Tool", "Regular Expression", "Regulärer Ausdruck"),
               content=("Händler", "Lager", "Vendor", "Stash", "Wegsteine", "Waystones", "Tablets", "Relikte", "Relics"))
    yield make("tools", "Affixes & Modifiers" if language == "en" else "Affixe & Modifikatoren", target="affixes",
               aliases=("Affixe", "Affixes", "Affix-Datenbank", "Affix database", "Crafting-Tags", "Crafting tags", "Modpools",
                        "Mod pools", "Rollgewicht", "Roll weight", "Itemlevel", "Gegenstandsstufe"))
    yield make("tools", "Web Build Planner ↗" if language == "en" else "Build-Planer auf der Website ↗",
               target="build-planner-web", aliases=("Build Planner", "Build-Planer", "Web-Planer", "Passive Tree", "Passivbaum"))
    yield make("tools", "PoB2 converter" if language == "en" else "PoB2-Konverter", target="pob-converter",
               aliases=("PoB2-Konverter", "PoB2 converter", "Path of Building", "PoB", "PoB-Code", "PoB code",
                        "Konverter", "Converter", "Umwandeln", "Convert"),
               content=("Mobalytics", "poe.ninja", "Build Planner", "Export", "Loadout"))
    for key, titles in AFFIX_TIPS.items():
        yield make("tips", display_label(titles, language), target=key,
                   aliases=(*titles, "Affix-Guide", "Affix guide"))
    for tip in GUIDE.get("tips", ()):
        yield make("tips", localized(tip["title"], language), details=(localized(tip["body"], language),),
                   aliases=tuple(tip["title"].values()), content=tuple(tip["body"].values()),
                   favorite_ref=("tips", "guide", tip.get("id") or tip["title"]["en"]))
    for ident, tip in CATALOG.get("townTipPool", {}).items():
        text = localized(tip.get(mode, {}), language)
        if text:
            content = [row[lang] for row in tip.values() for lang in LANGUAGES if lang in row]
            yield make("tips", text.split(". ", 1)[0].removesuffix("."), details=(text,), content=content,
                       favorite_ref=("tips", "town", ident))

    for build in companion.get("builds", ()):
        stages = [stage_view(stage, language) for stage in build.get("stages", ())]
        content = [plain_guide_text(line) for key in BUILD_TOPICS for line in editorial_lines(build, key, language)]
        content.extend(line for stage in stages for key in ("nextSteps", "playstyle", "why", "quests",
                                                             "skills", "passives", "craft") for line in stage[key])
        yield make("builds", build["name"], target=build,
                   aliases=(build["author"], *(stage["label"] for stage in stages)), content=content)


@lru_cache(maxsize=3)
def atlas_entries(language):
    atlas = read_json(BASE_DIR / "poe2_endgame_atlas.json")
    preview = read_json(BASE_DIR / "shared-data" / "atlas-quests-preview.v1.json")
    entries = [make("atlas", "Endgame", {"tab": "home"}, aliases=("Atlas", "Endspiel"),
                    favorite_ref=("menu", "endgame"))]
    translations = atlas.get("localized_text", {})
    crafting = atlas.get("crafting", {})
    tablets = atlas.get("tablets", {})
    progression = atlas.get("progression", {})
    for tab, rows in (
            ("progression", progression.get("stages", ())),
            ("crafting", (*crafting.get("slots", ()), *crafting.get("special_layers", ()))),
            ("affixes", crafting.get("affixes", ())),
            ("tablets", (*tablets.get("types", ()), *tablets.get("presets", ()), *tablets.get("regexes", ())))):
        for row in rows:
            label = row["label"]
            title = translations.get(language, {}).get(label, label)
            aliases = (table.get(label, label) for table in translations.values())
            target = {"tab": tab, "page_title": title}
            if row.get("experimental"):
                target["experimental"] = True
            entries.append(make("atlas", title, target,
                                aliases=(label, *aliases), content=_atlas_text(row),
                                favorite_ref=("atlas", tab, row["id"]),
                                league=ATLAS_LOOKUP_LEAGUES.get(tab, {}).get(row["id"], "")))
    for row in atlas.get("website_sections", ()):
        tab = {"atlas-entry": "progression", "atlas-details": "progression"}.get(row["placement"], row["placement"])
        content = tuple(line for body in row["body"].values() for line in body)
        title = row["title"][language]
        entries.append(make("atlas", title, {"tab": tab, "anchor": row["id"], "page_title": title},
                            details=row["body"][language], aliases=row["title"].values(), content=content,
                            favorite_ref=("atlas", tab, row["id"])))
    if preview.get("schema") == "buildschmiede.atlas-questvorschau":
        for quest in preview["questlines"]:
            title = quest["title"][language]
            target = {"tab": "quests", "anchor": quest["id"]}
            content = tuple(line for step in quest["steps"] for line in step["text"].values())
            league = ATLAS_MECHANIC_LEAGUES.get(quest["id"].removeprefix("atlas-"), "")
            entries.append(make("atlas", title, target, details=(quest["steps"][0]["text"][language],),
                                aliases=(*quest["title"].values(), *quest.get("search_aliases", ())), content=content,
                                favorite_ref=("atlas", "quests", quest["id"]), league=league))
    return tuple(entries)


def _atlas_text(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _atlas_text(item)
    elif isinstance(value, dict):
        for name, item in value.items():
            if name not in {"id", "source_ids", "slots", "builds", "pattern", "pattern_de", "pattern_hybrid"}:
                yield from _atlas_text(item)


def _is_omen(entry):
    return (entry.category == "lexicon" and entry.target.get("facet") == "currency"
            and entry.target["row"].get("currencyId", "").startswith("currency.omen-"))


def lookup_kind(entry):
    if entry.category == "atlas":
        if entry.target["tab"] == "home":
            return "overlay-menu"
        if entry.target["tab"] == "quests":
            return "atlas-quests"
    if entry.category == "tools" and entry.target in {"respec", "crafting-helper", "regex", "affixes", "build-planner-web",
                                                      "pob-converter"}:
        return "overlay-menu"
    if entry.category != "lexicon":
        return entry.category
    group = entry.target["group"]
    if group == "items" and _is_omen(entry):
        return "omen"
    if group in {"items", "nodes"}:
        facet = entry.target.get("facet")
        if group == "nodes" and facet == "support" and is_lineage_support(entry.target["row"]):
            return "lineage"
        return facet or group
    if group in {"pools", "affixes"}:
        return "mods"
    if group == "terms":
        record = entry.target["row"]
        if record["id"] in league_guides():
            return "league"
        if record.get("mechanic"):
            return "mechanics"
    return group


def lookup_tag(entry, language):
    """Describe a result in the local vocabulary, including its Lexicon section."""
    kind = lookup_kind(entry)
    if kind == "terms":
        row = entry.target["row"]
        labels = row.get("topicLabel") or TOPICS.get(row.get("topic"), GROUPS["terms"])
    else:
        labels = LOOKUP_KIND_LABELS.get(kind, CATEGORIES.get(kind, CATEGORIES[entry.category]))
    return display_label(labels, language)


def _lexicon_titles(category, target):
    if category != "lexicon" or not target:
        return "", ""
    group = target.get("group")
    record = target.get("row", {})
    if group == "terms":
        titles = record.get("title", {})
        return titles.get("de"), titles.get("en")
    if group in {"items", "nodes"}:
        return record.get("de"), record.get("name")
    return target.get("titles", ("", ""))


def lookup_alternate_title(entry, language):
    """Return a known title in the other client language for search rows."""
    de, en = _lexicon_titles(entry.category, entry.target)
    title = en if language == "de" else de
    return title if title and title.casefold() != entry.title.casefold() else ""


def lookup_gem_attributes(entry):
    target = entry.target
    if (entry.category != "lexicon" or target.get("group") != "nodes"
            or target.get("facet") not in {"skill", "support"}):
        return ()
    attributes = target["row"].get("attributeRequirements") or ()
    return tuple(attribute for attribute in GEM_ATTRIBUTE_BADGES if attribute in attributes)


LOOKUP_KIND_LABELS = {
    **GROUPS, **ITEM_KINDS, **NODE_KINDS,
    "atlas-quests": ("Atlas-Quests", "Atlas-Quests", "Atlas quests"),
    "mechanics": MECHANICS_LABELS,
    "omen": ("Omen", "Omen", "Omen"),
    "lineage": LINEAGE_GEM_LABELS,
}


def _search_names(entry, complete=False):
    primary, alias = 0, 1
    if entry.category == "lexicon":
        group = entry.target["group"]
        if group in ("affixes", "pools"):
            # Affix aliases include internal tier names, shared by many entries.
            alias = 2
        elif group == "nodes" and entry.target.get("facet") == "small":
            # Same-named minor passive variants should not crowd out the editorial entry.
            primary = alias = 2
        elif group == "items" and entry.target.get("facet") == "currency":
            alias = 0
        elif group == "terms":
            # The label in a different language is still an exact title.
            yield from ((name, primary) for name in entry.localized_names)
        if complete and group != "terms":
            yield from ((name, primary) for name in entry.localized_names)
    elif entry.category == "atlas" and entry.target.get("page_title"):
        primary = 1
    yield entry.name, primary
    yield from ((name, alias) for name in entry.aliases)


def _name_match(phrase, needle, tokens, prefix, name, priority, partial=False):
    if phrase == name:
        return 0, priority, 0
    padded = f" {name} "
    if needle in padded:
        return (1 if name.startswith(phrase) else 2), priority, 0
    if prefix and needle[:-1] in padded:
        return (3 if name.startswith(phrase) else 4), priority, len(name) - len(phrase)
    if len(tokens) > 1 and tokens <= set(name.split()):
        return 5, priority, 0
    if partial and (phrase in name or (len(tokens) > 1 and all(token in name for token in tokens))):
        return 6, priority, len(name) - len(phrase)
    return None


@lru_cache(maxsize=8192)
def _single_typo(word, candidate):
    """Allow a single insertion, deletion, substitution or adjacent swap."""
    if abs(len(word) - len(candidate)) > 1:
        return False
    first = next((index for index, pair in enumerate(zip(word, candidate)) if pair[0] != pair[1]),
                 min(len(word), len(candidate)))
    left, right = word[first:], candidate[first:]
    if len(left) == len(right):
        return left[1:] == right[1:] or (
            len(left) >= 2 and left[:2] == right[:2][::-1] and left[2:] == right[2:])
    short, long = sorted((left, right), key=len)
    return short == long[1:]


def _fuzzy_name(words, name, *, partial=False):
    candidates = name.split()
    minimum = 2 if len(words) > 1 else 4
    for offset in range(len(candidates) - len(words) + 1):
        errors = [(word, candidate) for word, candidate in zip(words, candidates[offset:]) if word != candidate]
        if len(errors) != 1:
            continue
        word, candidate = errors[0]
        if len(word) >= minimum and _single_typo(word, candidate):
            return 1, len(candidates) - len(words), offset
        if (partial and word == words[-1] and 4 <= len(word) < len(candidate)
                and _single_typo(word, candidate[:len(word)])):
            return 2, len(candidates) - len(words), offset
        if len(words) > 1 and word == words[-1] and len(word) == 2 and len(candidate) == 3 and word[0] == candidate[0]:
            # A short last word can have a missing and a wrong letter when the rest of the name is exact.
            return 2, len(candidates) - len(words), offset
    return None


def _matched_entries(ranked, limit):
    if not ranked:
        return []
    ranked.sort(key=lambda row: (row[0], row[1].name))
    best, _ = ranked[0]
    return [entry for score, entry in ranked[:limit] if score == best]


def _featured_trade_rank(entry):
    if entry.category != "lexicon":
        return None
    target = entry.target
    group, facet = target["group"], target.get("facet")
    if (group, facet) == ("items", "currency"):
        return _FEATURED_CURRENCY_RANKS.get(search_text(target["row"]["name"]))
    if (group, facet) == ("nodes", "support"):
        return _FEATURED_SUPPORT_RANKS.get(search_text(target["row"]["name"]))
    return None


def _matched_names(ranked, limit):
    strongest = min(score for score, _ in ranked)
    if strongest[0] not in (1, 2):
        return _matched_entries(ranked, limit)

    # Promote whole-word matches before the ordinary name results, even when
    # the term is inside the title, as with Light in Omen of Light.
    matches = []
    for score, entry in ranked:
        if score[0] > 2:
            continue
        trade_rank = _featured_trade_rank(entry)
        if trade_rank is not None:
            priority = (0, trade_rank)
        elif score[1] == 0 and entry.category == "lexicon" and entry.target["group"] == "terms":
            priority = (1, 0)
        elif score == strongest:
            priority = (2, 0)
        else:
            continue
        matches.append((priority, score, entry))
    matches.sort(key=lambda match: (match[0], match[1], match[2].name))
    return [entry for _, _, entry in matches[:limit]]


def _combat_scopes(tags):
    return {_property_scope(tag.strip()) for tag in tags} & COMBAT_SCOPES


def _currency_subtype_scopes(row, family):
    ident = row.get("currencyId") or ""
    slug_parts = ident.removeprefix("currency.").split("-")
    if family == "breach" and ident.endswith("-catalyst"):
        return {"catalyst"}
    if family == "delirium" and "liquid" in slug_parts:
        return {"liquid-emotion"}
    if family == "expedition":
        if ident.endswith("verisium"):
            return {"verisium"}
        if ident == "currency.expedition-logbook":
            return {"logbook"}
    if "key" in slug_parts:
        return {"key", "reliquary-key"} if family == "fragment" and "reliquary" in slug_parts else {"key"}
    if uncut := UNCUT_CURRENCY_ID.fullmatch(ident):
        gem_type, level = uncut.groups()
        scopes = {"uncut", f"uncut-{gem_type}"}
        if level:
            scopes.add(f"uncut-level-{level}")
        return scopes
    return set()


def _endgame_access_scope(row):
    identification = row.get("currencyId")
    if identification in {"currency.breach-splinter", "currency.simulacrum-splinter"}:
        return "splinter"
    if row.get("currencyFamily") == "Fragments" or identification == "currency.simulacrum":
        return "fragment"
    for game_id in (*row.get("gameIds", ()), row.get("gameId") or ""):
        if game_id.endswith("PinnacleKeyShard"):
            return "splinter"
        if game_id.endswith("PinnacleKey"):
            return "key"
        if game_id.startswith("Metadata/Items/MapFragments/") or game_id.endswith(("/ExpeditionLogbook", "/Expedition2Logbook")):
            return "fragment"
    return ""


def item_league(kind, row):
    if kind == "currency":
        return CURRENCY_LEAGUES.get(row.get("currencyFamily"), "")
    if kind == "tablet":
        leagues = {ATLAS_MECHANIC_LEAGUES[scope] for tag in row.get("tags") or ()
                   if (scope := TABLET_TAG_SCOPES.get(tag)) in ATLAS_MECHANIC_LEAGUES}
        if len(leagues) == 1:
            return leagues.pop()
    return ""


def item_scopes(kind, row, *, complete=False):
    if kind == "currency":
        scopes = {"currency"}
        family = CURRENCY_SCOPES.get(row.get("currencyFamily"))
        if family:
            scopes.add(family)
        if (row.get("currencyId") or "").startswith("currency.omen-"):
            scopes.add("omen")
        if access := _endgame_access_scope(row):
            scopes.add("endgame")
            if access != "fragment":
                scopes.add(access)
            if complete:
                scopes.add("fragment")
        return scopes | _currency_subtype_scopes(row, family)

    scopes = {"item", kind}
    tags = row.get("tags") or ()
    if kind in {"tablet", "waystone"}:
        scopes.add("endgame")
    if kind == "waystone" and row.get("mapTier"):
        scopes.add(f"waystone-tier-{row['mapTier']}")
    if kind == "tablet":
        if str(row.get("rarity", "")).casefold() == "unique":
            scopes.update(("unique", "unique-tablet"))
        else:
            scopes.add("precursor-tablet")
        scopes.update(TABLET_TAG_SCOPES[tag] for tag in tags if tag in TABLET_TAG_SCOPES)
    if kind in ("base", "unique"):
        scopes.add("gear")
        scopes.update(GEAR_SCOPES.intersection(tags))
        scopes.update(GEAR_TAG_SCOPES[tag] for tag in tags if tag in GEAR_TAG_SCOPES)
        scopes.update({_property_scope(tag) for tag in tags if tag != "default"} - ENTRY_TYPE_SCOPES)
        if "utility flask" in scopes:
            scopes.add("charm")
        item_type = row.get("item", {}).get("type") or row.get("type") or ""
        if scope := _ITEM_TYPE_SCOPES.get(item_type.casefold().replace("_", " ")):
            scopes.add(scope)
            if scope in {"ring", "amulet", "belt"}:
                scopes.add("jewellery")
            if scope in WEAPON_TYPES:
                scopes.add("weapon")
            if scope in ARMOUR_TYPES:
                scopes.add("armour")
            if scope.startswith(("one hand ", "two hand ")):
                hand, _, family = scope.split()
                scopes.update((hand + "hand", family))
    return scopes


def _entry_scopes(entry, complete=False):
    scopes = _base_entry_scopes(entry, complete)
    if entry.category == "lexicon" and (target := entry.target).get("group") in ("nodes", "items", "terms"):
        scopes |= entry_status_scopes(target["group"], target.get("facet"), target.get("row", {}))
    return scopes


def _base_entry_scopes(entry, complete=False):
    category, target = entry.category, entry.target
    if category == "build-section":
        return {"builds"}
    if category == "atlas":
        tab = target["tab"]
        if tab == "home":
            return {"atlas", "overlay-menu"}
        if tab == "quests":
            return {"atlas", "quest", "atlas-quest"}
        if tab == "crafting":
            return {"atlas", "crafting"}
        return {"atlas"}
    if category == "tools":
        return {"tools", lookup_kind(entry), "crafting" if target == "crafting-helper" else target}
    if category == "overlay-menu" and isinstance(target, tuple) and target[:2] == ("lookup", "market"):
        return {category, "market", *entry.scopes}
    if category != "lexicon":
        return {category, *entry.scopes}

    group, kind = target["group"], target.get("facet")
    if group in ("affixes", "pools"):
        properties = {_property_scope(tag) for tag in target.get("tags", ())}
        if "support" in properties:
            properties.add("support-property")
        return {"affix", target["side"].lower()} | (properties - ENTRY_TYPE_SCOPES)
    if group == "items":
        return item_scopes(kind, target["row"], complete=complete)
    if group == "nodes":
        if kind not in ("skill", "support"):
            scopes = {"passive", kind}
            if target["row"].get("class") or any(target.get("positions") or ()):
                scopes.add("ascendancy")
            return scopes
        row = target["row"]
        traits = {_property_scope(tag) for tag in gem_tags(row)}
        scopes = {"skill", *lookup_gem_attributes(entry), *(traits - {"lineage"})}
        if kind == "skill":
            scopes.add("active")
            if isinstance(row.get("cuttable"), bool):
                scopes.add("cuttable" if row["cuttable"] else "granted")
            if row.get("kind") in {"skill", "spirit", "meta"}:
                scopes.add(row["kind"] + "-gem")
        else:
            scopes.add("support")
            if is_lineage_support(row):
                scopes.add("lineage")
            if (tier := row.get("tier")) in (1, 2, 3, 4, 5):
                scopes.add(f"gem-tier-{tier}")
        return scopes
    if group == "terms":
        row = target["row"]
        scopes = {"terms"}
        if row.get("mechanic"):
            scopes.add("mechanic")
        if row.get("ascendancy"):
            scopes.add("ascendancy")
        if row.get("topic") == "quest":
            scopes.add("quest")
        english_title = row["title"].get("en") or ""
        if (scope := SCOPE_NAMES.get(search_text(english_title))) in COMBAT_SCOPES:
            scopes.add(scope)
        if row.get("id") in league_guides():
            scopes.update(("league", "mechanic"))
            scopes.add({"atziri": "temple"}.get(row["id"], row["id"]))
            if scope in CURRENCY_SCOPES.values():
                scopes.add(scope)
        return scopes
    return set()


@lru_cache(maxsize=2)
def _filter_prefixes(complete):
    prefixes = set()
    for alias in _search_scope_aliases(complete):
        parts = alias.split()
        prefixes.update(" ".join(parts[:end]) for end in range(1, len(parts)))
    return prefixes


def _filter_tokens(query, aliases, prefixes):
    previous_end = -1
    for token in FILTER_TOKEN.finditer(query):
        start = token.start()
        if start and start != previous_end and (query[start - 1].isalnum() or query[start - 1] in "_#!"):
            continue
        name, end = search_text(token[2]), token.end()
        candidate, cursor = name, end
        # Consume following words only when they complete a known filter.
        while candidate in prefixes and (word := FILTER_CONTINUATION.match(query, cursor)):
            candidate += " " + search_text(word[0])
            cursor = word.end()
            if candidate in aliases:
                name, end = candidate, cursor
        previous_end = end
        yield token[1], name, start, end


def _search_terms(query, *, complete=False):
    query = unicodedata.normalize("NFC", query[:QUERY_LIMIT])
    if not query.strip():
        return query, "", set(), set(), []
    aliases = _search_scope_aliases(complete)
    tokens = tuple(_filter_tokens(query, aliases, _filter_prefixes(complete)))
    declared_scopes = {aliases.get(name, "") for operator, name, _, _ in tokens if operator == "#"}
    uncut = any(scope == "uncut" or scope.startswith("uncut-") for scope in declared_scopes)
    numbered_scope = "uncut-level" if uncut else ("waystone-tier" if declared_scopes & {"waystone", "endgame"} else "")
    scopes = {"#": set(), "!": set()}
    matched = []
    parts = []
    start = 0
    for operator, name, first, last in tokens:
        scope = aliases.get(name)
        if numbered_scope and (number := NUMBERED_SCOPE.fullmatch(name)):
            scope = f"{numbered_scope}-{number[1]}"
        elif uncut:
            scope = {
                "active": "uncut-skill", "skill": "uncut-skill", "skill-gem": "uncut-skill",
                "support": "uncut-support", "spirit": "uncut-spirit", "spirit-gem": "uncut-spirit",
            }.get(scope or name, scope)
        if not scope and (complete or operator == "!"):
            scope = name.replace(" ", "-")
        if scope:
            parts.append(query[start:first])
            start = last
            scopes[operator].add(scope)
            matched.append((operator, scope, first, last))
    parts.append(query[start:])
    phrase = search_text(" ".join(parts))
    if complete and (aliases.get(phrase) == "lineage" or phrase in {
        "lineage support", "lineage support gem", "lineage support gems",
        "abstammungs unterstutzungsgemme", "abstammungs unterstutzungsgemmen",
    }):
        phrase = ""
        scopes["#"].add("lineage")
    return query, phrase, scopes["#"], scopes["!"], matched


@lru_cache(maxsize=2)
def _search_scope_aliases(complete):
    if complete:
        return SCOPE_NAMES | _gem_scope_names() | LEXICON_SCOPE_NAMES
    return _gem_scope_names() | SCOPE_NAMES


def search_filter_selected(query, scope):
    if not query.strip():
        return ""
    _, _, included, excluded, _ = _search_terms(query, complete=True)
    return "!" if scope in excluded else "#" if scope in included else ""


def toggle_search_filter(query, scope, operator="#"):
    value, phrase, included, _, tokens = _search_terms(query, complete=True)
    if not phrase and not tokens and included == {"lineage"} and scope == "lineage":
        return "" if operator == "#" else "!lineage"
    selected = False
    parts = []
    start = 0
    for typed_operator, key, first, last in tokens:
        if key == scope:
            selected |= typed_operator == operator
            parts.append(value[start:first])
            start = last
    parts.append(value[start:])
    if not selected:
        parts.append(operator + scope.replace(" ", "-"))
    updated = " ".join(" ".join(parts).split())
    return updated if len(updated) <= QUERY_LIMIT else value


def _with_related_league(matches, entries, limit):
    articles = [entry for entry in matches if entry.category == "lexicon"]
    if len(articles) != 1 or (limit is not None and len(matches) >= limit) or "currency" not in _entry_scopes(articles[0]):
        return matches
    currency_id = articles[0].target["row"].get("currencyId")
    if not currency_id:
        return matches
    linked = {ident for ident, guide in league_guides().items()
              if any(target["id"] == currency_id for target in guide["tooltip_targets"])}
    if linked:
        for entry in entries:
            if entry.category == "lexicon" and entry.target["group"] == "terms" and entry.target["row"]["id"] in linked:
                return [*matches, entry]
    return matches


def _scope_order(entry):
    if (trade_rank := _featured_trade_rank(entry)) is not None:
        return 0, trade_rank, (0, 0), entry.name
    editorial = entry.category == "lexicon" and entry.target["group"] == "terms"
    return (1 if editorial else 2), 0, _affix_priority(entry), entry.name


def _affix_priority(entry):
    if _is_small_passive(entry):
        return SMALL_PASSIVE_PRIORITY
    return entry.target.get("affix_priority", (0, 0)) if entry.category == "lexicon" else (0, 0)


# A stat word such as "physical" names a dozen minor passives of the same name. They follow the ordinary
# gear affixes (1, -tiers) and come before league-only rows (3, 0).
SMALL_PASSIVE_PRIORITY = (2, 0)


def _is_small_passive(entry):
    return (entry.category == "lexicon" and entry.target.get("group") == "nodes"
            and entry.target.get("facet") == "small")


def _affix_equipment_query(phrase):
    for label, category in _affix_equipment_names():
        if phrase.startswith(label + " "):
            return phrase[len(label) + 1:], category
        if phrase.endswith(" " + label):
            stat = phrase[:-len(label) - 1]
            return re.sub(r" (?:on|for|auf|fur)$", "", stat), category
    return phrase, ""


def _context_priority(entry, context):
    """Prefer the open phase or area, then related entries from the same section."""
    category, selection, phase = context
    kind, target = entry.category, entry.target
    if category == "builds" and kind == "build-section":
        build, stage, _ = target
        if (build, stage) == (selection, phase):
            return 0
        return 1 if build == selection else 2
    if kind == "overlay-menu":
        if category == "notes" and target == ("notes",):
            return 0
        if target[:2] == ("lookup", category):
            return 0 if selection and target[2:] == (selection,) else 1
        if category == "atlas" and target[0] == "endgame":
            return 0 if target[1] == selection else 1
    if kind == category:
        if kind == "campaign":
            return 0 if target[1] == selection else 1
        if kind == "atlas":
            return 0 if target["tab"] == selection else 1
        if kind == "lexicon":
            return 0 if target["group"] == selection else 1
        if kind == "market":
            return 0 if target[0] == selection else 1
        if isinstance(target, dict) and selection and selection in (target.get("id"), target.get("topic")):
            return 0
        return 1
    if category == "campaign" and kind == "boss":
        return 2
    if kind == "faq" and target.get("topic") == category:
        return 2
    return 3


def search_entries(entries, query, *, limit=SEARCH_LIMIT, browse_scopes=False, complete=False, context=None):
    """Rank names, and apply inclusion and exclusion against structured filters."""
    _, phrase, included, excluded, _ = _search_terms(query, complete=complete)
    if not (phrase or included or excluded) or (limit is not None and limit < 1):
        return []
    if complete and 0 < len(phrase) < 2:
        return []
    if complete and included and "market" not in excluded and re.fullmatch(_PRICE_CUE, phrase):
        included.add("market")
        phrase = ""
    if complete and "affix" in included:
        for scopes in (included, excluded):
            if "support" in scopes:
                scopes.remove("support")
                scopes.add("support-property")
    if included or excluded:
        entries = tuple(entry for entry in entries
                        if included <= (facets := _entry_scopes(entry, complete)) and not excluded & facets)
    else:
        entries = tuple(entries)
    if not phrase:
        matches = sorted(entries, key=lambda entry: (_context_priority(entry, context), _scope_order(entry))
                         if context else _scope_order(entry))
        return matches if browse_scopes else matches[:limit]
    if complete and "market" not in excluded and (prices := _search_implicit_prices(entries, phrase, limit, context)):
        return prices
    if complete and "affix" in included:
        stat, category = _affix_equipment_query(phrase)
        if category and not any(phrase in (entry.name, *entry.localized_names, *entry.aliases) for entry in entries):
            candidates = tuple(entry for entry in entries if category in entry.target.get("affix_categories", ()))
            if matches := _search_ranked_entries(candidates, stat, limit, True, context):
                return matches
    return _search_ranked_entries(entries, phrase, limit, complete, context)


def _search_implicit_prices(entries, phrase, limit, context):
    market_query = PLAIN_PRICE_CUE.sub("", phrase, count=1)
    joined = JOINED_PRICE_CUE.fullmatch(phrase) if market_query == phrase else None
    if joined:
        market_query = joined[1]
    if market_query == phrase:
        return []
    # Keep real titles such as Blood Price when the price cue is part of the name.
    if any(entry.category != "market" and phrase in (entry.name, *entry.localized_names) for entry in entries):
        return []
    if joined:
        # A joined word is a price query only when its suffix begins a known item name.
        candidates = tuple(entry for entry in entries if entry.category == "market"
                           and any(word.startswith(market_query) for name in entry.aliases for word in name.split()))
    else:
        candidates = tuple(entry for entry in entries
                           if entry.category in {"market", "overlay-menu"} and "market" in _entry_scopes(entry))
    return _search_ranked_entries(candidates, market_query, limit, True, context)


def _search_ranked_entries(entries, phrase, limit, complete, context):
    words = phrase.split()
    tokens = set(words)
    needle = f" {phrase} "
    prefix = len(words[-1]) >= (2 if complete else 3)
    if not context and phrase in {"omen", "omens"} and (omens := [entry for entry in entries if _is_omen(entry)]):
        return sorted(omens, key=_scope_order)[:limit]

    def rank_results(ranked, best_only=False):
        if complete:
            def order(pair):
                score, entry = pair
                affinity = _affix_priority(entry)
                band = score[0]
                priority = _context_priority(entry, context) if context else 0
                if band == 0 and _is_small_passive(entry):
                    # "Physical Damage" is the exact name of many minor passives, not the one meant.
                    band = 1
                if context or affinity[0]:
                    # The exact name leads. A phrase in the open guide belongs alongside
                    # whole-word matches, before unrelated substring matches.
                    if band in (1, 2) or (band == 7 and context and priority < 3):
                        band = 1
                    elif band in (3, 4) and affinity[0]:
                        # An unfinished word such as "physisch" ranks the same way as the whole word.
                        band = 3
                return band, priority, affinity, score, entry.name
            ranked.sort(key=order)
            return [entry for _, entry in ranked[:limit]]
        if best_only:
            return _matched_entries(ranked, limit)
        return _matched_names(ranked, limit)

    ranked, guide_text = [], []
    for entry in entries:
        scores = [match for name, priority in _search_names(entry, complete)
                  if (match := _name_match(phrase, needle, tokens, prefix, name, priority, complete)) is not None]
        if scores:
            ranked.append((min(scores), entry))
        elif complete and context and len(phrase) >= 3 and entry.category not in {"lexicon", "market"}:
            if needle in f" {entry.keywords} ":
                guide_text.append(((7, 0, 0), entry))
            elif len(tokens) > 1 and tokens <= set(entry.keywords.split()):
                guide_text.append(((8, 0, 0), entry))
    if ranked:
        return _with_related_league(rank_results(ranked + guide_text), entries, limit)

    if any(len(word) >= 4 for word in words):
        for entry in entries:
            scores = [(*match, priority) for name, priority in _search_names(entry, complete)
                      if (match := _fuzzy_name(words, name, partial=complete and entry.category == "market")) is not None]
            if scores:
                ranked.append((min(scores), entry))
        if ranked:
            # A guide can also match by typo. Keep the stronger name result for that entry.
            found = {id(entry) for _, entry in ranked}
            ranked.extend((score, entry) for score, entry in guide_text if id(entry) not in found)
            return rank_results(ranked, best_only=True)

    if len(phrase) < 3:
        return []
    for entry in entries:
        content = f" {entry.keywords} "
        if needle in content:
            ranked.append(((0,), entry))
        elif len(tokens) > 1 and tokens <= set(entry.keywords.split()):
            ranked.append(((1,), entry))
    if complete:
        return rank_results(ranked)
    return _matched_entries(ranked, 5 if limit is None else min(limit, 5))


def find_entries(entries, query, category):
    if category == "lexicon" and query.strip():
        return search_entries((entry for entry in entries if entry.category == category), query,
                              complete=True, limit=None)
    _, phrase, included, excluded, _ = _search_terms(query)
    words = phrase.split()
    if not (words or included or excluded) and query.strip():
        return []
    matches = [entry for entry in entries if (category == "all" or entry.category == category)
               and (not (included or excluded) or (
                   included <= (facets := _entry_scopes(entry)) and not excluded & facets))
               and all(word in entry.keywords for word in words)]
    def rank(entry):
        names = (entry.name, *entry.aliases)
        return (
            not words and entry.target != "respec",
            not words and category == "tips" and entry.target not in AFFIX_TIPS,
            bool(words) and phrase not in names,
            bool(words) and entry.name != phrase,
            bool(words) and not any(phrase in name for name in names),
            bool(words) and not all(any(word in name for name in names) for word in words),
            bool(words) and entry.category == "lexicon" and entry.target["group"] != "terms",
            bool(words) and not entry.name.startswith(phrase),
            entry.name,
        )

    return sorted(matches, key=rank)

