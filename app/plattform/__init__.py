"""Single place for operating-system decisions of the desktop guide.

The HUD talks to the operating system only through the object returned by
``create_native_overlay()``:

- ``plattform/windows.py``: ``WindowsOverlay`` (Win32).
- ``plattform/linux.py``: ``LinuxOverlay`` (X11, also XWayland under Wayland desktops).
- ``plattform/macos.py``: ``MacOverlay`` (AppKit and Carbon).
- Any other system runs without a native backend (``None``): opaque HUD without click-through.

Backends set ``color_key``. Only a colour-key backend (Windows) can make the HUD
background see-through; the HUD then uses separate click-target and backdrop windows.
Without a colour key the HUD keeps an opaque background, and the backend limits mouse
input to the buttons through ``set_input_region``. macOS has no input region either: its backend
lets the mouse through until the pointer reaches one of these buttons.

``window_origin`` and ``place_window`` (with ``frame_origin`` and ``frame_offset``) need no backend
object: KWin under Wayland frames X11 windows without reparenting them. A window with a title bar takes a
position it writes back from ``window_origin`` and is placed through ``place_window``.

Further platform specific spots outside this package:
- ``server._steam_paths`` / ``server.find_client_log``: Steam and Proton locations of Client.txt.
- ``server.GuideServer``: socket reuse differs between Windows and other systems.
- ``Windows/``, ``Linux/`` and ``Mac/`` in the project folder: starters, release manifests and packaging.
"""

from __future__ import annotations

from functools import lru_cache
import logging
import os
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
from typing import Protocol

IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"
APP_USER_MODEL_ID = "Bildschmiede.PoE2Companion"
CLIPBOARD_IMAGE_MAX_PIXELS = 40_000_000
CLIPBOARD_IMAGE_MAX_BYTES = 160 * 1024 * 1024
CLIPBOARD_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class NativeOverlay(Protocol):
    """Methods and attributes the HUD uses on the native backend."""

    color_key: bool  # True: TRANSPARENT pixels of the HUD are not drawn and let clicks through

    def claim(self) -> bool: ...  # single-instance handover, False: another guide takes over
    def close(self) -> None: ...
    def recovery_requested(self) -> bool: ...
    def hwnd(self, window): ...  # opaque handle, only passed back to this backend
    def dpi_for_window(self, hwnd) -> int: ...  # 0: let Tk decide
    def pointer(self) -> tuple[int, int] | None: ...
    def mouse_button_held(self) -> bool: ...  # left or right button, also over window frames
    # capture=True: screen recorders such as OBS's window capture list the window (HUD, speedrun timer).
    def set_click_mode(self, window, enabled, *, no_activate=False, alpha=255, owner=None,
                       capture=False) -> None: ...
    def set_desktop_mode(self, window) -> None: ...
    def set_input_region(self, window, rectangles) -> None: ...  # None: whole window takes input
    # Optional (Linux): transparent_background, mirror_update(window, alpha), mirror_hide(window)
    # and mirror_close(window, alpha) show the HUD see-through via an ARGB mirror window;
    # see poe2_overlay_controls.BackgroundMirror.
    # Optional: show_tray_icon(root, image, activate, menu, *, icon=None) docks a tray icon with show and quit:
    # on Linux from image, since the guide has no taskbar entry there, on Windows from the .ico file icon.
    def requested_commands(self) -> tuple[str, ...]: ...  # "settings", "quit" from a second start (Windows)
    def set_jump_list(self, tasks, *, icon=None) -> None: ...  # taskbar button tasks: (title, program, args)
    def set_opacity(self, window, alpha) -> None: ...
    def clipboard_images(self, window) -> tuple[bytes, ...]: ...  # PNG payloads, () for ordinary text
    def stack_below(self, window, target, rect) -> None: ...
    def set_wheel_target(self, owner, rect, exclude=None, *, hover_window=None) -> None: ...
    def start_hotkeys(self, queue) -> None: ...
    def configure_hotkeys(self, bindings, *, strict=False) -> None: ...
    controller_hotkeys: bool  # controller combinations (poe2_hotkeys.PAD_KEY) work as hotkeys; Windows: XInput
    def controller_buttons(self) -> int | None: ...  # held controller buttons for the options, None: no controller
    game_chat_hotkey: bool  # keys can be sent to the focused game (/hideout, item copy)
    def allow_item_copy(self) -> None: ...  # the guide noted the clipboard: send the game's Ctrl+C now
    def clipboard_sequence(self) -> int | None: ...  # changes with every copy, None: compare the text
    def item_copy_busy(self) -> bool: ...  # still waiting for the player's keys or trying the copy again
    # A price window is open: Escape with the game in front (Windows: any other program, and B on a controller)
    # sends poe2_hotkeys.PRICE_CLOSE_ACTION.
    def set_price_close(self, active) -> None: ...
    def return_to_game(self) -> None: ...  # a price window that held the keyboard closed: the game gets it back
    def style_dialog(self, window, *, palette=None) -> None: ...
    def style_popup(self, window, *, border=None) -> None: ...  # rounded corners of a borderless popup menu
    def repaint_changed_only(self, window) -> None: ...  # no full repaint of a window on each size change
    def display_bounds(self, window) -> tuple[int, int, int, int]: ...
    def work_area(self, *, rect=None, point=None, full_monitor=False): ...
    def positioned_at(self, hwnd): ...
    # (x, y, width, height, B-G-R-0 pixels) of a window without colour key and alpha, or None (OBS browser source).
    def window_pixels(self, window): ...
    def place(self, hwnd, x, y, width, height) -> None: ...
    def move_child(self, widget, x, y) -> None: ...  # at once, ahead of Tk's next layout pass
    game_panel_detection: bool
    def game_panel_view(self): ...
    def capture_game_panel_headers(self, view) -> bytes | tuple[bytes, int] | None: ...
    def read_game_panel_headers(self, image: bytes | tuple[bytes, int]) -> str: ...
    boss_fight_detection: bool
    def capture_game_boss_header(self, view) -> tuple[int, int, bytes] | None: ...
    def read_game_boss_header(self, bitmap: bytes) -> str: ...
    def stop_game_panel_reader(self) -> None: ...


def clipboard_image_png(data):
    """Return PNG for a clipboard image, checking its size before Tk decodes it."""
    if len(data) > CLIPBOARD_IMAGE_MAX_BYTES:
        raise ValueError("Clipboard image is too large")
    if data.startswith(b"\xff\xd8\xff"):
        from .clipboard_jpeg import jpeg_to_png
        data = jpeg_to_png(data, CLIPBOARD_IMAGE_MAX_PIXELS)
    if len(data) < 33 or not data.startswith(PNG_SIGNATURE + b"\x00\x00\x00\x0dIHDR"):
        raise ValueError("Unsupported clipboard image")
    width, height = struct.unpack_from(">II", data, 16)
    if not width or not height or width * height > CLIPBOARD_IMAGE_MAX_PIXELS:
        raise ValueError("Invalid clipboard image dimensions")
    offset = len(PNG_SIGNATURE)
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        offset += length + 12
        if offset > len(data):
            break
        if kind == b"IEND" and length == 0:
            return data[:offset]
    raise ValueError("Incomplete clipboard PNG")


def clipboard_image_files(paths):
    images = []
    remaining = CLIPBOARD_IMAGE_MAX_BYTES
    for path in map(Path, paths):
        if path.suffix.casefold() not in CLIPBOARD_IMAGE_SUFFIXES:
            continue
        if not path.is_file():
            raise ValueError("Clipboard image file is unavailable")
        size = path.stat().st_size
        if size > remaining:
            raise ValueError("Clipboard images are too large")
        with path.open("rb") as source:
            data = source.read(size + 1)
        if len(data) != size:
            raise ValueError("Clipboard image file changed while reading")
        png = clipboard_image_png(data)
        remaining -= max(len(data), len(png))
        if remaining < 0:
            raise ValueError("Clipboard images are too large")
        images.append(png)
    return tuple(images)


def game_panel_header_height(height, *, include_secondary_line=False):
    # Keep the title and the first line below it. The world and minimap can also show "Stash".
    return min(600, round(height * (.17 if include_secondary_line else .13)))


def game_boss_header_region(width, height):
    # Keep the crop centered and constrain its width by client height on wide displays.
    crop = min(round(width * .56), round(height * .96))
    return (width - crop) // 2, 0, crop, min(320, round(height * .145))


def is_poe2_window(title):
    title = title.strip().casefold()
    return title == "path of exile 2" or title.startswith(
        ("path of exile 2 - ", "path of exile 2 – ", "path of exile 2 [", "path of exile 2 ("))


def is_poe_executable(name):
    executable = name.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return executable.removesuffix(".exe") in {
        "pathofexile", "pathofexile_steam", "pathofexilesteam", "pathofexile_x64", "pathofexile_x64steam",
        "pathofexile2", "pathofexile2_steam", "pathofexile2steam", "pathofexile2_x64", "pathofexile2_x64steam",
    }


def panel_bitmap(width, height, pixels):
    """Wrap a top-down BGRA image for the platform OCR decoder."""
    header = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
    return header + struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0,
                                len(pixels), 0, 0, 0, 0) + pixels


@lru_cache(maxsize=1)
def _migrate_windows_profile(legacy: Path, profile: Path) -> Path:
    def ignore_update_downloads(directory, _names):
        # An older updater may still be running from this folder during the first launch.
        return ("update-downloads",) if Path(directory) == legacy else ()

    try:
        profile.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".profile-migration-", dir=profile.parent) as staging:
            staged_profile = Path(staging) / profile.name
            shutil.copytree(legacy, staged_profile, symlinks=True, ignore=ignore_update_downloads)
            staged_profile.rename(profile)
    except OSError as error:
        if not profile.is_dir():
            logging.getLogger(__name__).warning("Runbook-Profil konnte nicht übernommen werden: %s", error)
            return legacy
    return profile


def windows_profile_dir(*, migrate: bool = False) -> Path:
    root = Path(os.environ["LOCALAPPDATA"])
    profile = root / "Buildschmiede" / "PoE2-Companion"
    legacy = root / "Bildschmiede" / "PoE2-Companion"
    if not profile.is_dir() and legacy.is_dir():
        return _migrate_windows_profile(legacy, profile) if migrate else legacy
    return profile


def data_dir(base_dir: Path, installed: bool) -> Path:
    """User data folder: per-user app data for the installed build, otherwise next to the app."""
    if installed and IS_WINDOWS:
        return windows_profile_dir(migrate=True)
    if installed and IS_MAC:
        return Path.home() / "Library" / "Application Support" / "Buildschmiede" / "PoE2-Companion"
    if installed:
        # Packaged Linux builds follow the XDG base directory convention.
        root = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
        return Path(root) / "Buildschmiede" / "PoE2-Companion"
    return base_dir / "userdata"


def send_command(name: str) -> bool:
    """Hand "settings" or "quit" to the running Runbook (Windows jump list). False: none runs that listens."""
    if IS_WINDOWS:
        from plattform.windows_shell import send_command as send

        try:
            return send(name)
        except OSError:
            return False
    return False


def set_app_id() -> None:
    """Group the guide windows under its own taskbar icon."""
    if IS_WINDOWS:
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)


def pressed_key(event) -> tuple[str, str, int | None]:
    """(keysym, character, Win32 virtual-key code or None) of a Tk key event, as a hotkey field names the key."""
    if IS_WINDOWS:
        return event.keysym, event.char, event.keycode
    if IS_MAC:
        try:
            from plattform import macos
            return macos.pressed_key(event.keysym, event.char, event.keycode, macos.keyboard_layout())
        except OSError:
            pass
    return event.keysym, event.char, None


@lru_cache(maxsize=None)
def register_bundled_fonts(folder: Path) -> None:
    """Make bundled fonts available to this process before Tk chooses its fonts."""
    paths = tuple(sorted(folder.glob("*.ttf")))
    if not paths:
        return
    if IS_WINDOWS:
        from plattform.windows import register_private_fonts
    elif IS_LINUX:
        from plattform.linux import register_private_fonts
    elif IS_MAC:
        from plattform.macos import register_private_fonts
    else:
        return
    try:
        register_private_fonts(paths)
    except OSError as error:
        logging.warning("Mitgelieferte Schriften konnten nicht geladen werden: %s", error)


def frame_offset(window) -> tuple[int, int]:
    """(left, top) by which a mapped window lies inside a frame that Tk does not see.

    KWin under Wayland frames X11 windows without reparenting them: Tk reports such a window below its
    title bar, while geometry() places the frame. Subtract this from a read position before writing it
    back. Windows, reparenting window managers and windows without a frame give (0, 0).
    """
    if not IS_LINUX:
        return 0, 0
    from plattform.linux import frame_offset as linux_frame_offset
    return linux_frame_offset(window)


def frame_origin(window) -> tuple[int, int] | None:
    """Where geometry() would have to put a window that KWin frames without reparenting it, so that it
    stays where it is; None for any other window. It comes from the X server, because right after a
    request Tk still reports the requested position."""
    if not IS_LINUX:
        return None
    from plattform.linux import frame_origin as linux_frame_origin
    return linux_frame_origin(window)


def window_origin(window) -> tuple[int, int]:
    """The position to pass to geometry() so that a window with a title bar stays where it is.

    Use it instead of winfo_x()/winfo_y() wherever a read position is written back. Outside KWin's
    unreparented frames it is exactly (winfo_x(), winfo_y()).
    """
    return frame_origin(window) or (window.winfo_x(), window.winfo_y())


def place_window(window, x, y, width=None, height=None) -> None:
    """geometry() with a position, and with a size if given, for a window with a title bar.

    KWin under Wayland answers a request twice, and Tk waits for the first answer only. A late second one
    that arrives after the next geometry() but before Tk sends it puts the old position back in its place:
    the window then stays where it was or, as it grows, lands at the bottom of the screen. On KWin's frames
    the request therefore leaves at once; everywhere else this is geometry() alone.
    """
    window.geometry(f"+{x}+{y}" if width is None else f"{width}x{height}+{x}+{y}")
    if frame_origin(window) is not None:
        window.update_idletasks()


def create_native_overlay() -> NativeOverlay | None:
    if IS_WINDOWS:
        from plattform.windows import WindowsOverlay
        return WindowsOverlay()
    if IS_LINUX and os.environ.get("DISPLAY"):
        from plattform.linux import LinuxOverlay
        try:
            return LinuxOverlay()
        except OSError as error:
            logging.warning("X11-Anbindung nicht verfügbar, HUD läuft ohne Klickdurchlässigkeit: %s", error)
    if IS_MAC:
        try:
            from plattform.macos import MacOverlay
            return MacOverlay()
        except OSError as error:
            logging.warning("AppKit-Anbindung nicht verfügbar, HUD läuft ohne Klickdurchlässigkeit: %s", error)
    return None
