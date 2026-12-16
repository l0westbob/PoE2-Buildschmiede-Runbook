"""Constants, small records and helpers shared by the Runbook HUD modules."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import server
from plattform import data_dir
from poe2_endgame_atlas_ui import ATLAS_TABS
from poe2_focus_route import act_one_focus_area
from poe2_language import CATALOG, LANGUAGES
from poe2_lexicon_ui import TITLE_ROLE_COLORS
from poe2_overlay_theme_art import CHRISTMAS_MOTIF, CLASSIC, ThemeTreatment, mix_color
from poe2_overlay_version import APP_NAME, INSTALLED_BUILD
from poe2_r18_features import PALETTE, TERM_CATALOG, term_aliases
from poe2_shared_content import campaign_section_rows


BASE_DIR = Path(__file__).resolve().parent
COMPANION_FILE = BASE_DIR / "poe2_campaign_companion.json"
ATLAS_FILE = BASE_DIR / "poe2_endgame_atlas.json"
BRAND_IMAGES = BASE_DIR / "web" / "images"
BRAND_URL = "https://buildschmiede.de/"
TITLE = APP_NAME
HUD_HEIGHT_LIMIT = "campaign_height_limit"
DATA_DIR = data_dir(BASE_DIR, INSTALLED_BUILD)
ERROR_LOG = DATA_DIR / "overlay_fehler.txt"
ERROR_LOG_LIMIT = 1_000_000
GOLD = "#e1c887"
TEXT = "#f7f2e8"
MUTED = "#d1c9ba"
PANEL_EDGE = "#81704d"
BUTTON_BG = "#1e1b17"
ACTIVE_BG = "#4a3c26"
INFO = "#87ecff"
QUEST = "#e4ce98"
OPTIONAL = "#b89378"
GUIDE_BLUE = "#8eb6ff"
BUILD_IMPORT_ACCENT = "#c6a9ec"
SUCCESS = "#a0ee7d"
DANGER = "#ffbdb0"
HUD_COLLAPSED_RED = "#ff615b"
HUD_UNLOCK_REMINDER_SECONDS = 60
# A running Runbook asks the website for newer planner guides this often.
GUIDE_CHECK_SECONDS = 3600
# It asks the release feed for a newer Runbook this often; the HUD offers one in the guide's update line.
UPDATE_CHECK_SECONDS = 3600
ATLAS_TABLET_TONE = "#c5b49b"
ATLAS_WAYSTONE_TONE = "#b6cadb"
ATLAS_LOOKUP_ACCENT = "#d8aeae"
MARKET_LOOKUP_ACCENT = "#a6d9c9"
BUILD_CLASS_ATTRIBUTES = {
    "Warrior": ("str",),
    "Ranger": ("dex",), "Huntress": ("dex",),
    "Witch": ("int",), "Sorceress": ("int",),
    "Mercenary": ("str", "dex"), "Duelist": ("str", "dex"),
    "Druid": ("str", "int"),
    "Monk": ("dex", "int"), "Shadow": ("dex", "int"),
}
HUD_TABS = {
    "quest": ("Kampagne", "Campaign", None),
    "build": ("Build-Guide", "Build guide", "campaign_tools"),
    "lookup": ("Nachschlagen", "Lookup", None),
    "endgame": ("Endgame", "Endgame", "atlas"),
}
SEARCH_BAR_SECTIONS = {**HUD_TABS, "notes": ("Notizen", "Notes", None)}
SETTINGS_TABS = {
    "general": ("Allgemein", "General"),
    "hud": ("Spielansicht", "In-game view"),
    "design": ("Design", "Appearance"),
    "campaign": ("Spiel", "Gameplay"),
    "website": ("Website & Clips", "Website & Clips"),
    "hotkeys": ("Tastenkürzel", "Shortcuts"),
}
CAMPAIGN_CONTEXT_TIPS_LABEL = ("Situative Kampagnenhinweise", "Contextual campaign tips")
ENDGAME_READER_PAGES = frozenset((*ATLAS_TABS, "home", "boss"))
# The Atlas has no tools tab any more: older Atlas links open the matching lookup tool.
ENDGAME_TOOL_ALIASES = {"crafting": "crafting-helper", "craft-helper": "crafting-helper", "craft-tools": "crafting-helper",
                        "affixes": "affixes", "affix-search": "affixes", "regex": "regex"}
LOOKUP_TOOL_TITLES = {"crafting-helper": ("Crafting-Helfer", "Crafting Helper"),
                      "affixes": ("Affixe & Modifikatoren", "Affixes & Modifiers"),
                      "regex": ("PoE 2 Regex-Tool", "PoE 2 Regex Tool"),
                      "pob-converter": ("PoB2-Konverter", "PoB2 converter")}
HUD_QUICK = {
    "lock": ("Spielansicht verschieben", "Move in-game view", None),
    "eye": ("Runbook einklappen", "Collapse Runbook", None),
}
PANEL_POLL_MS = 350
WHEEL_SETTLE_MS = 120
# A wheel turn that scrolls the route keeps scrolling when a zoomable view slides under the pointer.
ROUTE_WHEEL_LATCH_S = .45
PANEL_VISIBILITY_MODES = {
    "visible": ("Sichtbar lassen", "Keep visible"),
    "collapse": ("Einklappen", "Collapse"),
    "hide": ("Ganz ausblenden", "Hide completely"),
}
BOSS_MARKER = "#ff8278"
GAMEPLAY_TITLE = "#e0e6ed"
ROLE_COLORS = {**PALETTE, "info": INFO, "blue": GUIDE_BLUE, "gold": GOLD,
               "optional": OPTIONAL, "gameplay": GAMEPLAY_TITLE}
LEXICON_ROLE_COLORS = {**ROLE_COLORS, **TITLE_ROLE_COLORS}
LEXICON_TERM_COLORS = {
    language: {name: LEXICON_ROLE_COLORS[role] for name, ident in term_aliases(language).items()
               if (role := TERM_CATALOG[ident]["role"]) in LEXICON_ROLE_COLORS}
    for language in LANGUAGES
}
TRANSPARENT = "#010101"
PREVIEW_BG = "#181411"


class Theme(NamedTuple):
    panel: str
    edge: str
    text: str
    accent: str
    control: str
    active: str
    field: str = ""
    selection: str = ""
    selection_text: str = "#111214"
    treatment: ThemeTreatment = CLASSIC
    menu: str = ""
    red_green_aid: bool = False
    desktop_panel: str = ""

    @property
    def field_color(self):
        return self.field or self.active

    @property
    def selection_color(self):
        return self.selection or self.accent

    @property
    def menu_color(self):
        return self.menu or self.control


DEFAULT_THEME = "Buildschmiede"
DEFAULT_FONT_STYLE = "neutral"
LEGACY_RED_GREEN_THEME = "Buildschmiede Colorblind"
FONT_STYLES = {
    "neutral": ("Neutral", "Neutral"),
    "poe2": ("PoE2", "PoE2"),
}

CARD_BACKGROUNDS = {
    "off": ("Aus (nicht empfohlen)", "Off (not recommended)"),
    "translucent": ("Halbtransparent", "Translucent"),
    "opaque": ("Deckend", "Opaque"),
}
MENU_BACKGROUNDS = {
    "opaque": CARD_BACKGROUNDS["opaque"],
    "translucent": CARD_BACKGROUNDS["translucent"],
    "off": ("Transparent", "Transparent"),
}
MENU_TRANSLUCENT_OPACITY = 0.46
CARD_TRANSLUCENT_OPACITY = 0.43

CARD_ACCENTS = {
    "headings": ("Nur Reiter", "Headings only"),
    "cards": ("Nur Kacheln", "Cards only"),
    "both": ("Reiter und Kacheln", "Headings and cards"),
    "off": ("Keine Abschnittsfarben", "No section colors"),
}
COLOR_INTENSITY = {
    "soft": ("Blass", "Soft"),
    "strong": ("Kräftig", "Vivid"),
}
SECTION_PALETTES = {
    "soft": {
        INFO: "#90b1d8", GUIDE_BLUE: "#a6bbda", SUCCESS: "#a0c9a7", QUEST: "#d4bf94",
        GOLD: "#d4bc94", OPTIONAL: "#b5a5c8", BOSS_MARKER: "#dc9891", DANGER: "#dda9a1",
    },
    "strong": {
        INFO: "#6da9ff", GUIDE_BLUE: "#a0c3ff", SUCCESS: "#56dc88", QUEST: "#f2cd69",
        GOLD: "#edc36b", OPTIONAL: "#c4a9f5", BOSS_MARKER: "#ff6e69", DANGER: "#ff907f",
    },
}
SECTION_PALETTES["soft"] = {
    role: mix_color(color, SECTION_PALETTES["strong"][role], .08)
    for role, color in SECTION_PALETTES["soft"].items()
}
LOOKUP_SEARCH_FILTERS = (
    ("league", "Liga-Mechaniken", "League mechanics", "market_endgame"),
    ("currency", "Währungen", "Currency", "market_currency"),
    ("active", "Fertigkeiten", "Skills", "filter_skill"),
    ("support", "Unterstützungen", "Support Gems", "filter_support"),
    ("lineage", "Abstammungsgemmen", "Lineage Gems", "filter_lineage"),
    ("passive", "Passive", "Passives", "filter_passive"),
    ("item", "Gegenstände", "Items", "filter_item"),
    ("endgame", "Endgame", "Endgame", "atlas_waystone"),
    ("affix", "Affixe", "Affixes", "atlas_mod_list"),
)
LOOKUP_VISUALS = {
    "overlay-menu": ("settings", None),
    "campaign": ("quest", GUIDE_BLUE),
    "boss": ("boss", BOSS_MARKER),
    "builds": ("build", BUILD_IMPORT_ACCENT),
    "build-section": ("build", BUILD_IMPORT_ACCENT),
    "market": ("market_currency", MARKET_LOOKUP_ACCENT),
    "shortcuts": ("keyboard", None),
    "faq": ("faq", QUEST),
    "tools": ("settings", "#ffad75"),
    "tips": ("learn", INFO),
    "constructs": ("endgame", OPTIONAL),
    "atlas": ("endgame", ATLAS_LOOKUP_ACCENT),
    "atlas-quests": ("atlas_quests", ATLAS_LOOKUP_ACCENT),
    "terms": ("lookup", None),
    "mechanics": ("settings", None),
    "league": ("endgame", None),
    "mods": ("modifier", OPTIONAL),
    "currency": ("market_currency", GOLD),
    "omen": ("market_ritual", None),
    "base": ("inventory", None),
    "items": ("inventory", None),
    "unique": ("inventory", "#efb287"),
    "waystone": ("atlas_progression", INFO),
    "tablet": ("atlas_tablets", INFO),
    "skill": ("gem", "#8ad9be"),
    **dict.fromkeys(("support", "lineage"), ("gem", "#abd889")),
    "socket": ("empty_socket", GUIDE_BLUE),
    **dict.fromkeys(("small", "notable", "keystone"), ("passive", GUIDE_BLUE)),
}
LOOKUP_MENU_AREAS = {
    ("tab", "quest"): "campaign", ("tab", "build"): "build-section",
    ("lookup", "builds"): "builds", ("lookup", "market"): "market",
}
HUD_ICON_ART = {
    # The Schmiedeplan mark of the website's Blueprint planner.
    "blueprint": ("topics/blueprint-schmiedeplan.png", "build"),
    "filter_skill": ("game/skill-ancestralcryplayer.webp", "gem"),
    "filter_support": ("art/gems/support-0cdd4e3a6b4d3a81.webp", "gem"),
    "filter_lineage": ("art/gems/support-6b5c428673fde016.webp", "gem"),
    "filter_passive": ("topics/lexicon-passive.webp", "passive"),
    "filter_item": ("topics/gear-sceptre.webp", "inventory"),
    "atlas_mod_list": ("atlas/mod-badge.png", "modifier"),
    "atlas_tablets": ("atlas/tablet-generic.webp", "atlas_tablets"),
    "atlas_waystone": ("topics/waystones.webp", "atlas_progression"),
    "market_currency": ("currency/currency-1f071f03b48ff6c2.webp", "currency"),
    "market_ritual": ("topics/ritual.webp", "ritual"),
    "market_endgame": ("topics/breach.webp", "endgame"),
    "market_support": ("currency/aab43e4dff3c6883366ee7a67868e73d3711aad3288b45f8906684e0b3142c57.webp", "gem"),
    "market_rune": ("currency/b9f1f49236aaf5f75cb5d893415aab073c1b23c1606648663eb757f4738584aa.webp", "currency"),
    "market_soul_core": ("currency/1b6f5d852094abd480e83ed6dee33420eb79a6e5ee63ea6744d520dfb67f87a8.webp", "currency"),
    "market_essence": ("currency/currency-d2afe5cf8ea2296f.webp", "currency"),
    "market_uncut": ("currency/c89e6e83a90040b96d4d9da48daa50419dfc8c54d3de4643a1f86ca6de02eb8e.webp", "gem"),
    "market_abyss": ("currency/afd9b0b86084eadaf494af28bf7d2687e818a7077e68ce26c038c1480091bb80.webp", "currency"),
    "market_idol": ("currency/1670cf212b9b03e2ae01d8f033bda842f1ae62f7c62bd441cfd28ae516cea3d8.webp", "currency"),
    "market_expedition": ("currency/40dacece06297a23e6719b7f089577bac5adadfd2edad76d8120985c71a9a712.webp", "currency"),
    "market_delirium": ("currency/currency-ca0fecf26ea18398.webp", "currency"),
    "market_catalyst": ("currency/currency-1005958fc29dfa40.webp", "currency"),
    "market_verisium": ("currency/c38030320871c705ace4808d9cb37d876ee426dcc7bad720b62403cb163aa364.webp", "currency"),
}
ATLAS_SLOT_ART = {
    "weapon": "weapon", "body": "body_armour", "helmet": "helmet",
    "gloves": "gloves", "boots": "boots", "jewellery": "amulet",
}
THEMES = {
    # Matched to buildschmiede.de: card #1a1d22, text #f0ede7, accent #dab568, border = 14 % white on the card.
    DEFAULT_THEME: Theme("#111214", "#3a3d41", "#f0ede7", "#dab568", "#1a1d22", "#3a2f1f",
                         "#25282d", "#fff3b7", "#231c11", menu="#111214"),
    "PoE2": Theme("#151515", PANEL_EDGE, TEXT, GOLD, BUTTON_BG, ACTIVE_BG),
    "Minimal": Theme(
        "#1a1c1a", "#555a54", "#f1f1eb", "#d5decf", "#222522", "#373c36", "#292d29", "#d5decf", "#202520",
        ThemeTreatment("minimal", ("Segoe UI",), ("Segoe UI Semibold", "Segoe UI"),
                       card_inset=5, card_padding=3, card_border=0, tab_padding=3, slider_thumb="dot"),
    ),
    "Cobalt": Theme(
        "#0e1928", "#395d7b", "#e7f1fb", "#90e0ff", "#14263c", "#204362", "#172d44", "#284c68", "#f4fcff",
        ThemeTreatment("precision", ("Segoe UI",), ("Bahnschrift", "Segoe UI"),
                       card_inset=9, button_relief="solid", slider_thumb="chamfer"),
    ),
    "Vaal": Theme(
        "#190f14", "#774637", "#f2e1cb", "#efbf7b", "#25141b", "#652b38", "#2f1a21", "#6e293b", "#ffe6bc",
        ThemeTreatment("temple", ("Segoe UI",), ("Cinzel", "Trajan Pro", "Constantia", "Georgia"),
                       card_inset=9, card_border=2, button_relief="ridge"),
    ),
    "Code": Theme(
        "#0c0c0c", "#3c5146", "#d9e2dc", "#86e1a1", "#111511", "#263b2b", "#121b14", "#76ca8d", "#101910",
        ThemeTreatment("terminal", ("Cascadia Mono", "Consolas", "Lucida Console"),
                       card_inset=7, card_padding=4, tab_padding=4, slider_thumb="block"),
        desktop_panel="#06080a",
    ),
    "Dark": Theme(
        "#000000", "#303236", "#e8e9ed", "#d7dbe3", "#000000", "#1b1d23", "#0b0c0f", "#272a31", "#f4f5f8",
        ThemeTreatment("oled", ("Segoe UI",), ("Segoe UI Semibold", "Segoe UI"),
                       card_inset=7, card_border=0, tab_padding=5, slider_thumb="bar"),
    ),
    "Scribe": Theme(
        "#211c16", "#5e4b37", "#f0e3cd", "#e4bb7c", "#2b231a", "#493823", "#32281e", "#59432a", "#fff0d5",
        ThemeTreatment("ledger", ("Cambria", "Georgia"), ("Palatino Linotype", "Georgia"),
                       card_inset=12, card_padding=6, button_relief="groove", slider_thumb="tally"),
    ),
    "Christmas Edition": Theme("#111b17", "#52685a", "#f6efe0", "#ecc98b", "#1a2a22", "#60343e",
                               "#22372c", "#f4d395", "#251815", ThemeTreatment(CHRISTMAS_MOTIF), "#121d18",
                               desktop_panel="#0d1511"),
}
THEME_APPEARANCE = {
    DEFAULT_THEME: ("translucent", "headings", "strong"),
    "PoE2": ("translucent", "headings", "strong"),
    "Minimal": ("off", "off", "strong"),
    "Cobalt": ("translucent", "off", "strong"),
    "Vaal": ("translucent", "headings", "strong"),
    "Code": ("translucent", "headings", "strong"),
    "Dark": ("translucent", "headings", "strong"),
    "Scribe": ("opaque", "headings", "strong"),
    "Christmas Edition": ("translucent", "headings", "soft"),
}


def theme_label(name, language):
    if name == DEFAULT_THEME:
        return name + (" (Default)" if language == "en" else " (Standard)")
    return name


class WelcomeSample(NamedTuple):
    language: str
    mode: str
    background: str
    accents: str
    theme_name: str
    intensity: str
    experience_level: str = "maps"
    fixed_size: bool = False
    focus_detail: str | None = None
    level_visible: bool = False
    timer_visible: bool = False


class SearchOrigin(NamedTuple):
    section: str
    notes: bool
    endgame_mode: bool
    scroll: float
    lookup: tuple | None
    campaign: tuple | None
    build: tuple | None
    atlas: tuple | None
    boss: tuple | None


class PageTab(NamedTuple):
    """A page in the second-monitor window that waits in the tab bar while another one is shown."""
    origin: SearchOrigin | None
    search_origin: SearchOrigin | None
    launch: tuple | None
    title: str


# The tab bar of the second-monitor window keeps every tab readable at the minimum width.
PAGE_TAB_LIMIT = 8


CAMPAIGN_ACTS = tuple(f"Act {act}" for act in range(1, 7))
# Acts 5 and 6 tell the end of the story: players may keep their guides hidden and play them unspoiled.
LATE_ACTS = ("Act 5", "Act 6")
LAYOUT_KINDS = {"Wegsignal", "Layoutregel", "Gebietseingang", "Hörhinweis", "Abstecher für Spirit"}
BOSS_KINDS = {"Optionaler Boss", "Boss-Check"}
MODE_LABELS = {
    "basis": ("Ausführlich", "Detailed"),
    "veteran": ("Kompakt", "Compact"),
    "focus": ("Intelligent", "Intelligent"),
}
DETAILED_DEFAULT_ZOOM = 90
PLACEHOLDER_GOALS = {"", "Route und Build vorbereiten"}


def zone_key(value):
    return str(value or "").strip().lower().replace("’", "'").removeprefix("the ")


def without_late_acts(state):
    """The guide state without the route clues of Acts 5 and 6, for an unspoiled end of the story."""
    return {**state, "routeClues": [clue for clue in state.get("routeClues", ()) if clue.get("act") not in LATE_ACTS]}


def area_clues(state, zone):
    key = zone_key(zone)
    if not key:
        return []
    matches = []
    for clue in state.get("routeClues", ()):
        if clue.get("status") in {"skip", "blind"}:
            continue
        keys = [zone_key(name) for name in clue.get("zoneMatch") or [clue.get("zone")]]
        if clue.get("exactZone"):
            matched = key in keys
        else:
            matched = any(name and name in key for name in keys)
        if matched:
            matches.append(clue)
    return sorted(matches, key=lambda clue: not clue.get("mandatory"))


def campaign_layout_id(catalog, zone, matches):
    layouts = catalog.get("areaLayouts", {})
    return catalog.get("sharedZones", {}).get(zone_key(zone)) or next(
        (clue["id"] for clue in matches if clue["id"] in layouts), None
    )


ACT_BOSS_FOCUS_CHECKS = {
    "a2-jamanra": "boss:jamanra",
    "a3-doryani": "boss:doryani",
    "a4-tavakai": "route:a4-tavakai",
}


def campaign_focus_xp_tip(catalog, zone, matches, check_id, language):
    layout_id = campaign_layout_id(catalog, zone, matches)
    if act_one_focus_area(zone) or (layout_id or "").startswith("a1-"):
        return ""
    if boss_check := ACT_BOSS_FOCUS_CHECKS.get(layout_id):
        if check_id != boss_check:
            return ""
    layout = catalog.get("areaLayouts", {}).get(layout_id, {})
    if not layout.get("sections"):
        return ""
    return next(
        (row[language] for _, _, rows in campaign_section_rows(layout, "veteran")
         for row in rows if row.get("id") == f"xp:{layout_id}"),
        "",
    )


def campaign_index(clues):
    names = {zone_key(name): name for name in server.CLIENT_AREA_IDS.values()}
    acts = {}
    for clue in clues:
        if not clue.get("zone") or clue.get("act") not in CAMPAIGN_ACTS:
            continue
        zone_names = [clue["zone"]] if clue.get("singleArea") else (clue.get("zoneMatch") or [clue["zone"]])
        for name in zone_names:
            key = zone_key(name)
            title = clue["zone"] if zone_key(clue["zone"]) == key else name.title()
            acts.setdefault(clue["act"], {})[key] = names.get(key, title)
    for area_id, name in server.CLIENT_AREA_IDS.items():
        if area_id.startswith("G") and area_id.lower().endswith("_town"):
            act = "Act " + area_id[1]
            if act in CAMPAIGN_ACTS:
                acts.setdefault(act, {}).setdefault(zone_key(name), name)
    for ident, shared in CATALOG.get("sharedAreas", {}).items():
        if CATALOG["areaLayouts"][ident].get("template") and shared["act"] in CAMPAIGN_ACTS:
            for name in shared["zones"]:
                acts.setdefault(shared["act"], {})[zone_key(name)] = name
    return {act: acts[act] for act in CAMPAIGN_ACTS if act in acts}


def quest_clues(matches):
    return [clue for clue in matches if clue.get("kind") not in LAYOUT_KINDS | BOSS_KINDS]


def reward_key(value):
    return "".join(str(value or "").lower().split())


def next_objective(progress, matches, bosses, checked):
    goal = progress.get("nextAction") or ""
    if goal not in PLACEHOLDER_GOALS:
        return goal
    objectives = [clue for clue in quest_clues(matches) if not checked.get('route:' + clue['id'])]
    primary = next((clue for clue in objectives if clue.get("mandatory")), None)
    if primary:
        return primary["cue"]
    required_boss = next((boss for boss in bosses if boss["required"] and not checked.get("boss:" + boss["id"])), None)
    if required_boss:
        return required_boss["name"] + " besiegen"
    if objectives:
        return objectives[0]["cue"]
    pending = next((clue for clue in matches if not checked.get("route:" + clue["id"])), None)
    if pending:
        return pending["cue"]
    return ""


def format_time(seconds):
    hours, rest = divmod(max(0, int(seconds or 0)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


GUIDE_SECTIONS = ("Layout", "Quest", "Permanenter Bonus", "Optionale Ziele",
                  "Tipps", "Settings / Gameplay", "Boss-Guide")
LIVE_TRACKER_FEEDBACK_MS = 800
# The search hotkey unlocks the HUD; the check how long the Runbook keeps the focus runs this often.
SEARCH_FOCUS_CHECK_MS = 250
# Windows may take a moment to hand the focus over; without it, the HUD locks again after this time.
SEARCH_FOCUS_GRACE_S = 2.0
SEARCH_WARMUP_DELAY_MS = 2000
MENU_LAYOUT_SETTLE_MS = 40
BUILD_LAYOUT_SETTLE_MS = 80
# A new page is arranged outside the viewport and shown once it settles, at the latest after this time.
ROUTE_STAGE_LIMIT_MS = 600
ROUTE_STAGE_POLL_MS = 20
# Replaced pages are destroyed after the new one is on screen; destroying many widgets blocks Tk.
ROUTE_RETIRE_MS = 300
# Second-monitor window: the guide reflows once the user pauses while dragging its size.
# Quiet period after the last edge-drag step before the second-monitor window shows its content again.
DESKTOP_RESIZE_SETTLE_MS = 160
TRACKER_TOPICS = {
    "Layout": ("Route", "Route", "detailed"),
    "Quest": ("Quest", "Quest", "quest"),
    "Questbelohnungen": ("Belohnungen", "Rewards", "currency"),
    "Tipps": ("Tipps", "Tips", "learn"),
    "Optionale Ziele": ("Optionale Ziele", "Optional goals", "endgame"),
    "Permanenter Bonus": ("Permanenter Bonus", "Permanent bonus", "atlas_progression"),
    "Settings / Gameplay": ("Gameplay", "Gameplay", "settings"),
    "Boss-Guide": ("Bossguide", "Boss guide", "boss"),
}
VERTICAL_ICON_WIDTH = 30
VERTICAL_ICON_ROW = 21
VERTICAL_NAV_COLUMNS = 2
VERTICAL_NAV_TILE = 32
VERTICAL_NAV_ROW = 24
VERTICAL_SHELL_PADDING = 3
OBJECTIVE_INSET = 8
HUD_LAYOUTS = {
    "standard": ("Klassische Spielansicht", "Classic in-game view"),
    "top_bar": ("Vertikale Symbolleisten", "Vertical icon bars"),
}
TOP_BAR_EDGES = {"top": ("Oben", "Top"), "bottom": ("Unten", "Bottom")}
# Pages of the vertical HUD open compact; "Ausklappen" shows them at the full height used before.
VERTICAL_PAGE_HEIGHTS = {
    "compact": ("Kompakt (mehr per Ausklappen)", "Compact (more via Expand)"),
    "expanded": ("Ausgeklappt", "Expanded"),
}
