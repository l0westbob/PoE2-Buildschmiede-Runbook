"""AppKit integration of the HUD for macOS.

Tk draws through Aqua, so every Tk toplevel is an NSWindow. This backend reaches AppKit and Carbon through
ctypes and the Objective-C runtime, like the Linux backend reaches Xlib: nothing beyond Python is needed.

What this backend provides:
- click-through: NSWindow.ignoresMouseEvents, switched while the pointer moves on and off the guide's buttons,
- the keyboard stays with the game: Tk comes forward only for a window that asks for the keyboard,
- global hotkeys: Carbon RegisterEventHotKey, which needs no accessibility permission,
- keys for the game (/hideout, item copy): Quartz events, which need that permission,
- controller buttons as hotkeys: GameController, read while the game is in front (macOS 11.3),
- game panels and boss fights: a picture of the game window (screen recording permission), read by Vision,
- monitor and work area: NSScreen,
- menu bar icon: NSStatusItem, as the guide has no Dock icon,
- single instance: a lock file with handover to a newer build, like on Linux.

Without a colour key the HUD keeps an opaque background; the guide's transparency slider maps to the
window opacity.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
import errno
import fcntl
from functools import lru_cache
import logging
import os
from pathlib import Path
import platform
import signal
import struct
import subprocess
import tempfile
import threading
import time
import tkinter
from tkinter import TclError

from plattform import (CLIPBOARD_IMAGE_MAX_BYTES, CLIPBOARD_IMAGE_MAX_PIXELS, clipboard_image_files,
                        clipboard_image_png, game_boss_header_region, game_panel_header_height, is_poe2_window,
                        panel_bitmap)
from poe2_hotkeys import (HIDEOUT_ACTION, HIDEOUT_COMMAND, ITEM_CHECK_ACTION, ITEM_COPY_ACTION, ITEM_COPY_WAIT,
                          HideoutHotkey, HotkeyRegistrationError, KEYPAD_ENTER, PAD_KEY, PAD_KNOWN, PAD_MASK,
                          PAD_TRIGGERS, PRICE_CLOSE_ACTION, PRICE_CLOSE_KEY, PadPresses, SYMBOL_KEY, is_pad_binding,
                          pad_close_pressed)
from poe2_overlay_version import APP_NAME, BUILD, BUILD_LABEL, running_guide_build

FRAMEWORKS = "/System/Library/Frameworks/{0}.framework/{0}"
QUIT_ACTION = 3  # HUD_HOTKEYS id of "Overlay beenden"
POLL_MS = 30  # how often the pointer is compared with the guide's buttons
FOCUS_RETURN_DELAY = .15  # seconds a clicked button gets before the game has the keyboard again
KEYBOARD_WAIT = 1.0  # seconds a window that asked for the keyboard gets to appear
# kCGUtilityWindowLevel: where Tk itself keeps "-topmost" windows that have a title bar.
OVERLAY_LEVEL = 19
ACCESSORY = 1  # NSApplicationActivationPolicyAccessory
# NSWindowCollectionBehavior: CanJoinAllSpaces and FullScreenAuxiliary put a window on every space, the
# fullscreen space of another application included. MoveToActiveSpace, FullScreenPrimary and FullScreenNone
# contradict them.
ALL_SPACES = 1 << 0 | 1 << 8
OWN_SPACE = 1 << 1 | 1 << 7 | 1 << 9
TITLED = 1  # NSWindowStyleMaskTitled
SQUARE_LENGTH = -2.0  # NSSquareStatusItemLength
STATUS_ICON = 18  # points a picture in the menu bar is high
MOUSE_DOWN_MASK = 1 << 1 | 1 << 3  # NSEventMaskLeftMouseDown, NSEventMaskRightMouseDown
MOUSE_DOWN_EVENTS = (1, 3)  # kCGEventLeftMouseDown, kCGEventRightMouseDown
PNG_FILE_TYPE = 4  # NSBitmapImageFileTypePNG
FONT_SCOPE_PROCESS = 1  # kCTFontManagerScopeProcess
TEXT_INPUT_CLASSES = {"Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox"}

# Carbon modifier masks and the levels of a keyboard layout that are searched for a symbol.
COMMAND_KEY, SHIFT_KEY, OPTION_KEY, CONTROL_KEY = 0x0100, 0x0200, 0x0800, 0x1000
MODIFIERS = {1: OPTION_KEY, 2: CONTROL_KEY, 4: SHIFT_KEY, 8: COMMAND_KEY}  # Alt, Ctrl, Shift, Win in poe2_hotkeys
LAYOUT_LEVELS = (0, SHIFT_KEY, OPTION_KEY, SHIFT_KEY | OPTION_KEY)
# Keys the guide types into the game: (Carbon modifier, Quartz event flag, key code of the left modifier key).
MODIFIER_KEYS = ((SHIFT_KEY, 1 << 17, 0x38), (CONTROL_KEY, 1 << 18, 0x3B), (OPTION_KEY, 1 << 19, 0x3A),
                 (COMMAND_KEY, 1 << 20, 0x37))
MODIFIER_FLAGS = 1 << 17 | 1 << 18 | 1 << 19 | 1 << 20
RETURN_KEY = 0x24
GAME_BUNDLE = "com.ggg.pathofexile2"  # the native client's bundle identifier, in lower case
KEY_GAP = .008  # seconds between two key events of a chat command
COPY_KEY_GAP = .03  # the game reads a modifier as let go if its key follows at once
COPY_RETRY = .45  # seconds the game gets to copy before the keys are sent once more
GAME_FRONT_WAIT = .5  # seconds the game gets to come forward for an item check from a price window
GAME_FRONT_SETTLE = .05  # seconds the game gets after it came forward, before it is sent keys
# Where GCExtendedGamepad keeps the buttons of poe2_hotkeys.PAD_BUTTONS. A and B are the lower and the right one of
# the four, as on an Xbox pad; "Options" is the button left of the middle (View, Share), "Menu" the one right of it.
PAD_INPUTS = (
    (0x0001, ("dpad", "up")), (0x0002, ("dpad", "down")), (0x0004, ("dpad", "left")), (0x0008, ("dpad", "right")),
    (0x0010, ("buttonMenu",)), (0x0020, ("buttonOptions",)),
    (0x0040, ("leftThumbstickButton",)), (0x0080, ("rightThumbstickButton",)),
    (0x0100, ("leftShoulder",)), (0x0200, ("rightShoulder",)),
    (0x1000, ("buttonA",)), (0x2000, ("buttonB",)), (0x4000, ("buttonX",)), (0x8000, ("buttonY",)),
    (PAD_TRIGGERS[0], ("leftTrigger",)), (PAD_TRIGGERS[1], ("rightTrigger",)),
)
TRIGGER_HELD = .12  # how far a trigger is pulled to count, as XInput's threshold of 30 in 255
CHAT_OPENS = .03  # seconds the chat gets to open
HOTKEY_PAUSE = .5  # seconds one of the guide's hotkeys stays off after the guide typed its key
WINDOWS_ON_SCREEN = 1 | 16  # kCGWindowListOptionOnScreenOnly, kCGWindowListExcludeDesktopElements
ONE_WINDOW = 8  # kCGWindowListOptionIncludingWindow: the game without the guide lying over it
WINDOW_PICTURE = 1 | 16  # kCGWindowImageBoundsIgnoreFraming, kCGWindowImageNominalResolution
BGRX = 6 | 2 << 12  # kCGImageAlphaNoneSkipFirst, kCGBitmapByteOrder32Little
CAPTURE_RECHECK = 2.0  # seconds until the screen recording permission is looked up again
STASH_LABELS = frozenset(("stash", "truhe", "lagertruhe", "gildentruhe"))
KEY_ACTION_DISPLAY = 3  # kUCKeyActionDisplay
NO_DEAD_KEYS = 1  # kUCKeyTranslateNoDeadKeysMask

# macOS virtual key codes (Events.h) for the Win32 virtual-key codes poe2_hotkeys produces.
FUNCTION_KEYS = (0x7A, 0x78, 0x63, 0x76, 0x60, 0x61, 0x62, 0x64, 0x65, 0x6D, 0x67, 0x6F,
                 0x69, 0x6B, 0x71, 0x6A, 0x40, 0x4F, 0x50, 0x5A)  # F1-F20
KEYPAD_DIGITS = (0x52, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5B, 0x5C)
NAMED_KEYS = {
    0x08: 0x33, 0x09: 0x30, 0x0C: 0x47, 0x0D: 0x24, 0x1B: 0x35, 0x20: 0x31, 0x21: 0x74, 0x22: 0x79,
    0x23: 0x77, 0x24: 0x73, 0x25: 0x7B, 0x26: 0x7E, 0x27: 0x7C, 0x28: 0x7D, 0x2D: 0x72, 0x2E: 0x75,
    0x6A: 0x43, 0x6B: 0x45, 0x6D: 0x4E, 0x6E: 0x41, 0x6F: 0x4B, KEYPAD_ENTER: 0x4C,
}
# The keypad repeats digits and operators: a symbol is looked up on the main block only.
KEYPAD_CODES = {0x41, 0x43, 0x45, 0x47, 0x4B, 0x4C, 0x4E, 0x51, *KEYPAD_DIGITS}
# Positions on a US keyboard, used when the active layout has no Latin letter or digit.
ANSI_KEYS = {
    "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05, "z": 0x06, "x": 0x07, "c": 0x08,
    "v": 0x09, "b": 0x0B, "q": 0x0C, "w": 0x0D, "e": 0x0E, "r": 0x0F, "y": 0x10, "t": 0x11, "1": 0x12,
    "2": 0x13, "3": 0x14, "4": 0x15, "6": 0x16, "5": 0x17, "9": 0x19, "7": 0x1A, "8": 0x1C, "0": 0x1D,
    "o": 0x1F, "u": 0x20, "i": 0x22, "p": 0x23, "l": 0x25, "j": 0x26, "k": 0x28, "n": 0x2D, "m": 0x2E,
}


def carbon_modifiers(flags):
    mask = 0
    for flag, carbon_mask in MODIFIERS.items():
        if flags & flag:
            mask |= carbon_mask
    return mask


def mac_keycode(virtual_key, layout):
    """(key code, Carbon modifiers of its layout level) for a Win32 virtual-key code, or None.

    layout: {character: (key code, level modifiers)} of the active keyboard, see keyboard_layout().
    """
    if 0x70 <= virtual_key < 0x70 + len(FUNCTION_KEYS):
        return FUNCTION_KEYS[virtual_key - 0x70], 0
    if 0x60 <= virtual_key <= 0x69:
        return KEYPAD_DIGITS[virtual_key - 0x60], 0
    if virtual_key in NAMED_KEYS:
        return NAMED_KEYS[virtual_key], 0
    if 0x30 <= virtual_key <= 0x39 or 0x41 <= virtual_key <= 0x5A:
        # The key that types the letter or digit, wherever the layout puts it (Z and Y on QWERTZ).
        character = chr(virtual_key).lower()
        return (layout[character][0] if character in layout else ANSI_KEYS[character]), 0
    if virtual_key >= SYMBOL_KEY:
        return layout.get(chr(virtual_key - SYMBOL_KEY))
    return None


def pressed_key(keysym, char, keycode, layout):
    """(keysym, character, Win32 virtual-key code or None) naming the key of a Tk key event in a hotkey field.

    Option and Shift make a key type something else (Option+D a partial derivative sign, Option+ü a bullet),
    and that character may sit on another key as well. The key itself names the hotkey instead, as on
    Windows: a letter or digit key through its virtual-key code, any other typing key through the character
    it types on its own. Tk packs the key code into the top byte of its keycode.
    """
    code = keycode >> 24
    if not code and keycode >> 16 & 0x3F:
        return keysym, char, None  # Tk before 8.6.11 kept the key code in these bits instead
    if code == NAMED_KEYS[0x20]:
        return "space", " ", None  # Option makes the space bar type a no-break space
    typed = {level: character for character, (key, level) in layout.items() if key == code}
    plain, shifted = typed.get(0, ""), typed.get(SHIFT_KEY, "")
    # AZERTY types its digits with Shift; a letter counts only where the key types it unmodified.
    for character in (plain, shifted if shifted.isdigit() else ""):
        if character.isascii() and character.isalnum():
            return keysym, char, ord(character.upper())
    return (plain, plain, None) if plain else (keysym, char, None)


def mac_hotkey(flags, virtual_key, layout):
    """(key code, Carbon modifiers) of a poe2_hotkeys binding, None if this keyboard has no such key."""
    key = mac_keycode(virtual_key, layout)
    return None if key is None else (key[0], carbon_modifiers(flags) | key[1])


def chat_strokes(text, layout):
    """Key strokes (key code, Carbon modifiers, character) that open the game chat, type text and send it.

    layout: see keyboard_layout(). A character the layout reaches only with Option, or not at all, goes as a
    bare character on key code 0, which a game that reads characters still takes.
    """
    strokes = [(RETURN_KEY, 0, None)]
    for character in text:
        key = layout.get(character)
        strokes.append((*key, character) if key and not key[1] & ~SHIFT_KEY else (0, 0, character))
    return strokes + [(RETURN_KEY, 0, None)]


def key_events(strokes):
    """(key code, pressed, Quartz flags, character) events of the strokes, each modifier pressed around its key."""
    events = []
    for code, modifiers, character in strokes:
        held = [(flag, key) for mask, flag, key in MODIFIER_KEYS if modifiers & mask]
        flags = 0
        for flag, key in held:
            flags |= flag
            events.append((key, True, flags, None))
        events += [(code, True, flags, character), (code, False, flags, character)]
        for flag, key in reversed(held):
            flags &= ~flag
            events.append((key, False, flags, None))
    return events


def game_picture(bounds, monitors, title_bar):
    """(left, top, width, height) the game draws in, for its window's bounds (left, top, width, height).

    A window that fills a monitor has no title bar; any other is taken to have one.
    """
    left, top, width, height = bounds
    if (left, top, left + width, top + height) in monitors:
        return bounds
    return left, top + title_bar, width, height - title_bar


def uniform(pixels):
    """True for a picture of a single colour, as macOS returns it for a window it may not show."""
    return not any(pixels[index:index + 3] != pixels[:3] for index in range(0, len(pixels), 4092))


def panel_region(lines, width, heading_height, region, previous_stash=()):
    """(texts, stash labels) of one region of a panel picture: "heading", "footer" or "controller".

    lines: per recognized line its words (left, top, right, bottom, text) in pixels. The picture holds the top
    of the game down to heading_height and below it the bottom of the game. Same rules as the Windows reader
    (windows_panel_ocr.py), so poe2_game_panels.active_panels finds what it expects.
    """
    texts, stash = [], []
    for words in lines:
        group, previous = [], None
        for left, top, right, bottom, text in words:
            middle = (top + bottom) / 2
            if (middle >= heading_height) != (region == "footer"):
                continue
            if region == "controller" and (left < width * .29 or right > width * .71
                                           or not heading_height * .36 <= middle <= heading_height * .68):
                continue
            if region == "heading" and text.casefold() in STASH_LABELS:
                # Minimap labels can sit below the title bar. Labels in the world can pass through the title
                # bar while the player is moving.
                if top > heading_height * .535:
                    continue
                stash.append((left, top, right, bottom))
                if previous_stash and not any(
                        min(abs(left - last[0]), abs(right - last[2])) <= .5 * max(bottom - top, last[3] - last[1])
                        and abs(top - last[1]) <= .5 * max(bottom - top, last[3] - last[1])
                        for last in previous_stash):
                    continue
            if previous and left - previous[2] > 1.5 * max(bottom - top, previous[3] - previous[1]):
                texts.append(" ".join(group))
                group = []
            group.append(text)
            previous = left, top, right, bottom
        if group:
            texts.append(" ".join(group))
    return texts, stash


def panel_text(lines, width, heading_height, previous_stash=()):
    """(text, stash labels): headings, footer and controller headings of a panel picture, form feeds between."""
    headings, stash = panel_region(lines, width, heading_height, "heading", previous_stash)
    footer, controller = (panel_region(lines, width, heading_height, region)[0]
                          for region in ("footer", "controller"))
    return "\f".join("\n".join(texts) for texts in (headings, footer, controller)), stash


def boss_text(lines, width, height):
    """The centred lines in the upper part of a boss picture: where the game writes the boss's name."""
    return "\n".join(" ".join(word[-1] for word in words) for words in lines
                     if words and .38 * width <= (words[0][0] + words[-1][2]) / 2 <= .62 * width
                     and (words[0][1] + words[0][3]) / 2 <= height * .8)


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def monitor_index(monitors, *, rect=None, point=None):
    """Index of the monitor (left, top, right, bottom) that holds the point or overlaps the rectangle most."""
    if not monitors:
        return None
    if point is not None:
        x, y = point
        for index, monitor in enumerate(monitors):
            if monitor[0] <= x < monitor[2] and monitor[1] <= y < monitor[3]:
                return index
        rect = (x, y, x + 1, y + 1)
    if rect is None:
        return 0
    best = max(range(len(monitors)), key=lambda index: overlap(monitors[index], rect))
    if overlap(monitors[best], rect):
        return best
    # Off-screen: take the closest monitor.
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    return min(range(len(monitors)), key=lambda index: (
        max(monitors[index][0] - cx, 0, cx - monitors[index][2]) ** 2
        + max(monitors[index][1] - cy, 0, cy - monitors[index][3]) ** 2))


def flipped(x, y, width, height, main_height):
    """(left, top, right, bottom) in Tk's coordinates for an AppKit rectangle, whose y axis points up."""
    left, top = round(x), round(main_height - y - height)
    return left, top, left + round(width), top + round(height)


def inside(point, origin, rectangles):
    x, y = point[0] - origin[0], point[1] - origin[1]
    return any(left <= x < right and top <= y < bottom for left, top, right, bottom in rectangles)


def listening_ports(lsof_output):
    """Ports from `lsof -Fn` lines such as "n127.0.0.1:8765"."""
    ports = []
    for line in lsof_output.splitlines():
        port = line.rpartition(":")[2]
        if line.startswith("n") and port.isdigit():
            ports.append(int(port))
    return ports


# Objective-C runtime ---------------------------------------------------------------------

class NSPoint(c.Structure):
    _fields_ = [("x", c.c_double), ("y", c.c_double)]


class NSRange(c.Structure):
    _fields_ = [("location", c.c_ulong), ("length", c.c_ulong)]


class NSSize(c.Structure):
    _fields_ = [("width", c.c_double), ("height", c.c_double)]


class NSRect(c.Structure):
    _fields_ = [("x", c.c_double), ("y", c.c_double), ("width", c.c_double), ("height", c.c_double)]


class EventHotKeyID(c.Structure):
    _fields_ = [("signature", c.c_uint32), ("id", c.c_uint32)]


class EventTypeSpec(c.Structure):
    _fields_ = [("event_class", c.c_uint32), ("event_kind", c.c_uint32)]


EVENT_HANDLER = c.CFUNCTYPE(c.c_int32, c.c_void_p, c.c_void_p, c.c_void_p)
ACTION = c.CFUNCTYPE(None, c.c_void_p, c.c_void_p, c.c_void_p)  # -(void)selector:(id)sender
ACTIVATION = c.CFUNCTYPE(None, c.c_void_p, c.c_void_p, c.c_bool)  # -(void)activateIgnoringOtherApps:(BOOL)flag


def _bind(library, name, result, *args):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = args
    return function


def _four_chars(text):
    return int.from_bytes(text.encode("ascii"), "big")


@lru_cache(maxsize=None)
def _framework(name):
    return c.CDLL(FRAMEWORKS.format(name))


@lru_cache(maxsize=None)
def _runtime():
    runtime = c.CDLL("/usr/lib/libobjc.A.dylib")
    _framework("AppKit")  # registers the AppKit classes with the runtime
    _bind(runtime, "objc_getClass", c.c_void_p, c.c_char_p)
    _bind(runtime, "sel_registerName", c.c_void_p, c.c_char_p)
    return runtime


@lru_cache(maxsize=None)
def _class(name):
    return _runtime().objc_getClass(name.encode())


@lru_cache(maxsize=None)
def _selector(name):
    return _runtime().sel_registerName(name.encode())


@lru_cache(maxsize=None)
def _message(result, arguments):
    # On Intel a structure of more than two words comes back through objc_msgSend_stret.
    large = isinstance(result, type) and issubclass(result, c.Structure) and c.sizeof(result) > 16
    name = "objc_msgSend_stret" if large and platform.machine() == "x86_64" else "objc_msgSend"
    return c.CFUNCTYPE(result, c.c_void_p, c.c_void_p, *arguments)((name, _runtime()))


def send(receiver, selector, *values, result=c.c_void_p, arguments=()):
    """[receiver selector]; the C types of result and arguments must be given, as the call is variadic."""
    return _message(result, tuple(arguments))(receiver, _selector(selector), *values)


def _string(text):
    return send(_class("NSString"), "stringWithUTF8String:", text.encode(), arguments=(c.c_char_p,))


def _text(string):
    raw = send(string, "UTF8String", result=c.c_char_p) if string else None
    return raw.decode("utf-8", "replace") if raw else ""


def _application():
    return send(_class("NSApplication"), "sharedApplication")


_targets = {}  # Objective-C target object -> Python function, see _target()


@ACTION
def _target_called(receiver, selector, sender):
    try:
        _targets[receiver]()
    except Exception:
        logging.exception("Klick auf ein Bedienelement von macOS konnte nicht verarbeitet werden.")


def _target(call):
    """An Objective-C object whose "call:" runs the Python function: target and action of an AppKit control.

    AppKit calls it from inside Tk's event loop, where tkinter must not be entered: the function only notes
    what happened, and the poll acts on it.
    """
    runtime = _runtime()
    kind = runtime.objc_getClass(b"BuildschmiedeTarget")
    if not kind:
        kind = _bind(runtime, "objc_allocateClassPair", c.c_void_p, c.c_void_p, c.c_char_p, c.c_size_t)(
            _class("NSObject"), b"BuildschmiedeTarget", 0)
        _bind(runtime, "class_addMethod", c.c_bool, c.c_void_p, c.c_void_p, ACTION, c.c_char_p)(
            kind, _selector("call:"), _target_called, b"v@:@")
        _bind(runtime, "objc_registerClassPair", None, c.c_void_p)(kind)
    target = send(send(kind, "alloc"), "init")
    _targets[target] = call
    return target


@contextmanager
def _pool():
    """Release the temporary Objective-C objects of a block instead of leaving them to Tk's event loop."""
    pool = send(send(_class("NSAutoreleasePool"), "alloc"), "init")
    try:
        yield
    finally:
        send(pool, "drain", result=None)


def register_private_fonts(paths) -> None:
    text = _framework("CoreText")
    foundation = _framework("CoreFoundation")
    create_url = _bind(foundation, "CFURLCreateFromFileSystemRepresentation", c.c_void_p,
                       c.c_void_p, c.c_char_p, c.c_long, c.c_bool)
    release = _bind(foundation, "CFRelease", None, c.c_void_p)
    register = _bind(text, "CTFontManagerRegisterFontsForURL", c.c_bool, c.c_void_p, c.c_int, c.c_void_p)
    for path in paths:
        raw = os.fsencode(path.resolve())
        url = create_url(None, raw, len(raw), False)
        try:
            if not url or not register(url, FONT_SCOPE_PROCESS, None):
                logging.warning("Schrift konnte nicht geladen werden: %s", path.name)
        finally:
            if url:
                release(url)


def keyboard_layout():
    """{character: (key code, Carbon modifiers)} of the active keyboard layout, {} if it cannot be read.

    Main thread only (Text Input Sources).
    """
    carbon = _framework("Carbon")
    release = _bind(_framework("CoreFoundation"), "CFRelease", None, c.c_void_p)
    table = {}
    # An input method (e.g. Japanese) has no key layout of its own: its ASCII layout stands in.
    for name in ("TISCopyCurrentKeyboardLayoutInputSource", "TISCopyCurrentASCIICapableKeyboardLayoutInputSource"):
        source = _bind(carbon, name, c.c_void_p)()
        if not source:
            continue
        try:
            table = layout_table(source)
        finally:
            release(source)
        if table:
            break
    return table


def layout_table(source):
    """{character: (key code, Carbon modifiers)} of one keyboard input source, {} if it has no key layout.

    The lowest level wins: plain, Shift, Option, Shift+Option.
    """
    carbon = _framework("Carbon")
    data_bytes = _bind(_framework("CoreFoundation"), "CFDataGetBytePtr", c.c_void_p, c.c_void_p)
    source_property = _bind(carbon, "TISGetInputSourceProperty", c.c_void_p, c.c_void_p, c.c_void_p)
    translate = _bind(carbon, "UCKeyTranslate", c.c_int32, c.c_void_p, c.c_uint16, c.c_uint16, c.c_uint32,
                      c.c_uint32, c.c_uint32, c.POINTER(c.c_uint32), c.c_ulong, c.POINTER(c.c_ulong),
                      c.POINTER(c.c_uint16))
    keyboard = _bind(carbon, "LMGetKbdType", c.c_uint8)()
    data = source_property(source, c.c_void_p.in_dll(carbon, "kTISPropertyUnicodeKeyLayoutData"))
    layout = data_bytes(data) if data else None
    table = {}
    if not layout:
        return table
    for level in LAYOUT_LEVELS:
        for code in range(128):
            if code in KEYPAD_CODES:
                continue
            dead, length, text = c.c_uint32(), c.c_ulong(), (c.c_uint16 * 4)()
            status = translate(layout, code, KEY_ACTION_DISPLAY, level >> 8, keyboard, NO_DEAD_KEYS,
                               c.byref(dead), len(text), c.byref(length), text)
            if status == 0 and length.value == 1:
                character = chr(text[0])
                if character.isprintable() and not character.isspace():
                    table.setdefault(character, (code, level))
    return table


# Drawn buttons ---------------------------------------------------------------------------
#
# Tk on macOS paints the system's push button in place of a classic tk.Button and ignores the background
# it is given: the HUD's colours turn into grey boxes with unreadable labels, above all in dark mode.
# A label takes every colour. On macOS tk.Button therefore creates a label and adds what makes it a
# button. ttk buttons draw themselves through the "clam" theme and stay as they are.

BUTTON_ONLY = ("command", "default", "overrelief", "repeatdelay", "repeatinterval")  # unknown to a label
BUTTON_TAG = "RunbookButton"  # bind tag with the button behaviour, where a real button has its class
BUTTON_LOOK = {"relief": "raised", "highlightthickness": 1, "state": "normal"}  # a button's defaults on Windows
FOREGROUND = ("foreground", "fg")
# A held button keeps its colours unless the guide names others: the system's own would not match.
ACTIVE_COLOURS = {"activebackground": ("background", "bg"), "activeforeground": FOREGROUND}
BUTTON_EVENTS = {}  # filled below: event sequence -> handler


def _button_init(self, master=None, cnf={}, **kw):
    options = tkinter._cnfmerge((cnf, kw))
    self.button_options = dict.fromkeys(BUTTON_ONLY, "")
    self.button_follows = set(ACTIVE_COLOURS)
    self.button_focus = True  # Tab reaches an enabled button unless the guide decides on takefocus
    self.button_disabled = self.button_pressed = False
    self.button_relief = None  # relief to return to after a hover or a press
    tkinter.Widget.__init__(self, master, "label")
    self.button_foreground = tkinter.Misc.cget(self, "foreground")  # colour of the enabled button
    self.configure({**BUTTON_LOOK, **options})
    tags = self.bindtags()
    self.bindtags((tags[0], BUTTON_TAG, *tags[1:]))
    root = self._root()
    if not getattr(root, "button_events_bound", False):
        root.button_events_bound = True
        for sequence, handler in BUTTON_EVENTS.items():
            root.bind_class(BUTTON_TAG, sequence, handler)


def _button_configure(self, cnf=None, **kw):
    if isinstance(cnf, str) or (cnf is None and not kw):
        if cnf in BUTTON_ONLY:
            return cnf, cnf, cnf.capitalize(), "", self.button_options[cnf]
        return tkinter.Misc.configure(self, cnf)
    options = tkinter._cnfmerge((cnf, kw))
    recolour = bool(options.keys() & {"state", "disabledforeground", *FOREGROUND})
    for name in BUTTON_ONLY:
        if name in options:
            self.button_options[name] = options.pop(name)
    if "relief" in options:
        self.button_relief = None  # the guide's relief stands, whatever a press meant to restore
    if "takefocus" in options:
        self.button_focus = False
    if "state" in options:
        self.button_disabled = str(options["state"]) == "disabled"
        if self.button_disabled:
            # Tk on macOS blanks the image of a disabled label, so the label never learns of that state.
            options["state"] = "normal"
        if self.button_focus:
            options["takefocus"] = int(not self.button_disabled)
    for name in FOREGROUND:
        if name in options:
            self.button_foreground = options.pop(name)
    self.button_follows.difference_update(options)
    if "activebackground" in self.button_follows:
        for name in ACTIVE_COLOURS["activebackground"]:
            if name in options:
                options["activebackground"] = options[name]
    if recolour:
        faded = options["disabledforeground"] if "disabledforeground" in options \
            else tkinter.Misc.cget(self, "disabledforeground")
        options["foreground"] = faded if self.button_disabled and str(faded) else self.button_foreground
        if "activeforeground" in self.button_follows:
            options["activeforeground"] = self.button_foreground
    if options:
        tkinter.Misc.configure(self, options)


def _button_cget(self, key):
    if key in BUTTON_ONLY:
        return self.button_options[key]
    if key in FOREGROUND:
        return self.button_foreground
    if key == "state" and self.button_disabled:
        return "disabled"
    return tkinter.Misc.cget(self, key)


def _button_invoke(self):
    command = self.button_options["command"]
    if self.button_disabled or not command:
        return ""
    return command() if callable(command) else self.tk.eval(command)


def _button_show(button, *, held=False, hovered=False):
    """Draw the button as held down, as hovered or as it rests."""
    relief = "sunken" if held else button.button_options["overrelief"] if hovered else ""
    look = {"state": "active" if held else "normal"}
    if relief:
        if button.button_relief is None:
            button.button_relief = tkinter.Misc.cget(button, "relief")
        look["relief"] = relief
    elif button.button_relief is not None:
        look["relief"], button.button_relief = button.button_relief, None
    tkinter.Misc.configure(button, look)


def _button_event(handler):
    def handle(event):
        button = event.widget
        if isinstance(button, tkinter.Button) and button.winfo_exists():
            handler(button, event)
    return handle


def _button_enter(button, event):
    if not button.button_disabled:
        _button_show(button, held=button.button_pressed, hovered=True)


def _button_leave(button, event):
    _button_show(button)


def _button_press(button, event):
    if not button.button_disabled:
        button.button_pressed = True
        _button_show(button, held=True)


def _button_release(button, event):
    if not button.button_pressed:
        return
    button.button_pressed = False
    inside = 0 <= event.x < button.winfo_width() and 0 <= event.y < button.winfo_height()
    _button_show(button, hovered=inside)
    if inside:
        button.invoke()


BUTTON_EVENTS.update({
    "<Enter>": _button_event(_button_enter), "<Leave>": _button_event(_button_leave),
    "<ButtonPress-1>": _button_event(_button_press), "<ButtonRelease-1>": _button_event(_button_release),
    "<space>": _button_event(lambda button, event: button.invoke()),
})


def draw_buttons():
    """Let every tk.Button of this process draw itself in the colours the guide gives it."""
    button = tkinter.Button
    button.__init__ = _button_init
    button.configure = button.config = _button_configure
    button.cget = button.__getitem__ = _button_cget
    button.invoke = _button_invoke
    button.flash = lambda self: None


def leave_dock():
    """Run every Tk root of this process as an accessory application, without Dock icon and menu bar.

    macOS shows a window above another application's fullscreen space, such as PoE2 in fullscreen, only if
    its application was an accessory when the window was created: a later change does not reach windows that
    exist. Tk declares itself a regular application while a root starts, so the change follows tkinter.Tk().
    """
    create = tkinter.Tk.__init__
    if getattr(create, "leaves_dock", False):
        return

    def init(self, *arguments, **options):
        create(self, *arguments, **options)
        with _pool():
            send(_application(), "setActivationPolicy:", ACCESSORY, result=c.c_bool, arguments=(c.c_long,))

    init.leaves_dock = True
    tkinter.Tk.__init__ = init


_forward = {}  # what keep_behind() put in place: the backend to ask, and the calls AppKit holds on to


def keep_behind(overlay):
    """Let Tk bring the guide in front of the game only where the guide asks for the keyboard.

    Tk activates its application whenever one of its windows is mapped, with title bar or without, where
    Windows and X11 leave the keyboard alone: the game would lose it each time the guide shows itself again,
    as after a game panel closed. Tk's request now passes the backend, and every focus_force() reaches it:
    that is how the guide's shared code says that a window wants the keyboard.
    """
    installed = bool(_forward)
    _forward["overlay"] = overlay
    if installed:
        return
    runtime = _runtime()
    method = _bind(runtime, "class_getInstanceMethod", c.c_void_p, c.c_void_p, c.c_void_p)(
        _class("NSApplication"), _selector("activateIgnoringOtherApps:"))
    if not method:
        logging.warning("macOS nennt den Aufruf nicht, mit dem Tk nach vorn kommt: das HUD kann dem Spiel "
                        "beim Einblenden die Tastatur nehmen.")
        _forward.clear()
        return
    original = ACTIVATION(_bind(runtime, "method_getImplementation", c.c_void_p, c.c_void_p)(method))

    @ACTIVATION
    def asked(application, selector, others):
        # Called from inside Tk, where tkinter must not be entered.
        try:
            allowed = _forward["overlay"].may_come_forward()
        except Exception:
            allowed = True
        if allowed:
            original(application, selector, others)

    _forward.update(asked=asked, original=original)
    _bind(runtime, "method_setImplementation", c.c_void_p, c.c_void_p, c.c_void_p)(
        method, c.cast(asked, c.c_void_p))
    force = tkinter.Misc.focus_force

    def focus_force(widget):
        with _forward["overlay"].keyboard_asked(widget):
            force(widget)

    tkinter.Misc.focus_force = focus_force


class ControllerReader:
    """Buttons held on the controllers macOS knows through GameController: Xbox, PlayStation and Switch Pro pads and
    those made for Apple devices. Steam Input probably translates only inside the game's own process (unchecked).
    Reading never takes the buttons from the game. macOS hands them to a program in the background only if it asks,
    which macOS 11.3 brought: the guide reads them while the game is in front."""

    @staticmethod
    def available():
        try:
            _framework("GameController")
        except OSError:
            return False
        kind = _class("GCController")
        return bool(kind) and send(kind, "respondsToSelector:", _selector("setShouldMonitorBackgroundEvents:"),
                                   result=c.c_bool, arguments=(c.c_void_p,))

    def __init__(self):
        self.kind = _class("GCController")
        with _pool():
            send(self.kind, "setShouldMonitorBackgroundEvents:", True, result=None, arguments=(c.c_bool,))
            send(self.kind, "controllers")  # macOS starts looking for controllers; they show up a moment later

    @staticmethod
    def held(gamepad):
        """Mask of the buttons held on one GCExtendedGamepad (PAD_BUTTONS bits)."""
        mask = 0
        for bit, path in PAD_INPUTS:
            button = gamepad
            for name in path:
                button = send(button, name) if button else None
            if not button:
                continue  # a pad without this button
            if bit in PAD_TRIGGERS:
                pressed = send(button, "value", result=c.c_float) > TRIGGER_HELD
            else:
                pressed = send(button, "isPressed", result=c.c_bool)
            if pressed:
                mask |= bit
        return mask

    def buttons(self):
        """Mask of the buttons held on any controller, 0 without one."""
        held = 0
        with _pool():
            pads = send(self.kind, "controllers")
            for index in range(send(pads, "count", result=c.c_ulong)):
                gamepad = send(send(pads, "objectAtIndex:", index, arguments=(c.c_ulong,)), "extendedGamepad")
                if gamepad:
                    held |= self.held(gamepad)
        return held & PAD_KNOWN


class MacOverlay:
    color_key = False  # AppKit has no colour key for Tk windows: opaque HUD, input switched by the pointer
    controller_hotkeys = False  # set in __init__ by what this macOS offers
    game_chat_hotkey = True  # macOS asks for the accessibility permission when the first key is due
    price_close_active = False  # a price window is open: Escape in game closes it, see set_price_close
    last_game = None  # process id of the game the last item check copied from
    game_panel_detection = False  # set in __init__ by what this macOS offers
    controller_panel_detection = False
    boss_fight_detection = False

    def __init__(self):
        draw_buttons()
        leave_dock()
        self.queue = None
        self.tk = None  # Tk root, known from the first window the guide hands over
        self.poll_job = None
        self.windows = {}  # Tk window path -> input state of a window in click mode
        self._window_for = None  # Tk's lookup of the NSWindow behind a Tk window
        self.visible_windows = 0
        self.was_active = False
        self.previous_app = 0  # pid of the application that was in front before the guide
        self.focus_return = None  # (due time, visible windows before the click)
        self.asking = 0  # above zero while the guide itself brings its application forward
        self.keyboard_for = None  # (toplevel, deadline): a window whose focus_force() asked for the keyboard
        self.forward_until = 0  # until then the guide comes forward by its own wish, not by a click
        self.titled = frozenset()  # the windows with title bar that the last poll saw
        self.wheel_target = None
        self.status_item = None  # NSStatusItem: the guide's icon in the menu bar
        self.status_button = self.status_target = None
        self.status_menu = None  # opens the guide's menu at a point of the screen
        self.status_pressed = False  # set by AppKit, served by the poll
        self.popups = []  # popup menus that are open, see style_popup
        self.mouse_downs = None  # the session's count of mouse clicks at the last poll
        self.hotkeys = {}  # (key code, modifiers) -> (EventHotKeyRef, hot key id)
        self.hotkey_actions = {}  # hot key id -> action of poe2_hotkeys
        self.hotkey_bindings = {}
        self.hotkey_count = 0
        self.hotkeys_resume = None  # when the hotkeys the guide typed over are registered again
        self.typing_asked = False  # macOS was asked once to let the guide send keys
        self.item_copy_ready = threading.Event()
        self.hideout = HideoutHotkey(self._front_game, self._keys_released, self._send_hideout)
        self.item_copy = HideoutHotkey(self._item_copy_target, self._keys_released, self._copy_game_item,
                                       self.item_copy_ready, ITEM_COPY_WAIT)
        self.copy_due = None  # (game, deadline): the copy waits until the game came forward
        self.copy_check = None  # (game, clipboard count before, end of this try, second try)
        self.close_key = None  # (EventHotKeyRef, hot key id) of Escape while a price window is open, () if taken
        self.controller_hotkeys = ControllerReader.available()
        self.pads = None  # ControllerReader, made when a controller is first asked for
        self.pad_bindings = {}  # action -> (0, PAD_KEY | button mask): hotkeys on controller buttons, read by the poll
        self.pad_presses = PadPresses()
        self.pad_buttons = 0  # held controller buttons as the poll last read them
        quartz = _framework("CoreGraphics")
        self.boss_fight_detection = all(hasattr(quartz, name) for name in (
            "CGWindowListCreateImage", "CGWindowListCopyWindowInfo", "CGPreflightScreenCaptureAccess"))
        try:
            _framework("Vision")
            self.text_reader = bool(_runtime().objc_getClass(b"VNRecognizeTextRequest"))
        except OSError:
            self.text_reader = False
        # Without a reader a boss fight still shows by its life bar.
        self.game_panel_detection = self.controller_panel_detection = self.boss_fight_detection and self.text_reader
        self.capture_allowed = False
        self.capture_checked = None  # when the screen recording permission was last looked up
        self.capture_asked = False  # macOS was asked once to let the guide see the game
        self.frame = None  # (view, CGImage) of the game window, kept for the captures of one pass
        self.title_bar = None  # points a window's title bar is high
        self.stash_labels = ()  # where the last panel picture showed a stash label
        self.reader_lock = threading.Lock()
        self.reading = None  # the Vision request under way
        self.reader_stopped = False
        self._hotkey_handler = None
        self._handler_reference = c.c_void_p()
        self.lock = None
        folder = Path(tempfile.gettempdir())  # per user on macOS
        self.lock_path = folder / f"poe2-companion-{os.getuid()}.lock"
        self.show_path = folder / f"poe2-companion-{os.getuid()}.show"
        keep_behind(self)

    # Single instance ------------------------------------------------------------------

    def claim(self):
        deadline = time.monotonic() + 4
        requested = set()
        while True:
            handle = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                    os.close(handle)
                    raise
                pid = self._lock_owner(handle)
                os.close(handle)
                build = self._peer_build(pid)
                if build is not None and build >= BUILD:
                    self.show_path.touch()
                    return False
                if pid and build is not None and pid not in requested:
                    os.kill(pid, signal.SIGTERM)
                    logging.info("Vorherige Runbook-Instanz zum Schließen aufgefordert.")
                    requested.add(pid)
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Eine andere Runbook-Instanz läuft noch. Beende ihn mit F10 und starte {BUILD_LABEL} erneut.")
                time.sleep(.08)
                continue
            os.ftruncate(handle, 0)
            os.write(handle, str(os.getpid()).encode())
            self.lock = handle
            self.show_path.unlink(missing_ok=True)
            signal.signal(signal.SIGTERM, self._terminate)
            return True

    @staticmethod
    def _lock_owner(handle):
        try:
            return int(os.pread(handle, 16, 0).decode().strip() or 0)
        except (OSError, ValueError):
            return 0

    @staticmethod
    def _peer_build(pid):
        if not pid:
            return None
        try:
            # macOS has no /proc: lsof lists the loopback ports the other guide listens on.
            found = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-iTCP@127.0.0.1",
                                    "-sTCP:LISTEN", "-Fn"], capture_output=True, text=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            return None
        builds = [build for port in listening_ports(found.stdout)
                  if (build := running_guide_build(port)) is not None]
        return max(builds, default=None)

    def _terminate(self, signum, frame):
        # A newer guide asks this one to close: take the regular F10 path in the Tk loop.
        if self.queue is not None:
            self.queue.put(QUIT_ACTION)
        else:
            raise SystemExit(0)

    def recovery_requested(self):
        try:
            self.show_path.unlink()
            return True
        except OSError:
            return False

    def requested_commands(self):
        """Only Windows hands commands from the taskbar's jump list to the running Runbook."""
        return ()

    def set_jump_list(self, tasks, *, icon=None):
        """The Dock menu of a Python process is not the guide's to fill."""

    def show_tray_icon(self, root, image, activate, menu, *, icon=None):
        """The guide's icon in the menu bar: a click opens menu(x, y) below it, a second click closes that menu.

        The guide has no Dock icon (see leave_dock), so this icon is where the mouse finds it. A click in the
        menu bar opens a menu on macOS: activate() is that menu's first entry instead of the left click.
        Cmd+Q in one of the guide's windows closes it like F10.
        """
        root.createcommand("::tk::mac::Quit", lambda: self.queue.put(QUIT_ACTION) if self.queue is not None else None)
        if self.status_item is not None:
            return
        self._adopt(root)
        with _pool():
            item = send(send(_class("NSStatusBar"), "systemStatusBar"), "statusItemWithLength:", SQUARE_LENGTH,
                        arguments=(c.c_double,))
            button = send(item, "button") if item else None
            source = icon or (image.cget("file") if image is not None else "")
            picture = send(send(_class("NSImage"), "alloc"), "initWithContentsOfFile:", _string(str(source)),
                           arguments=(c.c_void_p,))
            if not button or not picture:
                if item:
                    send(send(_class("NSStatusBar"), "systemStatusBar"), "removeStatusItem:", item, result=None,
                         arguments=(c.c_void_p,))
                raise OSError("no menu bar icon")
            send(picture, "setSize:", NSSize(STATUS_ICON, STATUS_ICON), result=None, arguments=(NSSize,))
            send(button, "setImage:", picture, result=None, arguments=(c.c_void_p,))
            send(picture, "release", result=None)
            send(button, "setToolTip:", _string(APP_NAME), result=None, arguments=(c.c_void_p,))
            self.status_target = _target(self._status_pressed)
            send(button, "setTarget:", self.status_target, result=None, arguments=(c.c_void_p,))
            send(button, "setAction:", _selector("call:"), result=None, arguments=(c.c_void_p,))
            send(button, "sendActionOn:", MOUSE_DOWN_MASK, result=c.c_long, arguments=(c.c_ulong,))
            # The status bar does not keep the item alive.
            self.status_item, self.status_button, self.status_menu = send(item, "retain"), button, menu

    def _status_pressed(self):
        self.status_pressed = True

    def _status_frame(self):
        """(left, top, right, bottom) of the menu bar icon in Tk's coordinates, None without icon or screen."""
        if not self.status_button:
            return None
        window, height = send(self.status_button, "window"), self._main_height()
        if not window or height is None:
            return None
        frame = send(window, "frame", result=NSRect)
        return flipped(frame.x, frame.y, frame.width, frame.height, height)

    def _mouse_downs(self):
        count = _bind(_framework("CoreGraphics"), "CGEventSourceCounterForEventType", c.c_uint32, c.c_int32,
                      c.c_uint32)
        return tuple(count(0, kind) for kind in MOUSE_DOWN_EVENTS)  # kCGEventSourceStateCombinedSessionState

    def _reaches_guide(self, pointer):
        """True if a click at the pointer goes to one of the guide's windows, which Tk then hears of itself."""
        try:
            target = self.tk.winfo_containing(*pointer)
        except KeyError:  # a widget tkinter did not create, such as a combobox list
            return True
        if target is None:
            return False
        state = self.windows.get(str(target.winfo_toplevel()))
        return not (state and state["applied"] and state["applied"][1])  # play mode lets the click through

    def _dismiss_popups(self):
        """Tell the open popup menus of a click beside them; True if there was a menu to tell."""
        popups, self.popups = [popup for popup in self.popups if popup.winfo_exists()], []
        for popup in popups:
            # The menu closes itself as for a click it sees, so the guide's own state follows.
            beside = {"rootx": popup.winfo_rootx() - 1, "rooty": popup.winfo_rooty() - 1}
            popup.event_generate("<ButtonPress-1>", **beside)
            if popup.winfo_exists():
                popup.event_generate("<ButtonRelease-1>", **beside)
                self.popups.append(popup)
        return bool(popups)

    def _serve_menus(self, pointer, icon):
        """Open the menu bar icon's menu, and close a popup menu that is clicked beside.

        A popup menu has no title bar and its application may not be in front: of a click into the game, the
        desktop or the menu bar it hears nothing, and would stay open. icon: see _status_frame.
        """
        pressed, self.status_pressed = self.status_pressed, False
        downs = self._mouse_downs()
        clicked, self.mouse_downs = self.mouse_downs is not None and downs != self.mouse_downs, downs
        self.popups = [popup for popup in self.popups if popup.winfo_exists()]
        if pressed and icon is not None:
            if not self._dismiss_popups():
                self.status_menu(icon[0], icon[3])
        elif clicked and self.popups and pointer is not None and not pressed:
            # A click on the icon reports itself as pressed, here or in the next pass.
            on_icon = icon is not None and icon[0] <= pointer[0] < icon[2] and icon[1] <= pointer[1] < icon[3]
            if not on_icon and not self._reaches_guide(pointer):
                self._dismiss_popups()

    # Windows and monitors ---------------------------------------------------------------

    def hwnd(self, window):
        # The Tk toplevel itself serves as handle: geometry stays in Tk's hands.
        self._adopt(window)
        return window

    def _adopt(self, window):
        if self.tk is None:
            self.tk = window._root()
            self.poll_job = self.tk.after(POLL_MS, self._poll)

    def _nswindow(self, window):
        if self._window_for is None:
            process = c.CDLL(None)  # Tk is loaded with tkinter: its public lookup is found by name
            for name in ("Tk_MacOSXGetNSWindowForDrawable", "TkMacOSXGetNSWindowForDrawable"):
                if hasattr(process, name):
                    self._window_for = _bind(process, name, c.c_void_p, c.c_void_p)
                    break
            else:
                logging.warning("Tk nennt sein Fenster nicht: Spielmodus ohne Klickdurchlässigkeit.")
                self._window_for = lambda drawable: None
        return self._window_for(window.winfo_id())

    def dpi_for_window(self, hwnd):
        # Tk 8.6 counts 72 pixels to the inch on macOS, Tk 9 counts 96: the HUD is laid out for 96.
        try:
            return round(96 * float(os.environ.get("POE2_SCALE") or 1))
        except ValueError:
            return 96

    def pointer(self):
        with _pool():
            height = self._main_height()
            if height is None:
                return None
            point = send(_class("NSEvent"), "mouseLocation", result=NSPoint)
            return round(point.x), round(height - point.y)

    def mouse_button_held(self):
        return bool(send(_class("NSEvent"), "pressedMouseButtons", result=c.c_ulong) & 3)  # left or right

    @staticmethod
    def _screen_list():
        screens = send(_class("NSScreen"), "screens")
        count = send(screens, "count", result=c.c_ulong) if screens else 0
        return [send(screens, "objectAtIndex:", index, arguments=(c.c_ulong,)) for index in range(count)]

    def _main_height(self):
        screens = self._screen_list()  # the first screen has the menu bar and the origin of both systems
        return send(screens[0], "frame", result=NSRect).height if screens else None

    def _monitors(self):
        """[(monitor, work area)] in Tk's coordinates; the work area leaves out the menu bar and the Dock."""
        with _pool():
            screens = self._screen_list()
            if not screens:
                return []
            height = send(screens[0], "frame", result=NSRect).height
            monitors = []
            for screen in screens:
                frame, visible = send(screen, "frame", result=NSRect), send(screen, "visibleFrame", result=NSRect)
                monitors.append((flipped(frame.x, frame.y, frame.width, frame.height, height),
                                 flipped(visible.x, visible.y, visible.width, visible.height, height)))
            return monitors

    def work_area(self, *, rect=None, point=None, full_monitor=False):
        monitors = self._monitors()
        index = monitor_index([monitor for monitor, _ in monitors], rect=rect, point=point)
        return None if index is None else monitors[index][0 if full_monitor else 1]

    def display_bounds(self, window):
        x, y = window.winfo_rootx(), window.winfo_rooty()
        rect = (x, y, x + max(1, window.winfo_width()), y + max(1, window.winfo_height()))
        return self.work_area(rect=rect, full_monitor=True)

    def window_pixels(self, window):
        """The HUD's OBS browser source reads window pixels only on Windows so far."""
        return None

    def positioned_at(self, hwnd):
        hwnd.update_idletasks()
        return hwnd.winfo_rootx(), hwnd.winfo_rooty(), hwnd.winfo_width(), hwnd.winfo_height()

    def place(self, hwnd, x, y, width, height):
        hwnd.geometry(f"{width}x{height}+{x}+{y}")

    def move_child(self, widget, x, y):
        """Tk moves the child itself."""

    def style_dialog(self, window, *, palette=None):
        """Window decorations belong to macOS."""

    def style_popup(self, window, *, border=None):
        """Aqua keeps a popup menu's corners square. The poll closes the menu on a click beside it."""
        self._adopt(window)
        self.popups.append(window)

    def repaint_changed_only(self, window):
        """AppKit keeps a window's content while it is resized; nothing to change."""

    def stack_below(self, window, target, rect):
        self.place(window, *rect)
        window.lower(target)

    # Clipboard ----------------------------------------------------------------------------

    def clipboard_sequence(self):
        return send(send(_class("NSPasteboard"), "generalPasteboard"), "changeCount", result=c.c_long)

    def clipboard_images(self, window):
        with _pool():
            board = send(_class("NSPasteboard"), "generalPasteboard")
            for kind in ("public.png", "public.jpeg", "public.tiff"):
                if data := send(board, "dataForType:", _string(kind), arguments=(c.c_void_p,)):
                    return (clipboard_image_png(self._data_bytes(data if kind == "public.png" else self._png(data))),)
            # A file copied in the Finder.
            if link := send(board, "stringForType:", _string("public.file-url"), arguments=(c.c_void_p,)):
                url = send(_class("NSURL"), "URLWithString:", link, arguments=(c.c_void_p,))
                if path := _text(send(url, "path") if url else None):
                    return clipboard_image_files([path])
        return ()

    @staticmethod
    def _data_bytes(data):
        size = send(data, "length", result=c.c_ulong)
        if size > CLIPBOARD_IMAGE_MAX_BYTES:
            raise ValueError("Clipboard image is too large")
        return c.string_at(send(data, "bytes"), size)

    @staticmethod
    def _png(data):
        """PNG data for a JPEG or TIFF from the pasteboard, decoded by AppKit."""
        picture = send(_class("NSBitmapImageRep"), "imageRepWithData:", data, arguments=(c.c_void_p,))
        if not picture:
            raise OSError("Could not read the binary clipboard image")
        if (send(picture, "pixelsWide", result=c.c_long) * send(picture, "pixelsHigh", result=c.c_long)
                > CLIPBOARD_IMAGE_MAX_PIXELS):
            raise ValueError("Invalid clipboard image dimensions")
        png = send(picture, "representationUsingType:properties:", PNG_FILE_TYPE,
                   send(_class("NSDictionary"), "dictionary"), arguments=(c.c_ulong, c.c_void_p))
        if not png:
            raise OSError("Could not read the binary clipboard image")
        return png

    # Game ---------------------------------------------------------------------------------

    # Game panels and boss fights ---------------------------------------------------------------
    #
    # The guide looks at the top and bottom edge of the game window and reads the text there. macOS shows a
    # program other windows only with the screen recording permission (Privacy & Security), which belongs to
    # the program that started the guide, usually Terminal.

    def game_panel_view(self):
        """(window number, left, top, width, height) of the game's picture while PoE2 is in front, else None."""
        self._drop_frame()
        game = self._front_game()
        if game is None:
            return None
        with _pool():
            found = self._game_window(game)
            if found is None:
                return None
            if self.title_bar is None:
                frame = send(_class("NSWindow"), "frameRectForContentRect:styleMask:", NSRect(0, 0, 100, 100),
                             TITLED, result=NSRect, arguments=(NSRect, c.c_ulong))
                self.title_bar = round(frame.height - 100)
        window, *bounds = found
        left, top, width, height = game_picture(tuple(bounds), [monitor for monitor, _ in self._monitors()],
                                                self.title_bar)
        if not (640 <= width <= 7680 and height >= 360):
            return None
        return window, left, top, width, height

    @staticmethod
    def _game_window(game):
        """(window number, left, top, width, height) of the largest window of the process, None without one."""
        quartz = _framework("CoreGraphics")
        windows = _bind(quartz, "CGWindowListCopyWindowInfo", c.c_void_p, c.c_uint32, c.c_uint32)(
            WINDOWS_ON_SCREEN, 0)
        if not windows:
            return None
        rectangle = _bind(quartz, "CGRectMakeWithDictionaryRepresentation", c.c_bool, c.c_void_p, c.POINTER(NSRect))
        owner, layer, area, ident = (_string(key) for key in (
            "kCGWindowOwnerPID", "kCGWindowLayer", "kCGWindowBounds", "kCGWindowNumber"))

        def value(entry, key, *, number=True):
            item = send(entry, "objectForKey:", key, arguments=(c.c_void_p,))
            return send(item, "longValue", result=c.c_long) if item and number else item

        found = None
        try:
            for index in range(send(windows, "count", result=c.c_ulong)):
                entry = send(windows, "objectAtIndex:", index, arguments=(c.c_ulong,))
                bounds = NSRect()
                # Layer 0 holds the ordinary windows of an application.
                if (value(entry, owner) != game or value(entry, layer) != 0
                        or not rectangle(value(entry, area, number=False), c.byref(bounds))):
                    continue
                if found is None or bounds.width * bounds.height > found[3] * found[4]:
                    found = (value(entry, ident), round(bounds.x), round(bounds.y), round(bounds.width),
                             round(bounds.height))
        finally:
            _bind(_framework("CoreFoundation"), "CFRelease", None, c.c_void_p)(windows)
        return found

    def _capture_allowed(self):
        """True if macOS lets the guide see other windows; the first refusal makes macOS show its request."""
        now = time.monotonic()
        if not self.capture_allowed and (self.capture_checked is None
                                         or now - self.capture_checked >= CAPTURE_RECHECK):
            quartz = _framework("CoreGraphics")
            self.capture_checked = now
            self.capture_allowed = _bind(quartz, "CGPreflightScreenCaptureAccess", c.c_bool)()
            if not self.capture_allowed and not self.capture_asked:
                self.capture_asked = True
                _bind(quartz, "CGRequestScreenCaptureAccess", c.c_bool)()
                logging.warning("macOS lässt das Runbook das Spielfenster noch nicht sehen. Freigabe unter "
                                "Systemeinstellungen → Datenschutz & Sicherheit → Bildschirmaufnahme, danach "
                                "das Runbook neu starten.")
        return self.capture_allowed

    def _frame(self, view):
        """CGImage of the game window, one for all captures of a pass; None if macOS gives no picture."""
        if self.frame is not None and self.frame[0] == view:
            return self.frame[1]
        self._drop_frame()
        if not self._capture_allowed():
            return None
        window, left, top, width, height = view
        image = _bind(_framework("CoreGraphics"), "CGWindowListCreateImage", c.c_void_p, NSRect, c.c_uint32,
                      c.c_uint32, c.c_uint32)(NSRect(left, top, width, height), ONE_WINDOW, window, WINDOW_PICTURE)
        if image:
            self.frame = view, image
        return image or None

    def _drop_frame(self):
        if self.frame is not None:
            _bind(_framework("CoreFoundation"), "CFRelease", None, c.c_void_p)(self.frame[1])
            self.frame = None

    @staticmethod
    def _picture_size(image):
        quartz = _framework("CoreGraphics")
        return (_bind(quartz, "CGImageGetWidth", c.c_size_t, c.c_void_p)(image),
                _bind(quartz, "CGImageGetHeight", c.c_size_t, c.c_void_p)(image))

    @staticmethod
    def _pixels(image, left, top, width, height):
        """Top-down BGRA pixels of a part of the picture, None if it cannot be drawn."""
        quartz = _framework("CoreGraphics")
        release = _bind(_framework("CoreFoundation"), "CFRelease", None, c.c_void_p)
        part = _bind(quartz, "CGImageCreateWithImageInRect", c.c_void_p, c.c_void_p, NSRect)(
            image, NSRect(left, top, width, height))
        if not part:
            return None
        # Device RGB hands back the colours as the game set them, without the display's profile.
        space = _bind(quartz, "CGColorSpaceCreateDeviceRGB", c.c_void_p)()
        buffer = (c.c_ubyte * (width * height * 4))()
        context = _bind(quartz, "CGBitmapContextCreate", c.c_void_p, c.c_void_p, c.c_size_t, c.c_size_t, c.c_size_t,
                        c.c_size_t, c.c_void_p, c.c_uint32)(buffer, width, height, 8, width * 4, space, BGRX)
        try:
            if not context:
                return None
            _bind(quartz, "CGContextDrawImage", None, c.c_void_p, NSRect, c.c_void_p)(
                context, NSRect(0, 0, width, height), part)
            return bytes(buffer)
        finally:
            for reference in (context, space, part):
                if reference:
                    release(reference)

    def capture_game_panel_headers(self, view):
        """(bitmap, height of its upper part): the top of the game and below it the game's bottom edge."""
        image = self._frame(view)
        if not image:
            return None
        width, height = self._picture_size(image)
        heading = game_panel_header_height(height, include_secondary_line=True)
        footer = round(height * .075)
        if width < 640 or heading + footer >= height:
            return None
        upper = self._pixels(image, 0, 0, width, heading)
        lower = self._pixels(image, 0, height - footer, width, footer)
        if not upper or not lower or uniform(upper):
            return None
        return panel_bitmap(width, heading + footer, upper + lower), heading

    def capture_game_boss_header(self, view):
        image = self._frame(view)
        if not image:
            return None
        left, top, width, height = game_boss_header_region(*self._picture_size(image))
        pixels = self._pixels(image, left, top, width, height)
        return (width, height, pixels) if pixels and not uniform(pixels) else None

    def read_game_panel_headers(self, image):
        bitmap, heading = image
        lines, width, _ = self._read_text(bitmap)
        text, self.stash_labels = panel_text(lines, width, heading, self.stash_labels)
        return text

    def read_game_boss_header(self, bitmap):
        return boss_text(*self._read_text(bitmap)) if self.text_reader else ""

    def _read_text(self, bitmap):
        """(lines, width, height): per line of text in the bitmap its words (left, top, right, bottom, text).

        Runs in the panel reader's thread. OSError if Vision cannot read the picture.
        """
        width, height = struct.unpack_from("<ii", bitmap, 18)
        height = abs(height)
        lines = []
        with _pool():
            data = send(_class("NSData"), "dataWithBytes:length:", bitmap, len(bitmap),
                        arguments=(c.c_char_p, c.c_ulong))
            handler = send(send(_class("VNImageRequestHandler"), "alloc"), "initWithData:options:", data,
                           send(_class("NSDictionary"), "dictionary"), arguments=(c.c_void_p, c.c_void_p))
            request = send(send(_class("VNRecognizeTextRequest"), "alloc"), "init")
            try:
                languages = send(_class("NSArray"), "arrayWithObjects:count:",
                                 (c.c_void_p * 2)(_string("de-DE"), _string("en-US")), 2,
                                 arguments=(c.c_void_p, c.c_ulong))
                send(request, "setRecognitionLanguages:", languages, result=None, arguments=(c.c_void_p,))
                # Names of bosses and panels are no dictionary words.
                send(request, "setUsesLanguageCorrection:", False, result=None, arguments=(c.c_bool,))
                with self.reader_lock:
                    if self.reader_stopped:
                        return lines, width, height
                    self.reading = request
                done = handler and send(handler, "performRequests:error:",
                                        send(_class("NSArray"), "arrayWithObject:", request, arguments=(c.c_void_p,)),
                                        None, result=c.c_bool, arguments=(c.c_void_p, c.c_void_p))
                with self.reader_lock:
                    self.reading = None
                    if self.reader_stopped:
                        return lines, width, height
                if not done:
                    raise OSError("Vision could not read the game picture")
                found = send(request, "results")
                for index in range(send(found, "count", result=c.c_ulong) if found else 0):
                    best = send(send(send(found, "objectAtIndex:", index, arguments=(c.c_ulong,)), "topCandidates:", 1,
                                     arguments=(c.c_ulong,)), "firstObject")
                    text = _text(send(best, "string")) if best else ""
                    words, offset = [], 0
                    for word in text.split():
                        start = text.index(word, offset)
                        offset = start + len(word)
                        # NSRange counts in UTF-16 units.
                        span = NSRange(len(text[:start].encode("utf-16-le")) // 2, len(word.encode("utf-16-le")) // 2)
                        place = send(best, "boundingBoxForRange:error:", span, None, arguments=(NSRange, c.c_void_p))
                        if place:
                            # Vision measures from the lower left corner, in parts of the picture.
                            box = send(place, "boundingBox", result=NSRect)
                            words.append((box.x * width, (1 - box.y - box.height) * height,
                                          (box.x + box.width) * width, (1 - box.y) * height, word))
                    if words:
                        lines.append(words)
            finally:
                with self.reader_lock:
                    self.reading = None
                    send(request, "release", result=None)
                if handler:
                    send(handler, "release", result=None)
        return lines, width, height

    def stop_game_panel_reader(self):
        """End the reading under way, so the guide closes without waiting for it."""
        with self.reader_lock:
            self.reader_stopped = True
            if self.reading:
                send(self.reading, "cancel", result=None)

    def allow_item_copy(self):
        self.item_copy_ready.set()

    def set_price_close(self, active):
        self.price_close_active = bool(active)

    def return_to_game(self):
        """The price window of an item from the game closed while it held the keyboard: the game takes it back.
        Only while the guide has the keyboard, never away from another program."""
        if self.last_game and self._own_front():
            self._activate(self.last_game)

    def item_copy_busy(self):
        return self.item_copy.pending is not None or self.copy_due is not None or self.copy_check is not None

    # Input --------------------------------------------------------------------------------
    #
    # AppKit knows no input region: a window takes the mouse as a whole or not at all. In play mode the
    # guide therefore ignores the mouse until the pointer reaches one of its buttons.
    #
    # Tk 9.0 maps a window without title bar (overrideredirect) at the normal window level and with its
    # "-topmost" switched off, and keeps the keyboard out of it. The poll puts both back after each map.

    def _state(self, window):
        self._adopt(window)
        return self.windows.setdefault(str(window), {"window": window, "region": None, "keyboard": False,
                                                     "applied": None})

    def set_input_region(self, window, rectangles):
        """Mouse input only inside the rectangles (window coordinates); None: whole window."""
        state = self._state(window)
        state["region"] = None if rectangles is None else tuple(rectangles)
        self._sync_input(state, self.pointer(), False)

    def set_click_mode(self, window, enabled, *, no_activate=False, alpha=255, owner=None, capture=False):
        self._state(window)["keyboard"] = not no_activate
        self.set_opacity(window, alpha)
        # Play mode starts without input; the guide's InputRegion then adds its buttons.
        self.set_input_region(window, () if enabled else None)

    def set_desktop_mode(self, window):
        window.attributes("-alpha", 1)
        self.set_input_region(window, None)

    def set_opacity(self, window, alpha):
        window.attributes("-alpha", alpha / 255)

    def set_wheel_target(self, owner, rect, exclude=None, *, hover_window=None):
        # Wheel forwarding in play mode is not available on macOS yet; F9 enables scrolling.
        self.wheel_target = (owner, rect, exclude) if rect is not None else None

    def _sync_input(self, state, pointer, held):
        """Apply a window's input state; True while the pointer is on one of its play mode buttons."""
        window, region = state["window"], state["region"]
        if not window.winfo_viewable() or not (native := self._nswindow(window)):
            return False
        if state["keyboard"]:
            self._let_type(window, native)
        on_button = bool(region) and pointer is not None and inside(
            pointer, (window.winfo_rootx(), window.winfo_rooty()), region)
        ignore = region is not None and not on_button
        previous = state["applied"]
        if held and previous is not None and previous[0] == native:
            ignore = previous[1]  # a drag stays with the window it began in
        if previous != (native, ignore):
            send(native, "setIgnoresMouseEvents:", ignore, result=None, arguments=(c.c_bool,))
            state["applied"] = native, ignore
        return on_button

    @staticmethod
    def _let_type(window, native):
        """Let a window without title bar take the keyboard, which Tk keeps out of it."""
        if (not send(native, "styleMask", result=c.c_ulong) & TITLED
                and not send(native, "canBecomeKeyWindow", result=c.c_bool)):
            # Without "noActivates" the search field and the notes can be typed into.
            window.tk.call("::tk::unsupported::MacWindowStyle", "style", window._w, "simple")
            send(native, "setHasShadow:", False, result=None, arguments=(c.c_bool,))

    def _float_windows(self):
        """Keep the guide's windows without title bar above other applications, like "-topmost" asks.

        Every window that floats, a dialog with title bar included, also follows onto the game's fullscreen space.
        Returns how many of the guide's windows show, and those of them with title bar.
        """
        windows = send(_application(), "windows")
        kind = _class("TKWindow")
        visible, titled = 0, set()
        for index in range(send(windows, "count", result=c.c_ulong)):
            native = send(windows, "objectAtIndex:", index, arguments=(c.c_ulong,))
            if (not send(native, "isKindOfClass:", kind, result=c.c_bool, arguments=(c.c_void_p,))
                    or not send(native, "isVisible", result=c.c_bool)):
                continue
            visible += 1
            level = send(native, "level", result=c.c_long)
            if send(native, "styleMask", result=c.c_ulong) & TITLED:
                titled.add(native)
            elif level < OVERLAY_LEVEL:
                send(native, "setLevel:", level := OVERLAY_LEVEL, result=None, arguments=(c.c_long,))
            behaviour = send(native, "collectionBehavior", result=c.c_ulong)
            if level >= OVERLAY_LEVEL and behaviour != (everywhere := behaviour & ~OWN_SPACE | ALL_SPACES):
                send(native, "setCollectionBehavior:", everywhere, result=None, arguments=(c.c_ulong,))
        return visible, frozenset(titled)

    def _poll(self):
        self.poll_job = None
        try:
            with _pool():
                visible, titled = self._float_windows()
                pointer, held = self.pointer(), self.mouse_button_held()
                on_button = False
                for path, state in list(self.windows.items()):
                    if not state["window"].winfo_exists():
                        del self.windows[path]
                    elif self._sync_input(state, pointer, held):
                        on_button = True
                self._return_focus(pointer, held, on_button, visible)
                self._come_forward(titled)
                self.visible_windows = visible
                icon = self._status_frame()
                self._serve_game_keys()
                self._drop_frame()
            # Outside the pool: the guide builds and closes windows here.
            self._serve_menus(pointer, icon)
        except TclError:
            pass  # a window closed between two calls: the next pass sees it gone
        except Exception:
            logging.exception("Fensterzustand unter macOS konnte nicht abgeglichen werden.")
        try:
            self.poll_job = self.tk.after(POLL_MS, self._poll)
        except TclError:
            pass  # the guide is closing

    def _return_focus(self, pointer, held, on_button, visible):
        """Hand the keyboard back to the game after a click on one of the guide's buttons in play mode.

        A window without title bar still activates its application when it is clicked: the game would stay
        without keyboard until the player clicks into it. Text fields, and buttons that open a window, keep
        the guide in front.
        """
        application = _application()
        active = send(application, "isActive", result=c.c_bool)
        if not active:
            front = send(send(_class("NSWorkspace"), "sharedWorkspace"), "frontmostApplication")
            pid = send(front, "processIdentifier", result=c.c_int) if front else 0
            if pid and pid != os.getpid():
                self.previous_app = pid
            self.focus_return = None
        elif (not self.was_active and on_button and self.previous_app
              and time.monotonic() > self.forward_until):
            try:
                target = self.tk.winfo_containing(*pointer)
            except KeyError:  # a widget tkinter did not create, such as a combobox list
                target = None
            if target is None or target.winfo_class() not in TEXT_INPUT_CLASSES:
                self.focus_return = time.monotonic() + FOCUS_RETURN_DELAY, self.visible_windows
        self.was_active = active
        if self.focus_return is None or held or time.monotonic() < self.focus_return[0]:
            return
        windows_before, self.focus_return = self.focus_return[1], None
        key = send(application, "keyWindow")
        own = {state["applied"][0] for state in self.windows.values() if state["applied"]}
        if visible > windows_before or (key and key not in own):
            return  # the button opened a window that takes over
        self._activate(self.previous_app)

    # Tk would bring the guide forward for every window it maps, see keep_behind(). The guide comes forward
    # by a click on one of its windows, which AppKit sees to, and for the two kinds of window below.

    def may_come_forward(self):
        """Tk asks to activate the guide. Refused once the guide was behind another application, as behind
        the game, unless the guide itself asks."""
        return self.asking > 0 or not self.previous_app

    @contextmanager
    def keyboard_asked(self, widget):
        """Around focus_force(): the widget's window wants the keyboard, and the guide may come forward for it."""
        self.asking += 1
        try:
            yield
        finally:
            self.asking -= 1
        deadline = time.monotonic() + KEYBOARD_WAIT
        self.keyboard_for, self.forward_until = (widget.winfo_toplevel(), deadline), deadline
        self.focus_return = None  # a clicked button that asks for the keyboard keeps it

    def _come_forward(self, titled):
        """Bring the guide forward for a window that needs it.

        A window that asked for the keyboard: Tk ignores focus_force() in a window without title bar. And a
        dialog with title bar that just appeared: it does not float, and would lie hidden behind the game.
        The windows the guide handed over for click mode never count as such a dialog.
        """
        if not _forward:
            return  # keep_behind() found nothing to hold on to: Tk still comes forward by itself
        own = {state["applied"][0] for state in self.windows.values() if state["applied"]}
        appeared, self.titled = titled - self.titled - own, titled
        native = None
        if self.keyboard_for:
            window, deadline = self.keyboard_for
            if not window.winfo_exists() or time.monotonic() > deadline:
                self.keyboard_for = None
            elif window.winfo_viewable() and (native := self._nswindow(window)):
                self.keyboard_for = None
                self._let_type(window, native)
        if not appeared and not native:
            return
        application = _application()
        if not send(application, "isActive", result=c.c_bool):
            self.forward_until = time.monotonic() + KEYBOARD_WAIT
            self.asking += 1
            try:
                send(application, "activateIgnoringOtherApps:", True, result=None, arguments=(c.c_bool,))
            finally:
                self.asking -= 1
        if native and send(application, "keyWindow") != native:
            send(native, "makeKeyAndOrderFront:", None, result=None, arguments=(c.c_void_p,))

    @staticmethod
    def _own_front():
        """True while the guide is the application in front."""
        with _pool():
            return send(_application(), "isActive", result=c.c_bool)

    @staticmethod
    def _running(pid):
        """True while an application with this process id runs."""
        with _pool():
            target = send(_class("NSRunningApplication"), "runningApplicationWithProcessIdentifier:", pid,
                          arguments=(c.c_int,))
            return bool(target) and not send(target, "isTerminated", result=c.c_bool)

    def _activate(self, pid):
        """Hand the keyboard from the guide to the application with this process id; False if it is gone."""
        if not self._running(pid):
            return False
        with _pool():
            target = send(_class("NSRunningApplication"), "runningApplicationWithProcessIdentifier:", pid,
                          arguments=(c.c_int,))
            application = _application()
            if send(application, "respondsToSelector:", _selector("yieldActivationToApplication:"),
                    result=c.c_bool, arguments=(c.c_void_p,)):
                send(application, "yieldActivationToApplication:", target, result=None, arguments=(c.c_void_p,))
            send(target, "activateWithOptions:", 0, result=c.c_bool, arguments=(c.c_ulong,))
        return True

    # Global hotkeys -----------------------------------------------------------------------
    #
    # Carbon delivers a registered key to the application's event target, which Tk's event loop serves:
    # the handler runs in the main thread and needs no worker.

    def start_hotkeys(self, queue):
        self.queue = queue
        carbon = _framework("Carbon")
        install = _bind(carbon, "InstallEventHandler", c.c_int32, c.c_void_p, EVENT_HANDLER, c.c_ulong,
                        c.POINTER(EventTypeSpec), c.c_void_p, c.POINTER(c.c_void_p))
        pressed = EventTypeSpec(_four_chars("keyb"), 5)  # kEventClassKeyboard, kEventHotKeyPressed
        self._hotkey_handler = EVENT_HANDLER(self._hotkey_pressed)
        status = install(self._event_target(), self._hotkey_handler, 1, c.byref(pressed), None,
                         c.byref(self._handler_reference))
        if status:
            logging.warning("Globale Hotkeys nicht verfügbar (Carbon %s).", status)
            return
        self._apply_hotkeys(self.hotkey_bindings)

    def configure_hotkeys(self, bindings, *, strict=False):
        if self._hotkey_handler is None:
            self.hotkey_bindings = dict(bindings)  # start_hotkeys registers them
        else:
            self._apply_hotkeys(dict(bindings), strict=strict)

    @staticmethod
    def _event_target():
        return _bind(_framework("Carbon"), "GetApplicationEventTarget", c.c_void_p)()

    def _hotkey_pressed(self, call, event, data):
        try:
            parameter = _bind(_framework("Carbon"), "GetEventParameter", c.c_int32, c.c_void_p, c.c_uint32,
                              c.c_uint32, c.c_void_p, c.c_ulong, c.c_void_p, c.c_void_p)
            hotkey = EventHotKeyID()
            # kEventParamDirectObject as typeEventHotKeyID
            if parameter(event, _four_chars("----"), _four_chars("hkid"), None, c.sizeof(hotkey), None,
                         c.byref(hotkey)) == 0 and hotkey.signature == _four_chars("BSRB"):
                if self.close_key and hotkey.id == self.close_key[1]:
                    self.queue.put(PRICE_CLOSE_ACTION)
                elif (action := self.hotkey_actions.get(hotkey.id)) is not None:
                    code = next((key[0] for key, (_, ident) in self.hotkeys.items() if ident == hotkey.id), None)
                    self._hotkey_action(action, code)
        except Exception:
            logging.exception("Hotkey konnte nicht verarbeitet werden.")
        return 0

    def _hotkey_action(self, action, code):
        """Queue the action. /hideout and the item check in game type into the game once their keys are let go.

        Runs inside Tk's event loop, like _hotkey_pressed: tkinter must not be entered here.
        """
        if action == HIDEOUT_ACTION:
            if self._front_game() and self._typing_allowed():
                self.hideout.press(code)
        elif (action == ITEM_CHECK_ACTION and self._item_copy_target() and self._typing_allowed()
              and self.item_copy.press(code)):
            # In game the item under the mouse comes along: the guide notes the clipboard, then the game copies.
            self.queue.put(ITEM_COPY_ACTION)
        else:
            self.queue.put(action)

    # Keys for the game --------------------------------------------------------------------
    #
    # Quartz posts key events for the application in front, which macOS allows a program only with the
    # accessibility permission (Privacy & Security). The permission belongs to the program that started the
    # guide, usually Terminal.

    @staticmethod
    def _front_game():
        """Process id of Path of Exile 2 while it is the application in front, else None."""
        with _pool():
            front = send(send(_class("NSWorkspace"), "sharedWorkspace"), "frontmostApplication")
            if front and (_text(send(front, "bundleIdentifier")).casefold() == GAME_BUNDLE
                          or is_poe2_window(_text(send(front, "localizedName")))):
                return send(front, "processIdentifier", result=c.c_int) or None
        return None

    def _item_copy_target(self):
        """The game the item check copies from: the one in front, or, while its price window holds the keyboard,
        the game the last item came from. The copy then brings the game forward first."""
        if target := self._front_game():
            return target
        game = self.last_game
        if game and self.price_close_active and self._own_front() and self._running(game):
            return game
        return None

    def _typing_allowed(self):
        """True if macOS lets the guide send keys; the first refusal makes macOS show its request."""
        quartz = _framework("CoreGraphics")
        # The accessibility switch in System Settings covers sending keys, but the check for sending keys
        # alone does not report it.
        if (_bind(quartz, "CGPreflightPostEventAccess", c.c_bool)()
                or _bind(_framework("ApplicationServices"), "AXIsProcessTrusted", c.c_bool)()):
            return True
        if not self.typing_asked:
            self.typing_asked = True
            _bind(quartz, "CGRequestPostEventAccess", c.c_bool)()
            logging.warning("macOS lässt das Runbook noch keine Tasten ans Spiel senden. Freigabe unter "
                            "Systemeinstellungen → Datenschutz & Sicherheit → Bedienungshilfen.")
        return False

    def _keys_released(self, code):
        """True once the hotkey's key (or controller buttons) and every modifier are let go: they would join the
        keys the guide types."""
        if code is not None and code >= PAD_KEY:
            held = bool(self.pad_buttons & code & PAD_MASK)
        else:
            held = code is not None and _bind(_framework("CoreGraphics"), "CGEventSourceKeyState", c.c_bool,
                                              c.c_int32, c.c_uint16)(0, code)  # ...CombinedSessionState
        return not held and not send(_class("NSEvent"), "modifierFlags", result=c.c_ulong) & MODIFIER_FLAGS

    def _type(self, target, strokes, gap):
        """Type the strokes (see chat_strokes) into the game if it is still in front; True if they went out."""
        if self._front_game() != target or not self._typing_allowed():
            return False
        quartz = _framework("CoreGraphics")
        create = _bind(quartz, "CGEventCreateKeyboardEvent", c.c_void_p, c.c_void_p, c.c_uint16, c.c_bool)
        set_flags = _bind(quartz, "CGEventSetFlags", None, c.c_void_p, c.c_uint64)
        set_text = _bind(quartz, "CGEventKeyboardSetUnicodeString", None, c.c_void_p, c.c_ulong,
                         c.POINTER(c.c_uint16))
        post = _bind(quartz, "CGEventPost", None, c.c_uint32, c.c_void_p)
        release = _bind(_framework("CoreFoundation"), "CFRelease", None, c.c_void_p)
        # One of the guide's own hotkeys on such a key would take it away from the game.
        for key in {(code, modifiers) for code, modifiers, _ in strokes} & set(self.hotkeys):
            self._unregister(self.hotkeys.pop(key)[0])
            self.hotkeys_resume = time.monotonic() + HOTKEY_PAUSE
        for index, (code, pressed, flags, character) in enumerate(key_events(strokes)):
            if index:
                time.sleep(gap)
            event = create(None, code, pressed)
            if not event:
                continue
            set_flags(event, flags)
            if character:
                units = character.encode("utf-16-le")
                set_text(event, len(units) // 2, (c.c_uint16 * (len(units) // 2)).from_buffer_copy(units))
            post(0, event)  # kCGHIDEventTap
            release(event)
            if code == RETURN_KEY and not pressed:
                time.sleep(CHAT_OPENS)
        return True

    def _send_hideout(self, target):
        self._type(target, chat_strokes(HIDEOUT_COMMAND, keyboard_layout()), KEY_GAP)

    def _copy_game_item(self, target):
        """Cmd+C to the game, which copies the item under the mouse; _serve_game_keys tries once more if nothing was
        copied. A game behind its own price window comes forward first and gets the keys then."""
        self.copy_due = self.copy_check = None
        if self._front_game() != target:
            if self._own_front() and self._activate(target):
                self.copy_due = target, time.monotonic() + GAME_FRONT_WAIT
            return
        before = self.clipboard_sequence()
        if self._send_copy(target):
            self.last_game = target
            self.copy_check = target, before, time.monotonic() + COPY_RETRY, False

    def _send_copy(self, target):
        letter = keyboard_layout().get("c", (ANSI_KEYS["c"], 0))[0]
        return self._type(target, [(letter, COMMAND_KEY, None)], COPY_KEY_GAP)

    def _serve_game_keys(self):
        self._serve_controller()
        actions = {*self.hotkey_actions.values(), *self.pad_bindings}
        for action, hotkey in ((HIDEOUT_ACTION, self.hideout), (ITEM_CHECK_ACTION, self.item_copy)):
            if action in actions:
                hotkey.poll()
            else:
                hotkey.pending = None
        if self.copy_due is not None:
            target, deadline = self.copy_due
            if self._front_game() == target:
                time.sleep(GAME_FRONT_SETTLE)
                self._copy_game_item(target)
            elif time.monotonic() >= deadline:
                self.copy_due = None
        if self.copy_check is not None:
            target, before, due, retried = self.copy_check
            if self.clipboard_sequence() != before or retried and time.monotonic() >= due:
                self.copy_check = None
            elif time.monotonic() >= due:
                # The game missed the copy, for example during a frame hitch: one more try, and the guide waits as
                # long again for it.
                self.copy_check = target, before, time.monotonic() + COPY_RETRY, True
                self._send_copy(target)
        self._sync_price_close()
        if self.hotkeys_resume is not None and time.monotonic() >= self.hotkeys_resume:
            self.hotkeys_resume = None
            self._apply_hotkeys(self.hotkey_bindings)

    def _sync_price_close(self):
        """Take Escape while a price window is open and the game is in front: it closes the window and the game does
        not see it. In the guide's own windows Tk takes Escape, so a field or a dropdown closes first."""
        wanted = (self.price_close_active and bool(self._handler_reference.value)
                  and (0, PRICE_CLOSE_KEY) not in self.hotkey_bindings.values() and self._front_game() is not None)
        if wanted and self.close_key is None:
            # Carbon delivers a press only: an Escape held from before does not count.
            self.close_key = self._register(mac_hotkey(0, PRICE_CLOSE_KEY, {})) or ()
        elif not wanted and self.close_key is not None:
            if self.close_key:
                self._unregister(self.close_key[0])
            self.close_key = None

    def _controllers(self):
        """The reader of the controllers, None where macOS does not hand their buttons to the guide."""
        if self.pads is None and self.controller_hotkeys:
            self.pads = ControllerReader()
        return self.pads

    def controller_buttons(self):
        """Controller buttons held right now, for a hotkey field in the options. None without GameController."""
        reader = self._controllers()
        return reader.buttons() if reader else None

    def _serve_controller(self):
        """Run the actions of the controller combinations just pressed. Controller buttons are no Carbon hotkey:
        the poll reads them, and the game still sees them."""
        masks = {action: key & PAD_MASK for action, (_, key) in self.pad_bindings.items()}
        closing = self.price_close_active and self.queue is not None
        if (masks or closing) and (reader := self._controllers()):
            # An open price window reads the controller too: B closes it.
            last, self.pad_buttons = self.pad_buttons, reader.buttons()
            for action in self.pad_presses.update(masks, self.pad_buttons):
                self._hotkey_action(action, self.pad_bindings[action][1])
            if closing and pad_close_pressed(last, self.pad_buttons, masks):
                self.queue.put(PRICE_CLOSE_ACTION)
        elif self.pad_buttons or self.pad_presses.masks:
            # Without controller bindings the last read buttons would hold a keyboard item check back.
            self.pad_buttons, self.pad_presses = 0, PadPresses()

    def _register(self, key):
        """(EventHotKeyRef, hot key id) of a newly registered (key code, modifiers), None if it is taken."""
        register = _bind(_framework("Carbon"), "RegisterEventHotKey", c.c_int32, c.c_uint32, c.c_uint32,
                         EventHotKeyID, c.c_void_p, c.c_uint32, c.POINTER(c.c_void_p))
        self.hotkey_count += 1
        reference = c.c_void_p()
        status = register(key[0], key[1], EventHotKeyID(_four_chars("BSRB"), self.hotkey_count),
                          self._event_target(), 0, c.byref(reference))
        return None if status or not reference.value else (reference, self.hotkey_count)

    @staticmethod
    def _unregister(reference):
        _bind(_framework("Carbon"), "UnregisterEventHotKey", c.c_int32, c.c_void_p)(reference)

    def _apply_hotkeys(self, bindings, *, strict=False):
        """Register the bindings {action: (modifiers, key)} and release the keys no longer wanted.

        strict: a changed key that cannot be registered raises HotkeyRegistrationError and leaves all keys
        as they were. Otherwise it is skipped with a log entry, like in LinuxOverlay._grab.
        """
        layout = keyboard_layout()
        previous = self.hotkey_bindings
        wanted, added, pads = {}, {}, {}
        for action, raw in bindings.items():
            changed = strict and previous.get(action) != raw
            if is_pad_binding(raw):
                # Controller buttons: read by the poll, see _serve_controller.
                if raw not in pads.values():
                    pads[action] = raw
                    continue
                key, reason = None, "duplicate"
            else:
                key = mac_hotkey(*raw, layout)
                reason = "layout" if key is None else "duplicate" if key in wanted else None
            if reason is None and key not in self.hotkeys:
                if registered := self._register(key):
                    added[key] = registered
                else:
                    reason = "busy"
            if reason is None:
                wanted[key] = action
            elif changed or strict and reason == "duplicate":
                for reference, _ in added.values():
                    self._unregister(reference)
                raise HotkeyRegistrationError(reason, action)
            elif reason == "busy":
                logging.warning("Hotkey %s ist bereits von einem anderen Programm belegt.", action)
            else:
                logging.warning("Hotkey %s wird auf dieser Tastatur übersprungen (%s).", action, reason)
        for key in set(self.hotkeys) - set(wanted):
            self._unregister(self.hotkeys.pop(key)[0])
        self.hotkeys.update(added)
        self.hotkey_actions = {self.hotkeys[key][1]: action for key, action in wanted.items()}
        self.pad_bindings = pads if self.controller_hotkeys else {}
        self.hotkey_bindings = dict(bindings)

    def close(self):
        if self.poll_job is not None:
            try:
                self.tk.after_cancel(self.poll_job)
            except TclError:
                pass
            self.poll_job = None
        if self.status_item is not None:
            with _pool():
                send(send(_class("NSStatusBar"), "systemStatusBar"), "removeStatusItem:", self.status_item,
                     result=None, arguments=(c.c_void_p,))
                send(self.status_item, "release", result=None)
                send(self.status_target, "release", result=None)
            _targets.pop(self.status_target, None)
            self.status_item = self.status_button = self.status_target = None
        self._drop_frame()
        for reference, _ in self.hotkeys.values():
            self._unregister(reference)
        self.hotkeys.clear()
        if self.close_key:
            self._unregister(self.close_key[0])
        self.close_key = None
        if self._handler_reference.value:
            _bind(_framework("Carbon"), "RemoveEventHandler", c.c_int32, c.c_void_p)(self._handler_reference)
            self._handler_reference = c.c_void_p()
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None
