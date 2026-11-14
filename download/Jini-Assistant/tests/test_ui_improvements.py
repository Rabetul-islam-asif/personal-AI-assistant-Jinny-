import json
import os
import sys
import tempfile
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_config_contains_robot_and_extended_settings():
    """Verify CONFIG dictionary has robot window, mascot settings and accent defaults."""
    from jini.core.config import CONFIG

    assert "robot_window" in CONFIG
    assert CONFIG["robot_window"]["w"] >= 90
    assert CONFIG["robot_window"]["h"] >= 100
    assert "active_avatar" in CONFIG
    assert "robot_blinking" in CONFIG
    assert "robot_hover" in CONFIG
    assert "accent_color" in CONFIG
    assert "always_on_top" in CONFIG


def test_save_config_file(monkeypatch, tmp_path):
    """Verify save_config_file updates CONFIG and writes to disk."""
    import jini.core.config as config_mod

    test_cfg_path = os.path.join(tmp_path, "test_config.json")
    monkeypatch.setattr(config_mod, "_CONFIG_PATH", test_cfg_path)

    updates = {
        "active_avatar": "robot",
        "robot_blinking": False,
        "accent_color": "#a855f7",
        "volume": 0.85,
    }

    ok = config_mod.save_config_file(updates)
    assert ok is True
    assert config_mod.CONFIG["active_avatar"] == "robot"
    assert config_mod.CONFIG["robot_blinking"] is False
    assert config_mod.CONFIG["accent_color"] == "#a855f7"
    assert config_mod.CONFIG["volume"] == 0.85

    # Check file on disk
    with open(test_cfg_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["active_avatar"] == "robot"
    assert data["accent_color"] == "#a855f7"


def test_window_geometry_robot_mode():
    """Verify window_geometry handles 'robot' mode correctly."""
    from jini.ui.window import window_geometry
    from jini.core.config import CONFIG

    rw = CONFIG["robot_window"]["w"]
    rh = CONFIG["robot_window"]["h"]

    x, y, w, h = window_geometry("robot")
    assert w == rw
    assert h == rh
    assert x >= 0
    assert y >= 0


def test_jini_bridge_methods_exist():
    """Verify JiniBridge has start_drag, move_window, to_robot_mode, to_genie_mode, get_settings, save_settings."""
    from jini.ui.bridge import JiniBridge

    bridge = JiniBridge()
    assert hasattr(bridge, "start_drag")
    assert hasattr(bridge, "move_window")
    assert hasattr(bridge, "to_robot_mode")
    assert hasattr(bridge, "to_genie_mode")
    assert hasattr(bridge, "hide_mascot")
    assert hasattr(bridge, "get_settings")
    assert hasattr(bridge, "save_settings")
    assert hasattr(bridge, "run_diagnostics")


def test_jini_bridge_get_and_save_settings(tmp_path, monkeypatch):
    """Verify get_settings returns schema and save_settings persists."""
    import jini.core.config as config_mod
    from jini.ui.bridge import JiniBridge

    test_cfg_path = os.path.join(tmp_path, "bridge_config.json")
    monkeypatch.setattr(config_mod, "_CONFIG_PATH", test_cfg_path)

    bridge = JiniBridge()
    settings = bridge.get_settings()
    assert "config" in settings
    assert "microphones" in settings
    assert isinstance(settings["microphones"], list)

    res = bridge.save_settings(json.dumps({
        "accent_color": "#10b981",
        "robot_blinking": True,
        "temperature": 0.5
    }))
    assert res.get("success") is True
    assert config_mod.CONFIG["accent_color"] == "#10b981"
    assert config_mod.CONFIG["temperature"] == 0.5


def test_overlay_html_has_topbar_robot_and_settings_buttons():
    """Verify overlay.html has robot, settings buttons and fixed drag region class."""
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert "id=\"btn-robot\"" in html
    assert "id=\"btn-settings\"" in html
    assert "pywebview-drag-region" in html
    assert "pywebview-drag-range" in html  # backward compatibility


def test_overlay_html_has_robot_mascot_mode_and_animations():
    """Verify overlay.html contains the standalone Cyber Robot Mascot doll and animations."""
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert "id=\"robot-container\"" in html
    assert "mode-robot" in html
    assert "robotBlink" in html
    assert "robotHover" in html
    assert "toRobotMode" in html
    assert "toGenieMode" in html
    assert "startDrag" in html


def test_overlay_html_has_settings_modal_and_tabs():
    """Verify overlay.html contains the 5-tab settings modal and JS controllers."""
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert "id=\"settings-modal\"" in html
    assert "id=\"btn-save-settings\"" in html
    assert "id=\"btn-close-settings\"" in html
    assert "tab-ai" in html
    assert "tab-voice" in html
    assert "tab-mascot" in html
    assert "tab-system" in html
    assert "tab-keys" in html
    assert "openSettings" in html
    assert "closeSettings" in html


