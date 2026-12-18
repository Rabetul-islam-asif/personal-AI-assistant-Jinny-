"""Native Win32 layered sprite window (ULW_ALPHA) & loopback pixel transport for frameless Robot mode."""

from __future__ import annotations

import ctypes
import math
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional, Tuple

try:
    import numpy as np
except Exception:
    np = None

from jini.core.logging_setup import log

# Win32 constants
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

CS_DBLCLKS = 0x0008

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_SETCURSOR = 0x0020
WM_WINDOWPOSCHANGED = 0x0047
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_MOUSELEAVE = 0x02A3
WM_APP = 0x8000
WM_APP_FRAME = WM_APP + 101
WM_APP_CMD = WM_APP + 102

HTCLIENT = 1
TME_LEAVE = 0x00000002

BI_RGB = 0
DIB_RGB_COLORS = 0
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01

DWMWA_NCRENDERING_POLICY = 2
DWMNCRP_DISABLED = 1
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_DONOTROUND = 1

IDC_ARROW = 32512
IDC_HAND = 32649
IDC_SIZEALL = 32646

MONITOR_DEFAULTTONEAREST = 2


def rgba_to_premultiplied_bgra(
    raw_bytes: bytes,
    w: int,
    h: int,
    bottom_up: bool = True,
    already_premultiplied: bool = True,
) -> bytes:
    """Convert raw RGBA byte buffer into bottom-up premultiplied BGRA bytes for Win32 DIBSection."""
    expected = int(w) * int(h) * 4
    if w <= 0 or h <= 0 or len(raw_bytes) != expected:
        raise ValueError(f"Expected {expected} RGBA bytes for {w}x{h}, got {len(raw_bytes)}")

    if np is not None:
        src = np.frombuffer(raw_bytes, dtype=np.uint8).reshape((h, w, 4))
        if not bottom_up:
            src = src[::-1]
        r = src[:, :, 0]
        g = src[:, :, 1]
        b = src[:, :, 2]
        a = src[:, :, 3]
        if not already_premultiplied:
            a16 = a.astype(np.uint16)
            r = ((r.astype(np.uint16) * a16 + 127) // 255).astype(np.uint8)
            g = ((g.astype(np.uint16) * a16 + 127) // 255).astype(np.uint8)
            b = ((b.astype(np.uint16) * a16 + 127) // 255).astype(np.uint8)
        else:
            # Strict AC_SRC_ALPHA invariant (RGB <= A) avoids desktop fringing on glow sprites
            r = np.minimum(r, a)
            g = np.minimum(g, a)
            b = np.minimum(b, a)
        out = np.empty((h, w, 4), dtype=np.uint8)
        out[:, :, 0] = b
        out[:, :, 1] = g
        out[:, :, 2] = r
        out[:, :, 3] = a
        return out.tobytes()

    # Pure-Python fallback (slow path, avoids crashing if numpy missing)
    stride = w * 4
    buf = bytearray(expected)
    for row in range(h):
        src_row = row if bottom_up else (h - 1 - row)
        base_src = src_row * stride
        base_dst = row * stride
        for col in range(0, stride, 4):
            r = raw_bytes[base_src + col]
            g = raw_bytes[base_src + col + 1]
            b = raw_bytes[base_src + col + 2]
            a = raw_bytes[base_src + col + 3]
            if not already_premultiplied:
                r = (r * a + 127) // 255
                g = (g * a + 127) // 255
                b = (b * a + 127) // 255
            else:
                if r > a:
                    r = a
                if g > a:
                    g = a
                if b > a:
                    b = a
            buf[base_dst + col] = b
            buf[base_dst + col + 1] = g
            buf[base_dst + col + 2] = r
            buf[base_dst + col + 3] = a
    return bytes(buf)


if sys.platform == "win32":
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_ubyte),
            ("BlendFlags", ctypes.c_ubyte),
            ("SourceConstantAlpha", ctypes.c_ubyte),
            ("AlphaFormat", ctypes.c_ubyte),
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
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

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", RECT),
            ("rcWork", RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class TRACKMOUSEEVENT(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("hwndTrack", wintypes.HWND),
            ("dwHoverTime", wintypes.DWORD),
        ]

    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", POINT),
        ]

    class WINDOWPOS(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("hwndInsertAfter", wintypes.HWND),
            ("x", ctypes.c_int),
            ("y", ctypes.c_int),
            ("cx", ctypes.c_int),
            ("cy", ctypes.c_int),
            ("flags", wintypes.UINT),
        ]

    # Private Win32 DLL bindings so argtypes/restype never interfere with global ctypes.windll
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    except Exception:
        _dwmapi = None

    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    _user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    _user32.LoadCursorW.restype = wintypes.HANDLE
    _user32.SetCursor.argtypes = [wintypes.HANDLE]
    _user32.SetCursor.restype = wintypes.HANDLE

    _user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    _user32.RegisterClassExW.restype = wintypes.ATOM
    _user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    _user32.UnregisterClassW.restype = wintypes.BOOL

    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL

    _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.DefWindowProcW.restype = LRESULT

    _user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    _user32.DispatchMessageW.restype = LRESULT
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None

    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL

    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.SetCapture.argtypes = [wintypes.HWND]
    _user32.SetCapture.restype = wintypes.HWND
    _user32.ReleaseCapture.argtypes = []
    _user32.ReleaseCapture.restype = wintypes.BOOL
    _user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
    _user32.TrackMouseEvent.restype = wintypes.BOOL
    _user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
    _user32.MonitorFromPoint.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL

    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND,
        wintypes.HDC,
        ctypes.POINTER(POINT),
        ctypes.POINTER(SIZE),
        wintypes.HDC,
        ctypes.POINTER(POINT),
        wintypes.COLORREF,
        ctypes.POINTER(BLENDFUNCTION),
        wintypes.DWORD,
    ]
    _user32.UpdateLayeredWindow.restype = wintypes.BOOL

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL

    if _dwmapi is not None:
        _dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        _dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long


class _KeepAliveHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class RobotLayeredWindow:
    """
    Frameless Win32 WS_EX_LAYERED companion window updated via UpdateLayeredWindow (ULW_ALPHA).

    Receives raw RGBA pixel frames over an authenticated localhost HTTP/1.1 keep-alive channel
    from a hidden WebView2 WebGL/2D-Canvas producer and handles all drag, click, double-click,
    right-click, hover, and cursor telemetry natively in WndProc.
    """

    def __init__(
        self,
        *,
        on_click: Optional[Callable[[], None]] = None,
        on_double_click: Optional[Callable[[], None]] = None,
        on_right_click: Optional[Callable[[], None]] = None,
        on_hover: Optional[Callable[[bool], None]] = None,
        on_cursor: Optional[Callable[[float, float, bool], None]] = None,
        on_drag_state: Optional[Callable[[bool, float, float], None]] = None,
        on_moved: Optional[Callable[[int, int], None]] = None,
    ):
        self._on_click = on_click
        self._on_double_click = on_double_click
        self._on_right_click = on_right_click
        self._on_hover = on_hover
        self._on_cursor = on_cursor
        self._on_drag_state = on_drag_state
        self._on_moved = on_moved

        self.token = secrets.token_hex(16)
        self._httpd: Optional[_KeepAliveHTTPServer] = None
        self._http_thread: Optional[threading.Thread] = None
        self.url: str = ""

        self._ui_thread: Optional[threading.Thread] = None
        self._ready_event = threading.Event()
        self._hwnd: int = 0
        self.capture_excluded: bool = False
        self._class_name = f"JiniRobotLayered_{id(self)}_{secrets.token_hex(4)}"
        self._wndproc_ref = None
        self._closed = False
        self._visible_requested = False
        self._has_frame = False
        self._topmost = True

        self._x = 120
        self._y = 120
        self._pw = 220
        self._ph = 260

        # Persistent GDI DIBSection owned by the Win32 UI thread
        self._mem_dc = 0
        self._hbmp = 0
        self._old_bmp = 0
        self._bits_ptr = ctypes.c_void_p(0)
        self._dib_w = 0
        self._dib_h = 0

        # Single-slot frame queue with backpressure
        self._frame_lock = threading.Lock()
        self._pending_frame: Optional[Tuple[bytes, int, int]] = None
        self._frame_msg_posted = False

        # Command queue for cross-thread UI mutations
        self._cmd_lock = threading.Lock()
        self._pending_cmds: list[Tuple[str, tuple]] = []

        # Mouse & drag state (UI thread only)
        self._pressed = False
        self._dragging = False
        self._press_cursor = (0, 0)
        self._press_win = (0, 0)
        self._prev_cursor = (0, 0)
        self._prev_ts = 0.0
        self._last_vel_emit = 0.0
        self._last_cursor_emit = 0.0
        self._hover_tracked = False
        self._cursor_arrow = 0
        self._cursor_hand = 0

    @property
    def hwnd(self) -> int:
        return int(self._hwnd or 0)

    def start(self) -> bool:
        """Start the local HTTP/1.1 frame server and native Win32 layered HWND thread."""
        if self._closed:
            return False
        if not self._httpd:
            self._start_http_server()
        if sys.platform != "win32":
            return True
        if self._ui_thread and self._ui_thread.is_alive():
            return bool(self._hwnd)
        self._ready_event.clear()
        self._ui_thread = threading.Thread(
            target=self._run_win32_loop,
            name="JiniRobotLayeredUI",
            daemon=True,
        )
        self._ui_thread.start()
        self._ready_event.wait(timeout=4.0)
        return bool(self._hwnd)

    def _start_http_server(self) -> None:
        owner = self

        class FrameHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):  # noqa: A002
                return

            def _send_cors(self):
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type, X-Jini-Token, X-Frame-W, X-Frame-H, X-Bottom-Up, X-Premultiplied",
                )
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")

            def _reply(self, code: int, body: bytes = b""):
                self.send_response(code)
                self._send_cors()
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_OPTIONS(self):  # noqa: N802
                self._reply(204)

            def do_POST(self):  # noqa: N802
                if self.path != "/f":
                    self._reply(404)
                    return
                if self.headers.get("X-Jini-Token", "") != owner.token:
                    self._reply(403)
                    return
                try:
                    w = int(self.headers.get("X-Frame-W", "0"))
                    h = int(self.headers.get("X-Frame-H", "0"))
                    clen = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._reply(400)
                    return
                if not (32 <= w <= 1024 and 32 <= h <= 1024) or clen != w * h * 4:
                    if 0 < clen <= 8 * 1024 * 1024:
                        try:
                            self.rfile.read(clen)
                        except Exception:
                            pass
                    self._reply(400)
                    return
                try:
                    raw = self.rfile.read(clen)
                except Exception:
                    return
                if len(raw) != clen:
                    self._reply(400)
                    return
                bottom_up = self.headers.get("X-Bottom-Up", "1") != "0"
                premult = self.headers.get("X-Premultiplied", "1") != "0"
                ok = owner.push_rgba_frame(
                    raw, w, h, bottom_up=bottom_up, already_premultiplied=premult
                )
                self._reply(204 if ok else 500)

        srv = _KeepAliveHTTPServer(("127.0.0.1", 0), FrameHandler)
        port = srv.server_address[1]
        self._httpd = srv
        self.url = f"http://127.0.0.1:{port}/f"
        self._http_thread = threading.Thread(
            target=srv.serve_forever,
            kwargs={"poll_interval": 0.25},
            name="JiniRobotFrameHTTP",
            daemon=True,
        )
        self._http_thread.start()

    def push_rgba_frame(
        self,
        raw_rgba: bytes,
        w: int,
        h: int,
        *,
        bottom_up: bool = True,
        already_premultiplied: bool = True,
    ) -> bool:
        """Convert raw RGBA pixels to premultiplied bottom-up BGRA and schedule ULW_ALPHA blit."""
        if self._closed or w <= 0 or h <= 0:
            return False
        try:
            bgra = rgba_to_premultiplied_bgra(
                raw_rgba, w, h, bottom_up=bottom_up, already_premultiplied=already_premultiplied
            )
        except Exception:
            return False
        should_post = False
        with self._frame_lock:
            self._pending_frame = (bgra, int(w), int(h))
            if not self._frame_msg_posted:
                self._frame_msg_posted = True
                should_post = True
        if should_post and sys.platform == "win32" and self._hwnd:
            _user32.PostMessageW(self._hwnd, WM_APP_FRAME, 0, 0)
        return True

    def _enqueue_cmd(self, cmd: str, *args) -> None:
        if self._closed:
            return
        with self._cmd_lock:
            self._pending_cmds.append((cmd, args))
        if sys.platform == "win32" and self._hwnd:
            _user32.PostMessageW(self._hwnd, WM_APP_CMD, 0, 0)

    def show(self, x: int, y: int, pw: int, ph: int, topmost: bool = True) -> None:
        """Show layered robot at physical coordinates (x, y) and physical pixel buffer (pw, ph)."""
        if not self._hwnd:
            self.start()
        self._visible_requested = True
        self._enqueue_cmd("show", int(x), int(y), int(pw), int(ph), bool(topmost))

    def hide(self) -> None:
        """Hide layered robot window without closing its loopback endpoint."""
        self._visible_requested = False
        self._has_frame = False
        with self._frame_lock:
            self._pending_frame = None
        if self._hwnd:
            self._enqueue_cmd("hide")

    def move(self, x: int, y: int) -> None:
        if self._hwnd:
            self._enqueue_cmd("move", int(x), int(y))

    def set_topmost(self, topmost: bool) -> None:
        if self._hwnd:
            self._enqueue_cmd("topmost", bool(topmost))

    def get_rect(self) -> Tuple[int, int, int, int]:
        if sys.platform == "win32" and self._hwnd:
            r = RECT()
            if _user32.GetWindowRect(self._hwnd, ctypes.byref(r)):
                return (
                    int(r.left),
                    int(r.top),
                    max(1, int(r.right - r.left)),
                    max(1, int(r.bottom - r.top)),
                )
        return (int(self._x), int(self._y), int(self._pw), int(self._ph))

    def _fire_async(self, fn: Optional[Callable], *args) -> None:
        if fn is None:
            return
        threading.Thread(target=self._safe_invoke, args=(fn, *args), daemon=True).start()

    @staticmethod
    def _safe_invoke(fn: Callable, *args) -> None:
        try:
            fn(*args)
        except Exception as e:
            log(f"robot_window callback error: {e}")

    def _work_area_for_cursor(self, cx: int, cy: int) -> Tuple[int, int, int, int]:
        pt = POINT(int(cx), int(cy))
        hmon = _user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if _user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            return int(r.left), int(r.top), int(r.right), int(r.bottom)
        return 0, 0, 1920, 1080

    def _clamp_pos_to_work(self, nx: int, ny: int, ref_cx: int, ref_cy: int) -> Tuple[int, int]:
        wl, wt, wr, wb = self._work_area_for_cursor(ref_cx, ref_cy)
        # Keep robot interactive body comfortably reachable on-screen
        pad_x = min(64, self._pw // 3)
        pad_y = min(64, self._ph // 3)
        min_x = wl - pad_x
        max_x = max(min_x, wr - self._pw + pad_x)
        min_y = wt - pad_y
        max_y = max(min_y, wb - self._ph + pad_y)
        return max(min_x, min(nx, max_x)), max(min_y, min(ny, max_y))

    def _ensure_dib(self, w: int, h: int) -> bool:
        if self._dib_w == w and self._dib_h == h and self._hbmp and self._mem_dc and self._bits_ptr.value:
            return True
        self._free_dib()
        screen_dc = _user32.GetDC(0)
        mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = h  # Positive height => bottom-up rows matching gl.readPixels!
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bits_ptr = ctypes.c_void_p(0)
        hbmp = _gdi32.CreateDIBSection(
            screen_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), 0, 0
        )
        _user32.ReleaseDC(0, screen_dc)
        if not hbmp or not mem_dc or not bits_ptr.value:
            if hbmp:
                _gdi32.DeleteObject(hbmp)
            if mem_dc:
                _gdi32.DeleteDC(mem_dc)
            return False
        old_bmp = _gdi32.SelectObject(mem_dc, hbmp)
        self._mem_dc = mem_dc
        self._hbmp = hbmp
        self._old_bmp = old_bmp or 0
        self._bits_ptr = bits_ptr
        self._dib_w = w
        self._dib_h = h
        return True

    def _free_dib(self) -> None:
        if self._mem_dc:
            if self._old_bmp:
                _gdi32.SelectObject(self._mem_dc, self._old_bmp)
                self._old_bmp = 0
            if self._hbmp:
                _gdi32.DeleteObject(self._hbmp)
                self._hbmp = 0
            _gdi32.DeleteDC(self._mem_dc)
            self._mem_dc = 0
        elif self._hbmp:
            _gdi32.DeleteObject(self._hbmp)
            self._hbmp = 0
        self._bits_ptr = ctypes.c_void_p(0)
        self._dib_w = 0
        self._dib_h = 0

    def _blit_frame(self, bgra: bytes, w: int, h: int) -> None:
        if not self._hwnd or not self._visible_requested:
            return
        if not self._ensure_dib(w, h):
            return
        ctypes.memmove(self._bits_ptr.value, bgra, len(bgra))
        self._pw = w
        self._ph = h
        pt_dst = POINT(int(self._x), int(self._y))
        size = SIZE(int(w), int(h))
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        ok = _user32.UpdateLayeredWindow(
            self._hwnd,
            0,
            ctypes.byref(pt_dst),
            ctypes.byref(size),
            self._mem_dc,
            ctypes.byref(pt_src),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )
        if ok and not self._has_frame:
            self._has_frame = True
            insert_after = wintypes.HWND(HWND_TOPMOST if self._topmost else HWND_NOTOPMOST)
            _user32.SetWindowPos(
                self._hwnd,
                insert_after,
                int(self._x),
                int(self._y),
                int(w),
                int(h),
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )

    def _drain_cmds(self) -> None:
        with self._cmd_lock:
            cmds = list(self._pending_cmds)
            self._pending_cmds.clear()
        for cmd, args in cmds:
            if cmd == "show":
                x, y, pw, ph, topmost = args
                self._x = x
                self._y = y
                self._pw = pw
                self._ph = ph
                self._topmost = topmost
                insert_after = wintypes.HWND(HWND_TOPMOST if topmost else HWND_NOTOPMOST)
                swp = SWP_NOACTIVATE | (SWP_SHOWWINDOW if self._has_frame else 0)
                _user32.SetWindowPos(self._hwnd, insert_after, x, y, pw, ph, swp)
            elif cmd == "hide":
                if self._pressed:
                    _user32.ReleaseCapture()
                    self._pressed = False
                    self._dragging = False
                _user32.ShowWindow(self._hwnd, SW_HIDE)
            elif cmd == "move":
                x, y = args
                self._x, self._y = x, y
                _user32.SetWindowPos(
                    self._hwnd, 0, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
                )
            elif cmd == "topmost":
                (topmost,) = args
                self._topmost = topmost
                insert_after = wintypes.HWND(HWND_TOPMOST if topmost else HWND_NOTOPMOST)
                _user32.SetWindowPos(
                    self._hwnd, insert_after, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                )

    def _run_win32_loop(self) -> None:
        hinst = _kernel32.GetModuleHandleW(None)
        self._cursor_arrow = _user32.LoadCursorW(0, ctypes.cast(IDC_ARROW, wintypes.LPCWSTR))
        self._cursor_hand = _user32.LoadCursorW(0, ctypes.cast(IDC_HAND, wintypes.LPCWSTR))

        def wndproc(hwnd, msg, wparam, lparam):
            try:
                if msg == WM_APP_FRAME:
                    self._drain_cmds()
                    with self._frame_lock:
                        frame = self._pending_frame
                        self._pending_frame = None
                        self._frame_msg_posted = False
                    if frame is not None:
                        bgra, w, h = frame
                        self._blit_frame(bgra, w, h)
                    return 0

                if msg == WM_APP_CMD:
                    self._drain_cmds()
                    return 0

                if msg == WM_WINDOWPOSCHANGED:
                    wp = ctypes.cast(lparam, ctypes.POINTER(WINDOWPOS)).contents
                    if not (wp.flags & SWP_NOMOVE):
                        self._x = int(wp.x)
                        self._y = int(wp.y)
                    return 0

                if msg == WM_SETCURSOR:
                    hit = lparam & 0xFFFF
                    if hit == HTCLIENT and self._cursor_hand:
                        _user32.SetCursor(self._cursor_hand)
                        return 1

                if msg == WM_LBUTTONDOWN:
                    pt = POINT()
                    _user32.GetCursorPos(ctypes.byref(pt))
                    self._pressed = True
                    self._dragging = False
                    self._press_cursor = (int(pt.x), int(pt.y))
                    self._press_win = (int(self._x), int(self._y))
                    self._prev_cursor = self._press_cursor
                    self._prev_ts = time.perf_counter()
                    _user32.SetCapture(hwnd)
                    return 0

                if msg == WM_MOUSEMOVE:
                    if not self._hover_tracked:
                        tme = TRACKMOUSEEVENT(
                            ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE, hwnd, 0
                        )
                        if _user32.TrackMouseEvent(ctypes.byref(tme)):
                            self._hover_tracked = True
                            self._fire_async(self._on_hover, True)

                    pt = POINT()
                    _user32.GetCursorPos(ctypes.byref(pt))
                    cx, cy = int(pt.x), int(pt.y)
                    now = time.perf_counter()

                    if self._pressed:
                        dx0 = cx - self._press_cursor[0]
                        dy0 = cy - self._press_cursor[1]
                        if not self._dragging and math.hypot(dx0, dy0) >= 4.0:
                            self._dragging = True
                            self._fire_async(self._on_drag_state, True, 0.0, 0.0)
                        if self._dragging:
                            nx, ny = self._clamp_pos_to_work(
                                self._press_win[0] + dx0,
                                self._press_win[1] + dy0,
                                cx,
                                cy,
                            )
                            self._x, self._y = nx, ny
                            _user32.SetWindowPos(
                                hwnd,
                                0,
                                nx,
                                ny,
                                0,
                                0,
                                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                            )
                            if now - self._last_vel_emit >= 0.032:
                                dt = max(0.008, now - self._prev_ts)
                                vx = (cx - self._prev_cursor[0]) / dt
                                vy = (cy - self._prev_cursor[1]) / dt
                                self._prev_cursor = (cx, cy)
                                self._prev_ts = now
                                self._last_vel_emit = now
                                self._fire_async(self._on_drag_state, True, vx, vy)
                    elif self._on_cursor and (now - self._last_cursor_emit >= 0.095):
                        self._last_cursor_emit = now
                        center_x = self._x + self._pw * 0.5
                        center_y = self._y + self._ph * 0.42
                        nx = max(-1.0, min(1.0, (cx - center_x) / max(80.0, self._pw * 1.4)))
                        ny = max(-1.0, min(1.0, (cy - center_y) / max(80.0, self._ph * 1.4)))
                        self._fire_async(self._on_cursor, nx, ny, True)
                    return 0

                if msg == WM_MOUSELEAVE:
                    self._hover_tracked = False
                    self._fire_async(self._on_hover, False)
                    return 0

                if msg == WM_LBUTTONUP:
                    if self._pressed:
                        _user32.ReleaseCapture()
                        self._pressed = False
                        was_drag = self._dragging
                        self._dragging = False
                        if was_drag:
                            self._fire_async(self._on_drag_state, False, 0.0, 0.0)
                            self._fire_async(self._on_moved, int(self._x), int(self._y))
                        else:
                            self._fire_async(self._on_click)
                    return 0

                if msg == WM_LBUTTONDBLCLK:
                    if self._pressed:
                        _user32.ReleaseCapture()
                        self._pressed = False
                        self._dragging = False
                    self._fire_async(self._on_double_click)
                    return 0

                if msg == WM_RBUTTONUP:
                    if self._pressed:
                        _user32.ReleaseCapture()
                        self._pressed = False
                        self._dragging = False
                    self._fire_async(self._on_right_click)
                    return 0

                if msg == WM_CLOSE:
                    self._free_dib()
                    _user32.DestroyWindow(hwnd)
                    return 0

                if msg == WM_DESTROY:
                    self._free_dib()
                    _user32.PostQuitMessage(0)
                    return 0
            except Exception as exc:
                log(f"robot wndproc error: {exc}")
            return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = CS_DBLCLKS
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.hCursor = self._cursor_arrow
        wc.hbrBackground = 0
        wc.lpszClassName = self._class_name

        atom = _user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready_event.set()
            return

        exstyle = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        hwnd = _user32.CreateWindowExW(
            exstyle,
            self._class_name,
            "JiniRobotSprite",
            WS_POPUP,
            int(self._x),
            int(self._y),
            int(self._pw),
            int(self._ph),
            0,
            0,
            hinst,
            None,
        )
        self._hwnd = int(hwnd or 0)
        if self._hwnd and _dwmapi is not None:
            try:
                nc_off = ctypes.c_int(DWMNCRP_DISABLED)
                _dwmapi.DwmSetWindowAttribute(
                    wintypes.HWND(self._hwnd),
                    DWMWA_NCRENDERING_POLICY,
                    ctypes.byref(nc_off),
                    ctypes.sizeof(nc_off),
                )
                no_round = ctypes.c_int(DWMWCP_DONOTROUND)
                _dwmapi.DwmSetWindowAttribute(
                    wintypes.HWND(self._hwnd),
                    DWMWA_WINDOW_CORNER_PREFERENCE,
                    ctypes.byref(no_round),
                    ctypes.sizeof(no_round),
                )
            except Exception:
                pass
        if self._hwnd:
            try:
                from jini.core.config import CONFIG
                from jini.ui.window import exclude_from_capture

                if CONFIG.get("capture_exclude_hud", True):
                    self.capture_excluded = bool(exclude_from_capture(self._hwnd))
            except Exception:
                self.capture_excluded = False
        self._ready_event.set()

        msg = MSG()
        while _user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

        self._free_dib()
        self._hwnd = 0
        try:
            _user32.UnregisterClassW(self._class_name, hinst)
        except Exception:
            pass

    def close(self) -> None:
        """Tear down Win32 window, GDI DIBSection, and loopback HTTP server cleanly."""
        if self._closed:
            return
        self._closed = True
        self._visible_requested = False
        if sys.platform == "win32" and self._hwnd:
            try:
                _user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._ui_thread and self._ui_thread.is_alive():
            self._ui_thread.join(timeout=1.5)
        if self._httpd is not None:
            srv = self._httpd
            self._httpd = None
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        self._hwnd = 0
