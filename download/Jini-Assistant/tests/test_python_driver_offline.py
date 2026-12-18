"""Offline tests for FakeDesktopDriver, PythonDesktopDriver helpers, UIA facade, and JiniBridge Phase 1."""

import os
import sys

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_quantize_virtual_desktop_negative_origin_and_bounds():
    from jini.desktop.python_driver import quantize_virtual_desktop

    # Primary screen 1920x1080 at origin (0,0)
    assert quantize_virtual_desktop(0, 0, 1920) == (1 * 32768) // 1920
    assert quantize_virtual_desktop(1919, 0, 1920) < 65536

    # Left secondary monitor at origin (-1920, 0) spanning total width 3840
    q_left = quantize_virtual_desktop(-1920, -1920, 3840)
    assert q_left == (1 * 32768) // 3840
    q_mid = quantize_virtual_desktop(0, -1920, 3840)
    assert q_mid == ((2 * 1920 + 1) * 32768) // 3840

    with pytest.raises(ValueError):
        quantize_virtual_desktop(-1921, -1920, 3840)


def test_unicode_key_encoding_bengali_and_emoji_surrogate_pairs():
    from jini.desktop.python_driver import (
        EVENT_TAG,
        KEYEVENTF_KEYUP,
        KEYEVENTF_UNICODE,
        encode_unicode_key_events,
        is_extended_vk,
        is_own_input_extra_info,
    )

    events = encode_unicode_key_events("জিনি🚀")
    # 'জ','ি','ন','ি' = 4 BMP code units, '🚀' = 2 UTF-16 surrogates -> 6 * 2 events = 12
    assert len(events) == 12
    assert events[0][1] == KEYEVENTF_UNICODE
    assert events[1][1] == (KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)

    assert is_own_input_extra_info(EVENT_TAG) is True
    assert is_own_input_extra_info(0) is False
    assert is_extended_vk(0x2E) is True  # Delete
    assert is_extended_vk(0x41) is False  # 'A'


def test_fake_desktop_driver_modes_and_password_block():
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement
    from jini.safety.modes import ExecutionMode

    drv = FakeDesktopDriver()
    assert drv.start() is True
    frame = drv.capture_snapshot()
    assert frame.width == 640

    res_dry = drv.execute("el_press #2", mode=ExecutionMode.DRY_RUN)
    assert res_dry.ok is True and res_dry.via == "dry-run"

    res_guide = drv.execute("click 0.5 0.5", mode=ExecutionMode.GUIDE)
    assert res_guide.ok is False and res_guide.error_code == "bad_command"

    pwd = AxElement(index=9, role="field", name="", automation_id="p", rect=(0, 0, 50, 20), is_password=True)
    res_pwd = drv.execute("el_type #9 secret", mode=ExecutionMode.BACKGROUND, target_el=pwd)
    assert res_pwd.ok is False and res_pwd.error_code == "password_protected"

    drv.stop()
    assert drv.released_count >= 1


def test_ui_automation_facade_has_no_blind_enter_fallback(monkeypatch):
    from tools.ui_automation import WindowsUIAutomation

    uia = WindowsUIAutomation()
    # Nonexistent control must return False cleanly instead of blindly pressing Enter
    assert uia.click_control("__nonexistent_app_window__", "__nonexistent_btn__") is False


def test_jini_bridge_phase1_mode_confirm_and_stop(tmp_path, monkeypatch):
    import jini.core.config as cfg_mod
    from jini.ui.bridge import JiniBridge

    monkeypatch.setattr(cfg_mod, "_CONFIG_PATH", str(tmp_path / "cfg.json"))
    bridge = JiniBridge()

    assert bridge.get_execution_mode() in ("dry-run", "background", "drive", "guide")

    # Drive without consent must fail
    res_denied = bridge.set_execution_mode("drive", drive_consent=False)
    assert res_denied["ok"] is False

    res_guide = bridge.set_execution_mode("guide")
    assert res_guide == {"ok": True, "mode": "guide", "drive_consent": False}

    pending = bridge._confirm_registry.create("Send email to test@example.com")
    fetched = bridge.get_pending_confirmation()
    assert fetched is not None and fetched["confirm_id"] == pending.confirm_id

    ok_confirm = bridge.confirm_pending_action(pending.confirm_id, True)
    assert ok_confirm == {"ok": True, "confirm_id": pending.confirm_id, "approved": True}
    assert bridge.get_pending_confirmation() is None

    stop_res = bridge.emergency_stop()
    assert stop_res["stopped"] is True
    assert bridge.get_safety_status()["stopped"] is True


def test_overlay_html_contains_phase1_safety_controls():
    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    for token in (
        'id="btn-exec-mode"',
        'id="btn-emergency-stop"',
        'id="confirm-banner"',
        'id="btn-confirm-yes"',
        'id="btn-confirm-no"',
        "cycleExecutionMode",
        "emergencyStop",
        "answerConfirmation",
    ):
        assert token in html, f"Expected {token!r} in overlay.html"


def test_python_driver_blocks_global_hid_in_background_mode(monkeypatch):
    from jini.desktop.elements import AxElement
    from jini.desktop.python_driver import PythonDesktopDriver
    from jini.safety.modes import ExecutionMode

    drv = PythonDesktopDriver(enable_hooks=False)
    called_send = []
    monkeypatch.setattr(drv, "_send_inputs", lambda seq: called_send.append(seq))

    for raw in ("click 0.5 0.5", "press ctrl+s", "type hello"):
        res = drv.execute(raw, mode=ExecutionMode.BACKGROUND)
        assert res.ok is False, f"Expected {raw!r} to be blocked in Background mode"
        assert res.error_code == "bad_command"
    assert called_send == []

    # Without an HWND, el_press in Background must also fail closed rather than faking noop
    el_no_hwnd = AxElement(index=1, role="button", name="OK", automation_id="ok", rect=(0, 0, 50, 20), hwnd=0)
    res_el = drv.execute("el_press #1", mode=ExecutionMode.BACKGROUND, target_el=el_no_hwnd)
    assert res_el.ok is False and res_el.error_code == "stale_target"


def test_python_driver_drag_executes_in_drive_mode(monkeypatch):
    from jini.desktop.python_driver import PythonDesktopDriver
    from jini.safety.modes import ExecutionMode

    if sys.platform != "win32":
        return
    drv = PythonDesktopDriver(enable_hooks=False)
    sent = []
    monkeypatch.setattr(drv, "_send_inputs", lambda seq: sent.append(list(seq)))
    res = drv.execute(
        {"verb": "drag", "args": {"from_target": {"norm": (0.2, 0.2)}, "to_target": {"norm": (0.6, 0.6)}}},
        mode=ExecutionMode.DRIVE,
    )
    assert res.ok is True and res.via == "hid-events"
    assert len(sent) == 1 and len(sent[0]) == 5
