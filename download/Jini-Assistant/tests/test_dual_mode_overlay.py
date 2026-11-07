import os
import pytest
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_overlay_html_dual_mode_elements():
    """Verify overlay.html contains the Siri orb, controls, and video layers."""
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    assert os.path.exists(overlay_path), "overlay.html must exist"

    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    # Compact mode Siri Orb
    assert "id=\"orb-container\"" in html
    assert "class=\"siri-orb\"" in html
    assert "siriBreathe" in html
    assert "siriPulseRing" in html

    # Top Control Bar & Minimize Button
    assert "id=\"top-bar\"" in html
    assert "id=\"btn-min\"" in html
    assert "pywebview-drag-range" in html

    # 3D Expression Video Layers
    for layer in ["v-summon", "v-idle", "v-listening", "v-thinking", "v-talking", "v-dismiss"]:
        assert f"id=\"{layer}\"" in html

    # JS Bridge methods
    assert "toExpanded" in html
    assert "toCompact" in html
    assert "onOrbClick" in html
    assert "onMinClick" in html
    assert "window.jini = jini;" in html


def test_jini_assistant_dual_mode_architecture():
    """Verify jini_assistant.py has JiniBridge and dual window geometry."""
    import jini_assistant as ja

    assert "compact_window" in ja.CONFIG
    assert ja.CONFIG["compact_window"]["w"] == 86
    assert ja.CONFIG["compact_window"]["h"] == 86

    # Test geometry calculations
    x_c, y_c, w_c, h_c = ja.window_geometry("compact")
    assert w_c == 86 and h_c == 86

    x_e, y_e, w_e, h_e = ja.window_geometry("expanded")
    assert w_e == 470 and h_e == 620

    # Test JiniBridge class
    bridge = ja.JiniBridge()
    assert bridge._mode == "expanded"
    assert hasattr(bridge, "expand")
    assert hasattr(bridge, "minimize")
    assert hasattr(bridge, "on_orb_clicked")
    assert hasattr(bridge, "on_minimize_clicked")

    # Test Overlay class methods
    overlay = ja.Overlay(None, bridge)
    assert hasattr(overlay, "to_expanded")
    assert hasattr(overlay, "to_compact")
