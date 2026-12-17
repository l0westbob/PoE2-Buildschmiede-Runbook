"""Campaign instructions driven by the current area and confirmed checklist goals."""
from dataclasses import dataclass

from poe2_focus_act2 import ACT_TWO_ZONES, act_two_steps
from poe2_focus_act3 import ACT_THREE_ZONES, act_three_steps
from poe2_focus_act4 import ACT_FOUR_ZONES, act_four_steps
from poe2_focus_conquerors import CONQUEROR_STEPS
from poe2_language import CATALOG, display_label
from poe2_focus_steps import FocusStep, step
from poe2_r18_features import area_key
from poe2_second_character import SKIPPED_CHECKS


@dataclass(frozen=True)
class FocusView:
    current: str
    following: str
    check_id: str | None
    previous_check_id: str | None
    next_zone: str | None
    smithing_hand_in_available: bool = False
    note: str = ""
    note_kind: str = ""
    alternate: str | None = None


@dataclass(frozen=True)
class AnnotatedStep(FocusStep):
    note: tuple[str, str, str] = ("", "", "")
    note_kind: str = ""
    note_check: str | None = None


def annotated(instruction, kind, de, hybrid, en, *, until=None):
    return AnnotatedStep(
        instruction.text, instruction.check, instruction.destination, instruction.blocks_exit,
        instruction.leaves_area, (de, hybrid, en), kind, until,
    )


FIRST_GEM = "run:hud-c08cfb3505695fb4d9e52eaa"
FIRST_RUNE = "run:focus-a1-red-vale-first-rune"
FIRST_TWO_RUNES = "route:a1-red-vale-obelisks"
THIRD_RUNE = "boss:rust-king"
RENLY_SPIKES = "run:red-vale-renly"
SPIKES_USED = "run:focus-a1-spikes-used"
UNA_QUEST = "run:grelwood-una"
GEONOR = "boss:geonor"
DEVOURER = "boss:devourer"
DEVOURER_REWARD = "run:devourer-support"
LACHLANN = "boss:lachlann"
LACHLANN_RING = "run:focus-a1-lachlann-ring"
EXECUTIONER = "boss:executioner"
LEITIS_REWARD = "route:a1-ogham-village"
FARROW_TOME = "run:a1-lost-catacombs-farrow"
FARROW_ANVIL = "run:a1-lost-catacombs-anvil"
BEIRA_REWARD = "run:beira-reward"
GRIM_TANGLE_EXIT = "run:hud-53bdbaaf84978b1e6b2cf1a6"
HUNTING_RITUAL = "run:hud-4c554d77351846c6631329cc"
HUNTING_EXIT = "run:focus-a1-hunting-exit-found"
HUNTING_EXIT_LAYOUT = "run:hud-8d08656f94b6f9309a697e62"
CROWBELL_REWARD = "route:a1-hunting-blood"
FREYTHORN_REWARD = "run:freythorn-reward"
FINN_CHARM = "run:freythorn-finn-charm"
UNA_LUTE_FOUND = "run:focus-a1-una-lute-found"
UNA_LUTE_REWARD = "route:a1-una-lute"
SMITHING_TOOLS = "route:a1-smithing-tools"
CANDLEMASS_REWARD = "route:a1-candlemass"
MANOR_ROUTE = "run:hud-9d7f24611022339eefe8e6e2"

ACT_ONE_TOWN_TIPS = {
    DEVOURER_REWARD: "devourer-support",
    LACHLANN_RING: "identify-items",
    UNA_LUTE_REWARD: "flask-recovery",
    SMITHING_TOOLS: "salvage-gear",
}

LEAVE_CAMP = step(
    "Nimm den Ausgang nach Lichtfall.",
    "Nimm den Ausgang nach Clearfell.",
    "Take the exit to Clearfell.", to="Clearfell",
)
RENLY_FIRST_GEM = step(
    "Sprich beim ersten Besuch mit Renly und hol deine Gemme ab.",
    "Sprich beim ersten Besuch mit Renly und hol deine Gem ab.",
    "Speak to Renly on your first visit and claim your gem.", check=FIRST_GEM,
)
RETURN_TO_GRELWOOD = step(
    "Kehre in den Grelwald zurück.",
    "Kehre in den Grelwood zurück.",
    "Return to the Grelwood.", to="The Grelwood",
)
RETURN_TO_CAMP = step(
    "Kehre ins Lichtfall-Lager zurück.",
    "Kehre ins Clearfell Encampment zurück.",
    "Return to Clearfell Encampment.", to="Clearfell Encampment",
)
RETURN_TO_CEMETERY = step(
    "Kehre zum Friedhof der Ewigen zurück.",
    "Kehre ins Cemetery of the Eternals zurück.",
    "Return to the Cemetery of the Eternals.", to="Cemetery of the Eternals",
)
RENLY = step(
    "Tausche bei Renly deine drei Runen gegen die Runenstacheln.",
    "Tausche bei Renly deine drei Runen gegen die Runed Spikes.",
    "Trade your three runes for Runed Spikes at Renly.", check=RENLY_SPIKES, blocks_exit=True,
)
USE_SPIKES = step(
    "Setze die Runenstacheln am Baum der Seelen ein.",
    "Setze die Runed Spikes am Tree of Souls ein.",
    "Use the Runed Spikes at the Tree of Souls.", check=SPIKES_USED,
)
UNA = step(
    "Sprich mit Una über den Baum der Seelen.",
    "Sprich mit Una über den Tree of Souls.",
    "Speak to Una about the Tree of Souls.",
    check=UNA_QUEST,
)
UNA_AT_TREE = step(
    "Ruf Una am Baum der Seelen und sprich direkt dort mit ihr. Ins Lager musst du dafür nicht zurück.",
    "Ruf Una am Tree of Souls und sprich direkt dort mit ihr. Ins Lager musst du dafür nicht zurück.",
    "Summon Una at the Tree of Souls and speak to her there. There is no need to return to town.",
    check=UNA_QUEST,
)
GRIM_TANGLE = step(
    "Folge den leuchtenden Pilzen zum Düsteren Dickicht.",
    "Folge den leuchtenden Pilzen zum Grim Tangle.",
    "Follow the glowing mushrooms to the Grim Tangle.", to="The Grim Tangle",
)
ACT_TWO = step(
    "Sprich mit dem Verhüllten, um nach Akt 2 weiterzureisen.",
    "Sprich mit dem Hooded One, um nach Akt 2 weiterzureisen.",
    "Speak to the Hooded One to travel to Act 2.", to="Vastiri Outskirts",
)
GEONOR_CLEAR = step(
    "Ist Graf Geonor gefallen? Bestätige den Sieg. Falls er noch lebt, kehre ins Herrenhaus zurück.",
    "Ist Count Geonor gefallen? Bestätige den Sieg. Falls er noch lebt, kehre nach Ogham Manor zurück.",
    "Confirm the victory if Count Geonor has fallen. If he is still alive, return to Ogham Manor.",
    check=GEONOR, blocks_exit=True,
)
CHECK_TOWN_QUEST = step(
    "Schau im Aufgabenbuch nach, wer im Lager auf dich wartet.",
    "Schau im Questlog nach, wer im Lager auf dich wartet.",
    "Check your quest log to see who is waiting for you in camp.",
)
RETURN_TO_HUNTING_GROUNDS = step(
    "Kehre zu den Jagdgründen zurück.",
    "Kehre zu den Hunting Grounds zurück.",
    "Return to the Hunting Grounds.", to="Hunting Grounds",
)
FIND_HUNTING_RITUAL = step(
    "Aktiviere den Wegpunkt und geh zum Ritualaltar in der Gebietsmitte.",
    "Aktiviere den Waypoint und geh zum Ritualaltar in der Gebietsmitte.",
    "Activate the Waypoint and head to the ritual altar near the centre.", check=HUNTING_RITUAL,
)
TO_FREYTHORN = step(
    "Folge nach dem Ritual den violetten Heuschrecken nach Freydorn.",
    "Folge nach dem Ritual den violetten Heuschrecken nach Freythorn.",
    "After the ritual, follow the purple locusts to Freythorn.",
    to="Freythorn",
)
RETURN_TO_FREYTHORN = step(
    "Kehre für den dauerhaften Wille-Bonus nach Freydorn zurück.",
    "Kehre für den dauerhaften Spirit-Bonus nach Freythorn zurück.",
    "Return to Freythorn for the permanent Spirit bonus.", to="Freythorn",
)
FIND_HUNTING_EXIT = step(
    "Suche den Wegweiser an der Hauptstraße zu den Ackerlanden von Ogham.",
    "Suche den Wegweiser an der Hauptstraße zu den Ogham Farmlands.",
    "Look for the signpost on the main road to Ogham Farmlands.", check=HUNTING_EXIT,
)
TO_FARMLANDS = step(
    "Folge der Hauptstraße zu den Ackerlanden von Ogham.",
    "Folge der Hauptstraße zu den Ogham Farmlands.",
    "Follow the main road to Ogham Farmlands.",
    to="Ogham Farmlands",
)
TO_VILLAGE = step(
    "Folge dem gepflasterten Hauptweg nach Dorf Ogham.",
    "Folge dem gepflasterten Hauptweg nach Ogham Village.",
    "Follow the paved main road to Ogham Village.", to="Ogham Village",
)
TO_RAMPARTS = step(
    "Geh weiter zu den Festungsmauern des Herrenhauses.",
    "Geh weiter zu den Manor Ramparts.",
    "Continue to the Manor Ramparts.", to="The Manor Ramparts",
)
CROWBELL = step(
    "Suche bei der Blutspur oder beim Tierkadaver nach der Glockenkrähe. Besiege sie und benutze das Buch der Spezialisierung.",
    "Suche bei der Blutspur oder beim Tierkadaver nach der Crowbell. Besiege sie und benutze das Book of Specialisation.",
    "Follow the blood trail or look near the animal carcass for the Crowbell. Defeat it and use the Book of Specialisation.",
    check=CROWBELL_REWARD,
)
CROWBELL_BOOK = step(
    "Benutze das Buch der Spezialisierung der Glockenkrähe für +2 passive Fertigkeitspunkte für Waffensets.",
    "Benutze das Book of Specialisation der Crowbell für +2 Waffen-Set-Passivpunkte.",
    "Use the Crowbell's Book of Specialisation for +2 Weapon Set Passive Skill Points.",
    check=CROWBELL_REWARD,
)
HUNTING_LOCUSTS = (
    "Nach dem Ritual weisen violette Heuschrecken nach Freydorn.",
    "Nach dem Ritual weisen violette Heuschrecken nach Freythorn.",
    "After the ritual, purple locusts point the way to Freythorn.",
)
FREYTHORN_SKULL = step(
    "Benutze den Blühenden Gemmenschädel für +30 Wille.",
    "Benutze den Gembloom Skull für +30 Spirit.",
    "Use the Gembloom Skull for +30 Spirit.", check=FREYTHORN_REWARD, blocks_exit=True,
)
UNA_LUTE_PICKUP = step(
    "Such beim Kontrollpunkt nach Unas Hütte neben dem Schuppen mit den Karren. Nimm Unas Laute aus der Truhe.",
    "Such beim Checkpoint nach Una's Hut neben dem Schuppen mit den Karren. Nimm Una's Lute aus der Truhe.",
    "Find Una's Hut by the checkpoint and the shed with carts. Take Una's Lute from the chest.",
    check=UNA_LUTE_FOUND, blocks_exit=True,
)
TAKE_LUTE_TO_TOWN = annotated(
    step("Bring Unas Laute zu Una ins Lichtfall-Lager.",
         "Bring Una's Lute zu Una ins Clearfell Encampment.",
         "Take Una's Lute to Una in Clearfell Encampment.", to="Clearfell Encampment"),
    "optional",
    "Am Kornkreis lässt ein seltener Gegner eine ungeschnittene Fertigkeitengemme fallen.",
    "Am Crop Circle lässt ein Rare Monster eine Uncut Skill Gem fallen.",
    "Defeat the rare enemy at the Crop Circle for an Uncut Skill Gem.",
    until="run:farmlands-crop-circle",
)
UNA_LUTE_BOOK = step(
    "Gib Una ihre Laute und benutze das Buch der Spezialisierung für +2 passive Fertigkeitspunkte für Waffensets.",
    "Bring Una ihre Lute und benutze das Book of Specialisation für +2 Waffen-Set-Passivpunkte.",
    "Give Una her lute and use the Book of Specialisation for +2 Weapon Set Passive Skill Points.",
    check=UNA_LUTE_REWARD, blocks_exit=True,
)
UNA_RING = step(
    "Gib Una Lachlanns Ring und warte, bis der Verhüllte erwacht.",
    "Gib Una Lachlann's Ring und warte, bis der Hooded One erwacht.",
    "Give Lachlann's Ring to Una and wait for the Hooded One to awaken.", check=LACHLANN_RING, blocks_exit=True,
)
RENLY_DEVOURER = step(
    "Hol bei Renly die ungeschnittene Unterstützungsgemme und 100 Gold für den Verschlinger ab.",
    "Hol bei Renly die Uncut Support Gem und 100 Gold für The Devourer ab.",
    "Claim the Uncut Support Gem and 100 Gold from Renly for defeating the Devourer.", check=DEVOURER_REWARD,
)
FINN_REWARD = step(
    "Hol bei Finn die Saphir-Phiole für den Sieg in Freydorn ab.",
    "Hol bei Finn den Sapphire Charm für den Sieg in Freythorn ab.",
    "Claim the Sapphire Charm from Finn for the victory in Freythorn.", check=FINN_CHARM,
)
LEITIS_GEM = step(
    "Sprich mit Leitis, um die ungeschnittene Fertigkeitengemme abzuholen.",
    "Sprich mit Leitis, um die Uncut Skill Gem abzuholen.",
    "Speak to Leitis to claim the Uncut Skill Gem.", check=LEITIS_REWARD,
)
FARROW_CRAFT = step(
    "Sprich mit Farrow und bearbeite mit Verisium eine Rüstung am Amboss.",
    "Sprich mit Farrow und bearbeite mit Verisium eine Rüstung am Anvil.",
    "Speak to Farrow and use Verisium to reforge armour at the anvil.", check=FARROW_ANVIL,
)


def resume_in(german, hybrid, english, zone):
    return step(f"Setze die Kampagne {german} fort.", f"Setze die Kampagne {hybrid} fort.",
                f"Continue the campaign in {english}.", to=zone)


# Read from the furthest campaign area back to the start. A confirmed milestone can
# outweigh an older waypoint visit, including when the recent location log is empty.
TOWN_RETURNS = (
    (("manor ramparts",), (EXECUTIONER, LEITIS_REWARD, "run:hud-b3a837151b213741c48ed90c"),
     resume_in("an den Festungsmauern des Herrenhauses", "bei den Manor Ramparts", "the Manor Ramparts", "The Manor Ramparts")),
    (("ogham village",), ("run:hud-7eb3dfb550b89bec8b0fe243",),
     resume_in("im Dorf Ogham", "in Ogham Village", "Ogham Village", "Ogham Village")),
    (("ogham farmlands",), (UNA_LUTE_FOUND, UNA_LUTE_REWARD, FARROW_TOME, FARROW_ANVIL, "run:farmlands-waypoint"),
     resume_in("im Ackerland von Ogham", "in den Ogham Farmlands", "Ogham Farmlands", "Ogham Farmlands")),
    (("hunting grounds", "freythorn"),
     (HUNTING_RITUAL, HUNTING_EXIT, HUNTING_EXIT_LAYOUT, CROWBELL_REWARD, FREYTHORN_REWARD, FINN_CHARM),
     resume_in("in den Jagdgründen", "in den Hunting Grounds", "the Hunting Grounds", "Hunting Grounds")),
    (("cemetery of the eternals", "mausoleum of the praetor", "tomb of the consort"),
     ("boss:asinia", "boss:draven", LACHLANN, LACHLANN_RING), RETURN_TO_CEMETERY),
    (("grim tangle",), (GRIM_TANGLE_EXIT,),
     resume_in("im Düsteren Dickicht", "im Grim Tangle", "the Grim Tangle", "The Grim Tangle")),
    ((), (RENLY_SPIKES, SPIKES_USED, UNA_QUEST), RETURN_TO_GRELWOOD),
    (("red vale",), (FIRST_RUNE, FIRST_TWO_RUNES, THIRD_RUNE),
     resume_in("im Roten Tal", "im Red Vale", "the Red Vale", "The Red Vale")),
    (("grelwood",), (), RETURN_TO_GRELWOOD),
    (("clearfell", "mud burrow"), (BEIRA_REWARD, DEVOURER, DEVOURER_REWARD),
     resume_in("in Lichtfall", "in Clearfell", "Clearfell", "Clearfell")),
)

LACHLANN_FIGHT = step(
    "Öffne mit beiden Schlüsselhälften das Tor, sprich mit Lachlann und besiege ihn.",
    "Öffne mit beiden Memorial Key Pieces das Memorial Gate, sprich mit Lachlann und besiege ihn.",
    "Use both Memorial Key Pieces to open the Memorial Gate. Speak to Lachlann and defeat him.",
    check=LACHLANN,
)
TO_HUNTING_GROUNDS = step(
    "Geh durch den Ausgang zu den Jagdgründen.",
    "Geh durch den Ausgang zu den Hunting Grounds.",
    "Take the exit to the Hunting Grounds.", to="Hunting Grounds",
)

RED_VALE_FIRST = annotated(
    step("Hol die erste Rune bei einem der ersten beiden Obelisken aus Rost.",
         "Hol die erste Rune bei einem der ersten beiden Obelisks of Rust.",
         "Collect the first rune at one of the first two Obelisks of Rust.", check=FIRST_RUNE),
    "hint",
    "Ein hallendes Rauschen kann dir den Weg zum Obelisken weisen.",
    "Ein hallendes Rauschen kann dir den Weg zum Obelisken weisen.",
    "An echoing rush of sound can lead you to the obelisk.",
)
RED_VALE_COLLECT_BOTH = step(
    "Hol die Runen von den ersten beiden Obelisken aus Rost.",
    "Hol die Runen von den ersten beiden Obelisks of Rust.",
    "Collect the runes from the first two Obelisks of Rust.", check=FIRST_TWO_RUNES,
)
RED_VALE_FINISH = annotated(
    step("Such den zweiten und dritten Obelisken. Nimm die Rune am zweiten mit.",
         "Such den zweiten und dritten Obelisken. Nimm die Rune am zweiten mit.",
         "Find the second and third obelisks. Take the rune from the second.", check=THIRD_RUNE),
    "hint",
    "Die drei Obelisken können ungefähr wie ein Dreieck stehen.",
    "Die drei Obelisken können ungefähr wie ein Dreieck stehen.",
    "The three obelisks may form a rough triangle.",
)
RED_VALE_KING = step(
    "Besiege den Rostkönig am dritten Obelisken und nimm die letzte Rune mit.",
    "Besiege den Rust King am dritten Obelisken und nimm die letzte Rune mit.",
    "Defeat the Rust King at the third obelisk and collect the last rune.", check=THIRD_RUNE,
)

AREA_STEPS = {
    "riverbank": (
        step("Hol deine Waffe und Gemme. Folge dem Ufer und besiege den Aufgedunsenen Müller.",
             "Hol deine Waffe und Gem. Folge dem Ufer und besiege The Bloated Miller.",
             "Pick up your weapon and gem. Follow the river and defeat the Bloated Miller.", check="boss:miller"),
        step("Betritt das Lichtfall-Lager.", "Betritt das Clearfell Encampment.",
             "Enter Clearfell Encampment.", to="Clearfell Encampment"),
    ),
    "clearfell": (
        annotated(
            step("Prüfe auf der Weltkarte (U), wo der Grelwald liegt, und lauf in diese Richtung.",
                 "Prüfe auf der Weltkarte (U), wo der Grelwood liegt, und lauf in diese Richtung.",
                 "Check which way the Grelwood lies on the world map (U) and head that way.", check=BEIRA_REWARD),
            "bonus",
            "Besiege Beira bei den vereisten Baumstämmen und benutze den Kopf des Winterwolfs für +10 % Kältewiderstand.",
            "Besiege Beira bei den vereisten Baumstämmen und benutze den Head of the Winter Wolf für +10 % Cold Resistance.",
            "Defeat Beira by the frozen logs and use the Head of the Winter Wolf for +10% Cold Resistance.",
        ),
        annotated(
            step("Folge dem Gebietsrand bis zum Ausgang in den Grelwald.",
                 "Folge dem Gebietsrand bis zum Ausgang in den Grelwood.",
                 "Follow the edge of the area to the Grelwood.", to="The Grelwood"),
            "optional",
            "Beim mysteriösen Lagerplatz findest du eine ungeschnittene Fertigkeitengemme.",
            "Beim Mysterious Campsite findest du eine Uncut Skill Gem.",
            "Pick up an Uncut Skill Gem at the Mysterious Campsite.",
            until="run:clearfell-campsite",
        ),
    ),
    "mud burrow": (
        step("Besiege den Verschlinger.", "Besiege The Devourer.",
             "Defeat the Devourer.", check=DEVOURER),
        RETURN_TO_CAMP,
    ),
    "grim tangle": (
        annotated(
            step("Schau auf der Weltkarte (U), wo der Friedhof der Ewigen liegt, und such den Ausgang in dieser Richtung.",
                 "Schau auf der Weltkarte (U), wo der Cemetery of the Eternals liegt, und such den Ausgang in dieser Richtung.",
                 "Check the world map (U) and look for the exit in the direction of the Cemetery of the Eternals.",
                 check=GRIM_TANGLE_EXIT),
            "optional",
            "Besiege Ervig am Teich für eine ungeschnittene Unterstützungsgemme.",
            "Besiege Ervig, the Rotten Druid, am Teich für eine Uncut Support Gem.",
            "Defeat Ervig, the Rotten Druid, by the pool for an Uncut Support Gem.",
            until="boss:ervig",
        ),
        step("Betritt den Friedhof der Ewigen.", "Betritt den Cemetery of the Eternals.",
             "Enter the Cemetery of the Eternals.", to="Cemetery of the Eternals"),
    ),
    "mausoleum of the praetor": (
        step("Suche hinter dem runden Raum Draven. Besiege ihn und nimm seine Schlüsselhälfte mit.",
             "Suche hinter dem runden Raum Draven. Besiege ihn und nimm sein Memorial Key Piece mit.",
             "Look beyond the round room for Draven. Defeat him and take his Memorial Key Piece.", check="boss:draven"),
        RETURN_TO_CEMETERY,
    ),
    "tomb of the consort": (
        annotated(
            step("Suche Asinia in den Seitengängen. Besiege sie und nimm ihre Schlüsselhälfte mit.",
                 "Suche Asinia in den Seitengängen. Besiege sie und nimm ihr Memorial Key Piece mit.",
                 "Look for Asinia in the side passages. Defeat her and take her Memorial Key Piece.", check="boss:asinia"),
            "optional",
            "Der Gegner bei der Truhe „Umkämpfter Schatz“ lässt eine ungeschnittene Unterstützungsgemme fallen.",
            "Der Gegner beim Haunted Treasure lässt eine Uncut Support Gem fallen.",
            "The enemy at the Haunted Treasure chest drops an Uncut Support Gem.",
            until="run:tomb-haunted-treasure",
        ),
        RETURN_TO_CEMETERY,
    ),
    "freythorn": (
        step("Schließe drei kleine Rituale ab und besiege am großen Altar den König in den Nebeln.",
             "Schließe drei kleine Rituale ab und besiege am großen Altar The King in the Mists.",
             "Complete three small rituals and defeat the King in the Mists at the main altar.",
             check="route:a1-freythorn-rituals"),
        FREYTHORN_SKULL,
        RETURN_TO_HUNTING_GROUNDS,
    ),
    "ogham village": (
        annotated(
            step("Besiege den Henker und benutze den Hebel, um Leitis zu befreien.",
                 "Besiege The Executioner und benutze den Hebel, um Leitis zu befreien.",
                 "Defeat the Executioner and pull the lever to free Leitis.", check=EXECUTIONER),
            "optional",
            "Öffne bei den Schmiedewerkzeugen die Schmiedetruhe für eine Sphäre des Kunsthandwerkers.",
            "Öffne bei den Smithing Tools die Blacksmith's Chest für einen Artificer's Orb.",
            "Open the Blacksmith's Chest by the Smithing Tools for an Artificer's Orb.",
            until="run:ogham-blacksmith-chest",
        ),
        TO_RAMPARTS,
    ),
    "manor ramparts": (
        annotated(
            step("Folge dem U-förmigen Weg zum Herrenhaus von Ogham.",
                 "Folge dem U-förmigen Weg nach Ogham Manor.",
                 "Follow the U-shaped path to Ogham Manor.", to="Ogham Manor"),
            "optional",
            "Beim Galgen findest du am Körper eine ungeschnittene Unterstützungsgemme.",
            "Untersuche bei The Gallows den Körper für eine Uncut Support Gem.",
            "The hanging body at the gallows holds an Uncut Support Gem.",
            until="run:ramparts-gallows",
        ),
    ),
    "ogham manor": (
        annotated(
            step("Aktiviere den Wegpunkt und suche auf der ersten Etage die Engstelle.",
                 "Aktiviere den Waypoint und suche auf der ersten Etage die Engstelle.",
                 "Activate the Waypoint and find the narrow passage on the first floor.", check=CANDLEMASS_REWARD),
            "bonus",
            "Besiege Lichtmess in den äußeren Räumen der ersten Etage und benutze die Essenz der Kerzenmasse für +20 maximales Leben.",
            "Besiege Candlemass in den äußeren Räumen der ersten Etage und benutze Candlemass' Essence für +20 Maximum Life.",
            "Defeat Candlemass in the outer rooms on the first floor and use Candlemass' Essence for +20 Maximum Life.",
        ),
        step("Suche Brücken und Treppen zur letzten Etage. Besiege dort Graf Geonor.",
             "Suche Brücken und Treppen zur letzten Etage. Besiege dort Count Geonor.",
             "Use the bridges and stairs to reach the top floor and defeat Count Geonor.", check=GEONOR),
        RETURN_TO_CAMP,
    ),
    "lost catacombs": (
        step("Ruf Farrow herbei und sprich mit ihm über den Folianten.",
             "Ruf Farrow herbei und sprich mit ihm über den Tome.",
             "Summon Farrow and speak to him about the Tome.", check=FARROW_TOME),
        RETURN_TO_CAMP,
    ),
}

LOCALIZED_ZONE_KEYS = {
    area_key(row["de"]): area_key(row.get("en") or key)
    for key, row in CATALOG.get("areas", {}).items() if row.get("de")
}
ZONE_ALIASES = {
    "freydorn": "freythorn",
    "iron manor": "ogham manor",
    "herrenhaus von ogham": "ogham manor",
    "dorf ogham": "ogham village",
    "ackerlande von ogham": "ogham farmlands",
    "dreadnaught": "dreadnought",
    "dreadnaught vanguard": "dreadnought vanguard",
    "vorhut der festungskarawane": "dreadnought vanguard",
    "utzaal (past)": "utzaal",
    "black chambers (past)": "black chambers",
    "ziggurat encampment (present)": "ziggurat encampment",
    "fernstation": "deserted post",
    "brunnen der seelen": "well of souls",
    "shark pit": "whakapanu island",
}
LATER_ACT_ROUTES = {
    **dict.fromkeys(ACT_TWO_ZONES, act_two_steps),
    **dict.fromkeys(ACT_THREE_ZONES, act_three_steps),
    **dict.fromkeys(ACT_FOUR_ZONES, act_four_steps),
}


def focus_zone_key(zone):
    key = area_key(zone)
    return ZONE_ALIASES.get(key, LOCALIZED_ZONE_KEYS.get(key, key))


def act_one_focus_area(zone):
    key = focus_zone_key(zone)
    return key in AREA_STEPS or key in {
        "clearfell encampment", "cemetery of the eternals", "hunting grounds", "ogham farmlands",
        "grelwood", "red vale",
    }


def act_one_beginner_tip(zone, view, confirmed=(), *, checked=None):
    """Choose one optional tip using the current area and the last confirmation on this visit."""
    if view is None:
        return ""
    key = focus_zone_key(zone)
    if key == "ogham manor":
        if view.check_id in (CANDLEMASS_REWARD, GEONOR) and not (checked or {}).get(GEONOR):
            return "geonor-prep"
        return ""
    if key != "clearfell encampment":
        return ""
    if confirmed and (tip := ACT_ONE_TOWN_TIPS.get(confirmed[-1])):
        return tip
    return "flask-recovery" if view.check_id == UNA_LUTE_REWARD else ""


def _town_route(checked, recent):
    # Setup choices and the account unlocks of second character mode are no campaign progress.
    campaign_checks = {key for key, value in checked.items()
                       if value and not key.startswith("setup:") and key not in SKIPPED_CHECKS}
    if recent and recent[-1] == "riverbank" and campaign_checks <= {"boss:miller", FIRST_GEM}:
        return RENLY_FIRST_GEM, LEAVE_CAMP
    if "ogham manor" in recent or any(checked.get(key) for key in (GEONOR, CANDLEMASS_REWARD, MANOR_ROUTE)):
        if not checked.get(CANDLEMASS_REWARD):
            return (step("Kehre für den permanenten Lebensbonus von Lichtmess zum Herrenhaus von Ogham zurück.",
                         "Kehre für den permanenten Lebensbonus von Candlemass nach Ogham Manor zurück.",
                         "Return to Ogham Manor for Candlemass' permanent life bonus.", to="Ogham Manor"),)
        return GEONOR_CLEAR, ACT_TWO
    for areas, milestones, destination in TOWN_RETURNS:
        if any(area in recent for area in areas) or any(checked.get(key) for key in milestones):
            return (destination,)
    if ("riverbank" in recent or checked.get("boss:miller") or checked.get(FIRST_GEM)
            or not recent and not campaign_checks):
        return RENLY_FIRST_GEM, LEAVE_CAMP
    return (CHECK_TOWN_QUEST,)


def act_one_smithing_hand_in_available(zone, checked, visited=()):
    """Offer a voluntary town confirmation when the Ogham Village trip is current."""
    town = "clearfell encampment"
    if focus_zone_key(zone) != town or checked.get(SMITHING_TOOLS):
        return False
    recent = tuple(key for area in visited if (key := focus_zone_key(area)) and key != town)
    if recent:
        return recent[-1] == "ogham village"
    return _town_route(checked, ())[-1].destination in ("Ogham Village", "The Manor Ramparts")


def _town_steps(checked, recent):
    route = _town_route(checked, recent)
    tree_stage = route[-1].destination in {"The Red Vale", "The Grelwood"}
    ready_for_renly = (red_vale_runes_complete(checked)
                       and not (checked.get(SPIKES_USED) or checked.get(UNA_QUEST)))
    hand_ins = (
        (tree_stage and ready_for_renly, RENLY),
        (tree_stage and checked.get(SPIKES_USED), UNA),
        (checked.get(LACHLANN) or checked.get(LACHLANN_RING), UNA_RING),
        (checked.get(UNA_LUTE_FOUND) or checked.get(UNA_LUTE_REWARD), UNA_LUTE_BOOK),
        (checked.get(DEVOURER) or checked.get(DEVOURER_REWARD), RENLY_DEVOURER),
        (checked.get(FREYTHORN_REWARD) and not checked.get(GEONOR), FINN_REWARD),
        (checked.get(EXECUTIONER) or checked.get(LEITIS_REWARD), LEITIS_GEM),
        (checked.get(FARROW_TOME) or checked.get(FARROW_ANVIL), FARROW_CRAFT),
    )
    return tuple(task for available, task in hand_ins if available) + route


def _cemetery_steps(checked):
    if checked.get(LACHLANN_RING):
        return (TO_HUNTING_GROUNDS,)
    if checked.get(LACHLANN):
        return LACHLANN_FIGHT, RETURN_TO_CAMP
    asinia = checked.get("boss:asinia")
    draven = checked.get("boss:draven")
    if not asinia and not draven:
        return (
            step("Such nahe der Außenmauer einen der beiden Grabeingänge. Nimm den, den du zuerst findest.",
                 "Such nahe der Außenmauer einen der beiden Grabeingänge. Nimm den, den du zuerst findest.",
                 "Look near the outer wall for either tomb entrance. Take the first one you find."),
            step("Hol dort die erste Schlüsselhälfte.", "Hol dort das erste Memorial Key Piece.",
                 "Recover your first Memorial Key Piece."),
        )
    if not asinia:
        return (step("Such das Grabmal der Gemahlin für Asinias Schlüsselhälfte.",
                     "Such das Tomb of the Consort für Asinias Memorial Key Piece.",
                     "Find the Tomb of the Consort for Asinia's Memorial Key Piece.", to="Tomb of the Consort"),)
    if not draven:
        return (step("Such das Mausoleum des Prätors für Dravens Schlüsselhälfte.",
                     "Such das Mausoleum of the Praetor für Dravens Memorial Key Piece.",
                     "Find the Mausoleum of the Praetor for Draven's Memorial Key Piece.", to="Mausoleum of the Praetor"),)
    return LACHLANN_FIGHT, RETURN_TO_CAMP


def red_vale_first_two_runes_done(checked):
    return bool(checked.get(FIRST_TWO_RUNES) or (checked.get(FIRST_RUNE) and checked.get(THIRD_RUNE)))


def red_vale_runes_complete(checked):
    return bool(checked.get(THIRD_RUNE) and red_vale_first_two_runes_done(checked))


def _red_vale_steps(checked):
    if checked.get(RENLY_SPIKES):
        return RENLY, RETURN_TO_GRELWOOD
    # Older checklists can already contain either of the original rune tasks.
    if checked.get(FIRST_TWO_RUNES) or (checked.get(THIRD_RUNE) and not checked.get(FIRST_RUNE)):
        return RED_VALE_COLLECT_BOTH, RED_VALE_KING, RETURN_TO_CAMP
    return RED_VALE_FIRST, RED_VALE_FINISH, RETURN_TO_CAMP


def _hunting_steps(checked, recent):
    freythorn_visited = "freythorn" in recent
    farmlands_visited = any(area in recent for area in ("ogham farmlands", "ogham village", "manor ramparts", "ogham manor"))
    farmlands_known = farmlands_visited or any(
        checked.get(ident) for ident in (HUNTING_EXIT, HUNTING_EXIT_LAYOUT, "run:farmlands-waypoint", UNA_LUTE_FOUND)
    )
    spirit_awarded = checked.get(FREYTHORN_REWARD)
    crowbell_defeated = checked.get("boss:crowbell")
    crowbell_awarded = checked.get(CROWBELL_REWARD)
    ritual_found = checked.get(HUNTING_RITUAL)
    ritual_area_known = ritual_found or crowbell_defeated or crowbell_awarded or freythorn_visited or spirit_awarded
    tasks = [] if ritual_area_known else [FIND_HUNTING_RITUAL]
    if ritual_area_known:
        crowbell = CROWBELL_BOOK if crowbell_defeated else CROWBELL
        if ritual_found and not spirit_awarded and not freythorn_visited:
            crowbell = annotated(crowbell, "hint", *HUNTING_LOCUSTS)
        tasks.append(crowbell)
        if not spirit_awarded:
            tasks.append(RETURN_TO_FREYTHORN if freythorn_visited else TO_FREYTHORN)
    if farmlands_known or (crowbell_awarded and spirit_awarded):
        tasks.append(TO_FARMLANDS)
    else:
        tasks.append(FIND_HUNTING_EXIT)
    return tuple(tasks)


def _steps(zone, checked, recent):
    if battle := CONQUEROR_STEPS.get(zone):
        return battle
    if route := LATER_ACT_ROUTES.get(zone):
        return route(zone, checked, recent)
    if zone == "clearfell encampment":
        return _town_steps(checked, recent)
    if zone == "cemetery of the eternals":
        return _cemetery_steps(checked)
    if zone == "mud burrow" and checked.get(DEVOURER_REWARD):
        return (step("Kehre nach Lichtfall zurück.", "Kehre nach Clearfell zurück.",
                     "Return to Clearfell.", to="Clearfell"),)
    if zone == "hunting grounds":
        return _hunting_steps(checked, recent)
    if zone == "freythorn" and checked.get(FREYTHORN_REWARD):
        return FREYTHORN_SKULL, RETURN_TO_HUNTING_GROUNDS
    if zone == "ogham farmlands":
        if checked.get(UNA_LUTE_REWARD):
            return UNA_LUTE_BOOK, TO_VILLAGE
        return UNA_LUTE_PICKUP, TAKE_LUTE_TO_TOWN
    if zone == "ogham village" and checked.get(LEITIS_REWARD) and not checked.get(EXECUTIONER):
        return (TO_RAMPARTS,)
    if zone == "grelwood":
        # Since 1.0, Una can be summoned at the tree once the Hooded One is free.
        if checked.get(UNA_QUEST):
            return (UNA_AT_TREE, GRIM_TANGLE)
        if checked.get(SPIKES_USED):
            return USE_SPIKES, UNA_AT_TREE, GRIM_TANGLE
        if checked.get(RENLY_SPIKES):
            return RENLY, USE_SPIKES, UNA_AT_TREE, GRIM_TANGLE
        if red_vale_runes_complete(checked):
            return (RETURN_TO_CAMP,)
        if recent and recent[-1] == "red vale":
            return (step("Hast du alle drei Runen? Geh zu Renly. Sonst kehr ins Rote Tal zurück.",
                         "Hast du alle drei Runen? Geh zu Renly. Sonst kehr ins Red Vale zurück.",
                         "Got all three runes? Go to Renly. If any are missing, return to the Red Vale."),)
        return (annotated(
            step("Folge dem Fluss aufwärts zum Ausgang ins Rote Tal.",
                 "Folge dem Fluss aufwärts zum Ausgang ins Red Vale.",
                 "Follow the river upstream to the Red Vale.", to="The Red Vale"),
            "optional",
            "An der Hexenhütte lässt Areagne eine ungeschnittene Unterstützungsgemme fallen.",
            "Bei der Witch Hut lässt Areagne eine Uncut Support Gem fallen.",
            "Areagne drops an Uncut Support Gem at the Witch Hut.",
            until="run:grelwood-hut",
        ),)
    if zone == "red vale":
        return _red_vale_steps(checked)
    return AREA_STEPS.get(zone, ())


def _pending(steps, checked):
    return [item for item in steps if not item.check or not checked.get(item.check)]


def _task_token(task):
    return task.check or task.destination


def _previous_act_one_check(key, steps, current, checked, recent):
    if key == "hunting grounds":
        complete = [ident for ident in (HUNTING_RITUAL, CROWBELL_REWARD, HUNTING_EXIT) if checked.get(ident)]
        return complete[0] if len(complete) == 1 else None
    earlier = []
    for task in steps:
        if task is current:
            break
        if task.check and checked.get(task.check):
            earlier.append(task.check)
    if earlier:
        return earlier[-1]
    if key == "grelwood":
        recent_step = THIRD_RUNE if recent and recent[-1] == "red vale" and red_vale_runes_complete(checked) else None
        return next((ident for ident in (UNA_QUEST, SPIKES_USED, RENLY_SPIKES) if checked.get(ident)), recent_step)
    if key == "cemetery of the eternals":
        if checked.get(LACHLANN_RING):
            return LACHLANN_RING
        tombs = {"tomb of the consort": "boss:asinia", "mausoleum of the praetor": "boss:draven"}
        complete = [ident for ident in tombs.values() if checked.get(ident)]
        if len(complete) == 1:
            return complete[0]
        if recent and (ident := tombs.get(recent[-1])) in complete:
            return ident
    if key == "ogham village" and checked.get(LEITIS_REWARD):
        return LEITIS_REWARD
    if key == "ogham manor" and checked.get(GEONOR):
        return GEONOR
    return None


def focus_view(zone, checked, language, visited=(), *, alternate=None):
    """Return a focus card. Zone history supplies context, never quest completion."""
    key = focus_zone_key(zone)
    recent = tuple(area for value in visited if (area := focus_zone_key(value)) and area != key)
    steps = _steps(key, checked, recent)
    pending = _pending(steps, checked)
    if not pending:
        return None

    next_task = None
    current = pending[0]
    if key == "hunting grounds":
        if alternate == HUNTING_EXIT and checked.get(HUNTING_EXIT):
            alternate = TO_FARMLANDS.destination
        index = next((index for index, task in enumerate(pending) if alternate == _task_token(task)), 0)
        current = pending[index]
        if len(pending) > 1:
            next_task = _task_token(pending[(index + 1) % len(pending)])

    following = None
    if key == "riverbank" and current.check == "boss:miller":
        following = pending[1]
    elif current is RED_VALE_FINISH:
        following = RED_VALE_KING
    note = current if isinstance(current, AnnotatedStep) and not checked.get(current.note_check) else None
    past = (_previous_act_one_check(key, steps, current, checked, recent) if act_one_focus_area(key) else None)
    return FocusView(
        display_label(current.text, language),
        display_label(following.text, language) if following else "",
        current.check,
        past,
        current.destination,
        smithing_hand_in_available=act_one_smithing_hand_in_available(key, checked, recent),
        note=display_label(note.note, language) if note else "",
        note_kind=note.note_kind if note else "",
        alternate=next_task,
    )
