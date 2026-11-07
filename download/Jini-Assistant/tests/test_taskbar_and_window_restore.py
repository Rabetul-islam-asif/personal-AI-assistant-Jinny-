import os
import sys
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import jini_assistant


def test_app_id_and_icon_assets_exist():
    """Verify that multi-res icon asset and tray icon exist for Windows Taskbar."""
    ico_path = os.path.join(BASE_DIR, "assets", "jini.ico")
    assert os.path.exists(ico_path), "assets/jini.ico must exist"
    assert os.path.getsize(ico_path) > 1000, "assets/jini.ico should be a valid icon file"

    tray_path = os.path.join(BASE_DIR, "assets", "tray_orb.png")
    assert os.path.exists(tray_path), "assets/tray_orb.png must exist"


def test_jini_bridge_has_minimize_and_toggle_size():
    """Verify that JiniBridge provides minimize and toggle_size for taskbar restore & window expansion."""
    wake_event = jini_assistant.threading.Event()
    session_active = jini_assistant.threading.Event()
    bridge = jini_assistant.JiniBridge(wake_event, session_active)

    assert hasattr(bridge, "minimize")
    assert hasattr(bridge, "toggle_size")
    assert hasattr(bridge, "expand")


def test_overlay_html_contains_size_toggle_and_taskbar_actions():
    """Verify that overlay.html contains action buttons for resize and minimize to taskbar."""
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert "id=\"btn-size\"" in html or "onToggleSize" in html
    assert "id=\"btn-min\"" in html
    assert "onMinClick" in html
    assert "jini.toCompact" in html
    assert "jini.toExpanded" in html
