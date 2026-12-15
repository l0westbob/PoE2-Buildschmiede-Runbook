"""Guide shortcut names and parsing of configurable keys.

Platform neutral: named keys use Windows virtual-key codes where possible.
Printable symbols are resolved against the native keyboard layout.
"""

from __future__ import annotations

import re
from concurrent.futures import Future
from queue import Empty, SimpleQueue
import sys
from time import monotonic


HIDEOUT_ACTION = 19
HIDEOUT_COMMAND = "/hideout"
ITEM_CHECK_ACTION = 13
# The key "Item prüfen" had in 1.0.1 and 1.0.2; profiles still holding it move to Alt+E once.
ITEM_CHECK_OLD_DEFAULT = "Strg+D"
# Internal: "Item prüfen" was pressed in game, which copies the item under the mouse (Ctrl+C) along.
ITEM_COPY_ACTION = 20
# How long the item check in game waits for the player to let go of its keys before it copies.
ITEM_COPY_WAIT = 2.0
# Opens the search and lets the player type right away, even while the HUD is locked.
SEARCH_FOCUS_ACTION = 21
HUD_HOTKEYS = {1: ("HUD anzeigen / verbergen", "F8"), 2: ("HUD bearbeiten", "F9"),
               3: ("Overlay beenden", "F10"), 4: ("Bedienung zurückholen", "Strg+Umschalt+F9"),
               5: ("Start / Pause / Weiter", ""), 6: ("Timer zurücksetzen", ""),
               7: ("Boss-Zeit Start / Stopp", ""), 8: ("Optionen öffnen", ""),
               9: ("HUD-Inhalte ein- / ausblenden", ""), 10: ("Nachschlagen öffnen", ""),
               SEARCH_FOCUS_ACTION: ("In die Suche springen", "Strg+Umschalt+F"),
               11: ("Kompakt / Ausführlich umschalten", ""),
               12: ("Maus bei gesperrtem HUD durchlassen", ""),
               ITEM_CHECK_ACTION: ("Item prüfen öffnen", "Alt+E"), 14: ("Marktpreise öffnen", ""),
               15: ("Atlas öffnen", ""), 16: ("Build-Guide öffnen", ""),
               17: ("Zurück im Runbook", ""), 18: ("Zweitmonitor-Modus umschalten", ""),
               HIDEOUT_ACTION: ("Zum Versteck reisen (/hideout)", "")}

TIMER_HOTKEY_ACTIONS = {5, 6, 7}
ADVANCED_HOTKEY_ACTIONS = {13, 14, 15, 16, 17, 18}
SYMBOL_KEY = 0x10000
KEYPAD_ENTER = 0x100

MODIFIERS = {"ALT": 1, "CTRL": 2, "CONTROL": 2, "STRG": 2, "SHIFT": 4, "UMSCHALT": 4,
             "WIN": 8, "WINDOWS": 8, "SUPER": 8, "META": 8}
NAMED_KEYS = {
    0x08: ("BACKSPACE", "RÜCKTASTE", "RÜCKSCHRITT"),
    0x09: ("TAB", "TABULATOR"),
    0x0C: ("CLEAR",),
    0x0D: ("ENTER", "RETURN", "EINGABE"),
    0x13: ("PAUSE", "BREAK"),
    0x14: ("CAPSLOCK", "FESTSTELLTASTE"),
    0x1B: ("ESC", "ESCAPE"),
    0x20: ("SPACE", "SPACEBAR", "LEER", "LEERTASTE"),
    0x21: ("PAGEUP", "PGUP", "BILDAUF", "BILDHOCH"),
    0x22: ("PAGEDOWN", "PGDN", "BILDAB", "BILDRUNTER"),
    0x23: ("END", "ENDE"),
    0x24: ("HOME", "POS1"),
    0x25: ("LEFT", "ARROWLEFT", "LINKS", "PFEILLINKS"),
    0x26: ("UP", "ARROWUP", "OBEN", "PFEILHOCH", "PFEILOBEN"),
    0x27: ("RIGHT", "ARROWRIGHT", "RECHTS", "PFEILRECHTS"),
    0x28: ("DOWN", "ARROWDOWN", "UNTEN", "PFEILRUNTER", "PFEILUNTEN"),
    0x2C: ("PRINTSCREEN", "PRINT", "PRTSC", "DRUCK"),
    0x2D: ("INSERT", "INS", "EINFG", "EINFÜGEN"),
    0x2E: ("DELETE", "DEL", "ENTF", "ENTFERNEN"),
    0x5D: ("MENU", "CONTEXTMENU", "MENÜ", "KONTEXTMENÜ"),
    0x6A: ("NUMMULTIPLY", "NUMASTERISK", "NUMMAL"),
    0x6B: ("NUMADD", "NUMPLUS"),
    0x6C: ("NUMSEPARATOR",),
    0x6D: ("NUMSUBTRACT", "NUMMINUS"),
    0x6E: ("NUMDECIMAL", "NUMDOT", "NUMPUNKT", "NUMKOMMA"),
    0x6F: ("NUMDIVIDE", "NUMSLASH", "NUMGETEILT"),
    0x90: ("NUMLOCK", "NUM"),
    0x91: ("SCROLLLOCK", "ROLLEN"),
    0xA6: ("BROWSERBACK",),
    0xA7: ("BROWSERFORWARD",),
    0xA8: ("BROWSERREFRESH",),
    0xA9: ("BROWSERSTOP",),
    0xAA: ("BROWSERSEARCH",),
    0xAB: ("BROWSERFAVORITES",),
    0xAC: ("BROWSERHOME",),
    0xAD: ("VOLUMEMUTE", "MUTE", "STUMM"),
    0xAE: ("VOLUMEDOWN", "LEISER"),
    0xAF: ("VOLUMEUP", "LAUTER"),
    0xB0: ("MEDIANEXT", "NEXTTRACK"),
    0xB1: ("MEDIAPREVIOUS", "PREVIOUSTRACK"),
    0xB2: ("MEDIASTOP",),
    0xB3: ("MEDIAPLAYPAUSE", "PLAYPAUSE"),
    0xB4: ("LAUNCHMAIL", "MAIL"),
    KEYPAD_ENTER: ("NUMENTER", "NUMEINGABE", "NUMRETURN"),
}
KEY_ALIASES = {alias: key for key, aliases in NAMED_KEYS.items() for alias in aliases}
KEY_ALIASES.update({f"NUM{digit}": 0x60 + digit for digit in range(10)})

# Pressed keys as the hotkey fields write them: Tk keysym -> (German, English). Every name parses above.
MODIFIER_KEYSYMS = {"Control_L": "ctrl", "Control_R": "ctrl", "Shift_L": "shift", "Shift_R": "shift",
                    "Alt_L": "alt", "Alt_R": "alt", "Meta_L": "alt", "Meta_R": "alt",
                    "Win_L": "win", "Win_R": "win", "Super_L": "win", "Super_R": "win"}
if sys.platform == "darwin":
    # Tk on macOS reports Command as Meta, which takes the Win key's part here, and Fn as Super, which is no modifier.
    MODIFIER_KEYSYMS.update({"Meta_L": "win", "Meta_R": "win"})
    del MODIFIER_KEYSYMS["Super_L"], MODIFIER_KEYSYMS["Super_R"]
MODIFIER_NAMES = {"ctrl": ("Strg", "Ctrl"), "alt": ("Alt", "Alt"), "shift": ("Umschalt", "Shift"),
                  "win": ("Win", "Win")}
KEYSYM_NAMES = {
    "Return": ("Eingabe", "Enter"), "KP_Enter": ("NumEingabe", "NumEnter"), "space": ("Leertaste", "Space"),
    "Prior": ("BildAuf", "PageUp"), "Next": ("BildAb", "PageDown"), "Home": ("Pos1", "Home"),
    "End": ("Ende", "End"), "Insert": ("Einfg", "Insert"), "Delete": ("Entf", "Delete"),
    "BackSpace": ("Rücktaste", "Backspace"), "Left": ("Links", "Left"), "Right": ("Rechts", "Right"),
    "Up": ("Oben", "Up"), "Down": ("Unten", "Down"), "Pause": ("Pause", "Pause"),
    "Print": ("Druck", "PrintScreen"), "Scroll_Lock": ("Rollen", "ScrollLock"), "Num_Lock": ("Num", "NumLock"),
    "Caps_Lock": ("Feststelltaste", "CapsLock"), "Menu": ("Menü", "Menu"), "App": ("Menü", "Menu"),
    "KP_Add": ("NumPlus", "NumAdd"), "KP_Subtract": ("NumMinus", "NumSubtract"),
    "KP_Multiply": ("NumMal", "NumMultiply"), "KP_Divide": ("NumGeteilt", "NumDivide"),
    "KP_Decimal": ("NumKomma", "NumDecimal"), "KP_Separator": ("NumKomma", "NumDecimal"),
    # Keypad without NumLock: the keys of the navigation block.
    "KP_Prior": ("BildAuf", "PageUp"), "KP_Next": ("BildAb", "PageDown"), "KP_Home": ("Pos1", "Home"),
    "KP_End": ("Ende", "End"), "KP_Insert": ("Einfg", "Insert"), "KP_Delete": ("Entf", "Delete"),
    "KP_Left": ("Links", "Left"), "KP_Right": ("Rechts", "Right"), "KP_Up": ("Oben", "Up"),
    "KP_Down": ("Unten", "Down"),
}


def display_hotkey(text, english=False):
    """A saved key in the HUD's language: Strg+D reads Ctrl+D in English and the other way round."""
    names = {alias.upper(): pair for pair in MODIFIER_NAMES.values() for alias in pair}
    names.update({"CONTROL": MODIFIER_NAMES["ctrl"], "UMSCHALT": MODIFIER_NAMES["shift"]})
    prefix, name = _parts(text.strip())
    return "+".join([*(names[piece.upper()][english] if piece.upper() in names else piece for piece in prefix),
                     name]) if text.strip() else ""


def pressed_hotkey(keysym, char, modifiers, english=False, *, virtual_key=None):
    """Field text for a key pressed in a hotkey field, None while only modifiers are down or for unknown keys.

    modifiers: names from MODIFIER_KEYSYMS ("ctrl", "alt", "shift", "win") held with the key. virtual_key: the
    Windows virtual-key code (Tk's keycode there); it names digits and letters that Shift turned into symbols.
    """
    if virtual_key is not None and (0x30 <= virtual_key <= 0x39 or 0x41 <= virtual_key <= 0x5A) \
            and not re.fullmatch(r"[A-Za-z0-9]", keysym) and keysym not in KEYSYM_NAMES:
        keysym = chr(virtual_key)
    if keysym in MODIFIER_KEYSYMS or keysym in ("ISO_Level3_Shift", "Mode_switch"):
        return None
    if re.fullmatch(r"F(?:[1-9]|1[0-9]|2[0-4])", keysym):
        name = keysym
    elif re.fullmatch(r"KP_[0-9]", keysym):
        name = "Num" + keysym[3:]
    elif keysym in KEYSYM_NAMES:
        name = KEYSYM_NAMES[keysym][english]
    elif len(keysym) == 1 and keysym.isalnum() and keysym.isascii():
        name = keysym.upper()
    elif char and len(char) == 1 and char.isprintable() and not char.isspace() and "shift" not in modifiers:
        # Symbols of the native layout such as # or ß; parsing resolves them against the same layout.
        name = char.upper() if char.isalpha() else char
    else:
        return None
    order = [MODIFIER_NAMES[mod][english] for mod in ("ctrl", "alt", "shift", "win") if mod in modifiers]
    return "+".join([*order, name])


class HotkeyRegistrationError(ValueError):
    def __init__(self, reason, action=None):
        self.reason = reason
        self.action = action
        super().__init__({
            "layout": "{key} kann auf dieser Tastatur nicht als eigenes globales Tastenkürzel verwendet werden.",
            "duplicate": "{key} ist im Guide bereits belegt.",
            "busy": "{key} konnte nicht global registriert werden. Die Taste oder Kombination ist möglicherweise belegt.",
            "worker": "Globale Tastenkürzel sind momentan nicht verfügbar.",
        }[reason])


class HotkeyUpdates:
    """Submit a preference change to the thread which owns the native hotkeys."""

    def __init__(self):
        self.requests = SimpleQueue()

    def apply(self, bindings):
        result = Future()
        self.requests.put((bindings, result))
        try:
            result.result(timeout=1)
        except TimeoutError:
            if result.cancel():
                raise HotkeyRegistrationError("worker") from None
            # A started update must finish before another change can use its result.
            result.result()

    def take(self):
        while True:
            try:
                bindings, result = self.requests.get_nowait()
            except Empty:
                return None, None
            if result.set_running_or_notify_cancel():
                return bindings, result


class HideoutHotkey:
    """Keep the request bound to the game that was focused when the key was pressed.

    With ``ready`` (a threading.Event) the keys also wait until the guide is prepared for what the game answers.
    """

    def __init__(self, active_window, released, send, ready=None, wait=1.0):
        self.active_window = active_window
        self.released = released
        self.send = send
        self.ready = ready
        self.wait = wait
        self.pending = None

    def press(self, key):
        if target := self.active_window():
            if self.ready is not None:
                self.ready.clear()
            self.pending = target, key, monotonic() + self.wait
            return True
        return False

    def poll(self):
        if self.pending is None:
            return
        target, key, deadline = self.pending
        if monotonic() >= deadline or self.active_window() != target:
            self.pending = None
        elif self.released(key) and (self.ready is None or self.ready.is_set()):
            self.pending = None
            self.send(target)


def _parts(text):
    if text == "+":
        return [], "+"
    *prefix, name = [piece.strip() for piece in text.split("+")]
    if not name and prefix and not prefix[-1]:
        return prefix[:-1], "+"
    return prefix, name


def _key_code(name):
    upper = name.upper()
    if re.fullmatch(r"F(?:[1-9]|1[0-9]|2[0-4])", upper):
        return 0x6F + int(upper[1:])
    if re.fullmatch(r"[A-Z0-9]", upper):
        return ord(upper)
    if len(name) == 1 and name.isprintable():
        lower = name.lower()
        return SYMBOL_KEY + ord(lower if len(lower) == 1 else name)
    named = re.sub(r"[\s_-]+", "", upper)
    for prefix in ("NUMPAD", "KEYPAD", "ZIFFERNBLOCK", "ZAHLENBLOCK"):
        if named.startswith(prefix):
            named = "NUM" + named[len(prefix):]
            break
    return KEY_ALIASES.get(named)


def hotkey_binding(text):
    """(modifiers, key) of one key text in German or English, or None if it is empty or unknown."""
    try:
        return timer_bindings({ITEM_CHECK_ACTION: text}).get(ITEM_CHECK_ACTION)
    except ValueError:
        return None


def timer_bindings(values, translate=str):
    bindings = {}
    used = set()
    for action in HUD_HOTKEYS:
        text = values.get(action, "").strip()
        if not text:
            continue
        prefix, name = _parts(text)
        if any(piece.upper() not in MODIFIERS for piece in prefix):
            raise ValueError(translate("Unbekannte Kombination: {key}").format(key=text))
        flags = 0
        for piece in prefix:
            flags |= MODIFIERS[piece.upper()]
        key = _key_code(name)
        if key is None:
            raise ValueError(translate("Ungültige Taste {key}. Nutze z. B. 9, F6 oder Strg+Alt+R.").format(key=text))
        binding = flags, key
        if binding in used:
            raise ValueError(translate("{key} ist im Guide bereits belegt.").format(key=text))
        used.add(binding)
        bindings[action] = binding
    return bindings
