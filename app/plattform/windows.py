"""Win32 window styles, monitor DPI and global guide shortcuts."""

from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import logging
import os
import socket
import struct
import time
import zlib
from threading import Event, Thread
from types import SimpleNamespace

from plattform import (CLIPBOARD_IMAGE_MAX_BYTES, CLIPBOARD_IMAGE_MAX_PIXELS, PNG_SIGNATURE, clipboard_image_files,
                        clipboard_image_png, game_boss_header_region, game_panel_header_height, is_poe2_window,
                        is_poe_executable, panel_bitmap)
from .windows_panel_ocr import WindowsPanelOCR
from .windows_shell import CommandEvents, TrayIcon, set_jump_list
from poe2_hotkeys import HUD_HOTKEYS, timer_bindings  # noqa: F401  (re-exported for older imports)
from poe2_hotkeys import (HIDEOUT_ACTION, HIDEOUT_COMMAND, ITEM_CHECK_ACTION, ITEM_COPY_ACTION, ITEM_COPY_WAIT,
                         HideoutHotkey, HotkeyRegistrationError, HotkeyUpdates, KEYPAD_ENTER, PAD_KEY, PAD_KNOWN,
                         PAD_MASK, PAD_TRIGGERS, PRICE_CLOSE_ACTION, PRICE_CLOSE_KEY, PadPresses, SYMBOL_KEY,
                         pad_close_pressed)
from poe2_overlay_version import APP_NAME, BUILD, BUILD_LABEL, LEGACY_WINDOW_TITLES, running_guide_build


WM_MOUSEWHEEL = 0x020A
CF_DIB = 8
CF_HDROP = 15
CF_DIBV5 = 17
GUIDE_WINDOWS = LEGACY_WINDOW_TITLES | {APP_NAME, f"{APP_NAME} – Kampagne", f"{APP_NAME} – Endgame & Atlas"}
# Window classes of tooltips: Windows 11 caption buttons ("Schließen") and the common controls.
TOOLTIP_CLASSES = frozenset({"MicrosoftWindowsTooltip", "tooltips_class32"})
WINDOW_PIXELS_LIMIT = 3840 * 2160  # largest window the HUD's OBS browser source reads
# Hotkey id of Escape while a price window is open; the ids of the player's own shortcuts stay below it.
PRICE_CLOSE_IDENT = 0xBFFF


def _bind(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = args
    return function


def _dib_to_png(data):
    """Encode the padded BGR/BGRX rows used by Win32 screenshots."""
    if len(data) < 40:
        raise ValueError("Incomplete clipboard bitmap")
    header, width, height, planes, depth, compression = struct.unpack_from("<IiiHHI", data)
    if (header < 40 or header > len(data) or width <= 0 or not height or planes != 1
            or depth not in (24, 32) or compression not in (0, 3)):
        raise ValueError("Unsupported clipboard bitmap")
    rows = abs(height)
    if width * rows > CLIPBOARD_IMAGE_MAX_PIXELS:
        raise ValueError("Clipboard bitmap is too large")
    start = header
    if compression == 3:  # BI_BITFIELDS, with masks inside V4/V5 or after BITMAPINFOHEADER
        if len(data) < 52 or struct.unpack_from("<III", data, 40) != (0xFF0000, 0xFF00, 0xFF):
            raise ValueError("Unsupported clipboard bitmap colors")
        start = max(start, 52)
    stride = ((width * depth + 31) // 32) * 4
    if start + stride * rows > len(data):
        raise ValueError("Incomplete clipboard bitmap")
    step = depth // 8
    compressor = zlib.compressobj(3)
    compressed = bytearray()
    indices = range(rows - 1, -1, -1) if height > 0 else range(rows)
    for row in indices:
        offset = start + stride * row
        pixels = data[offset:offset + width * step]
        scanline = bytearray(width * 3 + 1)
        scanline[1::3] = pixels[2::step]
        scanline[2::3] = pixels[1::step]
        scanline[3::3] = pixels[::step]
        compressed.extend(compressor.compress(scanline))
    compressed.extend(compressor.flush())

    def chunk(kind, content):
        return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", zlib.crc32(content, zlib.crc32(kind)))

    info = struct.pack(">IIBBBBB", width, rows, 8, 2, 0, 0, 0)
    return PNG_SIGNATURE + chunk(b"IHDR", info) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


def register_private_fonts(paths) -> None:
    # GDI keeps a private copy for this process and releases it on exit.
    gdi = c.WinDLL("gdi32")
    register = _bind(gdi, "AddFontMemResourceEx", w.HANDLE, c.c_void_p, w.DWORD,
                     c.c_void_p, c.POINTER(w.DWORD))
    for path in paths:
        data = path.read_bytes()
        font_count = w.DWORD()
        if not register(c.create_string_buffer(data), len(data), None, c.byref(font_count)):
            logging.warning("Schrift konnte nicht geladen werden: %s", path.name)


class MonitorInfo(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD),
    ]


class Message(c.Structure):
    _fields_ = [
        ("hwnd", w.HWND), ("message", w.UINT), ("wParam", w.WPARAM),
        ("lParam", w.LPARAM), ("time", w.DWORD), ("point", w.POINT), ("private", w.DWORD),
    ]


class MouseEvent(c.Structure):
    _fields_ = [
        ("point", w.POINT), ("data", w.DWORD), ("flags", w.DWORD),
        ("time", w.DWORD), ("extra_info", c.c_size_t),
    ]


class KeyInput(c.Structure):
    _fields_ = [("key", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra_info", c.c_size_t)]


class InputEvent(c.Structure):
    class Payload(c.Union):
        _fields_ = [("key", KeyInput), ("mouse", MouseEvent)]

    _fields_ = [("kind", w.DWORD), ("payload", Payload)]


class XInputState(c.Structure):
    # XINPUT_STATE with its XINPUT_GAMEPAD written out.
    _fields_ = [("packet", w.DWORD), ("buttons", w.WORD), ("left_trigger", w.BYTE), ("right_trigger", w.BYTE),
                ("thumb_lx", w.SHORT), ("thumb_ly", w.SHORT), ("thumb_rx", w.SHORT), ("thumb_ry", w.SHORT)]


class ControllerReader:
    """Buttons held on the XInput controllers: Xbox and compatible pads, PlayStation pads through a driver such as
    DS4Windows. Steam Input probably translates only inside the game's own process (unchecked). Reading never takes
    the buttons from the game. Empty slots are asked again only every few seconds, since XInput answers them slowly."""

    TRIGGER_THRESHOLD = 30  # XINPUT_GAMEPAD_TRIGGER_THRESHOLD
    RESCAN = 2.0

    def __init__(self):
        self.get_state = None
        for name in ("xinput1_4", "xinput9_1_0", "xinput1_3"):
            try:
                self.get_state = _bind(c.WinDLL(name), "XInputGetState", w.DWORD, w.DWORD, c.POINTER(XInputState))
                break
            except (OSError, AttributeError):
                continue
        self.connected = set()
        self.next_scan = 0.0

    def buttons(self):
        """Mask of the buttons held on any controller (PAD_BUTTONS bits), None without XInput."""
        if self.get_state is None:
            return None
        now = time.monotonic()
        slots = tuple(self.connected)
        if now >= self.next_scan:
            self.next_scan = now + self.RESCAN
            slots = range(4)
        state = XInputState()
        held = 0
        for slot in slots:
            if self.get_state(slot, c.byref(state)) == 0:  # ERROR_SUCCESS
                self.connected.add(slot)
                held |= state.buttons
                held |= PAD_TRIGGERS[0] if state.left_trigger > self.TRIGGER_THRESHOLD else 0
                held |= PAD_TRIGGERS[1] if state.right_trigger > self.TRIGGER_THRESHOLD else 0
            else:
                self.connected.discard(slot)
        return held & PAD_KNOWN


class WindowsOverlay:
    color_key = True  # the HUD's TRANSPARENT colour is invisible and lets clicks through
    COLOR_KEY = 0x00010101
    LAYERED = 0x00080000
    APP_WINDOW = 0x00040000
    TOPMOST = 0x00000008
    TOOL_WINDOW = 0x00000080
    TRANSPARENT_STYLE = 0x00000020
    NO_ACTIVATE = 0x08000000
    PASS_THROUGH = TRANSPARENT_STYLE | NO_ACTIVATE
    game_panel_detection = True
    boss_fight_detection = True
    controller_panel_detection = True
    controller_hotkeys = True
    game_chat_hotkey = True
    price_close_active = False  # a price window is open: Escape and B close it, see set_price_close
    last_game = None  # the game window the last item check copied from

    def __init__(self):
        user = c.WinDLL("user32", use_last_error=True)
        kernel = c.WinDLL("kernel32", use_last_error=True)
        try:
            dpi_awareness = _bind(user, "SetProcessDpiAwarenessContext", w.BOOL, w.HANDLE)
            dpi_awareness(w.HANDLE(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            self.dpi_for_window = _bind(user, "GetDpiForWindow", w.UINT, w.HWND)
        except AttributeError:
            _bind(user, "SetProcessDPIAware", w.BOOL)()
            self.dpi_for_window = lambda hwnd: 0
        self.ancestor = _bind(user, "GetAncestor", w.HWND, w.HWND, w.UINT)
        self.monitor_from_window = _bind(user, "MonitorFromWindow", w.HMONITOR, w.HWND, w.DWORD)
        self.monitor_from_point = _bind(user, "MonitorFromPoint", w.HMONITOR, w.POINT, w.DWORD)
        self.monitor_from_rect = _bind(user, "MonitorFromRect", w.HMONITOR, c.POINTER(w.RECT), w.DWORD)
        self.monitor_info = _bind(user, "GetMonitorInfoW", w.BOOL, w.HMONITOR, c.POINTER(MonitorInfo))
        self.cursor_pos = _bind(user, "GetCursorPos", w.BOOL, c.POINTER(w.POINT))
        self.window_from_point = _bind(user, "WindowFromPoint", w.HWND, w.POINT)
        self.window_rect = _bind(user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
        self.window_pos = _bind(user, "SetWindowPos", w.BOOL,
                                w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
        self.redraw_window = _bind(user, "RedrawWindow", w.BOOL, w.HWND, c.POINTER(w.RECT), w.HRGN, w.UINT)
        self.get_style = _bind(user, "GetWindowLongW", w.LONG, w.HWND, c.c_int)
        self.set_style = _bind(user, "SetWindowLongW", w.LONG, w.HWND, c.c_int, w.LONG)
        set_window_long = "SetWindowLongPtrW" if c.sizeof(c.c_void_p) == 8 else "SetWindowLongW"
        self.set_window_long_ptr = _bind(user, set_window_long, c.c_ssize_t, w.HWND, c.c_int, c.c_ssize_t)
        self.get_window = _bind(user, "GetWindow", w.HWND, w.HWND, w.UINT)
        self.create_window = _bind(user, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                                   c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
        self.set_layered =_bind(user, "SetLayeredWindowAttributes", w.BOOL, w.HWND, w.COLORREF, w.BYTE, w.DWORD)
        self.register = _bind(user, "RegisterHotKey", w.BOOL, w.HWND, c.c_int, w.UINT, w.UINT)
        self.unregister = _bind(user, "UnregisterHotKey", w.BOOL, w.HWND, c.c_int)
        self.keyboard_layout = _bind(user, "GetKeyboardLayout", w.HANDLE, w.DWORD)
        self.scan_key = _bind(user, "VkKeyScanExW", w.SHORT, w.WCHAR, w.HANDLE)
        self.peek = _bind(user, "PeekMessageW", w.BOOL, c.POINTER(Message), w.HWND, w.UINT, w.UINT, w.UINT)
        self.key_state = _bind(user, "GetAsyncKeyState", w.SHORT, c.c_int)
        self.send_input = _bind(user, "SendInput", w.UINT, w.UINT, c.POINTER(InputEvent), c.c_int)
        self.clipboard_number = _bind(user, "GetClipboardSequenceNumber", w.DWORD)
        self.map_key = _bind(user, "MapVirtualKeyW", w.UINT, w.UINT, w.UINT)
        self.mouse_proc = c.WINFUNCTYPE(c.c_ssize_t, c.c_int, w.WPARAM, w.LPARAM)
        self.hook_mouse = _bind(user, "SetWindowsHookExW", w.HANDLE,
                                c.c_int, self.mouse_proc, w.HMODULE, w.DWORD)
        self.unhook_mouse = _bind(user, "UnhookWindowsHookEx", w.BOOL, w.HANDLE)
        self.next_mouse_hook = _bind(user, "CallNextHookEx", c.c_ssize_t,
                                     w.HANDLE, c.c_int, w.WPARAM, w.LPARAM)
        self.wait_input = _bind(user, "MsgWaitForMultipleObjectsEx", w.DWORD,
                                w.DWORD, c.POINTER(w.HANDLE), w.DWORD, w.DWORD, w.DWORD)
        self.module_handle = _bind(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
        self.window_enum_proc = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        self.enum_windows = _bind(user, "EnumWindows", w.BOOL, self.window_enum_proc, w.LPARAM)
        self.window_pid = _bind(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
        self.window_visible = _bind(user, "IsWindowVisible", w.BOOL, w.HWND)
        self.class_name = _bind(user, "GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
        self.show_window = _bind(user, "ShowWindow", w.BOOL, w.HWND, c.c_int)
        self.open_process = _bind(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
        self.process_image = _bind(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR,
                                   c.POINTER(w.DWORD))
        self.window_title = _bind(user, "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
        self.foreground_window = _bind(user, "GetForegroundWindow", w.HWND)
        self.set_foreground = _bind(user, "SetForegroundWindow", w.BOOL, w.HWND)
        self.is_window = _bind(user, "IsWindow", w.BOOL, w.HWND)
        self.is_iconic = _bind(user, "IsIconic", w.BOOL, w.HWND)
        self.client_rect = _bind(user, "GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
        self.client_to_screen = _bind(user, "ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
        self._panel_ocr = WindowsPanelOCR()
        self.post_message = _bind(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.create_event = _bind(kernel, "CreateEventW", w.HANDLE, c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
        self.signal = _bind(kernel, "SetEvent", w.BOOL, w.HANDLE)
        self.wait = _bind(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
        self.close_handle = _bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
        shell = c.WinDLL("shell32", use_last_error=True)
        self._drag_query_file = _bind(shell, "DragQueryFileW", w.UINT, w.HANDLE, w.UINT, w.LPWSTR, w.UINT)
        self._open_clipboard = _bind(user, "OpenClipboard", w.BOOL, w.HWND)
        self._close_clipboard = _bind(user, "CloseClipboard", w.BOOL)
        self._get_clipboard_data = _bind(user, "GetClipboardData", w.HANDLE, w.UINT)
        self._global_size = _bind(kernel, "GlobalSize", c.c_size_t, w.HANDLE)
        self._global_lock = _bind(kernel, "GlobalLock", c.c_void_p, w.HANDLE)
        self._global_unlock = _bind(kernel, "GlobalUnlock", w.BOOL, w.HANDLE)
        register_format = _bind(user, "RegisterClipboardFormatW", w.UINT, w.LPCWSTR)
        self._clipboard_image_formats = tuple(
            ident for name in ("PNG", "image/png", "JPEG", "JFIF", "image/jpeg")
            if (ident := register_format(name)))
        self.event = None
        self.capture_owner = None  # hidden owner of the windows OBS may capture, see set_click_mode
        self._gdi = None  # GDI calls for window_pixels, bound on first use
        self.commands = None  # commands a second start hands over, see plattform.windows_shell
        self.tray = None
        self.worker = None
        self.stop = Event()
        self.extra_hotkeys = {}
        self.hotkey_updates = HotkeyUpdates()
        self.item_copy_ready = Event()
        self.item_copy_state = False
        self.wheel_target = None
        self.pad_buttons = 0  # held controller buttons as the hotkey thread last read them
        self._pad_capture = None  # reader for the options' hotkey fields, on the Tk thread

    def claim(self):
        deadline = time.monotonic() + 4
        requested = set()
        while True:
            c.set_last_error(0)
            handle = self.create_event(None, False, False, r"Local\terence.PoE2IngameGuide")
            error = c.get_last_error()
            if not handle:
                raise c.WinError(error)
            if error != 183:  # ERROR_ALREADY_EXISTS
                self.event = handle
                try:
                    self.commands = CommandEvents()
                except OSError:
                    logging.warning("Runbook-Befehle aus der Sprungliste sind nicht verfügbar.", exc_info=True)
                return True
            try:
                peer = self._running_overlay()
                if peer:
                    build, pid = peer
                    if build >= BUILD:
                        if not self.signal(handle):
                            raise c.WinError(c.get_last_error())
                        return False
                    if pid not in requested and self._request_guide_close(pid):
                        logging.info("Vorheriges Runbook-Fenster zum Schließen aufgefordert.")
                        requested.add(pid)
            finally:
                self.close_handle(handle)
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Eine andere Runbook-Instanz läuft noch. Beende ihn mit F10 und starte {BUILD_LABEL} erneut.")
            time.sleep(.08)

    def _running_overlay(self):
        listeners = self._local_listeners()
        pids = {pid for _, pid in listeners if pid != os.getpid()}
        windows = self._guide_windows(pids)
        peers = []
        for port, pid in listeners:
            if pid in windows:
                build = running_guide_build(port)
                if build is not None:
                    peers.append((build, pid))
        return max(peers, default=None, key=lambda peer: peer[0])

    def _local_listeners(self):
        ip_helper = c.WinDLL("iphlpapi")
        table = _bind(ip_helper, "GetExtendedTcpTable", c.c_uint32,
                      c.c_void_p, c.POINTER(c.c_uint32), w.BOOL, c.c_uint32, c.c_int, c.c_uint32)
        size = c.c_uint32()
        table(None, c.byref(size), False, socket.AF_INET, 3, 0)  # TCP_TABLE_OWNER_PID_LISTENER
        for _ in range(2):
            buffer = c.create_string_buffer(size.value)
            status = table(buffer, c.byref(size), False, socket.AF_INET, 3, 0)
            if status == 0:
                return self._loopback_listeners(buffer.raw)
            if status != 122:  # ERROR_INSUFFICIENT_BUFFER
                break
        return []

    @staticmethod
    def _loopback_listeners(data):
        if len(data) < 4:
            return []
        count, = struct.unpack_from("<I", data)
        row = struct.Struct("<6I")
        end = 4 + count * row.size
        if end > len(data):
            return []
        loopback = int.from_bytes(socket.inet_aton("127.0.0.1"), "little")
        return [
            (socket.ntohs(port & 0xffff), pid)
            for _, address, port, _, _, pid in row.iter_unpack(data[4:end])
            if address == loopback
        ]

    def _guide_windows(self, pids):
        windows = {}

        @self.window_enum_proc
        def find_window(hwnd, _):
            owner = w.DWORD()
            if not self.window_pid(hwnd, c.byref(owner)) or owner.value not in pids:
                return True
            title = c.create_unicode_buffer(96)
            if self.window_title(hwnd, title, len(title)) and title.value in GUIDE_WINDOWS:
                windows.setdefault(owner.value, hwnd)
            return True

        self.enum_windows(find_window, 0)
        return windows

    def hide_stale_tooltips(self):
        """Hide the tooltips this process still shows. Windows 11 leaves a caption button's tooltip ("Schließen")
        on screen when its window closes while the tooltip shows, until the mouse finds another caption button."""
        own, stale = os.getpid(), []

        @self.window_enum_proc
        def visit(hwnd, _):
            pid = w.DWORD()
            if self.window_pid(hwnd, c.byref(pid)) and pid.value == own and self.window_visible(hwnd):
                name = c.create_unicode_buffer(64)
                if self.class_name(hwnd, name, len(name)) and name.value in TOOLTIP_CLASSES:
                    stale.append(hwnd)
            return True

        self.enum_windows(visit, 0)
        for hwnd in stale:
            self.show_window(hwnd, 0)  # SW_HIDE; the tooltip shows again on the next hover
        return len(stale)

    def _request_guide_close(self, pid):
        window = self._guide_windows({pid}).get(pid)
        return bool(window and self.post_message(window, 0x0010, 0, 0))  # WM_CLOSE

    def recovery_requested(self):
        return self.event is not None and self.wait(self.event, 0) == 0

    def requested_commands(self):
        return self.commands.requested() if self.commands is not None else ()

    def show_tray_icon(self, root, image, activate, menu, *, icon=None):
        """The Runbook's icon beside the clock, from the .ico file; image serves the Linux tray."""
        if icon and self.tray is None:
            self.tray = TrayIcon(root, icon, APP_NAME, activate, menu)

    def set_jump_list(self, tasks, *, icon=None):
        from plattform import APP_USER_MODEL_ID

        set_jump_list(APP_USER_MODEL_ID, tasks, icon)

    def hwnd(self, window):
        child = window.winfo_id()
        return self.ancestor(child, 2) or child  # GA_ROOT

    def _clipboard_memory(self, handle):
        size = self._global_size(handle)
        if not size or size > CLIPBOARD_IMAGE_MAX_BYTES:
            raise ValueError("Invalid clipboard image size")
        address = self._global_lock(handle)
        if not address:
            raise OSError("Could not read the clipboard image")
        try:
            return c.string_at(address, size)
        finally:
            self._global_unlock(handle)

    def _clipboard_image_data(self, window):
        if not self._open_clipboard(self.hwnd(window)):
            return None, None
        try:
            for kind in (*self._clipboard_image_formats, CF_DIBV5, CF_DIB):
                if handle := self._get_clipboard_data(kind):
                    return kind, self._clipboard_memory(handle)
            if handle := self._get_clipboard_data(CF_HDROP):
                paths = []
                for index in range(self._drag_query_file(handle, 0xFFFFFFFF, None, 0)):
                    size = self._drag_query_file(handle, index, None, 0)
                    buffer = c.create_unicode_buffer(size + 1)
                    if self._drag_query_file(handle, index, buffer, len(buffer)):
                        paths.append(buffer.value)
                return CF_HDROP, paths
            return None, None
        finally:
            self._close_clipboard()

    def clipboard_images(self, window):
        kind, data = self._clipboard_image_data(window)
        if kind == CF_HDROP:
            return clipboard_image_files(data)
        if kind in (CF_DIB, CF_DIBV5):
            return (_dib_to_png(data),)
        return (clipboard_image_png(data),) if kind is not None else ()

    def work_area(self, *, rect=None, point=None, full_monitor=False):
        if point is not None:
            monitor = self.monitor_from_point(w.POINT(*point), 2)
        else:
            native_rect = w.RECT(*rect)
            monitor = self.monitor_from_rect(c.byref(native_rect), 2)
        info = MonitorInfo(size=c.sizeof(MonitorInfo))
        if monitor and self.monitor_info(monitor, c.byref(info)):
            bounds = info.monitor if full_monitor else info.work
            return bounds.left, bounds.top, bounds.right, bounds.bottom
        return None

    def display_bounds(self, window):
        info = MonitorInfo()
        info.size = c.sizeof(info)
        monitor = self.monitor_from_window(self.hwnd(window), 2)
        if self.monitor_info(monitor, c.byref(info)):
            r = info.monitor
            return r.left, r.top, r.right, r.bottom
        return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()

    def style_dialog(self, window, *, palette=None):
        # Supported attributes depend on the Windows build. The OS keeps its
        # standard title bar controls and ignores unsupported colour attributes.
        setter = _bind(c.WinDLL("dwmapi"), "DwmSetWindowAttribute", c.c_long,
                       w.HWND, w.DWORD, c.c_void_p, w.DWORD)
        colors = (0x44586D, 0x171717, 0xADCEE0)
        if palette:
            colors = tuple(int.from_bytes(bytes.fromhex(color[1:]), "little") for color in palette)
        hwnd = self.hwnd(window)
        for attribute, color in zip((20, 34, 35, 36), (1, *colors)):
            value = w.DWORD(color)
            setter(hwnd, attribute, c.byref(value), c.sizeof(value))

    def style_popup(self, window, *, border=None):
        # Windows 11 rounds the corners of a borderless popup like its own menus; older builds ignore it.
        setter = _bind(c.WinDLL("dwmapi"), "DwmSetWindowAttribute", c.c_long,
                       w.HWND, w.DWORD, c.c_void_p, w.DWORD)
        hwnd = self.hwnd(window)
        values = [(33, 3)]  # DWMWA_WINDOW_CORNER_PREFERENCE: DWMWCP_ROUNDSMALL
        if border:
            values.append((34, int.from_bytes(bytes.fromhex(border[1:]), "little")))
        for attribute, setting in values:
            value = w.DWORD(setting)
            setter(hwnd, attribute, c.byref(value), c.sizeof(value))

    def repaint_changed_only(self, window):
        # Tk's window classes carry CS_HREDRAW | CS_VREDRAW: every size change of a window made Windows repaint it
        # with all its content, although each Tk widget redraws itself when its own size changes. On a large
        # window that doubled the work of each drag step. The class style holds for every Tk window of the process.
        user = c.WinDLL("user32")
        try:
            get = _bind(user, "GetClassLongPtrW", c.c_size_t, w.HWND, c.c_int)
            put = _bind(user, "SetClassLongPtrW", c.c_size_t, w.HWND, c.c_int, c.c_size_t)
        except AttributeError:  # 32-bit Windows names them without Ptr
            get = _bind(user, "GetClassLongW", w.DWORD, w.HWND, c.c_int)
            put = _bind(user, "SetClassLongW", w.DWORD, w.HWND, c.c_int, w.DWORD)
        for hwnd in (self.hwnd(window), window.winfo_id()):  # the frame window and Tk's own windows
            style = get(hwnd, -26)  # GCL_STYLE
            if style & 0x3:
                put(hwnd, -26, style & ~0x3)

    def positioned_at(self, hwnd):
        rect = w.RECT()
        if self.window_rect(hwnd, c.byref(rect)):
            return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        return None

    def _window_gdi(self):
        if self._gdi is None:
            user, gdi = c.WinDLL("user32"), c.WinDLL("gdi32")
            hdc, handle = w.HDC, w.HANDLE
            self._gdi = SimpleNamespace(
                window_dc=_bind(user, "GetWindowDC", hdc, w.HWND),
                release_dc=_bind(user, "ReleaseDC", c.c_int, w.HWND, hdc),
                create_dc=_bind(gdi, "CreateCompatibleDC", hdc, hdc),
                delete_dc=_bind(gdi, "DeleteDC", w.BOOL, hdc),
                select=_bind(gdi, "SelectObject", handle, hdc, handle),
                delete=_bind(gdi, "DeleteObject", w.BOOL, handle),
                dib=_bind(gdi, "CreateDIBSection", handle, hdc, c.c_void_p, w.UINT, c.POINTER(c.c_void_p),
                          handle, w.DWORD),
                copy=_bind(gdi, "BitBlt", w.BOOL, hdc, c.c_int, c.c_int, c.c_int, c.c_int, hdc, c.c_int, c.c_int,
                           w.DWORD),
                flush=_bind(gdi, "GdiFlush", w.BOOL))
        return self._gdi

    def window_pixels(self, window):
        """The window's own pixels and screen rect for the HUD's OBS browser source, or None.

        BitBlt reads the surface DWM keeps for the window, in about a millisecond and also below other windows.
        Windows applies colour key and window alpha only on screen, so TRANSPARENT stays #010101 here.
        Returns (x, y, width, height, pixels) with rows top-down and each pixel as B, G, R, 0.
        """
        hwnd = self.hwnd(window)
        rect = self.positioned_at(hwnd)
        if not rect or rect[2] <= 0 or rect[3] <= 0 or rect[2] * rect[3] > WINDOW_PIXELS_LIMIT:
            return None
        width, height = rect[2], rect[3]
        gdi = self._window_gdi()
        source = gdi.window_dc(hwnd)
        if not source:
            return None
        memory = bitmap = old = None
        try:
            memory = gdi.create_dc(source)
            if not memory:
                return None
            pixels = c.c_void_p()
            header = c.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0))
            bitmap = gdi.dib(source, header, 0, c.byref(pixels), None, 0)
            if not bitmap or not pixels:
                return None
            old = gdi.select(memory, bitmap)
            if not old or not gdi.copy(memory, 0, 0, width, height, source, 0, 0, 0x00CC0020):  # SRCCOPY
                return None
            gdi.flush()
            return (*rect, c.string_at(pixels, width * height * 4))
        finally:
            if old:
                gdi.select(memory, old)
            if bitmap:
                gdi.delete(bitmap)
            if memory:
                gdi.delete_dc(memory)
            gdi.release_dc(hwnd, source)

    def game_panel_view(self):
        hwnd = self.foreground_window()
        title = c.create_unicode_buffer(128)
        if not hwnd or not self.window_title(hwnd, title, len(title)) or not is_poe2_window(title.value):
            return None
        rect, point = w.RECT(), w.POINT()
        if not self.client_rect(hwnd, c.byref(rect)) or not self.client_to_screen(hwnd, c.byref(point)):
            return None
        width, height = rect.right, rect.bottom
        if width < 640 or height < 360:
            return None
        return hwnd, point.x, point.y, width, height

    def _focused_game_chat(self):
        view = self.game_panel_view()
        if not view:
            return None
        hwnd = view[0]
        pid = w.DWORD()
        self.window_pid(hwnd, c.byref(pid))
        handle = self.open_process(0x1000, False, pid.value) if pid.value else None  # QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            name = c.create_unicode_buffer(1024)
            length = w.DWORD(len(name))
            if self.process_image(handle, 0, name, c.byref(length)) and is_poe_executable(name.value):
                return hwnd
            return None
        finally:
            self.close_handle(handle)

    def _send_hideout(self, target, registered):
        if self.foreground_window() != target:
            return
        # Unicode input keeps the slash independent of the keyboard layout and the clipboard.
        keys = [(0x0D, 0, 0), *((0, ord(char), 4) for char in HIDEOUT_COMMAND), (0x0D, 0, 0)]
        events = (InputEvent * (2 * len(keys)))()
        for index, (key, scan, flags) in enumerate(keys):
            events[2 * index] = InputEvent(1, InputEvent.Payload(key=KeyInput(key, scan, flags)))
            events[2 * index + 1] = InputEvent(1, InputEvent.Payload(key=KeyInput(key, scan, flags | 2)))
        # A registered bare Enter would intercept our own chat opener and submit.
        skipped = [ident for ident, (_, binding) in registered.items()
                   if binding == (0, 0x0D) and self.unregister(None, ident)]
        try:
            if self.foreground_window() == target:
                self.send_input(len(events), events, c.sizeof(InputEvent))
        finally:
            for ident in skipped:
                self.register(None, ident, 0x4000, 0x0D)  # MOD_NOREPEAT

    def allow_item_copy(self):
        self.item_copy_ready.set()

    def set_price_close(self, active):
        self.price_close_active = bool(active)

    def return_to_game(self):
        """The price window of an item from the game closed: the game takes the keyboard back, which Windows would
        otherwise hand to the HUD. Only while a Runbook window has it, never away from another program."""
        game = self.last_game
        if game and self._own_foreground() and self.is_window(game) and not self.is_iconic(game):
            self.set_foreground(game)

    def _own_foreground(self):
        pid = w.DWORD()
        hwnd = self.foreground_window()
        return bool(hwnd) and self.window_pid(hwnd, c.byref(pid)) != 0 and pid.value == os.getpid()

    def _item_copy_target(self):
        """The game the item check copies from: the one in front, or, while its price window holds the keyboard,
        the game the last item came from. The copy then brings the game forward first."""
        if target := self._focused_game_chat():
            return target
        game = self.last_game
        if (game and self.price_close_active and self._own_foreground() and self.is_window(game)
                and not self.is_iconic(game)):
            return game
        return None

    def clipboard_sequence(self):
        return int(self.clipboard_number())

    def item_copy_busy(self):
        return self.item_copy_state

    def _copy_game_item(self, target, registered):
        """Ctrl+C to the focused game, which copies the item under the mouse. Returns the clipboard's copy counter
        from before, or None when the game was not in front."""
        if self.foreground_window() != target:
            return None
        before = self.clipboard_number()
        # A Runbook shortcut on Ctrl+C would intercept the copy.
        skipped = [ident for ident, (_, binding) in registered.items()
                   if binding == (2, 0x43) and self.unregister(None, ident)]
        try:
            if self.foreground_window() != target:
                return None
            self._press_copy()
        finally:
            for ident in skipped:
                self.register(None, ident, 0x4000 | 2, 0x43)  # MOD_NOREPEAT | MOD_CONTROL
        return before

    def _press_copy(self):
        """Ctrl+C as four key events with scan codes, a few milliseconds apart. In a single batch the game can
        read Ctrl as already released when it handles the C, and then copies nothing."""
        for key, flags in ((0x11, 0), (0x43, 0), (0x43, 2), (0x11, 2)):
            event = (InputEvent * 1)(InputEvent(1, InputEvent.Payload(key=KeyInput(key, self.map_key(key, 0), flags))))
            self.send_input(1, event, c.sizeof(InputEvent))
            if flags == 0:
                time.sleep(.03)

    def capture_game_panel_headers(self, view):
        _, _, _, width, height = view
        heading_height = game_panel_header_height(height, include_secondary_line=True)
        footer_height = round(height * .075)
        frame = self._capture_game_regions(view, ((0, 0, width, heading_height),
                                                  (0, height - footer_height, width, footer_height)))
        if frame:
            out_w, out_h, data = frame
            return panel_bitmap(out_w, out_h, data), round(heading_height * out_w / width)
        return None

    def capture_game_boss_header(self, view):
        # Composited capture can include the Companion's own boss-guide title.
        return self._capture_game_regions(view, (game_boss_header_region(*view[-2:]),),
                                          include_layers=False, max_width=1536)

    def _capture_game_regions(self, view, regions, *, include_layers=True, max_width=3840):
        hwnd, screen_x, screen_y, _, _ = view
        if self.foreground_window() != hwnd:
            return None
        user, gdi = c.WinDLL("user32"), c.WinDLL("gdi32")
        hdc, handle, integer = w.HDC, w.HANDLE, c.c_int
        get_dc = _bind(user, "GetDC", hdc, w.HWND)
        release_dc = _bind(user, "ReleaseDC", integer, w.HWND, hdc)
        create_dc = _bind(gdi, "CreateCompatibleDC", hdc, hdc)
        delete_dc = _bind(gdi, "DeleteDC", w.BOOL, hdc)
        select = _bind(gdi, "SelectObject", handle, hdc, handle)
        delete = _bind(gdi, "DeleteObject", w.BOOL, handle)
        dib = _bind(gdi, "CreateDIBSection", handle, hdc, c.c_void_p, w.UINT, c.POINTER(c.c_void_p), handle, w.DWORD)
        scale = _bind(gdi, "SetStretchBltMode", integer, hdc, integer)
        copy = _bind(gdi, "StretchBlt", w.BOOL, hdc, integer, integer, integer, integer, hdc,
                     integer, integer, integer, integer, w.DWORD)
        flush = _bind(gdi, "GdiFlush", w.BOOL)
        # At 4K, rescaling a dark serif game title to half its size can erase thin strokes.
        width = regions[0][2]
        out_w = min(width, max_width)
        heights = [round(region[3] * out_w / width) for region in regions]
        out_h = sum(heights)
        screen = get_dc(None)
        if not screen:
            return None
        memory = None
        bitmap = None
        old = None
        try:
            memory = create_dc(screen)
            if not memory:
                return None
            pixels = c.c_void_p()
            header = c.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, out_w, -out_h, 1, 32, 0, 0, 0, 0, 0, 0))
            bitmap = dib(screen, header, 0, c.byref(pixels), None, 0)
            if not bitmap or not pixels:
                return None
            old = select(memory, bitmap)
            # SRCCOPY omits layered windows such as the HUD.
            scale(memory, 4)  # HALFTONE
            if old:
                operations = (0x00CC0020, 0x40CC0020) if include_layers else (0x00CC0020,)
                for operation in operations:
                    out_y = 0
                    for (x, y, region_w, region_h), out_height in zip(regions, heights):
                        if not copy(memory, 0, out_y, out_w, out_height, screen, screen_x + x, screen_y + y,
                                    region_w, region_h, operation):
                            break
                        out_y += out_height
                    else:
                        flush()
                        data = c.string_at(pixels, out_w * out_h * 4)
                        # A blank frame is common when the graphics driver withholds the game surface.
                        if any(data[i:i+3] != data[:3] for i in range(0, out_w * heights[0] * 4, 4092)):
                            return out_w, out_h, data
            return None
        finally:
            if old:
                select(memory, old)
            if bitmap:
                delete(bitmap)
            if memory:
                delete_dc(memory)
            release_dc(None, screen)

    def read_game_panel_headers(self, image):
        bitmap, heading_height = image
        return self._panel_ocr.read(bitmap, heading_height)

    def read_game_boss_header(self, bitmap):
        return self._panel_ocr.read(bitmap, 0)

    def stop_game_panel_reader(self):
        self._panel_ocr.close()

    def place(self, hwnd, x, y, width, height):
        if not self.window_pos(hwnd, None, x, y, width, height, 0x0004 | 0x0010):
            raise c.WinError(c.get_last_error())

    def move_child(self, widget, x, y):
        """Move a Tk child window now; Tk applies the same position on its next layout pass."""
        self.window_pos(widget.winfo_id(), None, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010)  # NOSIZE | NOZORDER | NOACTIVATE

    def set_input_region(self, window, rectangles):
        """Not needed on Windows: the colour key and the click-target window route the input."""

    def set_opacity(self, window, alpha):
        """Apply the colour key and window alpha to an already layered window."""
        self.set_layered(self.hwnd(window), self.COLOR_KEY, alpha, 3)  # LWA_COLORKEY | LWA_ALPHA

    def stack_below(self, window, target, rect):
        """Place the window at rect directly below the native target window."""
        self.window_pos(self.hwnd(window), target, *rect, 0x0010)  # SWP_NOACTIVATE

    def pointer(self):
        point = w.POINT()
        if self.cursor_pos(c.byref(point)):
            return point.x, point.y
        return None

    def mouse_button_held(self):
        return any(self.key_state(key) & 0x8000 for key in (0x01, 0x02))  # VK_LBUTTON, VK_RBUTTON

    def _style(self, hwnd):
        c.set_last_error(0)
        style = self.get_style(hwnd, -20)  # GWL_EXSTYLE
        if not style and c.get_last_error():
            raise c.WinError(c.get_last_error())
        return style

    def _set_extended_style(self, hwnd, style):
        c.set_last_error(0)
        if not self.set_style(hwnd, -20, style) and c.get_last_error():
            raise c.WinError(c.get_last_error())

    def _capture_owner(self):
        """The hidden owner of capturable windows, created once on the Tk thread that owns them.

        Its title stays empty: a WM_CLOSE meant for a guide window would destroy it and every window it owns.
        """
        if not self.capture_owner:
            c.set_last_error(0)
            owner = self.create_window(0, "Static", "", 0x80000000, 0, 0, 0, 0,  # WS_POPUP, never shown
                                       None, None, self.module_handle(None), None)
            if not owner:
                raise c.WinError(c.get_last_error())
            self.capture_owner = owner
        return self.capture_owner

    def _set_owner(self, hwnd, owner):
        c.set_last_error(0)
        if not self.set_window_long_ptr(hwnd, -8, owner or 0) and c.get_last_error():  # GWLP_HWNDPARENT
            raise c.WinError(c.get_last_error())

    def set_click_mode(self, window, enabled, *, no_activate=False, alpha=255, owner=None, capture=False):
        """capture: OBS's window capture lists the window. OBS skips tool windows, so a hidden owner keeps the
        window off the taskbar and out of Alt+Tab instead of the tool window style."""
        hwnd = self.hwnd(window)
        if owner is not None:
            # An owned window stays above its guide even if Tk raises the guide
            # while returning focus from a dialog. This does not make it a child.
            self._set_owner(hwnd, self.hwnd(owner))
        elif capture:
            self._set_owner(hwnd, self._capture_owner())
        original = self._style(hwnd)
        desired = (original | self.LAYERED | self.TOOL_WINDOW) & ~(self.PASS_THROUGH | self.APP_WINDOW)
        if capture:
            desired &= ~self.TOOL_WINDOW
        if enabled:
            desired |= self.PASS_THROUGH
        elif no_activate:
            desired |= self.NO_ACTIVATE
        try:
            if original != desired:
                self._set_extended_style(hwnd, desired)
            flags = 1 if alpha == 255 else 3  # LWA_COLORKEY, plus LWA_ALPHA for the input window
            if not self.set_layered(hwnd, self.COLOR_KEY, alpha, flags):
                raise c.WinError(c.get_last_error())
            flags = 0x0001 | 0x0002 | 0x0010 | 0x0020
            if not self.window_pos(hwnd, w.HWND(-1), 0, 0, 0, 0, flags):  # HWND_TOPMOST
                raise c.WinError(c.get_last_error())
            if (self._style(hwnd) & self.PASS_THROUGH) != (desired & self.PASS_THROUGH):
                raise OSError("Windows hat den Klickmodus nicht übernommen.")
        except OSError:
            self._set_extended_style(hwnd, original)
            raise

    def set_desktop_mode(self, window):
        hwnd = self.hwnd(window)
        if self.capture_owner and self.get_window(hwnd, 4) == self.capture_owner:  # GW_OWNER
            # The desktop window has its own taskbar button and must minimise on its own.
            self._set_owner(hwnd, None)
        original = self._style(hwnd)
        desired = (original | self.APP_WINDOW) & ~(self.LAYERED | self.TOOL_WINDOW | self.PASS_THROUGH)
        was_topmost = bool(original & self.TOPMOST)
        if original == desired and not was_topmost:
            return
        if original != desired:
            self._set_extended_style(hwnd, desired)
        flags = 0x0001 | 0x0002 | 0x0010 | 0x0020  # NOSIZE | NOMOVE | NOACTIVATE | FRAMECHANGED
        insert_after = w.HWND(-2) if was_topmost else None  # HWND_NOTOPMOST
        if not was_topmost:
            flags |= 0x0004  # NOZORDER
        if not self.window_pos(hwnd, insert_after, 0, 0, 0, 0, flags):
            raise c.WinError(c.get_last_error())
        if original & self.LAYERED:
            # Discard the old composited HUD surface and repaint the desktop frame and its children.
            flags = 0x0001 | 0x0004 | 0x0080 | 0x0400  # INVALIDATE | ERASE | ALLCHILDREN | FRAME
            self.redraw_window(hwnd, None, None, flags)

    def start_hotkeys(self, queue):
        self.worker = Thread(target=self._hotkeys, args=(queue,), daemon=True)
        self.worker.start()

    def configure_hotkeys(self, bindings, *, strict=False):
        if strict:
            self.hotkey_updates.apply(dict(bindings))
        else:
            self.extra_hotkeys = dict(bindings)

    def controller_buttons(self):
        """Controller buttons held right now, for a hotkey field in the options. None without XInput."""
        if self._pad_capture is None:
            self._pad_capture = ControllerReader()
        return self._pad_capture.buttons()

    def _resolve_hotkey(self, modifiers, key, layout):
        if key < KEYPAD_ENTER:
            return modifiers, key
        if SYMBOL_KEY <= key < SYMBOL_KEY + 0x10000:
            scan = self.scan_key(chr(key - SYMBOL_KEY), layout)
            shift = scan >> 8
            if scan != -1 and not shift & ~7:
                # VkKeyScanEx uses SHIFT=1, CTRL=2, ALT=4, unlike RegisterHotKey.
                modifiers |= (shift & 1) << 2 | (shift & 2) | (shift & 4) >> 2
                return modifiers, scan & 0xFF
        return None

    def _install_hotkeys(self, wanted, previous, registered, fallback, *, strict=False):
        layout = self.keyboard_layout(self.window_pid(self.foreground_window(), None))
        existing = {binding: ident for ident, (_, binding) in registered.items()}
        installed, polled, seen = {}, {}, set()
        try:
            for action, raw in wanted.items():
                changed = strict and previous.get(action) != raw
                if raw[1] >= PAD_KEY:
                    # Controller buttons have no Windows hotkey: the hotkey thread reads them like the fallback keys.
                    if raw in seen:
                        if changed or strict:
                            raise HotkeyRegistrationError("duplicate", action)
                        continue
                    seen.add(raw)
                    polled[action] = raw
                    continue
                binding = self._resolve_hotkey(*raw, layout)
                if binding is None or binding in seen:
                    reason = "layout" if binding is None else "duplicate"
                    if changed or strict and reason == "duplicate":
                        raise HotkeyRegistrationError(reason, action)
                    logging.warning("Hotkey %s wird auf dieser Tastatur übersprungen (%s).", action, reason)
                    continue
                seen.add(binding)
                if binding in existing:
                    installed[existing[binding]] = action, binding
                    continue
                if not changed and fallback.get(action) == binding:
                    polled[action] = binding
                    continue
                ident = next(value for value in range(0x100, PRICE_CLOSE_IDENT)
                             if value not in registered and value not in installed)
                modifiers, key = binding
                if self.register(None, ident, modifiers | 0x4000, key):  # MOD_NOREPEAT
                    installed[ident] = action, binding
                elif changed:
                    raise HotkeyRegistrationError("busy", action)
                else:
                    polled[action] = binding
                    logging.warning("Hotkey %s belegt. Tastenzustand wird als Ersatz gelesen.", action)
        except HotkeyRegistrationError:
            for ident in installed.keys() - registered.keys():
                self.unregister(None, ident)
            raise
        for ident in registered.keys() - installed.keys():
            self.unregister(None, ident)
        return installed, polled

    def set_wheel_target(self, owner, rect, exclude=None, *, hover_window=None):
        if rect is not None:
            hwnd = self.hwnd(hover_window) if hover_window is not None else None
            self.wheel_target = (owner, rect, exclude, hwnd)
        elif self.wheel_target is not None and self.wheel_target[0] is owner:
            self.wheel_target = None

    def _wheel_event(self, queue, code, message, address):
        target = self.wheel_target
        if code >= 0 and message == WM_MOUSEWHEEL and target is not None:
            owner, (left, top, right, bottom), exclude, hover_hwnd = target
            mouse = c.cast(address, c.POINTER(MouseEvent)).contents
            x, y = mouse.point.x, mouse.point.y
            covered = exclude and exclude[0] <= x < exclude[2] and exclude[1] <= y < exclude[3]
            if not covered and left <= x < right and top <= y < bottom:
                delta = c.c_short(mouse.data >> 16).value
                # The active desktop window already receives normal Tk events.
                # Use the actual window under the pointer when the guide is in the background.
                if delta and (hover_hwnd is None or (
                        self.foreground_window() != hover_hwnd
                        and self.ancestor(self.window_from_point(mouse.point), 2) == hover_hwnd)):
                    queue.put((owner, delta))
                    return 1
        return self.next_mouse_hook(None, code, message, address)

    def _hotkeys(self, queue):
        message = Message()
        # Create the worker thread's message queue before registering thread hotkeys.
        self.peek(c.byref(message), None, 0, 0, 0)
        callback = self.mouse_proc(lambda code, msg, address: self._wheel_event(queue, code, msg, address))
        hook = None
        wheel_active = False
        bindings, registered, fallback, down = {}, {}, {}, {}
        hideout = HideoutHotkey(self._focused_game_chat, self._chat_keys_released,
                               lambda target: self._send_hideout(target, registered))
        copy_check = None

        def copy_item(target):
            nonlocal copy_check
            if self.foreground_window() != target and self._own_foreground():
                # The price window holds the keyboard: the game comes forward again and takes the Ctrl+C.
                self.set_foreground(target)
                time.sleep(.05)
            before = self._copy_game_item(target, registered)
            if before is not None:
                self.last_game = target
            copy_check = None if before is None else (target, before, time.monotonic() + .45, False)

        item_copy = HideoutHotkey(self._item_copy_target, self._chat_keys_released, copy_item, self.item_copy_ready,
                                  ITEM_COPY_WAIT)
        pads, pad_presses = None, PadPresses()
        # Escape while a price window is open: "hotkey" registered, "polled" when another program holds it.
        close_key, close_down = None, True

        def notify(action, key):
            if action == HIDEOUT_ACTION:
                hideout.press(key)
            elif action == ITEM_CHECK_ACTION and item_copy.press(key):
                self.item_copy_state = True
                # In game the item under the mouse comes along: the guide notes the clipboard, then the game copies.
                queue.put(ITEM_COPY_ACTION)
            else:
                queue.put(action)

        try:
            while not self.stop.is_set():
                wanted_wheel = self.wheel_target is not None
                if wanted_wheel != wheel_active:
                    wheel_active = wanted_wheel
                    if wheel_active:
                        hook = self.hook_mouse(14, callback, self.module_handle(None), 0)  # WH_MOUSE_LL
                        if not hook:
                            logging.warning("Mausrad-Weiterleitung konnte nicht gestartet werden.")
                    elif hook:
                        self.unhook_mouse(hook)
                        hook = None
                requested, result = self.hotkey_updates.take()
                wanted = self.extra_hotkeys if result is None else requested
                if wanted != bindings:
                    try:
                        registered, wanted_fallback = self._install_hotkeys(
                            wanted, bindings, registered, fallback, strict=result is not None)
                    except HotkeyRegistrationError as error:
                        result.set_exception(error)
                        result = None
                    else:
                        down = {action: down.get(action, True) if fallback.get(action) == binding else True
                                for action, binding in wanted_fallback.items()}
                        fallback, bindings = wanted_fallback, wanted
                if result is not None:
                    self.extra_hotkeys = wanted
                    result.set_result(None)
                pad_masks = {action: key & PAD_MASK for action, (_, key) in fallback.items() if key >= PAD_KEY}
                closing = self.price_close_active
                if pad_masks or closing:
                    # An open price window reads the controller too: B closes it.
                    pads = pads or ControllerReader()
                    last_pad, self.pad_buttons = self.pad_buttons, pads.buttons() or 0
                    for action in pad_presses.update(pad_masks, self.pad_buttons):
                        notify(action, fallback[action][1])
                    if closing and pad_close_pressed(last_pad, self.pad_buttons, pad_masks):
                        queue.put(PRICE_CLOSE_ACTION)
                elif self.pad_buttons or pad_presses.masks:
                    # Without controller bindings the last read buttons would hold a keyboard item check back.
                    self.pad_buttons, pad_presses = 0, PadPresses()
                for ident, (mods, key) in fallback.items():
                    if key >= PAD_KEY:
                        continue
                    held = bool(self.key_state(key) & 0x8000)
                    if held and not down[ident] and self._modifiers() == mods:
                        notify(ident, key)
                    down[ident] = held
                # Escape closes the price window in the game or another program, and the game does not see it. In
                # the Runbook's own windows Tk takes Escape, so a field or a dropdown closes first.
                wanted_close = (closing and (0, PRICE_CLOSE_KEY) not in bindings.values()
                                and not self._own_foreground())
                if wanted_close and close_key is None:
                    close_key = "hotkey" if self.register(None, PRICE_CLOSE_IDENT, 0x4000, PRICE_CLOSE_KEY) else "polled"
                    close_down = True  # an Escape held from before does not count
                elif not wanted_close and close_key is not None:
                    if close_key == "hotkey":
                        self.unregister(None, PRICE_CLOSE_IDENT)
                    close_key = None
                if close_key == "polled":
                    held = bool(self.key_state(PRICE_CLOSE_KEY) & 0x8000)
                    if held and not close_down and not self._modifiers():
                        queue.put(PRICE_CLOSE_ACTION)
                    close_down = held
                while self.peek(c.byref(message), None, 0x0312, 0x0312, 1):  # WM_HOTKEY, PM_REMOVE
                    if int(message.wParam) == PRICE_CLOSE_IDENT:
                        queue.put(PRICE_CLOSE_ACTION)
                        continue
                    binding = registered.get(int(message.wParam))
                    if binding:
                        notify(binding[0], binding[1][1])
                if HIDEOUT_ACTION in bindings:
                    hideout.poll()
                else:
                    hideout.pending = None
                if ITEM_CHECK_ACTION in bindings:
                    item_copy.poll()
                else:
                    item_copy.pending = None
                if copy_check is not None:
                    target, before, deadline, retried = copy_check
                    if self.clipboard_number() != before or retried and time.monotonic() >= deadline:
                        copy_check = None
                    elif time.monotonic() >= deadline:
                        # The game missed the copy, for example during a frame hitch: one more try, and the guide
                        # waits as long again for it.
                        copy_check = target, before, time.monotonic() + .45, True
                        self._copy_game_item(target, registered)
                self.item_copy_state = item_copy.pending is not None or copy_check is not None
                if hook:
                    # Wake on sent mouse events rather than delaying them by the polling interval.
                    self.wait_input(0, None, 20, 0x0040 | 0x0080, 0x0004)
                else:
                    self.stop.wait(.02)
        finally:
            if hook:
                self.unhook_mouse(hook)
            for ident in registered:
                self.unregister(None, ident)
            if close_key == "hotkey":
                self.unregister(None, PRICE_CLOSE_IDENT)

    def _modifiers(self):
        flags = sum(mask for key, mask in ((0x12, 1), (0x11, 2), (0x10, 4)) if self.key_state(key) & 0x8000)
        return flags | (8 if (self.key_state(0x5B) | self.key_state(0x5C)) & 0x8000 else 0)

    def _chat_keys_released(self, key):
        if key >= PAD_KEY:
            return not (self.pad_buttons & key & PAD_MASK or self._modifiers())
        return not (self.key_state(key) & 0x8000 or self._modifiers())

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join(timeout=.3)
        if self.tray is not None:
            self.tray.close()
            self.tray = None
        if self.commands is not None:
            self.commands.close()
            self.commands = None
        if self.event:
            self.close_handle(self.event)
            self.event = None
