"""X11 integration of the HUD for Linux desktops.

Tk always talks X11 on Linux, so under Wayland desktops the guide runs through XWayland.
PoE2 under Steam/Proton is an X11 client as well, which keeps the guide, its global
hotkeys and the game in the same X11 world.

What this backend provides:
- click-through: the X Shape extension limits mouse input to the guide's buttons,
- global hotkeys: XGrabKey on the root window in a worker thread with its own connection,
- monitor and work area: XRandR monitors and _NET_WORKAREA,
- single instance: a lock file with handover to a newer build, like on Windows.

Without a colour key the HUD keeps an opaque background; the guide's transparency
slider maps to the window opacity (needs a compositing desktop, which KDE and GNOME are).
"""

from __future__ import annotations

import ctypes as c
import ctypes.util
from csv import DictReader
import errno
from io import StringIO
import logging
import os
from pathlib import Path
from shutil import which
import signal
import struct
import subprocess
import tempfile
from threading import Event, Thread
import time
from tkinter import TclError
from urllib.parse import urlsplit
from urllib.request import url2pathname

from plattform import (CLIPBOARD_IMAGE_MAX_BYTES, clipboard_image_files, clipboard_image_png, game_boss_header_region,
                        game_panel_header_height, is_poe2_window, is_poe_executable, panel_bitmap)
from poe2_hotkeys import (HIDEOUT_ACTION, HIDEOUT_COMMAND, ITEM_CHECK_ACTION, ITEM_COPY_ACTION, ITEM_COPY_WAIT,
                         HideoutHotkey, HotkeyRegistrationError, HotkeyUpdates, KEYPAD_ENTER, PRICE_CLOSE_ACTION,
                         PRICE_CLOSE_KEY, SYMBOL_KEY)
from poe2_overlay_version import BUILD, BUILD_LABEL, running_guide_build

IMAGE_MIME_TYPES = ("image/png", "image/jpeg", "image/jpg")
FILE_CLIPBOARD_TYPES = ("text/uri-list", "x-special/gnome-copied-files")


def _clipboard_output(command, limit):
    # Binary data can contain NULs, so do not pass it through Tk's text selection reader.
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                                    timeout=1.5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode:
            return None
        if output.tell() > limit:
            raise ValueError("Clipboard image is too large")
        output.seek(0)
        return output.read()


def _clipboard_file_paths(value):
    for line in value.splitlines():
        try:
            uri = urlsplit(line.strip())
        except ValueError:
            continue
        if uri.scheme == "file" and uri.netloc in ("", "localhost") and uri.path.startswith("/"):
            yield url2pathname(uri.path)


# X11 modifier masks
SHIFT_MASK, LOCK_MASK, CONTROL_MASK, MOD1_MASK, MOD2_MASK, MOD3_MASK, MOD4_MASK, MOD5_MASK = (1, 2, 4, 8, 16, 32, 64, 128)
# poe2_hotkeys uses the Win32 flags ALT=1, CTRL=2, SHIFT=4, WIN=8
MODIFIERS = {1: MOD1_MASK, 2: CONTROL_MASK, 4: SHIFT_MASK, 8: MOD4_MASK}
RELEVANT_MASK = SHIFT_MASK | CONTROL_MASK | MOD1_MASK | MOD3_MASK | MOD4_MASK | MOD5_MASK
# Grab each key also with Caps Lock and Num Lock, otherwise it fails while they are on.
LOCK_VARIANTS = (0, LOCK_MASK, MOD2_MASK, LOCK_MASK | MOD2_MASK)
XK_F1 = 0xFFBE
XK_ISO_LEVEL3_SHIFT = 0xFE03
XK_MODE_SWITCH = 0xFF7E
XKB_CORE_KEYBOARD = 0x100
NAMED_KEYSYMS = {
    0x08: 0xFF08, 0x09: 0xFF09, 0x0C: 0xFF0B, 0x0D: 0xFF0D, 0x13: 0xFF13, 0x14: 0xFFE5, 0x1B: 0xFF1B,
    0x20: 0x20, 0x21: 0xFF55, 0x22: 0xFF56, 0x23: 0xFF57, 0x24: 0xFF50,
    0x25: 0xFF51, 0x26: 0xFF52, 0x27: 0xFF53, 0x28: 0xFF54,
    0x2C: 0xFF61, 0x2D: 0xFF63, 0x2E: 0xFFFF, 0x5D: 0xFF67,
    0x6A: 0xFFAA, 0x6B: 0xFFAB, 0x6C: 0xFFAC, 0x6D: 0xFFAD, 0x6E: 0xFFAE, 0x6F: 0xFFAF,
    0x90: 0xFF7F, 0x91: 0xFF14, KEYPAD_ENTER: 0xFF8D,
    0xA6: 0x1008FF26, 0xA7: 0x1008FF27, 0xA8: 0x1008FF29, 0xA9: 0x1008FF28,
    0xAA: 0x1008FF1B, 0xAB: 0x1008FF30, 0xAC: 0x1008FF18,
    0xAD: 0x1008FF12, 0xAE: 0x1008FF11, 0xAF: 0x1008FF13,
    0xB0: 0x1008FF17, 0xB1: 0x1008FF16, 0xB2: 0x1008FF15, 0xB3: 0x1008FF14, 0xB4: 0x1008FF19,
}
KEY_PRESS, KEY_RELEASE = 2, 3
GRAB_MODE_ASYNC = 1
SHAPE_INPUT, SHAPE_SET, UNSORTED = 2, 0, 0
BAD_ACCESS = 10
QUIT_ACTION = 3  # HUD_HOTKEYS id of "Overlay beenden"


def x_modifiers(flags):
    mask = 0
    for flag, x_mask in MODIFIERS.items():
        if flags & flag:
            mask |= x_mask
    return mask


def x_keysym(virtual_key):
    """Translate the Win32 virtual-key codes produced by poe2_hotkeys into X11 keysyms."""
    if 0x70 <= virtual_key <= 0x87:  # F1-F24
        return XK_F1 + virtual_key - 0x70
    if 0x30 <= virtual_key <= 0x39:  # 0-9
        return virtual_key
    if 0x41 <= virtual_key <= 0x5A:  # A-Z, X11 keysyms of the unshifted letters
        return virtual_key + 0x20
    if 0x60 <= virtual_key <= 0x69:
        return 0xFFB0 + virtual_key - 0x60
    if virtual_key >= SYMBOL_KEY:
        symbol = virtual_key - SYMBOL_KEY
        return symbol if symbol <= 0xFF else 0x1000000 | symbol
    if virtual_key in NAMED_KEYSYMS:
        return NAMED_KEYSYMS[virtual_key]
    raise ValueError(f"Keine X11-Taste für {virtual_key:#x}")


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def monitor_for(monitors, *, rect=None, point=None):
    """Monitor (left, top, right, bottom) that holds the point or overlaps the rectangle most."""
    if not monitors:
        return None
    if point is not None:
        x, y = point
        for monitor in monitors:
            if monitor[0] <= x < monitor[2] and monitor[1] <= y < monitor[3]:
                return monitor
        rect = (x, y, x + 1, y + 1)
    if rect is not None:
        best = max(monitors, key=lambda monitor: overlap(monitor, rect))
        if overlap(best, rect):
            return best
        # Off-screen: like MONITOR_DEFAULTTONEAREST, take the closest monitor.
        cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        return min(monitors, key=lambda m: (max(m[0] - cx, 0, cx - m[2]) ** 2 + max(m[1] - cy, 0, cy - m[3]) ** 2))
    return monitors[0]


def clip(monitor, work):
    if work is None:
        return monitor
    area = max(monitor[0], work[0]), max(monitor[1], work[1]), min(monitor[2], work[2]), min(monitor[3], work[3])
    return area if area[0] < area[2] and area[1] < area[3] else monitor


def loopback_listeners(tcp_table, inodes):
    """Ports of /proc/net/tcp sockets listening on 127.0.0.1 and owned by the given inodes."""
    ports = []
    for line in tcp_table.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 10 or fields[3] != "0A":  # TCP_LISTEN
            continue
        address, _, port = fields[1].partition(":")
        if address == "0100007F" and fields[9] in inodes:
            ports.append(int(port, 16))
    return ports


def socket_inodes(pid):
    inodes = set()
    try:
        for entry in os.scandir(f"/proc/{pid}/fd"):
            try:
                target = os.readlink(entry.path)
            except OSError:
                continue
            if target.startswith("socket:["):
                inodes.add(target[8:-1])
    except OSError:
        pass
    return inodes


def runtime_dir():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir())


class XRectangle(c.Structure):
    _fields_ = [("x", c.c_short), ("y", c.c_short), ("width", c.c_ushort), ("height", c.c_ushort)]


class XKeyEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
        ("window", c.c_ulong), ("root", c.c_ulong), ("subwindow", c.c_ulong), ("time", c.c_ulong),
        ("x", c.c_int), ("y", c.c_int), ("x_root", c.c_int), ("y_root", c.c_int),
        ("state", c.c_uint), ("keycode", c.c_uint), ("same_screen", c.c_int),
    ]


class XButtonEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
        ("window", c.c_ulong), ("root", c.c_ulong), ("subwindow", c.c_ulong), ("time", c.c_ulong),
        ("x", c.c_int), ("y", c.c_int), ("x_root", c.c_int), ("y_root", c.c_int),
        ("state", c.c_uint), ("button", c.c_uint), ("same_screen", c.c_int),
    ]


class XExposeEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
        ("window", c.c_ulong), ("x", c.c_int), ("y", c.c_int), ("width", c.c_int), ("height", c.c_int),
        ("count", c.c_int),
    ]


class XConfigureEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
        ("event", c.c_ulong), ("window", c.c_ulong), ("x", c.c_int), ("y", c.c_int),
        ("width", c.c_int), ("height", c.c_int), ("border_width", c.c_int), ("above", c.c_ulong),
        ("override_redirect", c.c_int),
    ]


class XReparentEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
        ("event", c.c_ulong), ("window", c.c_ulong), ("parent", c.c_ulong), ("x", c.c_int), ("y", c.c_int),
        ("override_redirect", c.c_int),
    ]


class XClientMessageEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
        ("window", c.c_ulong), ("message_type", c.c_ulong), ("format", c.c_int), ("data", c.c_long * 5),
    ]


class XEvent(c.Union):
    _fields_ = [("type", c.c_int), ("xkey", XKeyEvent), ("xbutton", XButtonEvent), ("xexpose", XExposeEvent),
                ("xconfigure", XConfigureEvent), ("xreparent", XReparentEvent), ("xclient", XClientMessageEvent),
                ("pad", c.c_long * 24)]


class XkbState(c.Structure):
    _fields_ = [
        ("group", c.c_ubyte), ("locked_group", c.c_ubyte),
        ("base_group", c.c_ushort), ("latched_group", c.c_ushort),
        ("mods", c.c_ubyte), ("base_mods", c.c_ubyte), ("latched_mods", c.c_ubyte), ("locked_mods", c.c_ubyte),
        ("compat_state", c.c_ubyte), ("grab_mods", c.c_ubyte), ("compat_grab_mods", c.c_ubyte),
        ("lookup_mods", c.c_ubyte), ("compat_lookup_mods", c.c_ubyte), ("ptr_buttons", c.c_ushort),
    ]


class XErrorEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("display", c.c_void_p), ("resourceid", c.c_ulong), ("serial", c.c_ulong),
        ("error_code", c.c_ubyte), ("request_code", c.c_ubyte), ("minor_code", c.c_ubyte),
    ]


class XRRMonitorInfo(c.Structure):
    _fields_ = [
        ("name", c.c_ulong), ("primary", c.c_int), ("automatic", c.c_int), ("noutput", c.c_int),
        ("x", c.c_int), ("y", c.c_int), ("width", c.c_int), ("height", c.c_int),
        ("mwidth", c.c_int), ("mheight", c.c_int), ("outputs", c.c_void_p),
    ]


class XVisualInfo(c.Structure):
    _fields_ = [
        ("visual", c.c_void_p), ("visualid", c.c_ulong), ("screen", c.c_int), ("depth", c.c_int),
        ("klass", c.c_int), ("red_mask", c.c_ulong), ("green_mask", c.c_ulong), ("blue_mask", c.c_ulong),
        ("colormap_size", c.c_int), ("bits_per_rgb", c.c_int),
    ]


class XSetWindowAttributes(c.Structure):
    _fields_ = [
        ("background_pixmap", c.c_ulong), ("background_pixel", c.c_ulong), ("border_pixmap", c.c_ulong),
        ("border_pixel", c.c_ulong), ("bit_gravity", c.c_int), ("win_gravity", c.c_int),
        ("backing_store", c.c_int), ("backing_planes", c.c_ulong), ("backing_pixel", c.c_ulong),
        ("save_under", c.c_int), ("event_mask", c.c_long), ("do_not_propagate_mask", c.c_long),
        ("override_redirect", c.c_int), ("colormap", c.c_ulong), ("cursor", c.c_ulong),
    ]


class XImage(c.Structure):
    _fields_ = [
        ("width", c.c_int), ("height", c.c_int), ("xoffset", c.c_int), ("format", c.c_int),
        ("data", c.c_void_p), ("byte_order", c.c_int), ("bitmap_unit", c.c_int),
        ("bitmap_bit_order", c.c_int), ("bitmap_pad", c.c_int), ("depth", c.c_int),
        ("bytes_per_line", c.c_int), ("bits_per_pixel", c.c_int), ("red_mask", c.c_ulong),
        ("green_mask", c.c_ulong), ("blue_mask", c.c_ulong), ("obdata", c.c_void_p),
        ("funcs", c.c_void_p * 6),  # create, destroy, get_pixel, put_pixel, sub_image, add_pixel
    ]


IMAGE_DESTROY = c.CFUNCTYPE(c.c_int, c.POINTER(XImage))
ZPIXMAP, TRUE_COLOR, ALL_PLANES = 2, 4, 0xFFFFFFFF
CW_BACK_PIXEL, CW_BORDER_PIXEL, CW_OVERRIDE_REDIRECT, CW_COLORMAP = 1 << 1, 1 << 3, 1 << 9, 1 << 13
XA_CARDINAL = 6
MIRROR_HIDDEN_ALPHA = 1  # the Tk window stays mapped and clickable, but practically invisible
# System tray (freedesktop System Tray Protocol with XEmbed)
BUTTON_PRESS, EXPOSE, REPARENT_NOTIFY, CONFIGURE_NOTIFY, CLIENT_MESSAGE = 4, 12, 21, 22, 33
BUTTON_PRESS_MASK, EXPOSURE_MASK, STRUCTURE_NOTIFY_MASK = 1 << 2, 1 << 15, 1 << 17
SUBSTRUCTURE_NOTIFY_MASK, SUBSTRUCTURE_REDIRECT_MASK = 1 << 19, 1 << 20
CW_BACK_PIXMAP, CW_EVENT_MASK, PARENT_RELATIVE = 1 << 0, 1 << 11, 1
SHAPE_BOUNDING, SYSTEM_TRAY_REQUEST_DOCK, XEMBED_MAPPED = 0, 0, 1
TRAY_ICON_SOURCE = 64  # pixels of the square picture the tray icon is scaled from
TRAY_POLL_MS, TRAY_CHECK_S = 120, 3.0


def scale_icon(rgba, source, size):
    """Box-filter square RGBA pixels (source x source) to size x size, weighting colours by alpha."""
    result = bytearray(size * size * 4)
    for y in range(size):
        top = y * source // size
        bottom = max(top + 1, (y + 1) * source // size)
        for x in range(size):
            left = x * source // size
            right = max(left + 1, (x + 1) * source // size)
            red = green = blue = alpha = 0
            for row in range(top, bottom):
                for index in range((row * source + left) * 4, (row * source + right) * 4, 4):
                    weight = rgba[index + 3]
                    red += rgba[index] * weight
                    green += rgba[index + 1] * weight
                    blue += rgba[index + 2] * weight
                    alpha += weight
            if alpha:
                count = (bottom - top) * (right - left)
                result[(y * size + x) * 4:(y * size + x + 1) * 4] = (
                    red // alpha, green // alpha, blue // alpha, alpha // count)
    return result


def icon_pixels(rgba, alpha_index, premultiplied):
    """RGBA -> 32-bit ZPixmap pixels: B, G, R, A for LSBFirst (alpha_index 3), A, R, G, B for MSBFirst."""
    pixels = bytearray(len(rgba))
    for index in range(0, len(rgba), 4):
        red, green, blue, alpha = rgba[index:index + 4]
        if premultiplied:
            red, green, blue = red * alpha // 255, green * alpha // 255, blue * alpha // 255
        pixels[index:index + 4] = (blue, green, red, alpha) if alpha_index == 3 else (alpha, red, green, blue)
    return pixels


def opaque_rows(rgba, size, offset=(0, 0)):
    """Rectangles (left, top, right, bottom) covering the mostly opaque pixels, row by row."""
    rectangles = []
    for y in range(size):
        start = None
        for x in range(size + 1):
            opaque = x < size and rgba[(y * size + x) * 4 + 3] >= 128
            if opaque and start is None:
                start = x
            elif not opaque and start is not None:
                rectangles.append((offset[0] + start, offset[1] + y, offset[0] + x, offset[1] + y + 1))
                start = None
    return rectangles


def _pixel(rgb, alpha, alpha_index):
    r, g, b = rgb
    return bytes((b, g, r, alpha)) if alpha_index == 3 else bytes((alpha, r, g, b))


def color_key_to_alpha(pixels, alpha_index, key=(1, 1, 1), translucent=None):
    """32-bit ZPixmap pixels of the HUD -> premultiplied ARGB.

    The key colour (TRANSPARENT #010101) becomes fully transparent. `translucent` maps further
    key colours {(r, g, b): ((r, g, b), alpha)} to a colour with partial alpha, e.g. half-
    transparent menu bars and cards. alpha_index is 3 for LSBFirst (B, G, R, X) and 0 for
    MSBFirst (X, R, G, B). Key colours never contain 0xFF, so every match contains exactly one
    alpha byte and stays pixel-aligned.
    """
    data = bytearray(pixels)
    data[alpha_index::4] = b"\xff" * (len(data) // 4)
    data = data.replace(_pixel(key, 255, alpha_index), b"\x00\x00\x00\x00")
    for source, (color, alpha) in (translucent or {}).items():
        premultiplied = tuple(channel * alpha // 255 for channel in color)
        data = data.replace(_pixel(source, 255, alpha_index), _pixel(premultiplied, alpha, alpha_index))
    return data


ERROR_HANDLER = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(XErrorEvent))


def _bind(library, name, result, *args):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = args
    return function


def _library(name, required=True):
    path = ctypes.util.find_library(name)
    if not path:
        if required:
            raise OSError(f"lib{name} nicht gefunden")
        return None
    return c.CDLL(path)


def register_private_fonts(paths) -> None:
    fontconfig = _library("fontconfig", required=False)
    if fontconfig is None:
        return
    current_config = _bind(fontconfig, "FcConfigGetCurrent", c.c_void_p)
    add_font = _bind(fontconfig, "FcConfigAppFontAddFile", c.c_int, c.c_void_p, c.c_char_p)
    config = current_config()
    if config:
        for path in paths:
            if not add_font(config, os.fsencode(path.resolve())):
                logging.warning("Schrift konnte nicht geladen werden: %s", path.name)


class Xlib:
    """The few libX11, libXext and libXrandr calls the guide needs."""

    def __init__(self):
        x11 = _library("X11")
        p, ul, i, ui = c.c_void_p, c.c_ulong, c.c_int, c.c_uint
        self.init_threads = _bind(x11, "XInitThreads", i)
        self.open_display = _bind(x11, "XOpenDisplay", p, c.c_char_p)
        self.close_display = _bind(x11, "XCloseDisplay", i, p)
        self.default_root = _bind(x11, "XDefaultRootWindow", ul, p)
        self.default_screen = _bind(x11, "XDefaultScreen", i, p)
        self.display_width = _bind(x11, "XDisplayWidth", i, p, i)
        self.display_height = _bind(x11, "XDisplayHeight", i, p, i)
        self.keysym_to_keycode = _bind(x11, "XKeysymToKeycode", c.c_ubyte, p, ul)
        self.keycode_to_keysym = _bind(x11, "XkbKeycodeToKeysym", ul, p, c.c_ubyte, i, i)
        self.keysym_to_modifiers = _bind(x11, "XkbKeysymToModifiers", ui, p, ul)
        self.display_keycodes = _bind(x11, "XDisplayKeycodes", i, p, c.POINTER(i), c.POINTER(i))
        self.keyboard_state = _bind(x11, "XkbGetState", i, p, ui, c.POINTER(XkbState))
        self.query_keymap = _bind(x11, "XQueryKeymap", i, p, c.POINTER(c.c_ubyte))
        self.grab_key = _bind(x11, "XGrabKey", i, p, i, ui, ul, i, i, i)
        self.ungrab_key = _bind(x11, "XUngrabKey", i, p, i, ui, ul)
        self.pending = _bind(x11, "XPending", i, p)
        self.next_event = _bind(x11, "XNextEvent", i, p, c.POINTER(XEvent))
        self.sync = _bind(x11, "XSync", i, p, i)
        self.flush = _bind(x11, "XFlush", i, p)
        self.set_error_handler = _bind(x11, "XSetErrorHandler", p, ERROR_HANDLER)
        self.detectable_repeat = _bind(x11, "XkbSetDetectableAutoRepeat", i, p, i, c.POINTER(i))
        self.grab_server = _bind(x11, "XGrabServer", i, p)
        self.ungrab_server = _bind(x11, "XUngrabServer", i, p)
        xtst = _library("Xtst", required=False)
        self.test_extension = xtst and _bind(xtst, "XTestQueryExtension", i, p, *(c.POINTER(i),) * 4)
        self.fake_key = xtst and _bind(xtst, "XTestFakeKeyEvent", i, p, ui, i, ul)
        self.query_pointer = _bind(x11, "XQueryPointer", i, p, ul, c.POINTER(ul), c.POINTER(ul),
                                   c.POINTER(i), c.POINTER(i), c.POINTER(i), c.POINTER(i), c.POINTER(ui))
        self.intern_atom = _bind(x11, "XInternAtom", ul, p, c.c_char_p, i)
        self.get_property = _bind(x11, "XGetWindowProperty", i, p, ul, ul, c.c_long, c.c_long, i, ul,
                                  c.POINTER(ul), c.POINTER(i), c.POINTER(ul), c.POINTER(ul), c.POINTER(p))
        self.get_geometry = _bind(x11, "XGetGeometry", i, p, ul, c.POINTER(ul), c.POINTER(i), c.POINTER(i),
                                  c.POINTER(ui), c.POINTER(ui), c.POINTER(ui), c.POINTER(ui))
        self.query_tree = _bind(x11, "XQueryTree", i, p, ul, c.POINTER(ul), c.POINTER(ul), c.POINTER(p),
                                c.POINTER(ui))
        self.free = _bind(x11, "XFree", i, p)
        # ARGB mirror window (see LinuxOverlay.mirror_update)
        self.match_visual_info = _bind(x11, "XMatchVisualInfo", i, p, i, i, i, c.POINTER(XVisualInfo))
        self.create_colormap = _bind(x11, "XCreateColormap", ul, p, ul, p, i)
        self.create_window = _bind(x11, "XCreateWindow", ul, p, ul, i, i, ui, ui, ui, i, ui, p, ul,
                                   c.POINTER(XSetWindowAttributes))
        self.destroy_window = _bind(x11, "XDestroyWindow", i, p, ul)
        self.map_raised = _bind(x11, "XMapRaised", i, p, ul)
        self.unmap_window = _bind(x11, "XUnmapWindow", i, p, ul)
        self.raise_window = _bind(x11, "XRaiseWindow", i, p, ul)
        self.move_resize = _bind(x11, "XMoveResizeWindow", i, p, ul, i, i, ui, ui)
        self.create_gc = _bind(x11, "XCreateGC", p, p, ul, ul, p)
        self.free_gc = _bind(x11, "XFreeGC", i, p, p)
        self.get_image = _bind(x11, "XGetImage", c.POINTER(XImage), p, ul, i, i, ui, ui, ul, i)
        self.create_image = _bind(x11, "XCreateImage", c.POINTER(XImage), p, p, ui, i, i, c.c_char_p, ui, ui, i, i)
        self.put_image = _bind(x11, "XPutImage", i, p, ul, p, c.POINTER(XImage), i, i, i, i, ui, ui)
        self.change_property = _bind(x11, "XChangeProperty", i, p, ul, ul, ul, i, i, c.c_void_p, i)
        # System tray icon (see LinuxOverlay.show_tray_icon)
        self.selection_owner = _bind(x11, "XGetSelectionOwner", ul, p, ul)
        self.send_event = _bind(x11, "XSendEvent", i, p, ul, i, c.c_long, c.POINTER(XEvent))
        self.default_visual = _bind(x11, "XDefaultVisual", p, p, i)
        self.default_depth = _bind(x11, "XDefaultDepth", i, p, i)
        self.image_byte_order = _bind(x11, "XImageByteOrder", i, p)
        xext = _library("Xext", required=False)
        self.shape_rectangles = xext and _bind(xext, "XShapeCombineRectangles", None,
                                               p, ul, i, i, i, c.POINTER(XRectangle), i, i, i)
        self.shape_mask = xext and _bind(xext, "XShapeCombineMask", None, p, ul, i, i, i, ul, i)
        xrandr = _library("Xrandr", required=False)
        self.get_monitors = xrandr and _bind(xrandr, "XRRGetMonitors", c.POINTER(XRRMonitorInfo),
                                             p, ul, i, c.POINTER(i))
        self.free_monitors = xrandr and _bind(xrandr, "XRRFreeMonitors", None, c.POINTER(XRRMonitorInfo))


class FrameExtents:
    """The frame of a window that the window manager decorates without reparenting it, as KWin does
    with X11 windows under Wayland.

    Tk sees no frame then: it reports the window below the title bar, while a requested position
    places the frame. Each size Tk requests also moves the window down by the title bar. KWin names
    the frame in _NET_FRAME_EXTENTS on Tk's wrapper window.
    """

    def __init__(self, xlib=None):
        self.x = xlib or Xlib()
        self.display = self.x.open_display(None)
        if not self.display:
            raise OSError("X-Display nicht erreichbar (DISPLAY=%s)" % os.environ.get("DISPLAY", ""))
        self.root = self.x.default_root(self.display)
        self.atom = 0

    def _parent(self, xid):
        root, parent, children, count = c.c_ulong(), c.c_ulong(), c.c_void_p(), c.c_uint()
        if not self.x.query_tree(self.display, xid, c.byref(root), c.byref(parent), c.byref(children),
                                 c.byref(count)):
            return 0
        if children:
            self.x.free(children)
        return parent.value

    def _hidden_frame(self, window):
        """(wrapper, left, top) of the frame around a mapped window that Tk sees without one, otherwise None."""
        if window.wm_overrideredirect() or not window.winfo_ismapped():
            return None
        inner = window.winfo_id()
        if int(window.wm_frame(), 16) != inner:
            return None  # reparented: Tk reports the frame's own position
        self.atom = self.atom or self.x.intern_atom(self.display, b"_NET_FRAME_EXTENTS", 1)
        wrapper = self._parent(inner)
        if not self.atom or not wrapper or self._parent(wrapper) != self.root:
            return None
        kind, fmt, count, after, data = c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(), c.c_void_p()
        status = self.x.get_property(self.display, wrapper, self.atom, 0, 4, 0, 0, c.byref(kind), c.byref(fmt),
                                     c.byref(count), c.byref(after), c.byref(data))
        try:
            if status != 0 or fmt.value != 32 or count.value < 4 or not data:
                return None
            left, _right, top, _bottom = c.cast(data, c.POINTER(c.c_long))[:4]
        finally:
            if data:
                self.x.free(data)
        if not (0 <= left <= 64 and 0 <= top <= 128) or not (left or top):
            return None
        return wrapper, left, top

    def offset(self, window):
        """(left, top) of a frame that Tk does not see, otherwise (0, 0)."""
        frame = self._hidden_frame(window)
        return frame[1:] if frame else (0, 0)

    def origin(self, window):
        """Where a requested position would put the window, with a frame that Tk does not see; otherwise None.

        The X server says where the window is. Right after a request Tk still reports the requested
        position, before KWin has moved the window below its title bar.
        """
        frame = self._hidden_frame(window)
        if not frame:
            return None
        wrapper, left, top = frame
        root, x, y = c.c_ulong(), c.c_int(), c.c_int()
        width, height, border, depth = (c.c_uint() for _ in range(4))
        if not self.x.get_geometry(self.display, wrapper, c.byref(root), c.byref(x), c.byref(y), c.byref(width),
                                   c.byref(height), c.byref(border), c.byref(depth)):
            return None
        return x.value - left, y.value - top


_frame_extents = None  # FrameExtents, or False without X11


def _frames():
    global _frame_extents
    if _frame_extents is None:
        try:
            _frame_extents = FrameExtents()
        except (OSError, AttributeError) as error:
            logging.warning("Fensterrahmen nicht lesbar: %s", error)
            _frame_extents = False
    return _frame_extents


def frame_offset(window):
    """See plattform.frame_offset."""
    frames = _frames()
    try:
        return frames.offset(window) if frames else (0, 0)
    except (TclError, ValueError):
        return 0, 0


def frame_origin(window):
    """See plattform.frame_origin."""
    frames = _frames()
    try:
        return frames.origin(window) if frames else None
    except (TclError, ValueError):
        return None


class LinuxOverlay:
    color_key = False  # X11 has no colour key for Tk windows: opaque HUD, input region instead
    controller_hotkeys = False  # not yet: controller combinations stay saved but unused (evdev would read them)
    price_close_active = False  # a price window is open: Escape in game closes it, see set_price_close
    last_game = None  # the game window the last item check copied from

    def __init__(self, xlib=None):
        self.x = xlib or Xlib()
        self.x.init_threads()  # before any other Xlib call: Tk and the hotkey thread share Xlib
        self.errors = []
        self._error_handler = ERROR_HANDLER(self._x_error)
        self.x.set_error_handler(self._error_handler)
        self.display = self.x.open_display(None)
        if not self.display:
            raise OSError("X-Display nicht erreichbar (DISPLAY=%s)" % os.environ.get("DISPLAY", ""))
        self.root = self.x.default_root(self.display)
        probe = (c.c_int(), c.c_int(), c.c_int(), c.c_int())
        self.game_chat_hotkey = bool(self.x.test_extension and
                                     self.x.test_extension(self.display, *(c.byref(value) for value in probe)))
        self.stop = Event()
        self.worker = None
        self.queue = None
        self.extra_hotkeys = {}
        self.item_copy_ready = Event()
        self.item_copy_state = False
        self.hotkey_updates = HotkeyUpdates()
        self.wheel_target = None
        self.lock = None
        uid = os.getuid() if hasattr(os, "getuid") else 0
        self.lock_path = runtime_dir() / f"poe2-companion-{uid}.lock"
        self.show_path = runtime_dir() / f"poe2-companion-{uid}.show"
        self._shape_warned = False
        self._argb = None  # XVisualInfo of a 32-bit ARGB visual, False if none
        self.mirrors = {}  # Tk window path -> ARGB mirror window state
        self.tray = None  # system tray icon state, see show_tray_icon
        self._panel_ocr = which("tesseract")
        self.game_panel_detection = bool(self._panel_ocr)
        self.boss_fight_detection = True

    def _x_error(self, display, event):
        # Xlib's default handler would end the process, e.g. when another program owns a hotkey.
        self.errors.append((display, event.contents.error_code))
        return 0

    # Single instance ------------------------------------------------------------------

    def claim(self):
        import fcntl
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
            table = Path("/proc/net/tcp").read_text()
        except OSError:
            return None
        builds = [build for port in loopback_listeners(table, socket_inodes(pid))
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
        """Linux desktops have no jump list; the tray menu offers these actions."""

    # Windows and monitors ---------------------------------------------------------------

    def hwnd(self, window):
        # The Tk toplevel itself serves as handle: geometry stays in Tk's hands.
        return window

    def clipboard_images(self, window):
        image_offered = False
        if os.environ.get("WAYLAND_DISPLAY") and (wayland := which("wl-paste")):
            types = (_clipboard_output([wayland, "--list-types"], 65536) or b"").split()
            for kind in IMAGE_MIME_TYPES:
                if kind.encode("ascii") in types:
                    image_offered = True
                    if data := _clipboard_output([wayland, "--no-newline", "--type", kind], CLIPBOARD_IMAGE_MAX_BYTES):
                        return (clipboard_image_png(data),)
            for kind in FILE_CLIPBOARD_TYPES:
                if kind.encode("ascii") in types:
                    if data := _clipboard_output([wayland, "--no-newline", "--type", kind], 1024 * 1024):
                        if images := clipboard_image_files(_clipboard_file_paths(data.decode("utf-8"))):
                            return images

        try:
            targets = set(window.tk.splitlist(window.clipboard_get(type="TARGETS")))
        except TclError:
            targets = set()
        for kind in IMAGE_MIME_TYPES:
            if kind in targets:
                image_offered = True
                if xclip := which("xclip"):
                    cmd = [xclip, "-selection", "clipboard", "-out", "-target", kind]
                    if data := _clipboard_output(cmd, CLIPBOARD_IMAGE_MAX_BYTES):
                        return (clipboard_image_png(data),)
        for kind in FILE_CLIPBOARD_TYPES:
            if kind in targets:
                try:
                    content = window.clipboard_get(type=kind)
                except TclError:
                    continue
                if images := clipboard_image_files(_clipboard_file_paths(content)):
                    return images
        if image_offered:
            raise OSError("Could not read the binary clipboard image")
        return ()

    @staticmethod
    def _xid(window):
        # Tk maps a new toplevel from an idle callback. Flush only then: the mirror and the click
        # regions run on timers, and a flush there would also run layout callbacks.
        if not window.winfo_ismapped():
            window.update_idletasks()
        return int(window.wm_frame(), 16)

    def dpi_for_window(self, hwnd):
        scale = os.environ.get("POE2_SCALE", "")
        try:
            return round(96 * float(scale)) if scale else 0
        except ValueError:
            return 0

    def pointer(self):
        root, child = c.c_ulong(), c.c_ulong()
        x, y, wx, wy, mask = c.c_int(), c.c_int(), c.c_int(), c.c_int(), c.c_uint()
        if self.x.query_pointer(self.display, self.root, c.byref(root), c.byref(child),
                                c.byref(x), c.byref(y), c.byref(wx), c.byref(wy), c.byref(mask)):
            return x.value, y.value
        return None

    def mouse_button_held(self):
        root, child = c.c_ulong(), c.c_ulong()
        x, y, wx, wy, mask = c.c_int(), c.c_int(), c.c_int(), c.c_int(), c.c_uint()
        if self.x.query_pointer(self.display, self.root, c.byref(root), c.byref(child),
                                c.byref(x), c.byref(y), c.byref(wx), c.byref(wy), c.byref(mask)):
            return bool(mask.value & (1 << 8 | 1 << 10))  # Button1Mask, Button3Mask
        return False

    def _monitors(self):
        monitors = []
        if self.x.get_monitors:
            count = c.c_int()
            info = self.x.get_monitors(self.display, self.root, 1, c.byref(count))
            if info:
                try:
                    for index in range(count.value):
                        m = info[index]
                        monitors.append((m.x, m.y, m.x + m.width, m.y + m.height))
                finally:
                    self.x.free_monitors(info)
        if not monitors:
            screen = self.x.default_screen(self.display)
            monitors.append((0, 0, self.x.display_width(self.display, screen),
                             self.x.display_height(self.display, screen)))
        return monitors

    def _workarea(self):
        atom = self.x.intern_atom(self.display, b"_NET_WORKAREA", 1)
        if not atom:
            return None
        kind, fmt, count, after, data = c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(), c.c_void_p()
        status = self.x.get_property(self.display, self.root, atom, 0, 4, 0, 0, c.byref(kind), c.byref(fmt),
                                     c.byref(count), c.byref(after), c.byref(data))
        try:
            if status != 0 or fmt.value != 32 or count.value < 4 or not data:
                return None
            x, y, width, height = c.cast(data, c.POINTER(c.c_long))[:4]
            return x, y, x + width, y + height
        finally:
            if data:
                self.x.free(data)

    def work_area(self, *, rect=None, point=None, full_monitor=False):
        monitor = monitor_for(self._monitors(), rect=rect, point=point)
        if monitor is None or full_monitor:
            return monitor
        return clip(monitor, self._workarea())

    def display_bounds(self, window):
        x, y = window.winfo_rootx(), window.winfo_rooty()
        rect = (x, y, x + max(1, window.winfo_width()), y + max(1, window.winfo_height()))
        return monitor_for(self._monitors(), rect=rect)

    def window_pixels(self, window):
        """The HUD's OBS browser source reads window pixels only on Windows so far."""
        return None

    def positioned_at(self, hwnd):
        hwnd.update_idletasks()
        return hwnd.winfo_rootx(), hwnd.winfo_rooty(), hwnd.winfo_width(), hwnd.winfo_height()

    def _panel_property(self, window, name, format_bits, *, display=None):
        display = self.display if display is None else display
        atom = self.x.intern_atom(display, name, 1)
        if not atom:
            return None
        kind, fmt, count, after, data = c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(), c.c_void_p()
        status = self.x.get_property(display, window, atom, 0, 64, 0, 0, c.byref(kind), c.byref(fmt),
                                     c.byref(count), c.byref(after), c.byref(data))
        try:
            if status or not data or fmt.value != format_bits or not count.value:
                return None
            if format_bits == 32:
                return c.cast(data, c.POINTER(c.c_ulong))[0]
            return c.string_at(data, count.value).decode("utf-8", "replace")
        finally:
            if data:
                self.x.free(data)

    def game_panel_view(self):
        window = self._panel_property(self.root, b"_NET_ACTIVE_WINDOW", 32)
        if not window:
            return None
        title = self._panel_property(window, b"_NET_WM_NAME", 8) or self._panel_property(window, b"WM_NAME", 8)
        if not title or not is_poe2_window(title):
            return None
        root, x, y = c.c_ulong(), c.c_int(), c.c_int()
        width, height, border, depth = (c.c_uint() for _ in range(4))
        if not self.x.get_geometry(self.display, window, c.byref(root), c.byref(x), c.byref(y), c.byref(width),
                                   c.byref(height), c.byref(border), c.byref(depth)):
            return None
        if not (640 <= width.value <= 7680 and height.value >= 360):
            return None
        return window, width.value, height.value

    def _focused_game_chat(self):
        view = self.game_panel_view()
        if not view:
            return None
        window = view[0]
        classes = self._panel_property(window, b"WM_CLASS", 8) or ""
        if any(name.casefold() == "steam_app_2694490" or is_poe_executable(name) for name in classes.split("\0")):
            return window
        return None

    def _chat_keys_released(self, key):
        keys = (c.c_ubyte * 32)()
        self.x.query_keymap(self.display, keys)
        state = XkbState()
        failed = self.x.keyboard_state(self.display, XKB_CORE_KEYBOARD, c.byref(state))
        return not (failed or keys[key // 8] & (1 << (key % 8)) or state.mods & RELEVANT_MASK)

    def _chat_sequence(self, display):
        enter = self.x.keysym_to_keycode(display, NAMED_KEYSYMS[0x0D])
        shift = self.x.keysym_to_keycode(display, 0xFFE1)
        if not (enter and shift):
            return ()
        state = XkbState()
        self.x.keyboard_state(display, XKB_CORE_KEYBOARD, c.byref(state))
        keys = [(enter, 0)]
        for char in HIDEOUT_COMMAND:
            binding = self._resolve_hotkey(display, 0, SYMBOL_KEY + ord(char))
            if binding is None or binding[1] & ~SHIFT_MASK:
                return ()
            key, mask = binding
            if char.isalpha() and state.locked_mods & LOCK_MASK:
                mask ^= SHIFT_MASK
            keys.append((key, shift if mask else 0))
        keys.append((enter, 0))
        return keys

    def _send_hideout(self, target, display, root, grabbed):
        sequence = self._chat_sequence(display)
        if not sequence:
            return
        events = []
        for key, shift in sequence:
            events.extend(((shift, True),) if shift else ())
            events.extend(((key, True), (key, False)))
            events.extend(((shift, False),) if shift else ())
        self._fake_keys(target, display, root, grabbed, {(key, SHIFT_MASK if shift else 0) for key, shift in sequence},
                        events)

    def allow_item_copy(self):
        self.item_copy_ready.set()

    def set_price_close(self, active):
        self.price_close_active = bool(active)

    def return_to_game(self):
        """The price window of an item from the game closed while it held the keyboard: ask the window manager to
        give the game its keyboard back, as a taskbar click would."""
        game = self.last_game
        if not game or self._focused_game_chat() == game:
            return
        atom = self.x.intern_atom(self.display, b"_NET_ACTIVE_WINDOW", 0)
        if not atom:
            return
        event = XEvent()
        message = event.xclient
        message.type = CLIENT_MESSAGE
        message.window = game
        message.message_type = atom
        message.format = 32
        message.data[:] = (2, 0, 0, 0, 0)  # source: pager
        self.x.send_event(self.display, self.root, 0, SUBSTRUCTURE_REDIRECT_MASK | SUBSTRUCTURE_NOTIFY_MASK,
                          c.byref(event))
        self.x.flush(self.display)

    def clipboard_sequence(self):
        return None  # X11 has no copy counter: the guide compares the copied text instead

    def item_copy_busy(self):
        return self.item_copy_state

    def _copy_game_item(self, target, display, root, grabbed):
        self.last_game = target
        control = self.x.keysym_to_keycode(display, 0xFFE3)  # Control_L
        letter = self.x.keysym_to_keycode(display, 0x63)  # c
        if control and letter:
            # The game copies the item under the mouse on Ctrl+C.
            self._fake_keys(target, display, root, grabbed, {(letter, CONTROL_MASK)},
                            ((control, True), (letter, True), (letter, False), (control, False)))

    def _fake_keys(self, target, display, root, grabbed, used, events):
        # Some user bindings can match the keys we're generating. Keep them out of the
        # event sequence and restore the same passive grabs before releasing the X server.
        suspended = {ident: binding for ident, binding in grabbed.items() if binding in used}
        self.x.grab_server(display)
        released = False
        try:
            # Use the connection holding the grab, since all other X clients are blocked here.
            if self._panel_property(root, b"_NET_ACTIVE_WINDOW", 32, display=display) != target:
                return
            if suspended:
                self._ungrab(display, root, suspended)
                released = True
            for key, down in events:
                self.x.fake_key(display, key, down, 0)
        finally:
            if released:
                for keycode, mask in suspended.values():
                    for extra in LOCK_VARIANTS:
                        self.x.grab_key(display, keycode, mask | extra, root, 1, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC)
            self.x.ungrab_server(display)
            self.x.flush(display)

    def capture_game_panel_headers(self, view):
        window, width, height = view
        height = game_panel_header_height(height)
        pixels = self._capture_game_region(window, 0, 0, width, height)
        return panel_bitmap(width, height, pixels) if pixels else None

    def capture_game_boss_header(self, view):
        window, width, height = view
        if self._panel_property(self.root, b"_NET_ACTIVE_WINDOW", 32) != window:
            return None
        x, y, width, height = game_boss_header_region(width, height)
        pixels = self._capture_game_region(window, x, y, width, height)
        return (width, height, pixels) if pixels else None

    def _capture_game_region(self, window, x, y, width, height):
        image = self.x.get_image(self.display, window, x, y, width, height, ALL_PLANES, ZPIXMAP)
        if not image:
            return None
        try:
            source = image.contents
            if (source.bits_per_pixel, source.byte_order, source.bytes_per_line) != (32, 0, width * 4):
                return None
            return c.string_at(source.data, width * height * 4)
        finally:
            IMAGE_DESTROY(image.contents.funcs[1])(image)

    def read_game_panel_headers(self, bitmap):
        return self._ocr_game_header(bitmap)

    def _ocr_game_header(self, bitmap, *args):
        try:
            output = subprocess.run([self._panel_ocr, "stdin", "stdout", "--psm", "11", *args],
                                    input=bitmap, capture_output=True, timeout=3, check=True)
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
            raise OSError("Tesseract could not read the game panel headers") from error
        return output.stdout.decode("utf-8", "replace")

    def read_game_boss_header(self, bitmap):
        if not self._panel_ocr:
            return ""
        width, height = struct.unpack_from("<ii", bitmap, 18)
        lines = {}
        for row in DictReader(StringIO(self._ocr_game_header(bitmap, "tsv")), delimiter="\t"):
            if row.get("level") == "5" and (word := (row.get("text") or "").strip()):
                key = row["block_num"], row["par_num"], row["line_num"]
                left, top, size, tall = (int(row[field]) for field in ("left", "top", "width", "height"))
                lines.setdefault(key, []).append((left, top, left + size, top + tall, word))
        return "\n".join(" ".join(word[-1] for word in words) for words in lines.values()
                         if .38 * width <= (words[0][0] + words[-1][2]) / 2 <= .62 * width
                         and (words[0][1] + words[0][3]) / 2 <= abs(height) * .8)

    def stop_game_panel_reader(self):
        pass  # the individual OCR request has a timeout

    def place(self, hwnd, x, y, width, height):
        hwnd.geometry(f"{width}x{height}+{x}+{y}")

    def move_child(self, widget, x, y):
        """Tk moves the child itself once the window manager has applied the new size."""

    def style_dialog(self, window, *, palette=None):
        """Window decorations belong to the desktop on Linux."""

    def style_popup(self, window, *, border=None):
        """Popup corners belong to the compositor on Linux."""

    def repaint_changed_only(self, window):
        """X11 keeps a window's content on resize through bit gravity; nothing to change."""

    # Input --------------------------------------------------------------------------------

    def _shape(self, xid, kind, rectangles):
        if not self.x.shape_rectangles:
            if not self._shape_warned:
                logging.warning("libXext fehlt: Spielmodus ohne Klickdurchlässigkeit.")
                self._shape_warned = True
            return
        if rectangles is None:
            self.x.shape_mask(self.display, xid, kind, 0, 0, 0, SHAPE_SET)
        else:
            boxes = (XRectangle * max(1, len(rectangles)))()
            for box, (left, top, right, bottom) in zip(boxes, rectangles):
                box.x, box.y = max(-32768, left), max(-32768, top)
                box.width, box.height = max(0, right - left), max(0, bottom - top)
            self.x.shape_rectangles(self.display, xid, kind, 0, 0, boxes, len(rectangles), SHAPE_SET, UNSORTED)
        self.x.flush(self.display)

    def set_input_region(self, window, rectangles):
        """Mouse input only inside the rectangles (window coordinates); None: whole window."""
        self._shape(self._xid(window), SHAPE_INPUT, rectangles)

    def set_click_mode(self, window, enabled, *, no_activate=False, alpha=255, owner=None, capture=False):
        self.set_opacity(window, alpha)
        # Play mode starts without input; the guide's InputRegion then adds its buttons.
        self.set_input_region(window, () if enabled else None)

    def set_desktop_mode(self, window):
        self.mirror_close(window)
        window.attributes("-alpha", 1)
        self.set_input_region(window, None)

    def set_opacity(self, window, alpha):
        mirror = self.mirrors.get(str(window))
        if mirror is not None:
            # The visible picture is the mirror; the Tk window stays practically invisible.
            self._mirror_opacity(mirror, alpha)
            alpha = MIRROR_HIDDEN_ALPHA
        window.attributes("-alpha", alpha / 255)

    # See-through background under XWayland -------------------------------------------------
    #
    # Tk windows have no alpha channel and XWayland ignores window shapes for drawing. Like
    # Electron apps (e.g. Exiled Exchange), the guide therefore shows its picture in an X11
    # window with a 32-bit ARGB visual: the Tk window keeps position, input region and hotkeys
    # but is practically invisible; the mirror above it takes no input and shows the Tk picture
    # with the TRANSPARENT colour (#010101) as alpha 0, like the colour key on Windows.

    @property
    def transparent_background(self):
        """True when a 32-bit ARGB visual and the Shape extension (input pass-through) exist."""
        if self._argb is None:
            info = XVisualInfo()
            screen = self.x.default_screen(self.display)
            found = self.x.match_visual_info(self.display, screen, 32, TRUE_COLOR, c.byref(info))
            self._argb = info if found and info.visual else False
        return bool(self._argb) and bool(self.x.shape_rectangles)

    def _mirror_opacity(self, mirror, alpha):
        if mirror["alpha"] == alpha:
            return
        value = (c.c_ulong * 1)(min(0xFFFFFFFF, round(alpha / 255 * 0xFFFFFFFF)))
        atom = self.x.intern_atom(self.display, b"_NET_WM_WINDOW_OPACITY", 0)
        self.x.change_property(self.display, mirror["window"], atom, XA_CARDINAL, 32, 0, value, 1)
        mirror["alpha"] = alpha

    def _create_mirror(self):
        if not self.transparent_background:
            raise OSError("Kein 32-Bit-ARGB-Visual oder keine Shape-Erweiterung verfügbar.")
        visual = self._argb.visual
        attributes = XSetWindowAttributes()
        attributes.colormap = self.x.create_colormap(self.display, self.root, visual, 0)
        attributes.background_pixel = 0
        attributes.border_pixel = 0
        attributes.override_redirect = 1
        mask = CW_BACK_PIXEL | CW_BORDER_PIXEL | CW_OVERRIDE_REDIRECT | CW_COLORMAP
        window = self.x.create_window(self.display, self.root, 0, 0, 1, 1, 0, 32, 1, visual, mask,
                                      c.byref(attributes))
        if not window:
            raise OSError("ARGB-Fenster konnte nicht angelegt werden.")
        self._shape(window, SHAPE_INPUT, ())  # every click goes through to the Tk window or the game
        gc = self.x.create_gc(self.display, window, 0, None)
        return {"window": window, "gc": gc, "geometry": None, "mapped": False, "alpha": None, "picture": None}

    def mirror_update(self, window, alpha=255, translucent=None):
        """Copy the Tk window's current picture into its ARGB mirror. Returns False if not possible.

        translucent: {(r, g, b) of a key colour: ((r, g, b), alpha 0-255)} for half-transparent areas.
        """
        key = str(window)
        mirror = self.mirrors.get(key)
        if mirror is None:
            mirror = self.mirrors[key] = self._create_mirror()
            window.attributes("-alpha", MIRROR_HIDDEN_ALPHA / 255)
        self._mirror_opacity(mirror, alpha)
        # No update_idletasks: BackgroundMirror calls this from an idle callback after queued redraws.
        geometry = window.winfo_rootx(), window.winfo_rooty(), window.winfo_width(), window.winfo_height()
        if geometry[2] < 2 or geometry[3] < 2:
            return False
        translucent = dict(translucent or {})
        if geometry != mirror["geometry"] or translucent != mirror.get("translucent"):
            if geometry != mirror["geometry"]:
                self.x.move_resize(self.display, mirror["window"], *geometry)
                # XWayland may only pick up the input region of a mapped, current-size surface.
                self._shape(mirror["window"], SHAPE_INPUT, ())
            mirror["geometry"] = geometry
            mirror["translucent"] = translucent
            mirror["picture"] = None
        before = len(self.errors)
        image = self.x.get_image(self.display, self._xid(window), 0, 0, geometry[2], geometry[3], ALL_PLANES, ZPIXMAP)
        if not image or len(self.errors) > before:
            return False
        try:
            source = image.contents
            if source.bits_per_pixel != 32:
                raise OSError(f"Nicht unterstütztes Pixelformat: {source.bits_per_pixel} Bit")
            stride = source.bytes_per_line
            pixels = c.string_at(source.data, stride * source.height)
            alpha_index = 3 if source.byte_order == 0 else 0
        finally:
            IMAGE_DESTROY(image.contents.funcs[1])(image)
        if not mirror["mapped"]:
            self.x.map_raised(self.display, mirror["window"])
            mirror["mapped"] = True
            # X keeps no pixels of an unmapped window: draw only after mapping. Before, the first picture
            # (and the one after hiding) went into the unmapped mirror and a still HUD stayed empty.
            mirror["picture"] = None
            # Set the click-through again once the surface exists: XWayland may ignore an input
            # region set before mapping, then the mirror would swallow clicks now and then.
            self.x.sync(self.display, 0)
            self._shape(mirror["window"], SHAPE_INPUT, ())
        if pixels != mirror["picture"]:
            mirror["picture"] = pixels
            argb = color_key_to_alpha(pixels, alpha_index, translucent=translucent)
            buffer = (c.c_char * len(argb)).from_buffer(argb)
            target = self.x.create_image(self.display, self._argb.visual, 32, ZPIXMAP, 0, buffer,
                                         geometry[2], geometry[3], 32, stride)
            if not target:
                return False
            try:
                self.x.put_image(self.display, mirror["window"], mirror["gc"], target, 0, 0, 0, 0,
                                 geometry[2], geometry[3])
            finally:
                target.contents.data = None  # Python owns the pixels
                IMAGE_DESTROY(target.contents.funcs[1])(target)
        self.x.flush(self.display)
        return True

    # System tray -------------------------------------------------------------------------
    # Desktops without a window list for the guide (it has no taskbar entry on Linux) still show
    # this icon: XFCE, MATE, Cinnamon and LXQt directly, KDE Plasma through xembedsniproxy and
    # GNOME with the AppIndicator extension.

    def show_tray_icon(self, root, image, activate, menu, *, icon=None):
        """Dock an icon in the system tray. Left click calls activate(), right click menu(x_root, y_root).

        Waits for a tray to appear and docks again when the tray restarts.
        """
        factor = max(1, max(image.width(), image.height()) // TRAY_ICON_SOURCE)
        picture = image.subsample(factor)
        source = min(picture.width(), picture.height())
        rgba = bytearray()
        for y in range(source):
            for x in range(source):
                rgba += bytes((*picture.get(x, y), 0 if picture.transparency_get(x, y) else 255))
        self.tray = {"root": root, "activate": activate, "menu": menu, "rgba": rgba, "source": source,
                     "window": 0, "manager": 0, "argb": False, "gc": None, "size": (24, 24), "checked": 0.0}
        self._tray_poll()

    def _tray_dock(self):
        tray = self.tray
        tray["checked"] = time.monotonic()
        screen = self.x.default_screen(self.display)
        selection = self.x.intern_atom(self.display, f"_NET_SYSTEM_TRAY_S{screen}".encode(), 0)
        manager = self.x.selection_owner(self.display, selection) if selection else 0
        if not manager or manager == tray["manager"]:
            tray["manager"] = manager
            return
        tray["manager"] = manager
        if not tray["window"]:
            self._create_tray_window(manager)
        opcode = self.x.intern_atom(self.display, b"_NET_SYSTEM_TRAY_OPCODE", 0)
        event = XEvent()
        message = event.xclient
        message.type = CLIENT_MESSAGE
        message.window = manager
        message.message_type = opcode
        message.format = 32
        message.data[:] = (0, SYSTEM_TRAY_REQUEST_DOCK, tray["window"], 0, 0)
        self.x.send_event(self.display, manager, 0, 0, c.byref(event))
        self.x.flush(self.display)

    def _create_tray_window(self, manager):
        tray = self.tray
        wants_argb = self._read_cardinal(manager, b"_NET_SYSTEM_TRAY_VISUAL") is not None
        tray["argb"] = wants_argb and self.transparent_background
        attributes = XSetWindowAttributes()
        attributes.event_mask = EXPOSURE_MASK | BUTTON_PRESS_MASK | STRUCTURE_NOTIFY_MASK
        if tray["argb"]:
            visual = self._argb.visual
            attributes.colormap = self.x.create_colormap(self.display, self.root, visual, 0)
            mask, depth = CW_BACK_PIXEL | CW_BORDER_PIXEL | CW_COLORMAP | CW_EVENT_MASK, 32
        else:
            # Same depth as the tray: show its background around the shaped icon.
            attributes.background_pixmap = PARENT_RELATIVE
            visual, mask, depth = None, CW_BACK_PIXMAP | CW_EVENT_MASK, 0
        window = self.x.create_window(self.display, self.root, 0, 0, *tray["size"], 0, depth, 1, visual, mask,
                                      c.byref(attributes))
        tray["window"] = window
        tray["gc"] = self.x.create_gc(self.display, window, 0, None)
        info = (c.c_long * 2)(0, XEMBED_MAPPED)
        xembed = self.x.intern_atom(self.display, b"_XEMBED_INFO", 0)
        self.x.change_property(self.display, window, xembed, xembed, 32, 0, info, 2)
        name = "Buildschmiede Runbook".encode()
        self.x.change_property(self.display, window, self.x.intern_atom(self.display, b"_NET_WM_NAME", 0),
                               self.x.intern_atom(self.display, b"UTF8_STRING", 0), 8, 0, name, len(name))

    def _read_cardinal(self, window, name):
        atom = self.x.intern_atom(self.display, name, 1)
        if not atom:
            return None
        kind, form, count, remaining, data = c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(), c.c_void_p()
        status = self.x.get_property(self.display, window, atom, 0, 1, 0, 0, c.byref(kind), c.byref(form),
                                     c.byref(count), c.byref(remaining), c.byref(data))
        try:
            if status != 0 or not data.value or not count.value or form.value != 32:
                return None
            return c.cast(data, c.POINTER(c.c_ulong))[0]
        finally:
            if data.value:
                self.x.free(data)

    def _tray_poll(self):
        tray = self.tray
        if tray is None or not self.display:
            return
        try:
            event = XEvent()
            while self.x.pending(self.display):
                self.x.next_event(self.display, c.byref(event))
                self._tray_event(event)
            if time.monotonic() - tray["checked"] >= TRAY_CHECK_S or not tray["checked"]:
                self._tray_dock()
        finally:
            if self.tray is tray:
                tray["root"].after(TRAY_POLL_MS, self._tray_poll)

    def _tray_event(self, event):
        tray = self.tray
        if event.type == BUTTON_PRESS and event.xbutton.window == tray["window"]:
            button = event.xbutton
            if button.button == 1:
                tray["activate"]()
            elif button.button == 3:
                tray["menu"](button.x_root, button.y_root)
        elif event.type == EXPOSE and event.xexpose.window == tray["window"] and not event.xexpose.count:
            self._draw_tray_icon()
        elif event.type == CONFIGURE_NOTIFY and event.xconfigure.window == tray["window"]:
            size = event.xconfigure.width, event.xconfigure.height
            if size != tray["size"]:
                tray["size"] = size
                self._draw_tray_icon()
        elif (event.type == REPARENT_NOTIFY and event.xreparent.window == tray["window"]
              and event.xreparent.parent == self.root):
            tray["manager"] = 0  # The tray went away; dock again once one runs.

    def _draw_tray_icon(self):
        tray = self.tray
        width, height = tray["size"]
        size = max(1, min(width, height))
        rgba = scale_icon(tray["rgba"], tray["source"], size)
        alpha_index = 3 if self.x.image_byte_order(self.display) == 0 else 0
        pixels = icon_pixels(rgba, alpha_index, tray["argb"])
        screen = self.x.default_screen(self.display)
        visual = self._argb.visual if tray["argb"] else self.x.default_visual(self.display, screen)
        depth = 32 if tray["argb"] else self.x.default_depth(self.display, screen)
        buffer = (c.c_char * len(pixels)).from_buffer(pixels)
        image = self.x.create_image(self.display, visual, depth, ZPIXMAP, 0, buffer, size, size, 32, size * 4)
        if not image:
            return
        offset = (width - size) // 2, (height - size) // 2
        try:
            self.x.put_image(self.display, tray["window"], tray["gc"], image, 0, 0, *offset, size, size)
        finally:
            image.contents.data = None  # Python owns the pixels
            IMAGE_DESTROY(image.contents.funcs[1])(image)
        if not tray["argb"] and self.x.shape_rectangles:
            self._shape(tray["window"], SHAPE_BOUNDING, opaque_rows(rgba, size, offset))
        self.x.flush(self.display)

    def mirror_hide(self, window):
        mirror = self.mirrors.get(str(window))
        if mirror is not None and mirror["mapped"]:
            self.x.unmap_window(self.display, mirror["window"])
            mirror["mapped"] = False
            mirror["picture"] = None
            self.x.flush(self.display)

    def mirror_close(self, window, alpha=None):
        """Remove the mirror; the Tk window becomes visible again (alpha 0–255 or unchanged)."""
        mirror = self.mirrors.pop(str(window), None)
        if mirror is None or not self.display:
            return
        self.x.free_gc(self.display, mirror["gc"])
        self.x.destroy_window(self.display, mirror["window"])
        self.x.flush(self.display)
        if alpha is not None:
            try:
                window.attributes("-alpha", alpha / 255)
            except Exception:
                pass

    def stack_below(self, window, target, rect):
        self.place(window, *rect)
        window.lower(target)

    def set_wheel_target(self, owner, rect, exclude=None, *, hover_window=None):
        # Wheel forwarding in play mode is not available on X11 yet; F9 enables scrolling.
        self.wheel_target = (owner, rect, exclude) if rect is not None else None

    # Global hotkeys -----------------------------------------------------------------------

    def start_hotkeys(self, queue):
        self.queue = queue
        self.worker = Thread(target=self._hotkeys, args=(queue,), daemon=True)
        self.worker.start()

    def configure_hotkeys(self, bindings, *, strict=False):
        if strict:
            self.hotkey_updates.apply(dict(bindings))
        else:
            self.extra_hotkeys = dict(bindings)

    def controller_buttons(self):
        return None  # see controller_hotkeys

    def _resolve_hotkey(self, display, flags, virtual_key):
        keysym = x_keysym(virtual_key)
        keycode = self.x.keysym_to_keycode(display, keysym)
        mask = x_modifiers(flags)
        if virtual_key < SYMBOL_KEY:
            return (keycode, mask) if keycode else None
        state = XkbState()
        self.x.keyboard_state(display, XKB_CORE_KEYBOARD, c.byref(state))
        low, high = c.c_int(), c.c_int()
        self.x.display_keycodes(display, c.byref(low), c.byref(high))
        level3 = (self.x.keysym_to_modifiers(display, XK_ISO_LEVEL3_SHIFT)
                  or self.x.keysym_to_modifiers(display, XK_MODE_SWITCH))
        for level in range(4 if level3 else 2):
            for code in range(low.value, high.value + 1):
                if self.x.keycode_to_keysym(display, code, state.group, level) == keysym:
                    shift = SHIFT_MASK if level % 2 else 0
                    return code, mask | shift | (level3 if level >= 2 else 0)
        return None

    def _grab(self, display, root, bindings, *, current=None, previous=None, strict=False):
        current = current or {}
        previous = previous or {}
        existing = set(current.values())
        grabbed, seen = {}, set()
        for ident, raw in bindings.items():
            changed = strict and previous.get(ident) != raw
            try:
                binding = self._resolve_hotkey(display, *raw)
            except ValueError:
                binding = None
            if binding is None or binding in seen:
                reason = "layout" if binding is None else "duplicate"
                if changed or strict and reason == "duplicate":
                    self._ungrab(display, root, {key: value for key, value in grabbed.items() if value not in existing})
                    raise HotkeyRegistrationError(reason, ident)
                logging.warning("Hotkey %s wird auf dieser Tastatur übersprungen (%s).", ident, reason)
                continue
            seen.add(binding)
            if binding in existing:
                grabbed[ident] = binding
                continue
            keycode, mask = binding
            before = len(self.errors)
            for extra in LOCK_VARIANTS:
                self.x.grab_key(display, keycode, mask | extra, root, 1, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC)
            self.x.sync(display, 0)
            if any(code == BAD_ACCESS for owner, code in self.errors[before:] if owner == display):
                self._ungrab(display, root, {ident: binding})
                if changed:
                    self._ungrab(display, root, {key: value for key, value in grabbed.items() if value not in existing})
                    raise HotkeyRegistrationError("busy", ident)
                logging.warning("Hotkey %s ist bereits von einem anderen Programm belegt.", ident)
                continue
            grabbed[ident] = binding
        remaining = set(grabbed.values())
        self._ungrab(display, root, {key: binding for key, binding in current.items() if binding not in remaining})
        return grabbed

    def _ungrab(self, display, root, grabbed):
        for keycode, mask in grabbed.values():
            for extra in LOCK_VARIANTS:
                self.x.ungrab_key(display, keycode, mask | extra, root)
        self.x.sync(display, 0)

    def _sync_price_close(self, display, root, grab, bindings):
        """Grab Escape while a price window is open and the game is in front: it closes the window and the game does
        not see it. In the Runbook's own windows Tk takes Escape, so a field or a dropdown closes first.
        Returns the grab (keycode, 0), () while another program holds Escape, or None."""
        wanted = (self.price_close_active and (0, PRICE_CLOSE_KEY) not in (bindings or {}).values()
                  and self._focused_game_chat() is not None)
        if wanted and grab is None:
            keycode = self.x.keysym_to_keycode(display, NAMED_KEYSYMS[PRICE_CLOSE_KEY])
            if not keycode:
                return ()
            before = len(self.errors)
            for extra in LOCK_VARIANTS:
                self.x.grab_key(display, keycode, extra, root, 1, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC)
            self.x.sync(display, 0)
            if any(code == BAD_ACCESS for owner, code in self.errors[before:] if owner == display):
                self._ungrab(display, root, {PRICE_CLOSE_ACTION: (keycode, 0)})
                return ()
            return keycode, 0
        if not wanted and grab is not None:
            if grab:
                self._ungrab(display, root, {PRICE_CLOSE_ACTION: grab})
            return None
        return grab

    @staticmethod
    def _key_event(queue, grabbed, held, kind, keycode, state, *, hideout=None, item_copy=None):
        if kind == KEY_RELEASE:
            # Modifiers may already be up when the key is released: match the key alone.
            held.difference_update(ident for ident, (code, _) in grabbed.items() if code == keycode)
            return
        for ident, binding in grabbed.items():
            if binding == (keycode, state & RELEVANT_MASK) and ident not in held:
                held.add(ident)
                if ident == HIDEOUT_ACTION and hideout is not None:
                    hideout.press(keycode)
                elif ident == ITEM_CHECK_ACTION and item_copy is not None and item_copy.press(keycode):
                    # In game the item under the mouse comes along: the guide notes the clipboard, then the game copies.
                    queue.put(ITEM_COPY_ACTION)
                else:
                    queue.put(ident)

    def _hotkeys(self, queue):
        display = self.x.open_display(None)
        if not display:
            logging.warning("Globale Hotkeys nicht verfügbar: keine zweite X-Verbindung.")
            return
        root = self.x.default_root(display)
        supported = c.c_int()
        self.x.detectable_repeat(display, 1, c.byref(supported))  # held keys: one press, one release
        bindings, grabbed, held = None, {}, set()
        hideout = HideoutHotkey(self._focused_game_chat, self._chat_keys_released,
                               lambda target: self._send_hideout(target, display, root, grabbed))
        item_copy = HideoutHotkey(self._focused_game_chat, self._chat_keys_released,
                                  lambda target: self._copy_game_item(target, display, root, grabbed),
                                  self.item_copy_ready, ITEM_COPY_WAIT)
        event = XEvent()
        close_grab = None  # Escape while a price window is open, see _sync_price_close
        try:
            while not self.stop.is_set():
                requested, result = self.hotkey_updates.take()
                wanted = self.extra_hotkeys if result is None else requested
                if wanted != bindings:
                    try:
                        grabbed = self._grab(display, root, wanted, current=grabbed, previous=bindings, strict=result is not None)
                    except HotkeyRegistrationError as error:
                        result.set_exception(error)
                        result = None
                    else:
                        held, bindings = set(), wanted
                if result is not None:
                    self.extra_hotkeys = wanted
                    result.set_result(None)
                grab = self._sync_price_close(display, root, close_grab, bindings)
                if grab and grab != close_grab:
                    held.discard(PRICE_CLOSE_ACTION)  # its last release may have gone to the game
                close_grab = grab
                keys = {**grabbed, PRICE_CLOSE_ACTION: close_grab} if close_grab else grabbed
                while self.x.pending(display):
                    self.x.next_event(display, c.byref(event))
                    if event.type not in (KEY_PRESS, KEY_RELEASE):
                        continue
                    self._key_event(queue, keys, held, event.type, event.xkey.keycode, event.xkey.state,
                                    hideout=hideout if self.game_chat_hotkey else None,
                                    item_copy=item_copy if self.game_chat_hotkey else None)
                if HIDEOUT_ACTION in grabbed:
                    hideout.poll()
                else:
                    hideout.pending = None
                if ITEM_CHECK_ACTION in grabbed:
                    item_copy.poll()
                else:
                    item_copy.pending = None
                self.item_copy_state = item_copy.pending is not None
                self.stop.wait(.02)
        finally:
            self._ungrab(display, root, {**grabbed, PRICE_CLOSE_ACTION: close_grab} if close_grab else grabbed)
            self.x.close_display(display)

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join(timeout=.3)
        for mirror in self.mirrors.values():
            if self.display:
                self.x.destroy_window(self.display, mirror["window"])
        self.mirrors.clear()
        if self.tray is not None and self.tray["window"] and self.display:
            self.x.destroy_window(self.display, self.tray["window"])
        self.tray = None
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None
        if self.display:
            self.x.close_display(self.display)
            self.display = None
