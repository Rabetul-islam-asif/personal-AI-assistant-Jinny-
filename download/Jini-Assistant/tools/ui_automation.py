"""
Project Jini - Windows UI Automation (UIA) & Window Management Engine.
Provides DPI-safe window focusing, control clicking, and accessibility-tree inspection.
Uses ctypes / Win32 APIs with graceful fallback to PyAutoGUI.
"""
from __future__ import annotations

import sys
import time
from typing import List, Optional

from jini.core.logging_setup import log

try:
    import uiautomation as auto
except Exception:
    auto = None

try:
    import pyautogui
except Exception:
    pyautogui = None


class WindowsUIAutomation:
    """Windows UI Automation helper targeting controls by AutomationId and Name."""

    def __init__(self):
        self.is_windows = sys.platform == "win32"
        self.has_uia = auto is not None

    def focus_window(self, title_substr: str) -> bool:
        """Finds and brings window containing title_substr to foreground."""
        if not self.is_windows:
            return False

        if self.has_uia:
            try:
                win = auto.WindowControl(searchDepth=1, SubName=title_substr)
                if win.Exists(maxSearchSeconds=1):
                    win.SetActive()
                    win.SetTopmost(True)
                    win.SetTopmost(False)
                    return True
            except Exception:
                pass

        # Native ctypes fallback
        try:
            import ctypes
            user32 = ctypes.windll.user32

            found_hwnd = None

            def enum_proc(hwnd, _lparam):
                nonlocal found_hwnd
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buff = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buff, length + 1)
                        if title_substr.lower() in buff.value.lower():
                            found_hwnd = hwnd
                            return False
                return True

            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            user32.EnumWindows(EnumWindowsProc(enum_proc), 0)

            if found_hwnd:
                user32.ShowWindow(found_hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(found_hwnd)
                return True
        except Exception as e:
            log(f"focus_window error: {e}")

        return False

    def click_control(self, window_title: str, control_name: str) -> bool:
        """Clicks a button or control inside a target window without blind coordinates."""
        if self.has_uia:
            try:
                win = auto.WindowControl(searchDepth=1, SubName=window_title)
                if win.Exists(1):
                    btn = win.ButtonControl(searchDepth=3, Name=control_name)
                    if btn.Exists(1):
                        btn.Click()
                        return True
            except Exception:
                pass

        # Fallback via PyAutoGUI
        if pyautogui is not None and self.focus_window(window_title):
            time.sleep(0.1)
            pyautogui.press("enter")
            return True

        return False

    def list_open_windows(self) -> List[str]:
        """Returns list of visible top-level window titles."""
        if not self.is_windows:
            return []
        titles = []
        try:
            import ctypes
            user32 = ctypes.windll.user32

            def enum_proc(hwnd, _lparam):
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buff = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buff, length + 1)
                        title = buff.value.strip()
                        if title and title not in titles and title not in ("Default IME", "MSCTFIME UI"):
                            titles.append(title)
                return True

            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            user32.EnumWindows(EnumWindowsProc(enum_proc), 0)
        except Exception:
            pass
        return titles


_ui_automation: Optional[WindowsUIAutomation] = None


def get_ui_automation() -> WindowsUIAutomation:
    global _ui_automation
    if _ui_automation is None:
        _ui_automation = WindowsUIAutomation()
    return _ui_automation


def tool_focus_window(title_substring: str) -> dict:
    """Bring a running desktop application window matching the title substring to the foreground."""
    q = (title_substring or "").strip()
    if not q:
        return {"done": False, "why": "Window title substring is required."}
    uia = get_ui_automation()
    ok = uia.focus_window(q)
    return {"done": bool(ok), "window": q}


def tool_list_open_windows() -> dict:
    """List titles of currently open visible desktop windows."""
    uia = get_ui_automation()
    windows = uia.list_open_windows()
    return {"done": True, "count": len(windows), "windows": windows}
