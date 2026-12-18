"""Tests for Win32 WDA_EXCLUDEFROMCAPTURE HUD exclusion and fallback probing."""

import os
import sys
from unittest.mock import MagicMock

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_exclude_from_capture_invalid_hwnd():
    from jini.ui.window import exclude_from_capture

    assert exclude_from_capture(0) is False


def test_probe_capture_exclusion_live_windows():
    """Live probe on Windows host checking DWM WDA_EXCLUDEFROMCAPTURE support."""
    from jini.ui.window import probe_capture_exclusion

    res = probe_capture_exclusion()
    if sys.platform == "win32":
        assert res is True
    else:
        assert res is False


def test_robot_layered_window_sets_capture_exclusion():
    """Verify RobotLayeredWindow applies WDA_EXCLUDEFROMCAPTURE on its ULW_ALPHA HWND."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    from jini.ui.robot_window import RobotLayeredWindow
    from jini.ui.window import WDA_EXCLUDEFROMCAPTURE

    rw = RobotLayeredWindow()
    try:
        assert rw.start() is True
        assert rw.hwnd != 0
        assert rw.capture_excluded is True
        actual = wintypes.DWORD(0)
        ok = ctypes.windll.user32.GetWindowDisplayAffinity(wintypes.HWND(rw.hwnd), ctypes.byref(actual))
        assert ok != 0
        assert int(actual.value) == WDA_EXCLUDEFROMCAPTURE
    finally:
        rw.close()


def test_exclude_from_capture_verifies_get_affinity(monkeypatch):
    """If SetWindowDisplayAffinity succeeds but GetWindowDisplayAffinity mismatches, return False."""
    from jini.ui import window as win_mod

    fake_u32 = MagicMock()
    fake_u32.SetWindowDisplayAffinity.return_value = 1
    fake_u32.GetWindowDisplayAffinity.return_value = 1  # leaves DWORD(0) != 0x11
    monkeypatch.setattr(win_mod, "_wda_user32", fake_u32)

    if sys.platform == "win32":
        assert win_mod.exclude_from_capture(12345) is False
