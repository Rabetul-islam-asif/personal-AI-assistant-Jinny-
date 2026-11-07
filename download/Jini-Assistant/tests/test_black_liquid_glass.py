import os
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def test_overlay_contains_black_liquid_glass_styling():
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    assert os.path.exists(overlay_path)
    with open(overlay_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Must contain black liquid glass styling rules
    assert "mode-expanded #root" in content
    assert "backdrop-filter" in content
    assert "border-radius" in content
    # Auras must be class-activated, not perpetually running pulseMagic in idle
    assert "#aura-think.active" in content or "pulseMagic" not in content or "opacity: 0" in content
    # Mic button in top-bar
    assert "btn-mic" in content
