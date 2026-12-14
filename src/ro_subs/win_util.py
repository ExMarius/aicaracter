"""Utilitare Windows: gasirea ferestrei jocului, hotkeys globale, focus.

Totul e optional: pe Linux/macOS functiile intorc None si aplicatia merge in
modul de test.
"""

from __future__ import annotations

import ctypes
import logging
import platform
from ctypes import wintypes

log = logging.getLogger(__name__)

IS_WINDOWS = platform.system() == "Windows"

USER32 = ctypes.windll.user32 if IS_WINDOWS else None
KERNEL32 = ctypes.windll.kernel32 if IS_WINDOWS else None


def find_window(title_substr: str) -> tuple[int, str] | None:
    """Cauta fereastra vizibila cu titlul dat; returneaza (hwnd, titlu)."""
    if not IS_WINDOWS:
        return None
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lparam):
        if not USER32.IsWindowVisible(hwnd):
            return True
        length = USER32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        USER32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if title_substr.lower() in title.lower():
            found.append((hwnd, title))
            return False
        return True

    USER32.EnumWindows(_enum, 0)
    return found[0] if found else None


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Dreptunghiul client (fara bordura) al ferestrei, in pixeli fizici."""
    if not IS_WINDOWS:
        return None
    rect = wintypes.RECT()
    if not USER32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    pt = wintypes.POINT(0, 0)
    USER32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, rect.right - rect.left, rect.bottom - rect.top


def physical_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Dreptunghiul FIZIC (pixeli reali) al unei ferestre, indiferent de DPI.

    GetWindowRect intoarce coordonate „virtualizate” cand procesul nu e
    per-monitor DPI aware; aici cerem explicit valorile fizice.
    """
    if not IS_WINDOWS or not hwnd:
        return None
    try:
        fn = ctypes.windll.user32.GetWindowRect
        try:
            fn.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            fn.restype = wintypes.BOOL
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
            ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:  # noqa: BLE001
            pass
        rect = wintypes.RECT()
        if fn(hwnd, ctypes.byref(rect)):
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w > 0 and h > 0:
                return rect.left, rect.top, w, h
    except Exception as exc:  # noqa: BLE001
        log.debug("physical_window_rect: %s", exc)
    return None


def client_to_screen(hwnd: int, x: int = 0, y: int = 0) -> tuple[int, int] | None:
    if not IS_WINDOWS or not hwnd:
        return None
    pt = wintypes.POINT(x, y)
    if not USER32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return pt.x, pt.y


def is_window_mirrored(hwnd: int) -> bool:
    """Unele jocuri (DXGI flip model) au clientul oglindit pe orizontala.

    ClientToScreen(0,0) e la DREAPTA fata de ClientToScreen(width,0): atunci
    captura iese oglindita si textul trebuie inversat la afisare.
    """
    if not IS_WINDOWS or not hwnd:
        return False
    rect = window_rect(hwnd)
    if not rect:
        return False
    left = client_to_screen(hwnd, 0, 0)
    right = client_to_screen(hwnd, rect[2], 0)
    if not left or not right:
        return False
    return right[0] <= left[0]


def is_foreground(hwnd: int) -> bool:
    if not IS_WINDOWS:
        return False
    fg = USER32.GetForegroundWindow()
    return int(fg) == int(hwnd) or is_child_of_foreground(hwnd, fg)


def is_child_of_foreground(hwnd: int, fg: int) -> bool:
    if not IS_WINDOWS:
        return False
    root = USER32.GetAncestor(fg, 2)  # GA_ROOT
    return int(root) == int(hwnd)


def bring_to_front(hwnd: int) -> None:
    if not IS_WINDOWS:
        return
    try:
        USER32.ShowWindow(hwnd, 9)  # SW_RESTORE
        USER32.SetForegroundWindow(hwnd)
    except Exception as exc:  # noqa: BLE001
        log.debug("nu pot aduce fereastra in fata: %s", exc)


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def monitor_rects() -> list[tuple[int, int, int, int]]:
    """Dreptunghiurile monitoarelor, in pixeli fizici (0 = tot ecranul virtual)."""
    if not IS_WINDOWS:
        return []
    monitors = []
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def _cb(hmon, _hdc, _rect, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if USER32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            monitors.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    USER32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
    return monitors


def foreground_hwnd() -> int:
    return int(USER32.GetForegroundWindow()) if IS_WINDOWS else 0


def window_title(hwnd: int) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    length = USER32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    USER32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def list_windows() -> list[tuple[int, str]]:
    """Ferestre vizibile, cu titlu (pentru selectia aplicatiei)."""
    if not IS_WINDOWS:
        return []
    out: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lparam):
        if USER32.IsWindowVisible(hwnd):
            title = window_title(hwnd)
            if title.strip() and USER32.GetWindow(hwnd, 4) == 0:  # GW_OWNER == 0
                out.append((int(hwnd), title))
        return True

    USER32.EnumWindows(_enum, 0)
    return out


def active_window_title() -> str:
    if not IS_WINDOWS:
        return ""
    hwnd = USER32.GetForegroundWindow()
    length = USER32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    USER32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


class Hotkeys:
    """Hotkeys globale cu hotkey.Modifier + virtual key code (RegisterHotKey)."""

    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004

    def __init__(self):
        self._ids: dict[int, tuple[int, int]] = {}
        self._next_id = 1

    def register(self, vk: int, mods: int, name: str) -> bool:
        if not IS_WINDOWS:
            return False
        hwnd = 0
        if not USER32.RegisterHotKey(hwnd, self._next_id, mods, vk):
            log.warning("nu am putut inregistra hotkey %s (poate e folosit de alt program)", name)
            return False
        self._ids[self._next_id] = (mods, vk)
        self._next_id += 1
        return True

    @staticmethod
    def poll() -> list[int]:
        """Incasele de mesaje: returneaza ID-urile de hotkey apasate."""
        if not IS_WINDOWS:
            return []
        msg = wintypes.MSG()
        seen: list[int] = []
        while USER32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
            if msg.message == 0x0312:  # WM_HOTKEY
                seen.append(int(msg.wParam))
            USER32.TranslateMessage(ctypes.byref(msg))
            USER32.DispatchMessageW(ctypes.byref(msg))
        return seen
