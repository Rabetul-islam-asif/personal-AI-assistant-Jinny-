"""
Project Jini - Windows UI Automation (UIA) & Window Management Engine.
Provides DPI-safe window focusing, control clicking, and accessibility-tree inspection.
Delegates element table & safe actions through DesktopDriver with zero blind Enter fallbacks.
"""
from __future__ import annotations

import sys
from typing import List, Optional

from jini.core.logging_setup import log
from jini.desktop.elements import AxElementTable
from jini.desktop.python_driver import PythonDesktopDriver
from jini.safety.modes import ExecutionMode

try:
    import uiautomation as auto
except Exception:
    auto = None


class WindowsUIAutomation:
    """Windows UI Automation helper targeting controls safely via UIA and DesktopDriver."""

    def __init__(self, driver: Optional[PythonDesktopDriver] = None):
        self.is_windows = sys.platform == "win32"
        self.has_uia = auto is not None
        self._driver = driver

    def _get_driver(self) -> PythonDesktopDriver:
        if self._driver is None:
            self._driver = PythonDesktopDriver(enable_hooks=False)
        return self._driver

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

        try:
            return self._get_driver().focus_window(title_substr)
        except Exception as e:
            log(f"focus_window error: {e}")
        return False

    def click_control(self, window_title: str, control_name: str) -> bool:
        """Click a named control inside window_title without blind coordinate or Enter fallbacks."""
        if not self.is_windows:
            return False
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

        # Safe fallback via element table match (never presses blind Enter)
        try:
            table = self.read_ax_tree(target_app=window_title)
            q = (control_name or "").strip().lower()
            for el in table:
                if not el.is_password and el.enabled and q and q == el.name.strip().lower():
                    res = self._get_driver().execute(
                        {"verb": "el_press", "args": {"index": el.index}},
                        mode=ExecutionMode.BACKGROUND,
                        target_el=el,
                        ax_table=table,
                    )
                    return bool(res.ok)
        except Exception:
            pass
        return False

    def read_ax_tree(self, target_app: Optional[str] = None) -> AxElementTable:
        """Return cached AxElementTable (#N elements) with password fields stripped."""
        if not self.is_windows:
            return AxElementTable()
        return self._get_driver().read_ax_tree(target_app=target_app)

    def click_element_by_index(
        self,
        index: int,
        *,
        target_app: Optional[str] = None,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
    ) -> bool:
        """Click a control by #N index from the current AxElementTable."""
        table = self.read_ax_tree(target_app=target_app)
        el = table.get(index)
        if el is None or el.is_password:
            return False
        res = self._get_driver().execute(
            {"verb": "el_press", "args": {"index": el.index}},
            mode=mode,
            target_el=el,
            ax_table=table,
        )
        return bool(res.ok)

    def list_open_windows(self) -> List[str]:
        """Returns list of visible top-level window titles."""
        if not self.is_windows:
            return []
        titles: List[str] = []
        for win in self._get_driver().list_windows():
            if win.title and win.title not in titles:
                titles.append(win.title)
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
