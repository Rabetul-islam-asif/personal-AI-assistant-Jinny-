import os
import sys
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

def test_jini_bridge_has_mic_clicked_handler():
    from jini_assistant import JiniBridge
    import threading

    wake_event = threading.Event()
    bridge = JiniBridge(wake_event=wake_event)
    assert hasattr(bridge, "on_mic_clicked")
    assert not wake_event.is_set()
    res = bridge.on_mic_clicked()
    assert res is True
    assert wake_event.is_set(), "Clicking mic must set wake_event to summon Jini"

def test_overlay_has_mic_button_and_stage_click():
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    with open(overlay_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "id=\"btn-mic\"" in content
    assert "onMicClick" in content
    assert "onStageClick" in content
