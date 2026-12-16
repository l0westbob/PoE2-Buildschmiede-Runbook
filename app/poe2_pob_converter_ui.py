"""PoB2 converter page among the HUD's tools: a build from Mobalytics, poe.ninja or the Runbook as a PoB2 code."""

import tkinter as tk

from poe2_overlay_controls import FlowRow

POB_CONVERTER = "pob-converter"
POB_CONVERTER_TITLE = ("PoB2-Konverter", "PoB2 converter")


def render_pob_converter(window, parent):
    app = window.app
    english = app.language == "en"
    px = window.layout.px
    bg = parent.cget("background")

    def text(german, translated):
        return translated if english else german

    def convert():
        if app.convert_build_to_pob(parent=window.window):
            window.refresh_guide()

    window.pack_message(parent, POB_CONVERTER_TITLE[english], tone="gold", plain=True)
    window.pack_message(parent, text(
        "Macht aus einem Build einen Code für Path of Building 2: Mobalytics-ZIP oder .build aus dem Build Planner, "
        "ein poe.ninja-Code (die Gemmen holt der Konverter aus der Build-Planner-Datei des Charakters) oder ein "
        "Blueprint-Code. Jede Phase wird ein eigenes Loadout. Der Code landet in der Zwischenablage, im Runbook "
        "wird nichts gespeichert.",
        "Turns a build into a Path of Building 2 code: a Mobalytics ZIP or a Build Planner .build, a poe.ninja code "
        "(the converter takes the gems from the character's Build Planner file) or a Blueprint code. Every phase "
        "becomes a loadout of its own. The code goes to the clipboard; nothing is saved in the Runbook."),
        points=10, padding=4, plain=True)
    actions = FlowRow(parent, bg=bg, gap=px(4))
    actions.pack(fill="x", padx=px(4), pady=(px(2), px(6)))
    window.small_button(actions, text("Build umwandeln …", "Convert build …"), convert)

    conversion = app.pob_conversion
    if not conversion:
        return
    window.pack_message(parent, conversion["name"], tone="build", points=11, padding=4, plain=True)
    loadouts = conversion["loadouts"]
    facts = [counted(len(loadouts), ("Loadout", "Loadouts"), ("loadout", "loadouts"), english),
             counted(conversion["items"], ("Gegenstand", "Gegenstände"), ("item", "items"), english),
             counted(conversion["skills"], ("Fertigkeit", "Fertigkeiten"), ("skill", "skills"), english),
             text(f"{len(conversion['code']):,} Zeichen".replace(",", "."), f"{len(conversion['code']):,} characters")]
    window.pack_message(parent, " · ".join(facts), tone="muted", points=10, padding=2, plain=True)
    bare = set(conversion.get("withoutTree") or ())
    for title in loadouts:
        mark = (text(" (öffnet zuerst)", " (opens first)") if title == conversion.get("active") and len(loadouts) > 1
                else text(" (ohne Baum)", " (no tree)") if title in bare else "")
        window.pack_message(parent, "• " + title + mark, points=10, padding=1, plain=True)
    notes = []
    if bare:
        notes.append(text(
            (f"{len(bare)} Loadouts haben" if len(bare) != 1 else "1 Loadout hat") +
            " keinen Passivbaum, weil die Quelle dort keinen enthält. PoB2 öffnet deshalb das letzte Loadout mit Baum.",
            (f"{len(bare)} loadouts have" if len(bare) != 1 else "1 loadout has") +
            " no passive tree because the source holds none there. PoB2 therefore opens the last loadout with a tree."))
    if loose := conversion["notesOnly"]:
        notes.append(text(
            (f"{loose} Ausrüstungsplätze sind" if loose != 1 else "1 Ausrüstungsplatz ist") +
            " nur beschrieben, nicht als Gegenstand angelegt: PoB2 zeigt den Text als Notiz am Slot.",
            (f"{loose} gear slots are" if loose != 1 else "1 gear slot is") +
            " only described, not given as an item: PoB2 shows the text as the slot's note."))
    notes.append(text(
        "Seltene Gegenstände aus Guides tragen nur die Mods, die der Guide nennt. Neue 1.0-Gemmen zeigt PoB2 erst, "
        "wenn deine PoB2-Version sie kennt.",
        "Rare items from guides carry only the mods the guide names. PoB2 shows new 1.0 gems once your PoB2 "
        "version knows them."))
    for note in notes:
        window.pack_message(parent, note, tone="muted", points=9, padding=2, plain=True)
    again = FlowRow(parent, bg=bg, gap=px(4))
    again.pack(fill="x", padx=px(4), pady=(px(6), px(4)))
    window.small_button(again, text("Code erneut kopieren", "Copy code again"),
                        lambda: app.copy_pob_code(window.window))
    window.small_button(again, text("Als PoB2-Datei speichern …", "Save as PoB2 file …"),
                        lambda: app.save_pob_file(window.window))
    tk.Frame(parent, bg=bg, height=px(4)).pack(fill="x")


def counted(number, german, english_words, english):
    """The number with its word in singular or plural, as in 1 Loadout and 3 Loadouts."""
    singular, plural = english_words if english else german
    return f"{number} {singular if number == 1 else plural}"
