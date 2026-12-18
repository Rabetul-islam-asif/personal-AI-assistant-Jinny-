"""Pure-Python 3.13 Windows DesktopDriver fallback (zero mandatory extra packages)."""

from __future__ import annotations

import ctypes
import io
import queue
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from jini.core.config import CONFIG
from jini.core.logging_setup import log
from jini.desktop.commands import Command, parse_command
from jini.desktop.driver_base import (
    CommandResult,
    DesktopDriver,
    DisplayInfo,
    DriverCapabilities,
    OverlayShape,
    WindowInfo,
)
from jini.desktop.elements import AxElement, AxElementTable
from jini.desktop.frame_ring import Frame
from jini.safety.modes import ExecutionMode

try:
    import mss
except Exception:
    mss = None

try:
    import uiautomation as auto
except Exception:
    auto = None

try:
    from PIL import Image
except Exception:
    Image = None

EVENT_TAG = 0x4A49_4E49  # "JINI"
TEXT_CHAR_GAP_S = 0.015  # Win11 Notepad VK_PACKET burst pacing

# Win32 constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
WHEEL_DELTA = 120

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0

WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_MOUSEHWHEEL = 0x020E
WM_CHAR = 0x0102

ES_PASSWORD = 0x0020
GWL_STYLE = -16
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
BI_RGB = 0
DIB_RGB_COLORS = 0

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SW_RESTORE = 9

_EXTENDED_VKS = frozenset(
    {
        0x21, 0x22, 0x23, 0x24,  # PageUp, PageDown, End, Home
        0x25, 0x26, 0x27, 0x28,  # Left, Up, Right, Down
        0x2D, 0x2E,              # Insert, Delete
        0x5B, 0x5C, 0x5D,        # LWin, RWin, Apps
        0x6F,                    # Numpad Divide
        0xA3, 0xA5,              # RControl, RMenu
    }
)

_VK_MAP: Dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "option": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "super": 0x5B,
    "meta": 0x5B,
    "cmd": 0x5B,
    "esc": 0x1B,
    "escape": 0x1B,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "backspace": 0x08,
    "space": 0x20,
    "home": 0x24,
    "end": 0x23,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "left": 0x25,
    "arrowleft": 0x25,
    "up": 0x26,
    "arrowup": 0x26,
    "right": 0x27,
    "arrowright": 0x27,
    "down": 0x28,
    "arrowdown": 0x28,
    "pageup": 0x21,
    "pagedown": 0x22,
    "capslock": 0x14,
}
for _fn_i in range(1, 25):
    _VK_MAP[f"f{_fn_i}"] = 0x70 + (_fn_i - 1)


def is_own_input_extra_info(extra_info: int) -> bool:
    """Return True if a low-level hook event originated from Jinni's tagged SendInput."""
    return (int(extra_info) & 0xFFFFFFFF) == EVENT_TAG


def is_extended_vk(vk: int) -> bool:
    """Return True if virtual key requires KEYEVENTF_EXTENDEDKEY in SendInput."""
    return int(vk) in _EXTENDED_VKS


def quantize_virtual_desktop(pixel: int, origin: int, extent: int) -> int:
    """Convert physical pixel coordinate into 16-bit absolute virtual-desktop coordinate."""
    ext = int(extent)
    if ext <= 0:
        raise ValueError(f"Desktop extent must be positive, got {ext}")
    offset = int(pixel) - int(origin)
    if offset < 0 or offset >= ext:
        raise ValueError(f"Screen coordinate {pixel} outside desktop range [{origin}, {origin + ext})")
    return ((2 * offset + 1) * 32768) // ext


def encode_unicode_key_events(text: str) -> List[Tuple[int, int]]:
    """Encode arbitrary Unicode string (including Bengali/emoji) into UTF-16 KEYEVENTF_UNICODE pairs."""
    events: List[Tuple[int, int]] = []
    if not text:
        return events
    raw_u16 = text.encode("utf-16-le")
    for idx in range(0, len(raw_u16), 2):
        code_unit = int.from_bytes(raw_u16[idx : idx + 2], "little")
        events.append((code_unit, KEYEVENTF_UNICODE))
        events.append((code_unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    return events


def lookup_virtual_key(key_name: str) -> Optional[int]:
    """Map key name or single ASCII char to Windows VK code."""
    k = str(key_name or "").strip().lower()
    if not k:
        return None
    if k in _VK_MAP:
        return _VK_MAP[k]
    if len(k) == 1:
        b = ord(k)
        if ord("a") <= b <= ord("z"):
            return ord(k.upper())
        if ord("0") <= b <= ord("9"):
            return b
        if sys.platform == "win32":
            res = _u32.VkKeyScanW(k)
            if res != -1:
                return int(res) & 0xFF
    return None


class PhysicalPixels:
    """RAII thread-scoped DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 guard."""

    def __init__(self) -> None:
        self._prev = None

    def __enter__(self) -> "PhysicalPixels":
        if sys.platform != "win32":
            return self
        try:
            user32 = ctypes.windll.user32
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            self._prev = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            self._prev = None
        return self

    def __exit__(self, *_args) -> None:
        if sys.platform != "win32" or not self._prev:
            return
        try:
            ctypes.windll.user32.SetThreadDpiAwarenessContext(self._prev)
        except Exception:
            pass
        self._prev = None


if sys.platform == "win32":
    from ctypes import wintypes

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", _MOUSEINPUT),
            ("ki", _KEYBDINPUT),
            ("hi", _HARDWAREINPUT),
        ]

    class _INPUT(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("ii", _INPUT_UNION),
        ]

    class _KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("pt", wintypes.POINT),
            ("mouseData", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", ctypes.c_long),
            ("biHeight", ctypes.c_long),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", ctypes.c_long),
            ("biYPelsPerMeter", ctypes.c_long),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    _HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _g32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        _dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
    except Exception:
        _dwm = None

    _u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    _u32.SendInput.restype = wintypes.UINT
    _u32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _u32.SetWindowsHookExW.restype = wintypes.HHOOK
    _u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _u32.CallNextHookEx.restype = ctypes.c_ssize_t
    _u32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    _u32.UnhookWindowsHookEx.restype = wintypes.BOOL
    _u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _u32.GetMessageW.restype = ctypes.c_int
    _u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _u32.TranslateMessage.restype = wintypes.BOOL
    _u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _u32.DispatchMessageW.restype = ctypes.c_ssize_t
    _u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u32.PostThreadMessageW.restype = wintypes.BOOL
    _u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u32.PostMessageW.restype = wintypes.BOOL
    _u32.WindowFromPoint.argtypes = [wintypes.POINT]
    _u32.WindowFromPoint.restype = wintypes.HWND
    _u32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _u32.ScreenToClient.restype = wintypes.BOOL
    _u32.GetDC.argtypes = [wintypes.HWND]
    _u32.GetDC.restype = wintypes.HDC
    _u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _u32.ReleaseDC.restype = ctypes.c_int
    _u32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u32.GetWindowDisplayAffinity.restype = wintypes.BOOL
    _u32.IsWindowVisible.argtypes = [wintypes.HWND]
    _u32.IsWindowVisible.restype = wintypes.BOOL
    _u32.IsWindowEnabled.argtypes = [wintypes.HWND]
    _u32.IsWindowEnabled.restype = wintypes.BOOL
    _u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.ShowWindow.restype = wintypes.BOOL
    _u32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _u32.SetForegroundWindow.restype = wintypes.BOOL
    _u32.GetForegroundWindow.argtypes = []
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.SetFocus.argtypes = [wintypes.HWND]
    _u32.SetFocus.restype = wintypes.HWND
    _u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.GetWindowLongW.restype = ctypes.c_long
    _u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u32.GetClassNameW.restype = ctypes.c_int
    _u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _u32.GetWindowTextLengthW.restype = ctypes.c_int
    _u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u32.GetWindowTextW.restype = ctypes.c_int
    _u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _u32.GetWindowRect.restype = wintypes.BOOL
    _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _u32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _u32.GetSystemMetrics.restype = ctypes.c_int
    _u32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    _u32.EnumWindows.restype = wintypes.BOOL
    _u32.EnumChildWindows.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.LPARAM]
    _u32.EnumChildWindows.restype = wintypes.BOOL
    _u32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), ctypes.c_void_p, wintypes.LPARAM]
    _u32.EnumDisplayMonitors.restype = wintypes.BOOL
    _u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
    _u32.GetMonitorInfoW.restype = wintypes.BOOL
    _u32.VkKeyScanW.argtypes = [wintypes.WCHAR]
    _u32.VkKeyScanW.restype = ctypes.c_short

    _g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _g32.CreateCompatibleDC.restype = wintypes.HDC
    _g32.DeleteDC.argtypes = [wintypes.HDC]
    _g32.DeleteDC.restype = wintypes.BOOL
    _g32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    _g32.CreateDIBSection.restype = wintypes.HBITMAP
    _g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _g32.SelectObject.restype = wintypes.HGDIOBJ
    _g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _g32.DeleteObject.restype = wintypes.BOOL
    _g32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    _g32.BitBlt.restype = wintypes.BOOL

    _k32.GetCurrentThreadId.argtypes = []
    _k32.GetCurrentThreadId.restype = wintypes.DWORD

    if _dwm is not None:
        _dwm.DwmFlush.argtypes = []
        _dwm.DwmFlush.restype = ctypes.c_long


class Win32InputMonitor:
    """Dedicated WH_KEYBOARD_LL + WH_MOUSE_LL listener ignoring EVENT_TAG synthetic input."""

    def __init__(self, on_event: Callable[[Dict[str, Any]], None]) -> None:
        self._on_event = on_event
        self._events: queue.SimpleQueue[Dict[str, Any]] = queue.SimpleQueue()
        self._stop = threading.Event()
        self._hook_tid: int = 0
        self._ready = threading.Event()
        self._started = False
        self._kb_proc = None
        self._ms_proc = None
        self._pump_thread: Optional[threading.Thread] = None
        self._dispatch_thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        if sys.platform != "win32" or self._started:
            return sys.platform == "win32" and self._started
        self._stop.clear()
        self._ready.clear()
        self._pump_thread = threading.Thread(target=self._run_pump, daemon=True, name="JinniInputHookPump")
        self._dispatch_thread = threading.Thread(
            target=self._run_dispatch, daemon=True, name="JinniInputHookDispatch"
        )
        self._dispatch_thread.start()
        self._pump_thread.start()
        self._ready.wait(timeout=3.0)
        self._started = bool(self._hook_tid)
        return self._started

    def stop(self) -> None:
        self._stop.set()
        if sys.platform == "win32" and self._hook_tid:
            try:
                _u32.PostThreadMessageW(self._hook_tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        self._events.put({"kind": "_quit"})
        if self._pump_thread and self._pump_thread.is_alive():
            self._pump_thread.join(timeout=1.5)
        if self._dispatch_thread and self._dispatch_thread.is_alive():
            self._dispatch_thread.join(timeout=1.5)
        self._started = False
        self._hook_tid = 0

    def _run_dispatch(self) -> None:
        while not self._stop.is_set():
            try:
                ev = self._events.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev.get("kind") == "_quit":
                break
            try:
                self._on_event(ev)
            except Exception:
                pass

    def _run_pump(self) -> None:
        if sys.platform != "win32":
            self._ready.set()
            return
        q = self._events

        def kb_cb(code: int, wparam: int, lparam: int) -> int:
            if code == HC_ACTION and lparam:
                info = ctypes.cast(lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                if not is_own_input_extra_info(info.dwExtraInfo):
                    msg = int(wparam) & 0xFFFF
                    if msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        vk = int(info.vkCode)
                        if vk == 0xB3 or (0xC3 <= vk <= 0xDA):
                            return _u32.CallNextHookEx(None, code, wparam, lparam)
                        q.put_nowait(
                            {
                                "kind": "escape" if vk == 0x1B else "key_down",
                                "vk": vk,
                                "ts": time.monotonic(),
                            }
                        )
            return _u32.CallNextHookEx(None, code, wparam, lparam)

        def ms_cb(code: int, wparam: int, lparam: int) -> int:
            if code == HC_ACTION and lparam:
                info = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                if not is_own_input_extra_info(info.dwExtraInfo):
                    msg = int(wparam) & 0xFFFF
                    if msg == WM_MOUSEMOVE:
                        q.put_nowait(
                            {
                                "kind": "mouse_move",
                                "x": int(info.pt.x),
                                "y": int(info.pt.y),
                                "ts": time.monotonic(),
                            }
                        )
                    elif msg in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN, WM_XBUTTONDOWN, WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                        q.put_nowait(
                            {
                                "kind": "mouse_wheel" if msg in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL) else "mouse_click",
                                "x": int(info.pt.x),
                                "y": int(info.pt.y),
                                "ts": time.monotonic(),
                            }
                        )
            return _u32.CallNextHookEx(None, code, wparam, lparam)

        self._kb_proc = _HOOKPROC(kb_cb)
        self._ms_proc = _HOOKPROC(ms_cb)

        kb_hook = _u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc, 0, 0)
        ms_hook = _u32.SetWindowsHookExW(WH_MOUSE_LL, self._ms_proc, 0, 0)
        if not kb_hook or not ms_hook:
            if kb_hook:
                _u32.UnhookWindowsHookEx(kb_hook)
            if ms_hook:
                _u32.UnhookWindowsHookEx(ms_hook)
            self._ready.set()
            return

        self._hook_tid = int(_k32.GetCurrentThreadId())
        self._ready.set()

        msg = wintypes.MSG()
        while not self._stop.is_set():
            ret = _u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0:
                break
            if ret < 0:
                q.put_nowait({"kind": "hooks_lost", "ts": time.monotonic()})
                break
            _u32.TranslateMessage(ctypes.byref(msg))
            _u32.DispatchMessageW(ctypes.byref(msg))

        _u32.UnhookWindowsHookEx(kb_hook)
        _u32.UnhookWindowsHookEx(ms_hook)


def parse_shell_scope(target_app: Optional[str]) -> Optional[str]:
    """Classify special UIA shell sentinel targets (`@taskbar`, `@desktop`, `@shell`)."""
    raw = (target_app or "").strip().lower()
    if raw == "@taskbar":
        return "taskbar"
    if raw == "@desktop":
        return "desktop"
    if raw == "@shell":
        return "shell"
    return None


def _find_shell_hwnds(scope: str) -> List[int]:
    if sys.platform != "win32":
        return []
    find_ex = _u32.FindWindowExW
    find_ex.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    find_ex.restype = wintypes.HWND
    found: List[int] = []

    def _add(hwnd) -> None:
        val = int(hwnd or 0)
        if val and val not in found:
            found.append(val)

    if scope in ("taskbar", "shell"):
        _add(find_ex(None, None, "Shell_TrayWnd", None))
        prev = None
        while True:
            sec = find_ex(None, prev, "Shell_SecondaryTrayWnd", None)
            if not sec:
                break
            _add(sec)
            prev = sec

    if scope in ("desktop", "shell"):
        found_dt = False
        progman = find_ex(None, None, "Progman", None)
        if progman:
            dv = find_ex(progman, None, "SHELLDLL_DefView", None)
            if dv:
                _add(dv)
                found_dt = True
        if not found_dt:
            prev = None
            while True:
                worker = find_ex(None, prev, "WorkerW", None)
                if not worker:
                    break
                dv = find_ex(worker, None, "SHELLDLL_DefView", None)
                if dv:
                    _add(dv)
                    found_dt = True
                    break
                prev = worker
        if not found_dt and progman:
            _add(progman)
    return found


def _append_child_windows(root_hwnd: int, elements: List[AxElement], limit: int = 500) -> bool:
    """Append visible child control snapshots for `root_hwnd`; returns True if truncated."""
    truncated = False
    EnumChild = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def child_cb(chwnd, _lp):
        nonlocal truncated
        if len(elements) >= limit:
            truncated = True
            return False
        chw = wintypes.HWND(chwnd)
        if not _u32.IsWindowVisible(chw):
            return True
        style = _u32.GetWindowLongW(chw, GWL_STYLE)
        cls_buf = ctypes.create_unicode_buffer(64)
        _u32.GetClassNameW(chw, cls_buf, 64)
        cls_name = cls_buf.value.lower()
        is_pwd = bool(("edit" in cls_name) and (style & ES_PASSWORD))
        rect = wintypes.RECT()
        if not _u32.GetWindowRect(chw, ctypes.byref(rect)):
            return True
        w = max(0, int(rect.right - rect.left))
        h = max(0, int(rect.bottom - rect.top))
        if w <= 0 or h <= 0:
            return True
        name = ""
        if not is_pwd:
            tlen = _u32.GetWindowTextLengthW(chw)
            if tlen > 0:
                tbuf = ctypes.create_unicode_buffer(min(tlen + 1, 256))
                _u32.GetWindowTextW(chw, tbuf, len(tbuf))
                name = tbuf.value.strip()
        role = "field" if "edit" in cls_name else ("button" if "button" in cls_name else "control")
        elements.append(
            AxElement(
                index=len(elements) + 1,
                role=role,
                name="" if is_pwd else name,
                automation_id=cls_name,
                rect=(int(rect.left), int(rect.top), w, h),
                enabled=bool(_u32.IsWindowEnabled(chw)),
                is_password=is_pwd,
                hwnd=int(chwnd),
            )
        )
        return True

    _u32.EnumChildWindows(wintypes.HWND(root_hwnd), EnumChild(child_cb), 0)
    return truncated


class PythonDesktopDriver(DesktopDriver):
    """Pure-Python Windows driver implementing capture, UIA/Win32 elements, input, and LL hooks."""

    def __init__(self, *, enable_hooks: bool = True) -> None:
        super().__init__()
        self._enable_hooks = bool(enable_hooks)
        self._monitor: Optional[Win32InputMonitor] = None
        self._held_vks: set[int] = set()
        self._held_buttons: set[str] = set()
        self._input_lock = threading.Lock()
        self._started = False

    def start(self) -> bool:
        if self._started:
            return True
        if self._enable_hooks and sys.platform == "win32":
            self._monitor = Win32InputMonitor(self._emit_hook)
            if not self._monitor.start():
                log("Win32InputMonitor failed to start low-level hooks")
        self._started = True
        return True

    def stop(self) -> None:
        self.release_all()
        if self._monitor is not None:
            self._monitor.stop()
            self._monitor = None
        self._started = False

    def capabilities(self) -> DriverCapabilities:
        from jini.ui.window import probe_capture_exclusion

        return DriverCapabilities(
            backend="python",
            capture_api="mss" if mss is not None else "win32-gdi",
            wda_excluded=probe_capture_exclusion() if sys.platform == "win32" else False,
            uia_available=auto is not None or sys.platform == "win32",
            hooks_available=bool(self._monitor and self._monitor._started),
            private_mode=False,
            background_mode=True,
        )

    def _virtual_bounds(self) -> Tuple[int, int, int, int]:
        if sys.platform != "win32":
            return (0, 0, 1920, 1080)
        with PhysicalPixels():
            vx = int(_u32.GetSystemMetrics(SM_XVIRTUALSCREEN))
            vy = int(_u32.GetSystemMetrics(SM_YVIRTUALSCREEN))
            vw = max(1, int(_u32.GetSystemMetrics(SM_CXVIRTUALSCREEN)))
            vh = max(1, int(_u32.GetSystemMetrics(SM_CYVIRTUALSCREEN)))
            return (vx, vy, vw, vh)

    def _cursor_pixels(self) -> Tuple[int, int]:
        vx, vy, vw, vh = self._virtual_bounds()
        if sys.platform != "win32":
            return (vx + vw // 2, vy + vh // 2)
        with PhysicalPixels():
            pt = wintypes.POINT()
            ok = False
            if hasattr(_u32, "GetPhysicalCursorPos"):
                ok = bool(_u32.GetPhysicalCursorPos(ctypes.byref(pt)))
            if not ok:
                ok = bool(_u32.GetCursorPos(ctypes.byref(pt)))
            if ok:
                return (int(pt.x), int(pt.y))
        return (vx + vw // 2, vy + vh // 2)

    def _resolve_target_px(
        self,
        target: Dict[str, Any],
        target_el: Optional[AxElement] = None,
    ) -> Optional[Tuple[int, int, bool]]:
        vx, vy, vw, vh = self._virtual_bounds()
        if target_el is not None:
            px, py = target_el.center
            return (px, py, False)
        if target.get("at_pointer"):
            px, py = self._cursor_pixels()
            return (px, py, True)
        if "rel" in target:
            cx, cy = self._cursor_pixels()
            px = max(vx, min(vx + vw - 1, cx + int(target["rel"][0])))
            py = max(vy, min(vy + vh - 1, cy + int(target["rel"][1])))
            return (px, py, False)
        if "norm" in target:
            px, py = self._norm_to_pixel(target["norm"])
            return (px, py, False)
        return None

    def cursor_pos(self) -> Tuple[float, float]:
        vx, vy, vw, vh = self._virtual_bounds()
        px, py = self._cursor_pixels()
        nx = min(1.0, max(0.0, (float(px) - vx) / max(1.0, float(vw - 1))))
        ny = min(1.0, max(0.0, (float(py) - vy) / max(1.0, float(vh - 1))))
        return (nx, ny)

    def displays(self) -> List[DisplayInfo]:
        if sys.platform != "win32":
            return [DisplayInfo(id="PRIMARY", bounds=(0, 0, 1920, 1080), scale_factor=1.0, primary=True)]
        items: List[DisplayInfo] = []
        with PhysicalPixels():
            EnumProc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

            def cb(hmon, _hdc, _rect, _lparam):
                mi = _MONITORINFOEXW()
                mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
                if _u32.GetMonitorInfoW(wintypes.HMONITOR(hmon), ctypes.byref(mi)):
                    r = mi.rcMonitor
                    dpi_x = wintypes.UINT(96)
                    dpi_y = wintypes.UINT(96)
                    try:
                        ctypes.windll.shcore.GetDpiForMonitor(wintypes.HMONITOR(hmon), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
                    except Exception:
                        pass
                    items.append(
                        DisplayInfo(
                            id=mi.szDevice.rstrip("\x00") or f"DISPLAY{len(items) + 1}",
                            bounds=(int(r.left), int(r.top), max(1, int(r.right - r.left)), max(1, int(r.bottom - r.top))),
                            scale_factor=float(dpi_x.value or 96) / 96.0,
                            primary=bool(mi.dwFlags & 1),
                        )
                    )
                return 1

            _u32.EnumDisplayMonitors(None, None, EnumProc(cb), 0)
        return items or [DisplayInfo(id="PRIMARY", bounds=self._virtual_bounds(), scale_factor=1.0, primary=True)]

    def active_window(self) -> Optional[WindowInfo]:
        if sys.platform != "win32":
            return None
        hwnd = int(_u32.GetForegroundWindow() or 0)
        if not hwnd:
            return None
        return self._window_info(hwnd)

    def _window_info(self, hwnd: int) -> WindowInfo:
        hw = wintypes.HWND(hwnd)
        length = _u32.GetWindowTextLengthW(hw)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            _u32.GetWindowTextW(hw, buf, length + 1)
            title = buf.value.strip()
        pid = wintypes.DWORD(0)
        _u32.GetWindowThreadProcessId(hw, ctypes.byref(pid))
        rect = wintypes.RECT()
        bounds = (0, 0, 0, 0)
        if _u32.GetWindowRect(hw, ctypes.byref(rect)):
            bounds = (int(rect.left), int(rect.top), max(0, int(rect.right - rect.left)), max(0, int(rect.bottom - rect.top)))
        return WindowInfo(hwnd=hwnd, pid=int(pid.value), title=title, bounds=bounds)

    def list_windows(self) -> List[WindowInfo]:
        if sys.platform != "win32":
            return []
        out: List[WindowInfo] = []
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lp):
            if _u32.IsWindowVisible(wintypes.HWND(hwnd)):
                info = self._window_info(int(hwnd))
                if info.title and info.title not in ("Default IME", "MSCTFIME UI"):
                    out.append(info)
            return True

        _u32.EnumWindows(EnumProc(cb), 0)
        return out

    def focus_window(self, title_substr: str) -> bool:
        q = (title_substr or "").strip().lower()
        if not q or sys.platform != "win32":
            return False
        for win in self.list_windows():
            if q in win.title.lower():
                hw = wintypes.HWND(win.hwnd)
                _u32.ShowWindow(hw, SW_RESTORE)
                _u32.SetForegroundWindow(hw)
                return True
        return False

    def _capture_gdi_image(self, bounds: Tuple[int, int, int, int]) -> "Image.Image":
        if Image is None:
            raise RuntimeError("Pillow is required for screen capture")
        x, y, w, h = bounds
        with PhysicalPixels():
            screen_dc = _u32.GetDC(0)
            mem_dc = 0
            hbmp = 0
            old_bmp = 0
            try:
                mem_dc = _g32.CreateCompatibleDC(screen_dc)
                bmi = _BITMAPINFO()
                bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bmi.bmiHeader.biWidth = w
                bmi.bmiHeader.biHeight = -h  # top-down DIB
                bmi.bmiHeader.biPlanes = 1
                bmi.bmiHeader.biBitCount = 32
                bmi.bmiHeader.biCompression = BI_RGB
                bits_ptr = ctypes.c_void_p(0)
                hbmp = _g32.CreateDIBSection(screen_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), 0, 0)
                if not hbmp or not bits_ptr.value:
                    raise RuntimeError("CreateDIBSection failed")
                old_bmp = _g32.SelectObject(mem_dc, hbmp)
                if not _g32.BitBlt(mem_dc, 0, 0, w, h, screen_dc, x, y, SRCCOPY | CAPTUREBLT):
                    raise RuntimeError("BitBlt failed")
                raw = ctypes.string_at(bits_ptr.value, w * h * 4)
                return Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1).copy()
            finally:
                if mem_dc and old_bmp:
                    _g32.SelectObject(mem_dc, old_bmp)
                if hbmp:
                    _g32.DeleteObject(hbmp)
                if mem_dc:
                    _g32.DeleteDC(mem_dc)
                if screen_dc:
                    _u32.ReleaseDC(0, screen_dc)

    def capture_snapshot(
        self,
        *,
        capture_scope: str = "screen",
        target_app: Optional[str] = None,
        exclude_hwnds: Sequence[int] = (),
    ) -> Frame:
        if sys.platform != "win32":
            raise RuntimeError("PythonDesktopDriver capture requires Windows")
        from jini.ui.window import WDA_EXCLUDEFROMCAPTURE

        hidden_hwnds: List[int] = []
        if CONFIG.get("capture_exclude_fallback_hide", True):
            for hwnd in exclude_hwnds:
                if not hwnd:
                    continue
                actual = wintypes.DWORD(0)
                ok = _u32.GetWindowDisplayAffinity(wintypes.HWND(int(hwnd)), ctypes.byref(actual))
                if not (ok and int(actual.value) == WDA_EXCLUDEFROMCAPTURE):
                    if _u32.IsWindowVisible(wintypes.HWND(int(hwnd))):
                        _u32.ShowWindow(wintypes.HWND(int(hwnd)), SW_HIDE)
                        hidden_hwnds.append(int(hwnd))
            if hidden_hwnds and _dwm is not None:
                try:
                    _dwm.DwmFlush()
                except Exception:
                    pass

        try:
            bounds = self._virtual_bounds()
            if mss is not None:
                with mss.mss() as sct:
                    mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                    raw_shot = sct.grab(mon)
                    img = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")
            else:
                img = self._capture_gdi_image(bounds)

            scale_factor = 1.0
            for disp in self.displays():
                if disp.primary:
                    scale_factor = disp.scale_factor
                    break
            max_edge = 1600
            if max(img.width, img.height) > max_edge:
                scale_ratio = max_edge / float(max(img.width, img.height))
                scale_factor *= scale_ratio
                img = img.resize(
                    (max(1, int(img.width * scale_ratio)), max(1, int(img.height * scale_ratio))),
                    Image.Resampling.LANCZOS,
                )
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            jpg = buf.getvalue()
            active = self.active_window()
            return self.frame_ring.push(
                ts=time.monotonic(),
                width=img.width,
                height=img.height,
                scale=scale_factor,
                jpeg_bytes=jpg,
                image=img,
                active_window_title=active.title if active else "",
                active_window_pid=active.pid if active else 0,
            )
        finally:
            for hwnd in hidden_hwnds:
                try:
                    _u32.ShowWindow(wintypes.HWND(hwnd), SW_SHOWNOACTIVATE)
                except Exception:
                    pass

    def read_ax_tree(self, target_app: Optional[str] = None) -> AxElementTable:
        if sys.platform != "win32":
            return AxElementTable()
        scope = parse_shell_scope(target_app)
        if scope is not None:
            roots = _find_shell_hwnds(scope)
            elements: List[AxElement] = []
            truncated = False
            for rh in roots:
                if _append_child_windows(rh, elements, limit=500):
                    truncated = True
                    break
            return AxElementTable(elements, truncated=truncated)

        target_hwnd = 0
        if target_app:
            q = target_app.strip().lower()
            for win in self.list_windows():
                if q in win.title.lower():
                    target_hwnd = win.hwnd
                    break
        if not target_hwnd:
            active = self.active_window()
            target_hwnd = active.hwnd if active else 0
        if not target_hwnd:
            return AxElementTable()

        elements = []
        truncated = _append_child_windows(target_hwnd, elements, limit=500)
        return AxElementTable(elements, truncated=truncated)

    def _send_inputs(self, inputs: Sequence[_INPUT]) -> None:
        if sys.platform != "win32" or not inputs:
            return
        arr = (_INPUT * len(inputs))(*inputs)
        sent = _u32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))
        if sent != len(inputs):
            raise RuntimeError(f"SendInput sent {sent}/{len(inputs)} events")

    def _make_mouse_input(self, dx: int, dy: int, data: int, flags: int) -> _INPUT:
        return _INPUT(
            type=INPUT_MOUSE,
            ii=_INPUT_UNION(
                mi=_MOUSEINPUT(dx=dx, dy=dy, mouseData=data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=EVENT_TAG)
            ),
        )

    def _make_key_input(self, vk: int, scan: int, flags: int) -> _INPUT:
        return _INPUT(
            type=INPUT_KEYBOARD,
            ii=_INPUT_UNION(
                ki=_KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=EVENT_TAG)
            ),
        )

    @staticmethod
    def _pack_point_lparam(px: int, py: int) -> int:
        return ((int(py) & 0xFFFF) << 16) | (int(px) & 0xFFFF)

    def _target_hwnd_at(self, target_app: str, px: int, py: int) -> Tuple[Optional[wintypes.HWND], str]:
        q = str(target_app or "").strip().lower()
        if not q:
            return None, "off_target_window"
        matching_pids = {
            int(w.pid)
            for w in self.list_windows()
            if w.pid and (q in (w.title or "").lower() or q in (w.process_name or "").lower())
        }
        if not matching_pids:
            return None, "no_target_app"
        hwnd_pt = _u32.WindowFromPoint(wintypes.POINT(int(px), int(py)))
        if not hwnd_pt:
            return None, "off_target_window"
        pt_pid = wintypes.DWORD(0)
        _u32.GetWindowThreadProcessId(hwnd_pt, ctypes.byref(pt_pid))
        if int(pt_pid.value) not in matching_pids:
            return None, "off_target_window"
        return hwnd_pt, ""

    def _background_post_pointer(self, cmd: Command, target_app: str, t0: float) -> CommandResult:
        resolved = self._resolve_target_px(cmd.args.get("target") or {})
        if resolved is None:
            return CommandResult(ok=False, via="blocked", error_code="bad_command", message="Unresolved target")
        px, py, _in_place = resolved
        hwnd_pt, err_code = self._target_hwnd_at(target_app, px, py)
        if hwnd_pt is None:
            msg = "Target window missing" if err_code == "no_target_app" else "Cursor/target outside target window"
            return CommandResult(ok=False, via="blocked", error_code=err_code, message=msg)

        if cmd.verb == "scroll":
            dy = int(cmd.args.get("dy", 0))
            dx = int(cmd.args.get("dx", 0))
            lp = self._pack_point_lparam(px, py)
            if dy:
                delta = max(-20, min(20, dy)) * WHEEL_DELTA
                _u32.PostMessageW(hwnd_pt, WM_MOUSEWHEEL, ((delta & 0xFFFF) << 16), lp)
            if dx:
                delta = max(-20, min(20, -dx)) * WHEEL_DELTA
                _u32.PostMessageW(hwnd_pt, WM_MOUSEHWHEEL, ((delta & 0xFFFF) << 16), lp)
            return CommandResult(ok=True, via="bg-mousewheel", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        client = wintypes.POINT(int(px), int(py))
        _u32.ScreenToClient(hwnd_pt, ctypes.byref(client))
        lp = self._pack_point_lparam(client.x, client.y)
        btn = "right" if cmd.verb == "right_click" else str(cmd.args.get("button", "left")).lower()
        cnt = 2 if cmd.verb == "double" else max(1, min(5, int(cmd.args.get("count", 1))))
        dn, up, mk = {
            "left": (WM_LBUTTONDOWN, WM_LBUTTONUP, 0x0001),
            "right": (WM_RBUTTONDOWN, WM_RBUTTONUP, 0x0002),
            "middle": (WM_MBUTTONDOWN, WM_MBUTTONUP, 0x0010),
        }.get(btn, (WM_LBUTTONDOWN, WM_LBUTTONUP, 0x0001))
        _u32.PostMessageW(hwnd_pt, WM_MOUSEMOVE, 0, lp)
        for idx in range(cnt):
            if idx > 0:
                time.sleep(0.015)
            _u32.PostMessageW(hwnd_pt, dn, mk, lp)
            _u32.PostMessageW(hwnd_pt, up, 0, lp)
        return CommandResult(ok=True, via="bg-postmessage", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

    def _norm_to_pixel(self, norm: Tuple[float, float]) -> Tuple[int, int]:
        vx, vy, vw, vh = self._virtual_bounds()
        px = vx + min(vw - 1, max(0, int(round(norm[0] * (vw - 1)))))
        py = vy + min(vh - 1, max(0, int(round(norm[1] * (vh - 1)))))
        return px, py

    def execute(
        self,
        command: Command | Dict[str, Any] | str,
        *,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        target_el: Optional[AxElement] = None,
        ax_table: Optional[AxElementTable] = None,
        target_app: Optional[str] = None,
    ) -> CommandResult:
        t0 = time.perf_counter()
        cmd = parse_command(command)

        if mode == ExecutionMode.GUIDE and cmd.mutating:
            return CommandResult(ok=False, via="guide-refused", error_code="bad_command", message="Guide mode never acts")
        if target_el is not None and target_el.is_password:
            return CommandResult(ok=False, via="blocked", error_code="password_protected", message="Password field blocked")
        if target_el is not None and ax_table is not None:
            ok_live, reason = ax_table.verify_still_valid(target_el)
            if not ok_live:
                return CommandResult(ok=False, via="blocked", error_code=reason, message=f"Element check failed: {reason}")
        if mode == ExecutionMode.DRY_RUN:
            return CommandResult(ok=True, via="dry-run", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
        if mode == ExecutionMode.GUIDE:
            return CommandResult(ok=True, via="overlay", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
        if sys.platform != "win32":
            return CommandResult(ok=False, via="noop", error_code="bad_command", message="Requires Windows")

        if cmd.verb == "wait":
            time.sleep(cmd.args["ms"] / 1000.0)
            return CommandResult(ok=True, via="noop", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
        if not cmd.mutating:
            return CommandResult(ok=True, via="noop", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if mode == ExecutionMode.BACKGROUND:
            if cmd.verb in ("el_type", "el_press", "el_focus"):
                if target_el is None or not target_el.hwnd:
                    return CommandResult(
                        ok=False,
                        via="blocked",
                        error_code="stale_target",
                        message=f"{cmd.verb} in Background mode requires a live element HWND",
                    )
                hwnd_target = wintypes.HWND(target_el.hwnd)
                if cmd.verb == "el_type":
                    text = str(cmd.args.get("text", ""))
                    raw_u16 = text.encode("utf-16-le")
                    for idx in range(0, len(raw_u16), 2):
                        code_unit = int.from_bytes(raw_u16[idx : idx + 2], "little")
                        _u32.PostMessageW(hwnd_target, WM_CHAR, code_unit, 0)
                    return CommandResult(ok=True, via="pid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
                if cmd.verb == "el_press":
                    _u32.PostMessageW(hwnd_target, WM_LBUTTONDOWN, 1, 0)
                    _u32.PostMessageW(hwnd_target, WM_LBUTTONUP, 0, 0)
                    return CommandResult(ok=True, via="pid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
                _u32.SetFocus(hwnd_target)
                return CommandResult(ok=True, via="ax-focus", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
            if target_app and cmd.verb in ("click", "double", "right_click", "scroll"):
                return self._background_post_pointer(cmd, target_app, t0)
            return CommandResult(
                ok=False,
                via="blocked",
                error_code="bad_command",
                message=f"'{cmd.verb}' requires Drive mode (drive_consent=True); blocked in Background mode",
            )

        if mode != ExecutionMode.DRIVE:
            return CommandResult(ok=False, via="blocked", error_code="bad_command", message=f"Unsupported mode: {mode}")

        if cmd.verb == "hold":
            key = cmd.args["key"]
            if key in ("left", "right", "middle", "mouse"):
                btn = "left" if key == "mouse" else key
                dn = {"left": MOUSEEVENTF_LEFTDOWN, "right": MOUSEEVENTF_RIGHTDOWN, "middle": MOUSEEVENTF_MIDDLEDOWN}[btn]
                with self._input_lock:
                    self._send_inputs([self._make_mouse_input(0, 0, 0, dn)])
                    self._held_buttons.add(btn)
                return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
            vk = lookup_virtual_key(key)
            if vk is None:
                return CommandResult(ok=False, via="blocked", error_code="bad_command", message="Unknown hold key")
            flags = KEYEVENTF_EXTENDEDKEY if is_extended_vk(vk) else 0
            with self._input_lock:
                self._send_inputs([self._make_key_input(vk, 0, flags)])
                self._held_vks.add(vk)
            return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb == "release":
            key = cmd.args["key"]
            if key == "all":
                self.release_all()
                return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
            if key in ("left", "right", "middle", "mouse"):
                btn = "left" if key == "mouse" else key
                up = {"left": MOUSEEVENTF_LEFTUP, "right": MOUSEEVENTF_RIGHTUP, "middle": MOUSEEVENTF_MIDDLEUP}[btn]
                with self._input_lock:
                    self._send_inputs([self._make_mouse_input(0, 0, 0, up)])
                    self._held_buttons.discard(btn)
                return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
            vk = lookup_virtual_key(key)
            if vk is None:
                return CommandResult(ok=False, via="blocked", error_code="bad_command", message="Unknown release key")
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if is_extended_vk(vk) else 0)
            with self._input_lock:
                self._send_inputs([self._make_key_input(vk, 0, flags)])
                self._held_vks.discard(vk)
            return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb == "scroll":
            dy = int(cmd.args.get("dy", 0))
            dx = int(cmd.args.get("dx", 0))
            target = cmd.args.get("target") or {}
            seq: List[_INPUT] = []
            resolved = self._resolve_target_px(target)
            if resolved is not None and not resolved[2]:
                vx, vy, vw, vh = self._virtual_bounds()
                seq.append(
                    self._make_mouse_input(
                        quantize_virtual_desktop(resolved[0], vx, vw),
                        quantize_virtual_desktop(resolved[1], vy, vh),
                        0,
                        MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | MOUSEEVENTF_MOVE,
                    )
                )
            if dy:
                seq.append(self._make_mouse_input(0, 0, dy * WHEEL_DELTA, MOUSEEVENTF_WHEEL))
            if dx:
                seq.append(self._make_mouse_input(0, 0, -dx * WHEEL_DELTA, MOUSEEVENTF_HWHEEL))
            if seq:
                with self._input_lock:
                    self._send_inputs(seq)
            return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb in ("type", "el_type"):
            text = str(cmd.args.get("text", ""))
            with self._input_lock:
                pairs = encode_unicode_key_events(text)
                for i in range(0, len(pairs), 2):
                    down_scan, down_flags = pairs[i]
                    up_scan, up_flags = pairs[i + 1]
                    self._send_inputs(
                        [
                            self._make_key_input(0, down_scan, down_flags),
                            self._make_key_input(0, up_scan, up_flags),
                        ]
                    )
                    if i + 2 < len(pairs):
                        time.sleep(TEXT_CHAR_GAP_S)
            return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb == "press":
            vks = [lookup_virtual_key(k) for k in cmd.args["keys"]]
            if any(v is None for v in vks):
                return CommandResult(ok=False, via="blocked", error_code="bad_command", message="Unknown key name")
            seq: List[_INPUT] = []
            for vk in vks:
                flags = KEYEVENTF_EXTENDEDKEY if is_extended_vk(vk) else 0
                seq.append(self._make_key_input(vk, 0, flags))
            for vk in reversed(vks):
                flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if is_extended_vk(vk) else 0)
                seq.append(self._make_key_input(vk, 0, flags))
            with self._input_lock:
                self._send_inputs(seq)
            return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb in ("click", "double", "right_click", "move", "el_press"):
            vx, vy, vw, vh = self._virtual_bounds()
            in_place = False
            if cmd.verb == "el_press":
                if target_el is None:
                    return CommandResult(ok=False, via="blocked", error_code="stale_target", message="Unresolved element")
                px, py = target_el.center
            else:
                resolved = self._resolve_target_px(cmd.args["target"], target_el=target_el)
                if resolved is None:
                    return CommandResult(ok=False, via="blocked", error_code="stale_target", message="Unresolved target")
                px, py, in_place = resolved
            seq: List[_INPUT] = []
            if not in_place:
                ax = quantize_virtual_desktop(px, vx, vw)
                ay = quantize_virtual_desktop(py, vy, vh)
                seq.append(self._make_mouse_input(ax, ay, 0, MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | MOUSEEVENTF_MOVE))
            if cmd.verb != "move":
                btn = "left" if cmd.verb == "el_press" else cmd.args.get("button", "left")
                cnt = 1 if cmd.verb == "el_press" else cmd.args.get("count", 1)
                dn, up = {
                    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
                    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
                    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
                }[btn]
                for _ in range(cnt):
                    seq.append(self._make_mouse_input(0, 0, 0, dn))
                    seq.append(self._make_mouse_input(0, 0, 0, up))
            with self._input_lock:
                self._send_inputs(seq)
            return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb == "drag":
            ft = cmd.args.get("from_target", {})
            tt = cmd.args.get("to_target", {})
            r_start = self._resolve_target_px(ft)
            r_end = self._resolve_target_px(tt)
            if r_start is None or r_end is None:
                return CommandResult(ok=False, via="blocked", error_code="stale_target", message="Drag requires valid start/end targets")
            x0, y0, _ = r_start
            x1, y1, _ = r_end
            vx, vy, vw, vh = self._virtual_bounds()
            seq = [
                self._make_mouse_input(
                    quantize_virtual_desktop(x0, vx, vw),
                    quantize_virtual_desktop(y0, vy, vh),
                    0,
                    MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | MOUSEEVENTF_MOVE,
                ),
                self._make_mouse_input(0, 0, 0, MOUSEEVENTF_LEFTDOWN),
                self._make_mouse_input(
                    quantize_virtual_desktop((x0 + x1) // 2, vx, vw),
                    quantize_virtual_desktop((y0 + y1) // 2, vy, vh),
                    0,
                    MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | MOUSEEVENTF_MOVE,
                ),
                self._make_mouse_input(
                    quantize_virtual_desktop(x1, vx, vw),
                    quantize_virtual_desktop(y1, vy, vh),
                    0,
                    MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | MOUSEEVENTF_MOVE,
                ),
                self._make_mouse_input(0, 0, 0, MOUSEEVENTF_LEFTUP),
            ]
            with self._input_lock:
                self._send_inputs(seq)
            return CommandResult(ok=True, via="hid-events", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb == "el_focus" and target_el is not None and target_el.hwnd:
            _u32.SetFocus(wintypes.HWND(target_el.hwnd))
            return CommandResult(ok=True, via="ax-focus", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        return CommandResult(ok=False, via="blocked", error_code="bad_command", message=f"Unsupported verb in Drive mode: {cmd.verb}")

    def draw_overlay(self, shapes: Sequence[OverlayShape]) -> bool:
        return True

    def clear_overlay(self) -> bool:
        return True

    def release_all(self) -> None:
        if sys.platform != "win32":
            self._held_vks.clear()
            self._held_buttons.clear()
            return
        with self._input_lock:
            seq: List[_INPUT] = []
            for vk in list(self._held_vks):
                flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if is_extended_vk(vk) else 0)
                seq.append(self._make_key_input(vk, 0, flags))
            for btn in list(self._held_buttons):
                up = {
                    "left": MOUSEEVENTF_LEFTUP,
                    "right": MOUSEEVENTF_RIGHTUP,
                    "middle": MOUSEEVENTF_MIDDLEUP,
                }.get(btn)
                if up:
                    seq.append(self._make_mouse_input(0, 0, 0, up))
            self._held_vks.clear()
            self._held_buttons.clear()
            if seq:
                try:
                    self._send_inputs(seq)
                except Exception:
                    pass
