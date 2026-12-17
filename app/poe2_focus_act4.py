"""Focus routes for the open Act 4 island campaign."""

from poe2_focus_steps import step
from poe2_second_character import SKIPPED_CHECKS


BOAT_CHARTER = "run:a4-boat"
HARTLIN = "boss:hartlin"
VERISIUM_SPIKES = "run:focus-a4-verisium-spikes"
OMNIPHOBIA = "boss:omniphobia"
TUJEN_REWARD = "route:a4-omniphobia"
SHARK_FIN = "route:a4-whakapanu"
SHARK_BLESSING = "run:a4-shark-blessing"
HUMMING_PEARL = "run:a4-clam"
PEARL_REWARD = "run:a4-town-pearl"
ARASTAS_BARRIER = "run:a4-arastas-barrier"
TORVIAN = "route:a4-arastas"
FORGE = "route:a4-excavation"
TAVAKAI = "route:a4-tavakai"
EXPEDITION = "run:focus-a4-plunders-expedition"
RUNE_TOME = "run:a4-deserted-post-tome"
RUNE_ANVIL = "run:a4-deserted-post-anvil"
MAP_PIECES = ("route:a4-isle-of-kin", "route:a4-kedge-map", "run:a4-whaka-map", "route:a4-shrike")
KRUTOG = "route:a4-volcanic"
DIAMORA = "route:a4-singing"
PRISONER = "route:a4-solitary"
HINEKORA_REWARD = "route:a4-hinekora-points"
SAIL_TO_ORIATH = "run:a4-sail-oriath"

RETURN_TO_KINGSMARCH = step(
    "Kehre nach Königsmark zurück.",
    "Kehre nach Kingsmarch zurück.",
    "Return to Kingsmarch.", to="Kingsmarch",
)
ISLAND_CHOICE = step(
    "Wähle am Schiff eine Insel mit offenem Questmarker. Mit drei Waffenfragmenten geht es in Arastas weiter. Hast du Matiki befreit, kannst du zum Auge von Hinekora fahren.",
    "Wähle am Schiff eine Insel mit offenem Questmarker. Mit drei Weapon Pieces geht es in Arastas weiter. Hast du Matiki befreit, kannst du zum Eye of Hinekora fahren.",
    "Choose an island with an open quest marker at the ship. With three Weapon Pieces, you can continue in Arastas. If you freed Matiki, you can sail to Eye of Hinekora.",
    leaves_area=True,
)
JOURNEYS_END = step(
    "Kehre mit den Verisium-Stacheln über den Wegpunkt zum Ende der Welt zurück.",
    "Kehre mit den Verisium Spikes über den Waypoint nach Journey's End zurück.",
    "Take the Verisium Spikes back to Journey's End via the Waypoint.", to="Journey's End",
)
FIGHT_HARTLIN = step(
    "Ruf Tujen herbei und folge der Küste zu Kapitän Hartlin. Besiege ihn und nimm sein Verisium mit.",
    "Ruf Tujen herbei und folge der Küste zu Captain Hartlin. Besiege ihn und nimm sein Verisium mit.",
    "Summon Tujen and follow the coast to Captain Hartlin. Defeat him and collect his Verisium.", check=HARTLIN,
)
FIGHT_OMNIPHOBIA = step(
    "Sprich mit Freya, benutze die Verisium-Stacheln an den Karui-Totems und besiege Omniphobia.",
    "Sprich mit Freya, benutze die Verisium Spikes an den Karui Totems und besiege Omniphobia.",
    "Speak to Freya, use the Verisium Spikes at the Karui Totems and defeat Omniphobia.", check=OMNIPHOBIA,
)
SHARK_HAND_IN = step(
    "Gib Kaimana die Haiflosse und benutze deine gewählte Lektion. Die Wahl des Verteidigungsbonus ist dauerhaft.",
    "Gib Kaimana die Shark Fin und benutze deine gewählte Lektion. Die Wahl des Verteidigungsbonus ist dauerhaft.",
    "Give Kaimana the Shark Fin and use the lesson you choose. This choice of defences is permanent.",
    check=SHARK_BLESSING, blocks_exit=True,
)


def _kingsmarch(checked, recent):
    hand_ins = []
    if checked.get(OMNIPHOBIA) or checked.get(TUJEN_REWARD):
        hand_ins.append(step(
            "Hol bei Tujen das Buch und die ungeschnittene Fertigkeitengemme (Stufe 13) ab. Benutze das Buch für +2 Fertigkeitspunkte für Waffensets.",
            "Hol bei Tujen das Buch und die Uncut Skill Gem (Stufe 13) ab. Benutze das Buch für +2 Weapon Set Passive Skill Points.",
            "Collect the book and level 13 Uncut Skill Gem from Tujen. Use the book for +2 Weapon Set Passive Skill Points.",
            check=TUJEN_REWARD, blocks_exit=True,
        ))
    if checked.get(TAVAKAI) and checked.get(SHARK_FIN):
        hand_ins.append(SHARK_HAND_IN)
    if checked.get(HUMMING_PEARL) or checked.get(PEARL_REWARD):
        hand_ins.append(step(
            "Tausche bei Rog die Summende Perle gegen ein seltenes Perlmuttamulett.",
            "Tausche bei Rog die Humming Pearl gegen ein Rare Pearlescent Amulet.",
            "Trade the Humming Pearl to Rog for a rare Pearlescent Amulet.", check=PEARL_REWARD,
        ))
    if checked.get(RUNE_TOME) or checked.get("route:a4-plunders"):
        hand_ins.append(step(
            "Sprich für den Runensucher mit Farrow. Nimm sein Verisium und benutze den Verisium-Amboss auf einer Rüstung.",
            "Sprich für The Runeseeker mit Farrow. Nimm sein Verisium und benutze den Verisium Anvil auf einer Rüstung.",
            "Speak to Farrow for The Runeseeker. Take his Verisium and use the Verisium Anvil on a piece of armour.",
            check=RUNE_ANVIL,
        ))
    if checked.get(HARTLIN) and not (checked.get(OMNIPHOBIA) or checked.get(TUJEN_REWARD)):
        hand_ins.append(step(
            "Bring Hartlins Verisium zu Dannig und lass es zu Verisium-Stacheln verarbeiten.",
            "Bring Hartlins Verisium zu Dannig und lass es zu Verisium Spikes verarbeiten.",
            "Take Hartlin's Verisium to Dannig and have him turn it into Verisium Spikes.",
            check=VERISIUM_SPIKES, blocks_exit=True,
        ))
        if not checked.get(VERISIUM_SPIKES) or (recent and recent[-1] == "journey's end"):
            return (*hand_ins, JOURNEYS_END)

    ready_for_ngakanu = checked.get(FORGE) and not checked.get(TAVAKAI)
    ready_for_plunders = (
        (checked.get("route:a4-kingsmarch") or all(checked.get(key) for key in MAP_PIECES))
        and not (checked.get(RUNE_TOME) or checked.get("route:a4-plunders"))
    )
    if ready_for_ngakanu and ready_for_plunders:
        onward = step(
            "Für Ngakanu sprich mit dem Verhüllten und fahr mit Rhodri. Für die Plündererklippe sprich mit Dannig über die vier Kartenstücke und fahr mit Makoru oder Rhodri.",
            "Für Ngakanu sprich mit dem Hooded One und fahr mit Rhodri. Für Plunder's Point sprich mit Dannig über die vier Torn Map Pieces und fahr mit Makoru oder Rhodri.",
            "For Ngakanu, speak to the Hooded One and sail with Rhodri. For Plunder's Point, speak to Dannig about the four Torn Map Pieces and sail with Makoru or Rhodri.",
            leaves_area=True,
        )
    elif ready_for_ngakanu:
        onward = step(
            "Sprich mit dem Verhüllten. Am Steg kannst du mit Rhodri nach Ngakanu weiterfahren oder noch offene Inselziele angehen.",
            "Sprich mit dem Hooded One. Am Steg kannst du mit Rhodri nach Ngakanu weiterfahren oder noch offene Inselziele angehen.",
            "Speak to the Hooded One. Sail to Ngakanu with Rhodri at the docks, or finish any open island objectives.",
            to="Ngakanu",
        )
    elif ready_for_plunders:
        onward = step(
            "Sprich mit Dannig über die vier Kartenstücke und fahr am Steg mit Makoru oder später Rhodri zur Plündererklippe. Offene Inselziele zeigen dir die Questmarker.",
            "Sprich mit Dannig über die vier Torn Map Pieces und fahr am Steg mit Makoru oder später Rhodri nach Plunder's Point. Offene Inselziele zeigen dir die Questmarker.",
            "Speak to Dannig about the four Torn Map Pieces and sail to Plunder's Point from the docks with Makoru or, later, Rhodri. Quest markers still show other island objectives.",
            to="Plunder's Point",
        )
    elif checked.get(SHARK_FIN) and not checked.get(SHARK_BLESSING) and not (checked.get(FORGE) or checked.get(TAVAKAI)):
        onward = step(
            "Fahr für den Verteidigungsbonus nach Ngakanu, solange das Dorf friedlich ist. Ist Kaimana gerade unerreichbar, folge den Inselmarkern und hol den Bonus später in Königsmark ab.",
            "Fahr für den Verteidigungsbonus nach Ngakanu, solange das Dorf friedlich ist. Ist Kaimana gerade unerreichbar, folge den Inselmarkern und hol den Bonus später in Kingsmarch ab.",
            "Sail to Ngakanu for the defence bonus while the village is peaceful. If Kaimana is unavailable, follow the island markers and claim the bonus later in Kingsmarch.",
            leaves_area=True,
        )
    elif checked.get(TAVAKAI):
        # 1.0 client, quest "The Search": the Hooded One, then Makoru sails to Oriath (Act 5).
        onward = step(
            "Sprich mit dem Verhüllten und danach mit Makoru, um nach Oriath zu segeln.",
            "Sprich mit dem Hooded One und danach mit Makoru, um nach Oriath zu segeln.",
            "Speak to the Hooded One, then to Makoru to set sail for Oriath.",
            check=SAIL_TO_ORIATH, to="Oriath Harbour",
        )
    else:
        onward = ISLAND_CHOICE

    confirmed_island_progress = any(checked.get(key) for key in ISLAND_CHECKS)
    arrived_from_islands = bool(ACT_FOUR_ZONES.intersection(recent))
    if onward is ISLAND_CHOICE and not (checked.get(BOAT_CHARTER) or confirmed_island_progress or arrived_from_islands):
        hand_ins.append(step(
            "Sprich mit Doryani und triff Alva bei Rog. Gib Makoru am Schiff die Schiffspapiere vom Questmarker.",
            "Sprich mit Doryani und triff Alva bei Rog. Gib Makoru am Schiff den Boat Charter vom Questmarker.",
            "Speak to Doryani and meet Alva by Rog. Take the Boat Charter from the quest marker to Makoru at the ship.",
            check=BOAT_CHARTER, blocks_exit=True,
        ))
    return (*hand_ins, onward)


def _journeys_end(checked):
    if checked.get(OMNIPHOBIA) or checked.get(TUJEN_REWARD):
        return (RETURN_TO_KINGSMARCH,)
    if checked.get(VERISIUM_SPIKES):
        return FIGHT_OMNIPHOBIA, RETURN_TO_KINGSMARCH
    if not checked.get(HARTLIN):
        return FIGHT_HARTLIN, RETURN_TO_KINGSMARCH
    return (
        step(
            "Hast du die Verisium-Stacheln schon? Bestätige den Schritt, wenn du sie dabeihast. Sonst kehre nach Königsmark zurück.",
            "Hast du die Verisium Spikes schon? Bestätige den Schritt, wenn du sie dabeihast. Sonst kehre nach Kingsmarch zurück.",
            "Already carrying the Verisium Spikes? Confirm this step if you have them. Otherwise, return to Kingsmarch.",
            check=VERISIUM_SPIKES, leaves_area=True,
        ),
        FIGHT_OMNIPHOBIA,
        RETURN_TO_KINGSMARCH,
    )


TO_HEART = step(
    "Folge im Dorf einer Außenmauer zum Herz des Stammes.",
    "Folge im Dorf einer Außenmauer zum Heart of the Tribe.",
    "Follow an outer wall through the village to Heart of the Tribe.", to="Heart of the Tribe",
)


def _ngakanu(checked):
    if checked.get(TAVAKAI):
        return (RETURN_TO_KINGSMARCH,)
    if checked.get(FORGE):
        if checked.get(SHARK_FIN):
            return step(
                "Ist das Dorf friedlich? Gib Kaimana die Haiflosse und benutze deine Lektion. Ist das Dorf feindlich, folge der Außenmauer zum Herz des Stammes und hol den Bonus nach Tavakai am Steg ab.",
                "Ist das Dorf friedlich? Gib Kaimana die Shark Fin und benutze deine Lektion. Ist das Dorf feindlich, folge der Außenmauer zum Heart of the Tribe und hol den Bonus nach Tavakai am Steg ab.",
                "If the village is peaceful, give Kaimana the Shark Fin and use your lesson. If it is hostile, follow the outer wall to Heart of the Tribe and claim the bonus at the docks after Tavakai.",
                check=SHARK_BLESSING, blocks_exit=True, leaves_area=True,
            ), TO_HEART
        return (TO_HEART,)
    if checked.get(SHARK_FIN) or checked.get(SHARK_BLESSING):
        return SHARK_HAND_IN, RETURN_TO_KINGSMARCH
    return (step(
        "Ist das Dorf friedlich, kannst du mit Kaimana sprechen. Nach der Fahrt mit Rhodri durchquerst du das feindliche Dorf zum Herz des Stammes.",
        "Ist das Dorf friedlich, kannst du mit Kaimana sprechen. Nach der Fahrt mit Rhodri durchquerst du das feindliche Dorf zum Heart of the Tribe.",
        "If the village is peaceful, you can speak to Kaimana. After arriving with Rhodri, cross the hostile village to reach Heart of the Tribe.",
        leaves_area=True,
    ), RETURN_TO_KINGSMARCH)


AREA_STEPS = {
    "shoreline hideout": (
        step("Räume den Strand und die Seitenbuchten. Sprich danach mit Ange, um dein Versteck und ihren Handel freizuschalten.",
             "Räume den Strand und die Seitenbuchten. Sprich danach mit Ange, um dein Hideout und ihren Handel freizuschalten.",
             "Clear the beach and side coves. Speak to Ange to unlock your hideout and her trading services.", check="route:a4-shoreline"),
        RETURN_TO_KINGSMARCH,
    ),
    "isle of kin": (
        step("Optional für den Runensucher: Hol das Zerrissene Kartenstück beim Gehäuteten Seemann am Ufer.",
             "Optional für The Runeseeker: Hol das Torn Map Piece beim Flayed Sailor am Ufer.",
             "Optional for The Runeseeker: take the Torn Map Piece from the Flayed Sailor on the shore.", check=MAP_PIECES[0]),
        step("Folge vom Wegpunkt den Felswänden bis zu den Vulkanischen Bauen.",
             "Folge vom Waypoint den Felswänden bis zu den Volcanic Warrens.",
             "Follow the rock walls from the Waypoint to Volcanic Warrens.", to="Volcanic Warrens"),
    ),
    "volcanic warrens": (
        step("Folge den breiten Gängen zu Krutog, Herrscher der Kin, und besiege ihn. Öffne danach Matikis Käfig im Thronsaal, er ist leicht zu übersehen. Ohne Matiki bleibt das Auge von Hinekora verschlossen.",
             "Folge den breiten Gängen zu Krutog, Lord of Kin, und besiege ihn. Öffne danach Matikis Käfig im Thronsaal, er ist leicht zu übersehen. Ohne Matiki bleibt das Eye of Hinekora verschlossen.",
             "Follow the wide passages to Krutog, Lord of Kin, and defeat him. Then open Matiki's cage in the throne room, it is easy to miss. Without Matiki the Eye of Hinekora stays locked.",
             check=KRUTOG, blocks_exit=True),
        RETURN_TO_KINGSMARCH,
    ),
    "kedge bay": (
        step("Optional für den Runensucher: Such abseits des Strands in der Truhe des toten Mannes oder im Schmugglerversteck nach dem Zerrissenen Kartenstück.",
             "Optional für The Runeseeker: Such abseits des Strands im Dead Man's Chest oder Smuggler's Stash nach dem Torn Map Piece.",
             "Optional for The Runeseeker: look off the beach in the Dead Man's Chest or Smuggler's Stash for the Torn Map Piece.", check=MAP_PIECES[1]),
        step("Folge dem Strand zwischen den Wracks zum Ende der Welt.",
             "Folge dem Strand zwischen den Wracks zu Journey's End.",
             "Follow the beach through the wrecks to Journey's End.", to="Journey's End"),
    ),
    "whakapanu island": (
        step("Besiege den Großen Weißen Hai in der Haigrube und nimm die Haiflosse für Kaimana mit.",
             "Besiege Great White One im Shark Pit und nimm die Shark Fin für Kaimana mit.",
             "Defeat Great White One in the Shark Pit and take the Shark Fin for Kaimana.", check=SHARK_FIN),
        step("Optional für den Runensucher: Nimm dem Versteinerten Piraten am Ufer das Zerrissene Kartenstück ab.",
             "Optional für The Runeseeker: Hol das Torn Map Piece beim Petrified Pirate am Ufer.",
             "Optional for The Runeseeker: take the Torn Map Piece from the Petrified Pirate on the coast.", check=MAP_PIECES[2]),
        step("Such den Eingang zu den Singenden Höhlen. Führt der Kontrollpunkt nicht weiter, prüfe die gegenüberliegende Felswand.",
             "Such den Eingang zu den Singing Caverns. Führt der Checkpoint nicht weiter, prüfe die gegenüberliegende Felswand.",
             "Look for the entrance to Singing Caverns. If the checkpoint path stalls, check the opposite rock wall.", to="Singing Caverns"),
    ),
    "singing caverns": (
        step("Folge der Schleife um die Höhle zu Diamora, Lied des Todes. Prüfe nach dem Sieg den Questmarker beim Verhüllten oder Matikis Käfig, falls markiert.",
             "Folge der Schleife um die Höhle zu Diamora, Song of Death. Prüfe nach dem Sieg den Questmarker beim Hooded One oder Matikis Käfig, falls markiert.",
             "Follow the loop around the cavern to Diamora, Song of Death. After winning, check for the Hooded One or Matiki's cage if marked.",
             check=DIAMORA),
        step("Optional für Rog: Öffne die Lockende Muschel, räume den Hinterhalt und öffne sie erneut für die Summende Perle.",
             "Optional für Rog: Öffne die Beckoning Clam, räume den Hinterhalt und öffne sie erneut für die Humming Pearl.",
             "Optional for Rog: open the Beckoning Clam, clear the ambush and open it again for the Humming Pearl.", check=HUMMING_PEARL),
        RETURN_TO_KINGSMARCH,
    ),
    "abandoned prison": (
        step("Hol den Kapellenschlüssel von einem Nekromanten, besiege Forael und benutze die Göttin der Gerechtigkeit. Wähle 30 % erhöhte Lebens- oder Manawiederherstellung durch Flaschen.",
             "Hol den Chapel Key von einem Nekromanten, besiege Forael und benutze die Goddess of Justice. Wähle 30 % erhöhte Life Recovery oder Mana Recovery durch Flasks.",
             "Get the Chapel Key from a necromancer, defeat Forael and use the Goddess of Justice. Choose 30% increased Life or Mana Recovery from flasks.", check="route:a4-prison", blocks_exit=True),
        step("Such den Ausgang zum Ort der Abgeschiedenheit. Bei einem frühen Tor parallel zur Küste prüfe den inneren Südweg, bei einem Quertor den Norden.",
             "Such den Ausgang zu Solitary Confinement. Bei einem frühen Tor parallel zur Küste prüfe den inneren Südweg, bei einem Quertor den Norden.",
             "Look for the exit to Solitary Confinement. If the first gate runs along the coast, check inland to the south. If it crosses the coast, check the north.", to="Solitary Confinement"),
    ),
    "solitary confinement": (
        step("Öffne die Türen mit den Hebeln. Triff den Gefangenen mit einer Balliste, wenn er sich heilt. Folge nach dem Sieg dem Questmarker, falls einer erscheint.",
             "Öffne die Türen mit den Hebeln. Triff The Prisoner mit einer Ballista, wenn er sich heilt. Folge nach dem Sieg dem Questmarker, falls einer erscheint.",
             "Open the doors with the levers. Hit The Prisoner with a ballista whenever he heals. After winning, follow any quest marker that appears.",
             check=PRISONER, blocks_exit=True),
        RETURN_TO_KINGSMARCH,
    ),
    "shrike island": (
        step("Folge der Felsspirale zur Geißel des Himmels und besiege sie. Sprich mit dem Verhüllten, falls er erscheint. Hol das Waffenfragment oder befreie Matiki, falls der jeweilige Questmarker hier liegt.",
             "Folge der Felsspirale zur Scourge of the Skies und besiege sie. Sprich mit dem Hooded One, falls er erscheint. Hol das Weapon Piece oder befreie Matiki, falls der jeweilige Questmarker hier liegt.",
             "Follow the spiral around the rock and defeat Scourge of the Skies. Speak to the Hooded One if he appears. Collect the Weapon Piece or free Matiki if the corresponding quest marker is here.",
             check="run:a4-shrike-boss"),
        step("Optional für den Runensucher: Such im Leichennest beim aufgespießten Karui nach dem Zerrissenen Kartenstück.",
             "Optional für The Runeseeker: Such im Corpse Nest beim Impaled Karui nach dem Torn Map Piece.",
             "Optional for The Runeseeker: look for the Torn Map Piece in the Corpse Nest by the Impaled Karui.", check=MAP_PIECES[3]),
        RETURN_TO_KINGSMARCH,
    ),
    "eye of hinekora": (
        step("Sprich mit Matiki am Brunnen und absolviere die drei Prüfungen. Such am Kontrollpunkt den Abzweig zu Navalis Rast und benutze den Altar für dauerhaft 5 % erhöhtes maximales Mana.",
             "Sprich mit Matiki am Brunnen und absolviere die drei Prüfungen. Such am Checkpoint den Abzweig zur Silent Hall und benutze den Altar für dauerhaft 5 % erhöhtes maximales Mana.",
             "Speak to Matiki by the well and complete the three tests. At the Checkpoint, take the branch to Silent Hall and use the altar for 5% increased maximum Mana.",
             check="route:a4-hinekora-mana", blocks_exit=True),
        step("Nimm hinter den Prüfungen den Ausgang zu den Hallen der Toten.",
             "Nimm hinter den Prüfungen den Ausgang zu Halls of the Dead.",
             "Take the exit beyond the tests to Halls of the Dead.", to="Halls of the Dead"),
    ),
    "halls of the dead": (
        step("Optional: Finde in den Außenbereichen die Prüfungen von Tawhoa, Tasalio und Ngamahu. Tausche jede gewonnene Tätowierung am Totem gegen ein Attribut oder eine Resistenz und benutze sie.",
             "Optional: Finde in den Außenbereichen die Prüfungen von Tawhoa, Tasalio und Ngamahu. Tausche jedes gewonnene Tattoo am Totem gegen ein Attribut oder eine Resistenz und benutze es.",
             "Optional: find Tawhoa's, Tasalio's and Ngamahu's tests on the outer paths. Trade each blank tattoo at its totem for an attribute or resistance and use it.", check="run:a4-halls-tattoos"),
        step("Besiege Yama den Weißen und nimm die Silbermünze mit.",
             "Besiege Yama the White und nimm den Silver Coin mit.",
             "Defeat Yama the White and pick up the Silver Coin.", check="route:a4-halls-yama", blocks_exit=True),
        step("Nimm den Ausgang zur Prüfung der Ahnen.", "Nimm den Ausgang zum Trial of the Ancestors.",
             "Take the exit to Trial of the Ancestors.", to="Trial of the Ancestors"),
    ),
    "trial of the ancestors": (
        step("Sprich mit Navali und Hinekora. Benutze Hinekoras Tätowierung für +2 Fertigkeitspunkte für Waffensets.",
             "Sprich mit Navali und Hinekora. Benutze das Tattoo of Hinekora für +2 Weapon Set Passive Skill Points.",
             "Speak to Navali and Hinekora. Use the Tattoo of Hinekora for +2 Weapon Set Passive Skill Points.",
             check=HINEKORA_REWARD, blocks_exit=True),
        RETURN_TO_KINGSMARCH,
    ),
    "plunder's point": (
        step("Ruf Dannig an der Ausgrabung herbei. Platziere und zünde die Sprengladungen und besiege die Gegner der Expedition.",
             "Ruf Dannig an der Ausgrabung herbei. Platziere und zünde die Explosives und besiege die Gegner der Expedition.",
             "Summon Dannig at the excavation. Place and detonate the explosives and defeat the Expedition monsters.",
             check=EXPEDITION, blocks_exit=True),
        step("Geh hinter der Expedition zum Verlassenen Posten.", "Geh hinter der Expedition zum Deserted Post.",
             "Go beyond the Expedition to the Deserted Post.", to="Deserted Post"),
    ),
    "deserted post": (
        step("Ruf Farrow herbei, sprich mit ihm über den Folianten und hol dir das Runenschmiedewissen.",
             "Ruf Farrow herbei, sprich mit ihm über den Tome und hol dir das Runesmithing Knowledge.",
             "Summon Farrow, discuss the tome and obtain the Runesmithing Knowledge.", check=RUNE_TOME, blocks_exit=True),
        RETURN_TO_KINGSMARCH,
    ),
    "arastas": (
        step("Hast du drei Waffenfragmente? Dann folge Missionar Lorandis und brich beim Hinterhalt die Barriere auf. Ansonsten wähle am Schiff eine Insel mit offenem Questmarker.",
             "Hast du drei Weapon Pieces? Dann folge Missionary Lorandis und brich beim Hinterhalt die Barriere auf. Ansonsten wähle am Schiff eine Insel mit offenem Questmarker.",
             "With three Weapon Pieces, follow Missionary Lorandis and break the barrier during the ambush. If you need pieces, choose an island with an open quest marker at the ship.", check=ARASTAS_BARRIER, leaves_area=True),
        step("Besiege Torvian, Hand des Erlösers. Locke seine Felswürfe zu den Priesterplattformen und weich seitlich aus.",
             "Besiege Torvian, Hand of the Saviour. Locke seine Felswürfe zu den Priesterplattformen und weich seitlich aus.",
             "Defeat Torvian, Hand of the Saviour. Bait his rock throws into the priests' platforms and dodge sideways.",
             check=TORVIAN, blocks_exit=True),
        step("Nimm hinter Torvian den Ausgang zur Ausgrabungsstätte.", "Nimm hinter Torvian den Ausgang zur Excavation.",
             "Take the exit behind Torvian to The Excavation.", to="The Excavation"),
    ),
    "excavation": (
        step("Besiege Benedictus, folge Tavakai und Makoru zur Schmiede und sprich dort mit dem Verhüllten.",
             "Besiege Benedictus, folge Tavakai und Makoru zur Forge und sprich dort mit dem Hooded One.",
             "Defeat Benedictus, follow Tavakai and Makoru to the forge, then speak to the Hooded One there.", check=FORGE, blocks_exit=True),
        RETURN_TO_KINGSMARCH,
    ),
    "heart of the tribe": (
        step("Besiege Tavakai in allen drei Phasen und sprich nach dem Kampf mit ihm.",
             "Besiege Tavakai in allen drei Phasen und sprich nach dem Kampf mit ihm.",
             "Defeat Tavakai through all three phases and speak to him afterwards.", check=TAVAKAI, blocks_exit=True),
        RETURN_TO_KINGSMARCH,
    ),
}

ACT_FOUR_ZONES = set(AREA_STEPS) | {"kingsmarch", "journey's end", "ngakanu"}
# Account unlocks of second character mode are no island progress: the alt still needs the Boat Charter.
ISLAND_CHECKS = (frozenset(
    item.check for steps in AREA_STEPS.values() for item in steps if item.check
) | {HARTLIN, VERISIUM_SPIKES, OMNIPHOBIA, TUJEN_REWARD, SHARK_BLESSING, PEARL_REWARD, RUNE_ANVIL}) - SKIPPED_CHECKS
RETURN_AFTER_LOCAL_OBJECTIVES = {
    "isle of kin": (KRUTOG,),
    "kedge bay": (OMNIPHOBIA, TUJEN_REWARD),
    "whakapanu island": (DIAMORA,),
    "abandoned prison": (PRISONER,),
    "eye of hinekora": (HINEKORA_REWARD,),
    "halls of the dead": (HINEKORA_REWARD,),
}


def act_four_steps(zone, checked, recent):
    if zone == "kingsmarch":
        return _kingsmarch(checked, recent)
    if zone == "journey's end":
        return _journeys_end(checked)
    if zone == "ngakanu":
        return _ngakanu(checked)
    if zone == "arastas" and checked.get(TORVIAN):
        return AREA_STEPS[zone][1:]
    if zone == "plunder's point" and (checked.get(RUNE_TOME) or checked.get("route:a4-plunders")):
        return (RETURN_TO_KINGSMARCH,)
    if zone == "deserted post" and checked.get("route:a4-plunders"):
        return (RETURN_TO_KINGSMARCH,)
    if any(checked.get(key) for key in RETURN_AFTER_LOCAL_OBJECTIVES.get(zone, ())):
        if zone == "halls of the dead":
            return AREA_STEPS[zone][:1] + (RETURN_TO_KINGSMARCH,)
        return (*AREA_STEPS[zone][:-1], RETURN_TO_KINGSMARCH)
    return AREA_STEPS.get(zone, ())
