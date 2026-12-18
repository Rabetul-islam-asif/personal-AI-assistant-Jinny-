"""Native window geometry, styles, multi-monitor docking, hotkeys, and system tray."""

import ctypes
import os
import struct
import sys
import threading

try:
    import webview
except Exception:
    webview = None

from jini.core.config import ASSETS, BASE_DIR, CONFIG
from jini.core.logging_setup import log

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

_wda_user32 = None
if sys.platform == "win32":
    try:
        from ctypes import wintypes as _wintypes

        _wda_user32 = ctypes.WinDLL("user32", use_last_error=True)
        _wda_user32.SetWindowDisplayAffinity.argtypes = [_wintypes.HWND, _wintypes.DWORD]
        _wda_user32.SetWindowDisplayAffinity.restype = _wintypes.BOOL
        _wda_user32.GetWindowDisplayAffinity.argtypes = [
            _wintypes.HWND,
            ctypes.POINTER(_wintypes.DWORD),
        ]
        _wda_user32.GetWindowDisplayAffinity.restype = _wintypes.BOOL
        _wda_user32.CreateWindowExW.argtypes = [
            _wintypes.DWORD,
            _wintypes.LPCWSTR,
            _wintypes.LPCWSTR,
            _wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            _wintypes.HWND,
            _wintypes.HMENU,
            _wintypes.HINSTANCE,
            _wintypes.LPVOID,
        ]
        _wda_user32.CreateWindowExW.restype = _wintypes.HWND
        _wda_user32.DestroyWindow.argtypes = [_wintypes.HWND]
        _wda_user32.DestroyWindow.restype = _wintypes.BOOL
    except Exception:
        _wda_user32 = None


def exclude_from_capture(hwnd: int) -> bool:
    """Exclude a Win32 HWND from screen capture via WDA_EXCLUDEFROMCAPTURE and verify."""
    if sys.platform != "win32" or not hwnd or _wda_user32 is None:
        return False
    try:
        from ctypes import wintypes

        target = wintypes.HWND(int(hwnd))
        if not _wda_user32.SetWindowDisplayAffinity(target, WDA_EXCLUDEFROMCAPTURE):
            return False
        actual = wintypes.DWORD(WDA_NONE)
        if not _wda_user32.GetWindowDisplayAffinity(target, ctypes.byref(actual)):
            return False
        return int(actual.value) == WDA_EXCLUDEFROMCAPTURE
    except Exception as e:
        log(f"exclude_from_capture warning: {e}")
        return False


def probe_capture_exclusion() -> bool:
    """Probe whether the active Windows DWM environment honors WDA_EXCLUDEFROMCAPTURE."""
    if sys.platform != "win32" or _wda_user32 is None:
        return False
    WS_POPUP = 0x80000000
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000
    hwnd = None
    try:
        hwnd = _wda_user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            "STATIC",
            None,
            WS_POPUP,
            0,
            0,
            1,
            1,
            None,
            None,
            None,
            None,
        )
        if not hwnd:
            return False
        return exclude_from_capture(int(hwnd))
    except Exception:
        return False
    finally:
        if hwnd:
            try:
                _wda_user32.DestroyWindow(hwnd)
            except Exception:
                pass


def screen_size():
    """Screen size available BEFORE webview.start()."""
    try:                                            # Windows: no GUI init needed
        user32 = ctypes.windll.user32
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        pass
    try:
        s = webview.screens[0]
        return s.width, s.height
    except Exception:
        return 1920, 1080


def _cursor_working_area():
    """Return (x, y, w, h) working area of the monitor containing the cursor (Windows)."""
    try:
        from ctypes import wintypes
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        MONITOR_DEFAULTTONEAREST = 2
        hmon = ctypes.windll.user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        pass
    sw, sh = screen_size()
    return 0, 0, sw, sh


def window_geometry(mode="compact"):
    if mode == "compact":
        w = CONFIG.get("compact_window", {}).get("w", 86)
        h = CONFIG.get("compact_window", {}).get("h", 86)
        margin = CONFIG.get("compact_window", {}).get("margin", 36)
    elif mode == "robot":
        w = CONFIG.get("robot_window", {}).get("w", 180)
        h = CONFIG.get("robot_window", {}).get("h", 220)
        margin = CONFIG.get("robot_window", {}).get("margin", 36)
    else:
        w = CONFIG["window"]["w"]
        h = CONFIG["window"]["h"]
        margin = CONFIG["window"]["margin"]
    sw, sh = screen_size()
    return max(0, sw - w - margin), max(0, sh - h - margin - 40), w, h


def get_hwnd(window) -> int:
    """Resolve the native Win32 HWND for a pywebview Window instance."""
    if sys.platform != "win32" or window is None:
        return 0
    try:
        from webview.platforms.winforms import BrowserView
        uid = getattr(window, "uid", "master")
        form = BrowserView.instances.get(uid)
        if not form and BrowserView.instances:
            form = next(iter(BrowserView.instances.values()))
        if form:
            return int(form.Handle.ToInt64())
    except Exception:
        pass
    try:
        hwnd = ctypes.windll.user32.FindWindowW(None, "Jini")
        return int(hwnd or 0)
    except Exception:
        return 0


def get_dpi_scale(hwnd: int = 0) -> float:
    """Return the monitor DPI scale factor (e.g. 1.0, 1.25, 1.5)."""
    if sys.platform != "win32":
        return 1.0
    try:
        if hwnd:
            dpi = ctypes.windll.user32.GetDpiForWindow(ctypes.wintypes.HWND(hwnd))
            if dpi and dpi >= 96:
                return float(dpi) / 96.0
    except Exception:
        pass
    try:
        scale_pct = ctypes.windll.shcore.GetScaleFactorForDevice(0)
        if scale_pct and scale_pct >= 100:
            return float(scale_pct) / 100.0
    except Exception:
        pass
    return 1.0


def get_window_rect(hwnd: int):
    """Return (x, y, w, h) in physical screen pixels for hwnd."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        from ctypes import wintypes
        rect = wintypes.RECT()
        ok = ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        if ok:
            return (
                int(rect.left),
                int(rect.top),
                max(1, int(rect.right - rect.left)),
                max(1, int(rect.bottom - rect.top)),
            )
    except Exception:
        pass
    return None


def get_cursor_pos():
    """Return (x, y) physical screen cursor coordinates."""
    if sys.platform != "win32":
        return (0, 0)
    try:
        from ctypes import wintypes
        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return (int(pt.x), int(pt.y))
    except Exception:
        pass
    return (0, 0)


def apply_window_shape(hwnd: int, w: int, h: int, mode: str = "expanded") -> None:
    """Clip frameless window to crisp rounded/circular bounds without WS_EX_LAYERED click-through."""
    if sys.platform != "win32" or not hwnd or w <= 0 or h <= 0:
        return
    try:
        from ctypes import wintypes

        scale = get_dpi_scale(hwnd)
        eff_scale = min(scale, 1.5) if scale > 1.0 else 1.0
        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32

        if mode == "compact":
            diam = max(40, min(int(w), int(h)) - 4)
            x0 = (int(w) - diam) // 2
            y0 = (int(h) - diam) // 2
            rgn = gdi32.CreateEllipticRgn(x0, y0, x0 + diam + 1, y0 + diam + 1)
        elif mode == "robot":
            r = int(44 * eff_scale)
            rgn = gdi32.CreateRoundRectRgn(0, 0, int(w) + 1, int(h) + 1, r, r)
        else:
            r = int(48 * eff_scale)  # matches 24px CSS border-radius
            rgn = gdi32.CreateRoundRectRgn(0, 0, int(w) + 1, int(h) + 1, r, r)

        if rgn:
            # Windows takes ownership of rgn upon success; only delete on failure
            if not user32.SetWindowRgn(wintypes.HWND(hwnd), wintypes.HRGN(rgn), True):
                gdi32.DeleteObject(rgn)

        try:
            dwmapi = ctypes.windll.dwmapi
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref)
            )
        except Exception:
            pass
    except Exception:
        pass


def set_window_pos(
    hwnd: int,
    x: int,
    y: int,
    w: int,
    h: int,
    flags: int = 0x0040,
    topmost: bool = True,
    shape_mode: str = "",
) -> bool:
    """64-bit safe Win32 SetWindowPos wrapper (avoids Error 1400 on HWND_TOPMOST=-1)."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        try:
            user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
            ]
            user32.SetWindowPos.restype = wintypes.BOOL
        except Exception:
            pass
        insert_after = wintypes.HWND(-1 if topmost else -2)
        res = user32.SetWindowPos(
            wintypes.HWND(hwnd),
            insert_after,
            int(x),
            int(y),
            int(w),
            int(h),
            int(flags),
        )
        # Re-apply window region whenever size changed (SWP_NOSIZE = 0x0001 not set)
        if res and not (flags & 0x0001) and w > 0 and h > 0:
            apply_window_shape(hwnd, w, h, mode=shape_mode or "expanded")
        return bool(res)
    except Exception as e:
        log(f"set_window_pos warning: {e}")
        return False


_PARKED_HWNDS: set[int] = set()
_PARKED_LOCK = threading.Lock()


def is_host_parked(hwnd: int) -> bool:
    """Return True if the host WebView2 Form is currently parked for frameless Robot mode."""
    if not hwnd:
        return False
    with _PARKED_LOCK:
        return int(hwnd) in _PARKED_HWNDS


def park_host_window(window, hwnd: int, parked: bool) -> bool:
    """Hide host Form off-screen with LWA_ALPHA=0 + WS_EX_TRANSPARENT while keeping WebGL alive."""
    if sys.platform != "win32" or not hwnd:
        return False
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    LWA_ALPHA = 0x00000002
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    SWP_FRAMECHANGED = 0x0020

    form = _get_winforms_form(window)
    with _PARKED_LOCK:
        if parked:
            _PARKED_HWNDS.add(int(hwnd))
        else:
            _PARKED_HWNDS.discard(int(hwnd))

    if form is not None:
        try:
            setattr(form, "_jini_parked", bool(parked))
        except Exception:
            pass

    if parked:
        try:
            # Remove any window region before parking so WebView2 renders unclipped into GPU target
            user32.SetWindowRgn(wintypes.HWND(hwnd), 0, False)
            exstyle = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
            new_ex = exstyle | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
            user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, new_ex)
            user32.SetLayeredWindowAttributes(wintypes.HWND(hwnd), 0, 0, LWA_ALPHA)
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                0,
                -120,
                -120,
                1,
                1,
                SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
            if form is not None:
                from System import Action
                from System.Drawing import Color

                def _park_ctrl():
                    try:
                        form.AllowTransparency = False
                        form.BackColor = Color.FromArgb(255, 0, 0, 0)
                        for ctrl in form.Controls:
                            ctrl.BackColor = Color.FromArgb(255, 0, 0, 0)
                            if hasattr(ctrl, "DefaultBackgroundColor"):
                                ctrl.DefaultBackgroundColor = Color.FromArgb(0, 0, 0, 0)
                    except Exception:
                        pass

                if getattr(form, "InvokeRequired", False):
                    form.Invoke(Action(_park_ctrl))
                else:
                    _park_ctrl()
            return True
        except Exception as e:
            log(f"park_host_window(park) error: {e}")
            return False

    try:
        try:
            user32.SetLayeredWindowAttributes(wintypes.HWND(hwnd), 0, 255, LWA_ALPHA)
        except Exception:
            pass
        exstyle = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        new_ex = (exstyle | WS_EX_TOOLWINDOW) & ~(WS_EX_LAYERED | WS_EX_TRANSPARENT)
        user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, new_ex)
        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            0,
            0,
            0,
            0,
            0,
            0x0001 | 0x0002 | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        set_robot_window_visuals(window, hwnd, False)
        if CONFIG.get("capture_exclude_hud", True):
            exclude_from_capture(hwnd)
        return True
    except Exception as e:
        log(f"park_host_window(unpark) error: {e}")
        return False


def configure_native_window(window):
    """Applies native Win32 window styles, taskbar click-restore, custom orb icon, and DPI-safe positioning."""
    if sys.platform != "win32" or window is None:
        return
    try:
        from webview.platforms.winforms import BrowserView
        form = BrowserView.instances.get(window.uid)
        if not form:
            return
        hwnd = int(form.Handle.ToInt64())

        # 0. Ensure WinForms does NOT use TransparencyKey (WS_EX_LAYERED colorkey),
        #    which causes Windows + WebView2 DirectComposition to pass all mouse
        #    clicks straight through the window!
        try:
            from System import Action
            from System.Drawing import Color

            def _make_hittable():
                form.TransparencyKey = Color.Empty
                form.BackColor = Color.FromArgb(255, 6, 8, 15)
                form.AllowTransparency = False

            if form.InvokeRequired:
                form.Invoke(Action(_make_hittable))
            else:
                _make_hittable()
        except Exception:
            pass

        # 1. WS_MINIMIZEBOX and WS_SYSMENU enable taskbar click-to-restore/minimize.
        #    Avoid WS_THICKFRAME here because on a frameless WinForms window
        #    it draws a white/grey non-client top border bar; interactive resizing is
        #    handled smoothly via our 8-direction edge/corner resize grips in overlay.html.
        GWL_STYLE = -16
        WS_MINIMIZEBOX = 0x00020000
        WS_SYSMENU = 0x00080000
        WS_THICKFRAME = 0x00040000
        current_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
        new_style = (current_style | WS_MINIMIZEBOX | WS_SYSMENU) & ~WS_THICKFRAME
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_STYLE, new_style)

        # 2. Set the window icons via WM_SETICON and form.Icon
        ico_path = os.path.abspath(os.path.join(ASSETS, "jini.ico"))
        if os.path.exists(ico_path):
            try:
                from System.Drawing import Icon
                form.Icon = Icon(ico_path)
            except Exception:
                pass
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            WM_SETICON = 0x0080
            hicon_sm = ctypes.windll.user32.LoadImageW(None, ico_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            hicon_lg = ctypes.windll.user32.LoadImageW(None, ico_path, IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
            if hicon_sm:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_sm)
            if hicon_lg:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_lg)

        # 3. DPI-aware positioning: anchor directly in bottom-right corner of cursor monitor
        wa_x, wa_y, wa_w, wa_h = _cursor_working_area()
        scale = get_dpi_scale(hwnd)
        eff_scale = min(scale, 1.35) if scale > 1.0 else 1.0
        w = min(int(CONFIG["window"]["w"] * eff_scale), wa_w - 40)
        h = min(int(CONFIG["window"]["h"] * eff_scale), wa_h - 40)
        margin = CONFIG["window"].get("margin", 36)
        target_x = max(10, wa_x + wa_w - w - margin)
        target_y = max(10, wa_y + wa_h - h - 16)
        topmost = bool(CONFIG.get("always_on_top", True))

        # SWP_FRAMECHANGED (0x0020) | SWP_SHOWWINDOW (0x0040)
        set_window_pos(
            hwnd, target_x, target_y, w, h, 0x0020 | 0x0040,
            topmost=topmost, shape_mode="expanded"
        )
        ctypes.windll.user32.BringWindowToTop(hwnd)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        if CONFIG.get("capture_exclude_hud", True):
            excluded = exclude_from_capture(hwnd)
            log(f"hud capture exclusion (WDA_EXCLUDEFROMCAPTURE): {excluded}")

        # 4. Hook form.Activated so clicking the taskbar button always brings Jini to the front
        def on_activated(sender, args):
            try:
                if is_host_parked(hwnd):
                    return
                set_window_pos(
                    hwnd, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040,
                    topmost=bool(CONFIG.get("always_on_top", True))
                )
                ctypes.windll.user32.BringWindowToTop(hwnd)
            except Exception:
                pass
        form.Activated += on_activated

        log(f"native window placed at ({target_x}, {target_y}, {w}, {h}) inside screen ({wa_w}x{wa_h})")
    except Exception as e:
        log(f"native window styling warning: {e}")


def make_window(bridge=None):
    if webview is None:
        return None
    w = CONFIG["window"]["w"]
    h = CONFIG["window"]["h"]
    # Disable pywebview's built-in customize.js drag selector which multiplies coordinates
    # by scale_factor on every 1px mouse move and swallows button clicks inside #top-bar.
    try:
        webview.DRAG_REGION_SELECTOR = ".jini-native-drag-disabled"
    except Exception:
        pass
    # IMPORTANT: transparent=False is required on Windows WinForms+WebView2 because
    # pywebview's transparent=True sets Form.TransparencyKey which makes the entire
    # WebView2 window click-through (WindowFromPoint == NULL). Rounded corners and
    # compact/robot shapes are rendered natively via Win32 SetWindowRgn + DWM.
    return webview.create_window(
        "Jini", url=os.path.join(BASE_DIR, "overlay.html"),
        width=w, height=h,
        frameless=True, transparent=False, background_color="#06080f",
        on_top=bool(CONFIG.get("always_on_top", True)), easy_drag=False,
        resizable=True, min_size=(70, 70),
        js_api=bridge
    )


class _DwmMargins(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def _get_winforms_form(window):
    if sys.platform != "win32" or window is None:
        return None
    try:
        from webview.platforms.winforms import BrowserView
        uid = getattr(window, "uid", "master")
        form = BrowserView.instances.get(uid)
        if not form and BrowserView.instances:
            form = next(iter(BrowserView.instances.values()))
        return form
    except Exception:
        return None


def set_form_topmost(window, on_top: bool) -> bool:
    """Sync pywebview and WinForms TopMost state cleanly."""
    if window is None:
        return False
    target = bool(on_top)
    try:
        window.on_top = target
    except Exception:
        pass
    form = _get_winforms_form(window)
    if form is None:
        return False
    try:
        def _apply():
            form.TopMost = target

        if getattr(form, "InvokeRequired", False):
            from System import Action
            form.Invoke(Action(_apply))
        else:
            _apply()
        return True
    except Exception as e:
        log(f"set_form_topmost error: {e}")
        return False


def set_robot_window_visuals(window, hwnd: int, enabled: bool):
    """Toggle DWM glass sheet & WebView2 transparent background for floating 3D robot mode."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        dwmapi = ctypes.windll.dwmapi
        margins = _DwmMargins(-1, -1, -1, -1) if enabled else _DwmMargins(0, 0, 0, 0)
        dwmapi.DwmExtendFrameIntoClientArea(ctypes.wintypes.HWND(hwnd), ctypes.byref(margins))
    except Exception as e:
        log(f"dwm extend margins skipped: {e}")

    form = _get_winforms_form(window)
    if form is not None:
        try:
            from System import Action
            from System.Drawing import Color

            def _apply():
                try:
                    form.AllowTransparency = False
                    if enabled:
                        form.BackColor = Color.Black
                        for ctrl in form.Controls:
                            ctrl.BackColor = Color.Black
                            if hasattr(ctrl, "DefaultBackgroundColor"):
                                ctrl.DefaultBackgroundColor = Color.FromArgb(0, 0, 0, 0)
                    else:
                        bg = Color.FromArgb(255, 6, 8, 15)
                        form.BackColor = bg
                        for ctrl in form.Controls:
                            ctrl.BackColor = bg
                            if hasattr(ctrl, "DefaultBackgroundColor"):
                                ctrl.DefaultBackgroundColor = bg
                except Exception as inner_err:
                    log(f"winforms visual toggle error: {inner_err}")

            if getattr(form, "InvokeRequired", False):
                form.Invoke(Action(_apply))
            else:
                _apply()
        except Exception as e:
            log(f"set_robot_window_visuals error: {e}")

    # Apply a smooth initial silhouette ellipse without full WM_ERASEBKGND redraw
    if enabled:
        rect = get_window_rect(hwnd)
        if rect:
            _, _, w, h = rect
            pad_x = max(8, int(w * 0.14))
            pad_y = max(6, int(h * 0.08))
            rgn = ctypes.windll.gdi32.CreateEllipticRgn(pad_x, pad_y, max(pad_x + 10, w - pad_x), max(pad_y + 10, h - pad_y))
            if rgn:
                res = ctypes.windll.user32.SetWindowRgn(ctypes.wintypes.HWND(hwnd), rgn, False)
                if not res:
                    ctypes.windll.gdi32.DeleteObject(rgn)
    return True


def apply_robot_region_rects(hwnd: int, rects, gw: int, gh: int) -> bool:
    """Apply a normalized list of [x0, y0, x1, y1] grid spans via Win32 ExtCreateRegion."""
    if sys.platform != "win32" or not hwnd or not rects or gw <= 0 or gh <= 0:
        return False
    rect = get_window_rect(hwnd)
    if not rect:
        return False
    _, _, w, h = rect
    scaled = []
    sx = float(w) / float(gw)
    sy = float(h) / float(gh)
    for item in rects:
        if len(item) != 4:
            continue
        x0 = max(0, min(w, int(round(item[0] * sx))))
        y0 = max(0, min(h, int(round(item[1] * sy))))
        x1 = max(x0 + 1, min(w, int(round(item[2] * sx))))
        y1 = max(y0 + 1, min(h, int(round(item[3] * sy))))
        scaled.append((x0, y0, x1, y1))
    if not scaled:
        return False
    try:
        n = len(scaled)
        minx = min(r[0] for r in scaled)
        miny = min(r[1] for r in scaled)
        maxx = max(r[2] for r in scaled)
        maxy = max(r[3] for r in scaled)
        header = struct.pack("<IIIIiiii", 32, 1, n, n * 16, minx, miny, maxx, maxy)
        body = b"".join(struct.pack("<iiii", *r) for r in scaled)
        buf = ctypes.create_string_buffer(header + body)
        rgn = ctypes.windll.gdi32.ExtCreateRegion(None, len(header) + len(body), buf)
        if not rgn:
            return False
        res = ctypes.windll.user32.SetWindowRgn(ctypes.wintypes.HWND(hwnd), rgn, False)
        if not res:
            ctypes.windll.gdi32.DeleteObject(rgn)
            return False
        return True
    except Exception:
        return False


_HOTKEY_LOCK = threading.Lock()
_HOTKEY_HANDLE = None
_HOTKEY_COMBO = None
_HOTKEY_CALLBACK = None


def has_active_hotkey() -> bool:
    """Return True if a global hotkey listener has been started."""
    with _HOTKEY_LOCK:
        return _HOTKEY_CALLBACK is not None


def _normalize_hotkey(combo) -> str:
    return str(combo or "").strip().lower()


def _unregister_hotkey_handle(keyboard_mod, handle):
    if handle is None:
        return
    try:
        keyboard_mod.remove_hotkey(handle)
    except Exception:
        pass


def reload_hotkey(new_hotkey=None) -> tuple[bool, str]:
    """Validate and hot-swap Jini's global summon hotkey safely."""
    global _HOTKEY_HANDLE, _HOTKEY_COMBO
    try:
        import keyboard
    except Exception:
        return False, "keyboard module unavailable"

    with _HOTKEY_LOCK:
        if _HOTKEY_CALLBACK is None:
            return False, "hotkey listener not started"
        target = _normalize_hotkey(new_hotkey if new_hotkey is not None else CONFIG.get("hotkey", ""))
        if not target:
            return False, "hotkey cannot be empty"
        if target == _HOTKEY_COMBO and _HOTKEY_HANDLE is not None:
            return True, ""

        old_handle = _HOTKEY_HANDLE
        try:
            new_handle = keyboard.add_hotkey(target, _HOTKEY_CALLBACK)
        except Exception as e:
            return False, str(e)

        _unregister_hotkey_handle(keyboard, old_handle)
        _HOTKEY_HANDLE = new_handle
        _HOTKEY_COMBO = target
        CONFIG["hotkey"] = target
        log(f"hotkey {target} = summon")
        return True, ""


def start_hotkey(wake_event, bridge=None):
    global _HOTKEY_HANDLE, _HOTKEY_COMBO, _HOTKEY_CALLBACK
    try:
        import keyboard
    except Exception:
        log("hotkey unavailable: pip install keyboard")
        return

    def toggle():
        if bridge:
            bridge.bring_to_front()
        if wake_event.is_set():
            wake_event.clear()
            log("hotkey: summon withdrawn")
        else:
            wake_event.set()
            log("hotkey: summon requested")

    with _HOTKEY_LOCK:
        _unregister_hotkey_handle(keyboard, _HOTKEY_HANDLE)
        _HOTKEY_HANDLE = None
        _HOTKEY_CALLBACK = toggle
        target = _normalize_hotkey(CONFIG.get("hotkey", "ctrl+alt+j")) or "ctrl+alt+j"
        try:
            _HOTKEY_HANDLE = keyboard.add_hotkey(target, toggle)
            _HOTKEY_COMBO = target
            log(f"hotkey {target} = summon")
        except Exception as e:
            _HOTKEY_COMBO = None
            log(f"hotkey failed: {e}")


def start_tray(wake_event, stop_event, window, bridge=None):
    try:
        import pystray
        from PIL import Image
        from pystray import Menu, MenuItem
    except Exception:
        log("tray unavailable: pip install pystray")
        return None

    def on_quit(item):
        stop_event.set()
        if bridge and hasattr(bridge, "destroy"):
            try:
                bridge.destroy()
            except Exception:
                pass
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass

    try:
        tray_file = os.path.join(ASSETS, "tray_orb.png")
        if not os.path.exists(tray_file):
            tray_file = os.path.join(ASSETS, "pose.png")
        image = Image.open(tray_file).convert("RGBA").resize((64, 64))
    except Exception:
        image = Image.new("RGBA", (64, 64), (0, 210, 255, 255))

    def on_open(item=None):
        log("Tray icon clicked -> waking Jini & restoring window")
        if bridge:
            bridge.bring_to_front()
        elif window is not None:
            try:
                window.show()
                window.restore()
            except Exception:
                pass
        wake_event.set()

    icon = pystray.Icon(
        "Jini", image, "Jini Assistant",
        Menu(MenuItem("Open Jini (Ctrl+Alt+J)", on_open, default=True),
             MenuItem("Quit Jini", on_quit)))
    threading.Thread(target=icon.run, daemon=True).start()
    log("tray icon active")
    return icon
