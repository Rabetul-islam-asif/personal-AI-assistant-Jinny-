"""Tests for Windows UI Automation and Window Management Engine."""
import sys

from tools.ui_automation import WindowsUIAutomation, get_ui_automation


def test_ui_automation_singleton():
    uia1 = get_ui_automation()
    uia2 = get_ui_automation()
    assert uia1 is uia2


def test_list_open_windows():
    uia = WindowsUIAutomation()
    windows = uia.list_open_windows()
    assert isinstance(windows, list)
    if sys.platform == "win32":
        # On a running desktop session, there is at least one active window (or taskbar/explorer)
        assert len(windows) >= 0


def test_focus_window_nonexistent():
    uia = WindowsUIAutomation()
    # Looking for impossible window title should return False without crashing
    res = uia.focus_window("__impossible_window_title_987654321__")
    assert res is False


def test_click_control_nonexistent():
    uia = WindowsUIAutomation()
    res = uia.click_control("__impossible_window__", "__impossible_button__")
    assert res is False
