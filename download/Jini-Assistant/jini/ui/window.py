"""Native window geometry, styles, multi-monitor docking, hotkeys, and system tray."""

import ctypes
import os
import sys
import threading

try:
    import webview
except Exception:
    webview = None

from jini.core.config import ASSETS, BASE_DIR, CONFIG
from jini.core.logging_setup import log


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
        w = CONFIG.get("robot_window", {}).get("w", 105)
        h = CONFIG.get("robot_window", {}).get("h", 130)
        margin = CONFIG.get("robot_window", {}).get("margin", 36)
    else:
        w = CONFIG["window"]["w"]
        h = CONFIG["window"]["h"]
        margin = CONFIG["window"]["margin"]
    sw, sh = screen_size()
    return max(0, sw - w - margin), max(0, sh - h - margin - 40), w, h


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

        # 1. WS_MINIMIZEBOX and WS_SYSMENU enable taskbar click-to-restore/minimize.
        #    WS_THICKFRAME enables border resize so the user can freely expand the window.
        GWL_STYLE = -16
        WS_MINIMIZEBOX = 0x00020000
        WS_SYSMENU = 0x00080000
        WS_THICKFRAME = 0x00040000
        current_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
        ctypes.windll.user32.SetWindowLongW(
            hwnd, GWL_STYLE, current_style | WS_MINIMIZEBOX | WS_SYSMENU | WS_THICKFRAME
        )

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
        w = min(CONFIG["window"]["w"], wa_w - 40)
        h = min(CONFIG["window"]["h"], wa_h - 40)
        margin = CONFIG["window"].get("margin", 36)
        target_x = max(10, wa_x + wa_w - w - margin)
        target_y = max(10, wa_y + wa_h - h - 16)

        ctypes.windll.user32.SetWindowPos(
            hwnd, -1, target_x, target_y, w, h,
            0x0040  # SWP_SHOWWINDOW
        )
        ctypes.windll.user32.BringWindowToTop(hwnd)
        ctypes.windll.user32.SetForegroundWindow(hwnd)

        # 4. Hook form.Activated so clicking the taskbar button always brings Jini to the front
        def on_activated(sender, args):
            try:
                ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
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
    return webview.create_window(
        "Jini", url=os.path.join(BASE_DIR, "overlay.html"),
        width=w, height=h,
        frameless=True, transparent=True, on_top=True, easy_drag=True,
        js_api=bridge
    )


def start_hotkey(wake_event, bridge=None):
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
    try:
        keyboard.add_hotkey(CONFIG["hotkey"], toggle)
        log(f"hotkey {CONFIG['hotkey']} = summon")
    except Exception as e:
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
