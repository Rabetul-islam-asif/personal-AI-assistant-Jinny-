"""Phase 5 tests: safe Background-first pointer actions, EN/BN voice/HUD Drive escalation, & safety invariants."""

from __future__ import annotations

import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def _reset_singletons(monkeypatch, tmp_path):
    import jini.core.config as cfg_mod
    import jini_assistant
    from jini.computer_use.instant import reset_instant_repeat
    from jini.safety.modes import ExecutionMode

    monkeypatch.setattr(cfg_mod, "_CONFIG_PATH", str(tmp_path / "cfg_phase5.json"))
    monkeypatch.setitem(cfg_mod.CONFIG, "execution_mode", "background")
    monkeypatch.setitem(cfg_mod.CONFIG, "drive_consent", False)
    reset_instant_repeat()
    jini_assistant.get_kill_switch().reset()
    mm = jini_assistant.get_mode_manager()
    mm.set_mode(ExecutionMode.BACKGROUND, grant_drive_consent=False)
    monkeypatch.setattr(jini_assistant, "_active_overlay", None)
    monkeypatch.setattr(jini_assistant, "_active_bridge", None)
    return jini_assistant, mm


def test_background_first_pointer_click_and_scroll_without_cursor_hijack(monkeypatch, tmp_path):
    jini_assistant, mm = _reset_singletons(monkeypatch, tmp_path)
    from jini.computer_use.instant import safe_background_target_app
    from jini.desktop.driver_base import CommandResult, FakeDesktopDriver, WindowInfo
    from jini.safety.modes import ExecutionMode

    captured_calls = []

    class RecordingDriver(FakeDesktopDriver):
        def execute(self, command, *, mode=ExecutionMode.BACKGROUND, target_el=None, ax_table=None, target_app=None):
            captured_calls.append((command.verb, mode, target_app))
            return super().execute(command, mode=mode, target_el=target_el, ax_table=ax_table, target_app=target_app)

    chrome_win = WindowInfo(hwnd=2002, pid=888, title="Docs - Google Chrome", process_name="chrome.exe")
    drv = RecordingDriver(windows=[chrome_win])
    drv.start()
    monkeypatch.setattr(jini_assistant, "_desktop_driver", drv)

    assert mm.mode == ExecutionMode.BACKGROUND and mm.drive_consent is False
    reply_click = jini_assistant.try_instant_desktop_text("ক্লিক করো")
    assert reply_click == "হুকুম তামিল করেছি আকা!"
    reply_scroll = jini_assistant.try_instant_desktop_text("নিচে যাও")
    assert reply_scroll == "হুকুম তামিল করেছি আকা!"

    assert captured_calls == [
        ("click", ExecutionMode.BACKGROUND, "Docs - Google Chrome"),
        ("scroll", ExecutionMode.BACKGROUND, "Docs - Google Chrome"),
    ]
    assert mm.mode == ExecutionMode.BACKGROUND and mm.drive_consent is False

    # Shell desktop / HUD self-windows must NEVER be used as background click targets
    shell_drv = FakeDesktopDriver(windows=[WindowInfo(hwnd=3003, pid=10, title="Program Manager", process_name="explorer.exe")])
    assert safe_background_target_app(shell_drv, exclude_hwnds=()) is None
    assert safe_background_target_app(drv, exclude_hwnds=(2002,)) is None


def test_python_driver_background_post_pointer_window_check(monkeypatch):
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    from jini.desktop import python_driver as pd_mod
    from jini.desktop.driver_base import WindowInfo
    from jini.desktop.python_driver import PythonDesktopDriver, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEWHEEL
    from jini.safety.modes import ExecutionMode

    drv = PythonDesktopDriver(enable_hooks=False)
    monkeypatch.setattr(
        drv,
        "list_windows",
        lambda: [WindowInfo(hwnd=5555, pid=777, title="EditorWindow", process_name="code.exe", bounds=(0, 0, 1280, 720))],
    )
    monkeypatch.setattr(drv, "_cursor_pixels", lambda: (300, 240))

    posted = []
    pointed_pid = {"val": 777}

    monkeypatch.setattr(pd_mod._u32, "WindowFromPoint", lambda _pt: wintypes.HWND(5555))
    monkeypatch.setattr(pd_mod._u32, "ScreenToClient", lambda _h, _pt_ref: 1)
    monkeypatch.setattr(
        pd_mod._u32,
        "GetWindowThreadProcessId",
        lambda _h, pid_ref: setattr(ctypes.cast(pid_ref, ctypes.POINTER(wintypes.DWORD)).contents, "value", pointed_pid["val"]) or 1,
    )
    monkeypatch.setattr(pd_mod._u32, "PostMessageW", lambda h, msg, w, l: posted.append((getattr(h, "value", h), msg, w, l)) or 1)

    res_bg = drv.execute("click", mode=ExecutionMode.BACKGROUND, target_app="EditorWindow")
    assert res_bg.ok is True and res_bg.via == "bg-postmessage"
    assert any(m == WM_LBUTTONDOWN for _, m, _, _ in posted) and any(m == WM_LBUTTONUP for _, m, _, _ in posted)

    res_scr = drv.execute("scroll @pointer -4", mode=ExecutionMode.BACKGROUND, target_app="EditorWindow")
    assert res_scr.ok is True and res_scr.via == "bg-mousewheel"
    assert any(m == WM_MOUSEWHEEL for _, m, _, _ in posted)

    # Cursor over another window PID must fail cleanly with off_target_window
    pointed_pid["val"] = 9999
    res_off = drv.execute("click", mode=ExecutionMode.BACKGROUND, target_app="EditorWindow")
    assert res_off.ok is False and res_off.error_code == "off_target_window"


def test_en_bn_voice_and_hud_drive_escalation_end_to_end(monkeypatch, tmp_path):
    jini_assistant, mm = _reset_singletons(monkeypatch, tmp_path)
    from jini.desktop.driver_base import CommandResult, FakeDesktopDriver, WindowInfo
    from jini.safety.modes import ExecutionMode
    from jini.ui.bridge import Overlay

    class FakeWin:
        def __init__(self):
            self.scripts = []

        def evaluate_js(self, js: str):
            self.scripts.append(js)

    fake_win = FakeWin()
    overlay = Overlay(fake_win)
    monkeypatch.setattr(jini_assistant, "_active_overlay", overlay)

    drv = FakeDesktopDriver(windows=[WindowInfo(hwnd=2002, pid=888, title="Notepad", process_name="notepad.exe")])
    drv.start()
    monkeypatch.setattr(jini_assistant, "_desktop_driver", drv)

    # 1) Voice decline keeps BACKGROUND + drive_consent=False
    spoken_prompts = []
    res_no = jini_assistant.try_instant_desktop_text(
        "move mouse right 120",
        speak=lambda t, end_state="idle": spoken_prompts.append(t),
        listen_once=lambda timeout=10: "না, থাক",
    )
    assert "বাতিল" in res_no
    assert mm.mode == ExecutionMode.BACKGROUND and mm.drive_consent is False
    assert drv.executed == []
    assert any("showConfirmation" in s for s in fake_win.scripts)
    assert any("hideConfirmation" in s for s in fake_win.scripts)

    # 2) Voice approval ('হ্যাঁ করো') escalates to DRIVE, updates HUD pill, & moves immediately
    fake_win.scripts.clear()
    res_yes = jini_assistant.try_instant_desktop_text(
        "move mouse right 120",
        speak=lambda t, end_state="idle": spoken_prompts.append(t),
        listen_once=lambda timeout=10: "হ্যাঁ করো",
    )
    assert res_yes == "হুকুম তামিল করেছি আকা!"
    assert mm.mode == ExecutionMode.DRIVE and mm.drive_consent is True
    assert any('onExecutionModeUpdated("drive"' in s for s in fake_win.scripts)
    assert drv.executed[-1][0].verb == "move"
    assert drv.executed[-1][0].args["target"] == {"rel": (120, 0)}
    assert drv.executed[-1][1] == ExecutionMode.DRIVE

    # 3) HUD click resolution wins cleanly when off_target_window triggers escalation in BACKGROUND
    mm.set_mode(ExecutionMode.BACKGROUND, grant_drive_consent=False)

    class OffTargetBgDriver(FakeDesktopDriver):
        def execute(self, command, *, mode=ExecutionMode.BACKGROUND, target_el=None, ax_table=None, target_app=None):
            if mode == ExecutionMode.BACKGROUND:
                return CommandResult(ok=False, via="blocked", error_code="off_target_window", message="Taskbar hovered")
            return super().execute(command, mode=mode, target_el=target_el, ax_table=ax_table, target_app=target_app)

    off_drv = OffTargetBgDriver()
    off_drv.start()
    monkeypatch.setattr(jini_assistant, "_desktop_driver", off_drv)

    class RecordingOverlay:
        def __init__(self):
            self.shown = []
            self.modes = []

        def show_confirmation(self, confirm_id, summary, timeout_s=30):
            self.shown.append((confirm_id, summary))
            # Simulate local user clicking HUD Confirm button cleanly
            threading.Thread(
                target=lambda: (time.sleep(0.02), jini_assistant.get_confirm_registry().resolve(confirm_id, True, source="local_hud", synthetic=False)),
                daemon=True,
            ).start()

        def hide_confirmation(self):
            pass

        def set_execution_mode(self, mode, active=False):
            self.modes.append(mode)

    rec_ov = RecordingOverlay()
    monkeypatch.setattr(jini_assistant, "_active_overlay", rec_ov)
    res_hud = jini_assistant.try_instant_desktop_text("click")
    assert res_hud == "হুকুম তামিল করেছি আকা!"
    assert mm.mode == ExecutionMode.DRIVE and mm.drive_consent is True
    assert rec_ov.modes == ["drive"]

    # 4) Once drive_consent=True, dropping back to BACKGROUND auto-escalates explicit HID commands with 0 re-prompt
    mm.set_mode(ExecutionMode.BACKGROUND)
    assert mm.drive_consent is True
    rec_ov.shown.clear()
    res_auto = jini_assistant.try_instant_desktop_text("মাউস বামে ৮০ পিক্সেল সরাও")
    assert res_auto == "হুকুম তামিল করেছি আকা!"
    assert rec_ov.shown == []
    assert mm.mode == ExecutionMode.DRIVE
    assert off_drv.executed[-1][0].args["target"] == {"rel": (-80, 0)}


def test_safety_invariants_and_live_bridge_consent_boundaries(monkeypatch, tmp_path):
    jini_assistant, mm = _reset_singletons(monkeypatch, tmp_path)
    from jini.computer_use.live_bridge import LiveDesktopBridge
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement
    from jini.safety.modes import ExecutionMode, ModeManager

    els = [
        AxElement(index=1, role="button", name="Delete Account", automation_id="del_btn", rect=(400, 200, 100, 30), hwnd=1001),
        AxElement(index=2, role="field", name="Password", automation_id="pwd", rect=(200, 200, 120, 30), is_password=True, hwnd=1001),
    ]
    drv = FakeDesktopDriver(elements=els)
    drv.start()
    monkeypatch.setattr(jini_assistant, "_desktop_driver", drv)

    # Tier 4 destructive label STILL blocked if user declines voice confirmation, even with drive_consent=True!
    mm.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)
    res_del = jini_assistant.try_instant_desktop_text("click Delete Account", listen_once=lambda timeout=10: "no")
    assert "নিশ্চিত" in res_del and drv.executed == []

    # GUIDE & DRY_RUN modes NEVER auto-escalate to DRIVE
    for safe_mode in (ExecutionMode.GUIDE, ExecutionMode.DRY_RUN):
        mm.set_mode(safe_mode, grant_drive_consent=True)
        jini_assistant.try_instant_desktop_text("move mouse right 50")
        assert mm.mode == safe_mode

    # KillSwitch always blocks instant desktop commands even when drive_consent=True
    mm.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)
    jini_assistant.get_kill_switch().trigger("double Esc")
    ks_reply = jini_assistant.try_instant_desktop_text("move mouse right 50")
    assert "জরুরি স্টপ" in ks_reply
    jini_assistant.get_kill_switch().reset()

    # LiveDesktopBridge in BACKGROUND: refuses remote Drive opt-in when drive_consent=False, auto-escalates ONLY if drive_consent=True
    mm_live = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    bridge = LiveDesktopBridge(driver=drv, mode_manager=mm_live)
    blocked = bridge.execute_tool("move", {"rel": [50, 0]})
    assert blocked["ok"] is False and blocked.get("requires_drive_consent") is True
    assert mm_live.mode == ExecutionMode.BACKGROUND

    mm_live.set_drive_consent(True)
    allowed = bridge.execute_tool("move", {"rel": [50, 0]})
    assert allowed["ok"] is True and mm_live.mode == ExecutionMode.DRIVE

    # tool_keyboard_mouse_media executes safe Background click on active window without Drive escalation,
    # and _handle_tool_drive_escalation prompts via voice/HUD only when Drive is required.
    mm.set_mode(ExecutionMode.BACKGROUND, grant_drive_consent=False)
    bg_tool = jini_assistant.tool_keyboard_mouse_media("click", "")
    assert bg_tool["done"] is True and mm.mode == ExecutionMode.BACKGROUND
    refused_move = jini_assistant.tool_keyboard_mouse_media("move", "right 40")
    assert refused_move["done"] is False and refused_move.get("requires_drive_consent") is True
    ok_esc = jini_assistant._handle_tool_drive_escalation(
        refused_move,
        speak=lambda _t, end_state="idle": None,
        listen_once=lambda timeout=10: "yes please",
    )
    assert ok_esc is True and mm.mode == ExecutionMode.DRIVE and mm.drive_consent is True
