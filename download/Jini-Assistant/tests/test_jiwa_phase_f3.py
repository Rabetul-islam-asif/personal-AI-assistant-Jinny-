"""Phase F3 verification tests: numbered UIA badges, DPAPI secrets, clipboard paste, double-space, command bar."""

from __future__ import annotations

import json
import os
import re
import sys
import threading

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.audio.double_space import SPACE_VK, DoubleTap, SpaceKeyReader
from jini.computer_use.numbers import (
    MAX_BADGES,
    NumberedBadgesController,
    layout_badges,
    parse_number_command,
)
from jini.core.secrets import dpapi_available, load_dpapi_secrets, store_dpapi_secrets
from jini.desktop.clipboard import ClipboardError, paste_preserving_clipboard
from jini.desktop.driver_base import FakeDesktopDriver
from jini.desktop.elements import AxElement, AxElementTable
from jini.safety.gate import SafetyGate
from jini.safety.modes import ExecutionMode, ModeManager


# ----------------------------------------------------------------- 1. Numbered UIA Badges
def test_parse_number_commands_en_and_bn():
    assert parse_number_command("show numbers") == "show"
    assert parse_number_command("show the numbers") == "show"
    assert parse_number_command("নম্বর দেখাও") == "show"
    assert parse_number_command("hide numbers") == "hide"
    assert parse_number_command("নম্বর লুকাও") == "hide"

    assert parse_number_command("click 7") == 7
    assert parse_number_command("click number 12") == 12
    assert parse_number_command("click twenty-one") == 21
    assert parse_number_command("৭ নম্বরে ক্লিক করো") == 7
    assert parse_number_command("নম্বর ৩ ক্লিক") == 3
    assert parse_number_command("পাঁচ নম্বরে ক্লিক করো") == 5

    assert parse_number_command("click 99") == 0
    assert parse_number_command("click number nope") == 0
    assert parse_number_command("click", active=True) == 0
    assert parse_number_command("open notepad") is None


def test_layout_badges_cap_and_filters():
    els = [
        AxElement(index=1, role="button", name="Password Btn", automation_id="pw", rect=(100, 100, 60, 30), is_password=True),
        AxElement(index=2, role="button", name="Disabled", automation_id="dis", rect=(200, 100, 60, 30), enabled=False),
    ]
    for i in range(60):
        col = i % 10
        row = i // 10
        els.append(
            AxElement(
                index=10 + i,
                role="button",
                name=f"Btn {i}",
                automation_id=f"b{i}",
                rect=(60 + col * 140, 180 + row * 100, 80, 36),
            )
        )
    table = AxElementTable(els)
    pts, targets = layout_badges(table, (0, 0, 1920, 1080))
    assert len(pts) == len(targets) == MAX_BADGES
    assert all(not el.is_password and el.enabled for el in targets)
    # No two badges overlap tightly
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            assert abs(pts[i][0] - pts[j][0]) >= 33 or abs(pts[i][1] - pts[j][1]) >= 32


def test_numbered_badges_lifecycle_clear_before_click_and_gate():
    drv = FakeDesktopDriver()
    drv._elements = [
        AxElement(index=1, role="button", name="Save", automation_id="save", rect=(120, 120, 90, 32), hwnd=1001),
        AxElement(index=2, role="button", name="Delete account permanently", automation_id="del", rect=(300, 120, 140, 32), hwnd=1001),
    ]
    gate = SafetyGate()
    ctrl = NumberedBadgesController(lifetime_s=20.0)
    now = [100.0]

    show_res = ctrl.show(drv, clock_fn=lambda: now[0], schedule_timer=False)
    assert show_res.ok and show_res.count == 2
    assert len(drv.overlays) == 2
    assert all(s.kind == "step" and s.step_num in (1, 2) for s in drv.overlays)

    # Risky label clears overlay BEFORE asking confirmation, and denies if unapproved
    overlay_at_confirm = []

    def _confirm(_el, _reason, _tier):
        overlay_at_confirm.append(len(drv.overlays))
        return False

    deny_res = ctrl.click_number(
        2,
        driver=drv,
        safety_gate=gate,
        mode=ExecutionMode.BACKGROUND,
        confirm_fn=_confirm,
        clock_fn=lambda: now[0] + 1.0,
    )
    assert not deny_res.ok and deny_res.error_code == "requires_confirm"
    assert overlay_at_confirm == [0]
    assert not ctrl.active

    # Expired badges never click
    assert ctrl.show(drv, clock_fn=lambda: now[0], schedule_timer=False).ok
    exp_res = ctrl.click_number(
        1,
        driver=drv,
        safety_gate=gate,
        mode=ExecutionMode.BACKGROUND,
        clock_fn=lambda: now[0] + 25.0,
    )
    assert not exp_res.ok and exp_res.error_code == "no_matching_number"

    # Valid click executes el_press #1
    assert ctrl.show(drv, clock_fn=lambda: now[0], schedule_timer=False).ok
    ok_res = ctrl.click_number(
        1,
        driver=drv,
        safety_gate=gate,
        mode=ExecutionMode.BACKGROUND,
        clock_fn=lambda: now[0] + 2.0,
    )
    assert ok_res.ok
    assert drv.executed[-1][0].verb == "el_press"
    assert drv.executed[-1][0].args["index"] == 1

    # Stale target detection after control moves
    assert ctrl.show(drv, clock_fn=lambda: now[0], schedule_timer=False).ok
    drv._elements[0] = AxElement(index=1, role="button", name="Save", automation_id="save", rect=(600, 600, 90, 32), hwnd=1001)
    stale_res = ctrl.click_number(
        1,
        driver=drv,
        safety_gate=gate,
        mode=ExecutionMode.BACKGROUND,
        clock_fn=lambda: now[0] + 3.0,
    )
    assert not stale_res.ok and stale_res.error_code == "stale_target"


# ----------------------------------------------------------------- 2. DPAPI Secrets
def test_dpapi_secrets_mock_and_env_precedence(monkeypatch, tmp_path):
    store = str(tmp_path / "secrets.dpapi.json")
    monkeypatch.delenv("TEST_JINI_SECRET_A", raising=False)
    monkeypatch.setenv("TEST_JINI_SECRET_B", "already-exported")

    ok = store_dpapi_secrets(
        {"TEST_JINI_SECRET_A": "super-secret-value", "TEST_JINI_SECRET_B": "from-store"},
        path=store,
        protect_fn=lambda raw: raw[::-1],
    )
    assert ok
    blob_text = (tmp_path / "secrets.dpapi.json").read_text(encoding="utf-8")
    assert "super-secret-value" not in blob_text

    loaded = load_dpapi_secrets(path=store, override=False, unprotect_fn=lambda raw: raw[::-1])
    assert loaded == {"TEST_JINI_SECRET_A": "super-secret-value"}
    assert os.environ["TEST_JINI_SECRET_A"] == "super-secret-value"
    assert os.environ["TEST_JINI_SECRET_B"] == "already-exported"


@pytest.mark.skipif(not dpapi_available(), reason="Windows DPAPI unavailable")
def test_save_env_secrets_uses_dpapi_without_plaintext_env(monkeypatch, tmp_path):
    from jini.core import config as cfg_mod

    monkeypatch.setattr(cfg_mod, "BASE_DIR", str(tmp_path))
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    ok = cfg_mod.save_env_secrets({"XAI_API_KEY": "xai-test-dpapi-999"})
    assert ok is True
    assert os.environ.get("XAI_API_KEY") == "xai-test-dpapi-999"
    assert not (tmp_path / ".env").exists()
    dpapi_file = tmp_path / "data" / "secrets.dpapi.json"
    assert dpapi_file.exists()
    assert "xai-test-dpapi-999" not in dpapi_file.read_text(encoding="utf-8")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    loaded = load_dpapi_secrets(path=str(dpapi_file))
    assert loaded.get("XAI_API_KEY") == "xai-test-dpapi-999"


# ----------------------------------------------------------------- 3. Clipboard-Preserving Paste
class _FakeClipboard:
    def __init__(self, initial=None, fail_save=False):
        self.data = dict(initial or {13: "original".encode("utf-16-le")})
        self.marker = None
        self.fail_save = fail_save

    def read_snapshot(self):
        if self.fail_save:
            raise ClipboardError("Clipboard timed out")
        return dict(self.data)

    def write_marked(self, text, token):
        self.data = {13: text.encode("utf-16-le")}
        self.marker = token

    def has_marker(self, token):
        return self.marker == token

    def restore_snapshot(self, snapshot):
        self.data = dict(snapshot)
        self.marker = None


def test_clipboard_preserving_paste_roundtrip_and_guards():
    # Happy path: restores original clipboard
    clip = _FakeClipboard()
    pasted = []
    res = paste_preserving_clipboard("hello world", lambda: pasted.append(clip.data[13].decode("utf-16-le")), backend=clip)
    assert res.ok and res.restored and not res.skipped_restore_user_copy
    assert pasted == ["hello world"]
    assert clip.data[13].decode("utf-16-le") == "original"

    # Snapshot failure/timeout -> nothing pasted
    clip_fail = _FakeClipboard(fail_save=True)
    pasted.clear()
    res_fail = paste_preserving_clipboard("hello", lambda: pasted.append("sent"), backend=clip_fail)
    assert not res_fail.ok and res_fail.error_code == "clipboard_save_failed"
    assert pasted == []

    # User copies new content before send -> abort paste, keep user content
    clip_chg = _FakeClipboard()
    pasted.clear()

    def _user_copy_before():
        clip_chg.data = {13: "user-new".encode("utf-16-le")}
        clip_chg.marker = None

    res_chg = paste_preserving_clipboard("hello", lambda: pasted.append("sent"), backend=clip_chg, before_send=_user_copy_before)
    assert not res_chg.ok and res_chg.error_code == "clipboard_changed"
    assert res_chg.skipped_restore_user_copy
    assert pasted == []
    assert clip_chg.data[13].decode("utf-16-le") == "user-new"

    # User copies new content during send -> do NOT overwrite user copy
    clip_during = _FakeClipboard()

    def _send_and_user_copy():
        clip_during.data = {13: "user-during".encode("utf-16-le")}
        clip_during.marker = None

    res_dur = paste_preserving_clipboard("hello", _send_and_user_copy, backend=clip_during)
    assert res_dur.ok and not res_dur.restored and res_dur.skipped_restore_user_copy
    assert clip_during.data[13].decode("utf-16-le") == "user-during"


# ----------------------------------------------------------------- 4. Double-Tap Space
def test_double_space_state_machine_and_reader():
    dt = DoubleTap(gap_s=0.42, tap_s=0.30, quiet_s=0.25)
    # Initial state
    assert dt.sample(pressed=False, count=0, modifiers=False, now_s=0.0) is None
    # Standalone single tap -> emits "single" after gap_s
    assert dt.sample(pressed=True, count=1, modifiers=False, now_s=1.0) is None
    assert dt.sample(pressed=False, count=1, modifiers=False, now_s=1.1) is None
    assert dt.sample(pressed=False, count=1, modifiers=False, now_s=1.6) == "single"

    # Quick double tap after quiet -> emits "double", no stray "single"
    assert dt.sample(pressed=True, count=2, modifiers=False, now_s=3.0) is None
    assert dt.sample(pressed=False, count=2, modifiers=False, now_s=3.1) is None
    assert dt.sample(pressed=True, count=3, modifiers=False, now_s=3.25) == "double"
    assert dt.sample(pressed=False, count=3, modifiers=False, now_s=3.35) is None
    assert dt.sample(pressed=False, count=3, modifiers=False, now_s=4.0) is None

    # Normal typing right before double space ("end.  ") -> ignored
    assert dt.sample(pressed=False, count=4, modifiers=False, now_s=5.0) is None
    assert dt.sample(pressed=True, count=5, modifiers=False, now_s=5.05) is None
    assert dt.sample(pressed=False, count=5, modifiers=False, now_s=5.12) is None
    assert dt.sample(pressed=True, count=6, modifiers=False, now_s=5.20) is None
    assert dt.sample(pressed=False, count=6, modifiers=False, now_s=5.28) is None
    assert dt.sample(pressed=False, count=6, modifiers=False, now_s=6.0) is None

    # Modifier held cancels sequence
    assert dt.sample(pressed=True, count=7, modifiers=False, now_s=7.0) is None
    assert dt.sample(pressed=False, count=7, modifiers=True, now_s=7.05) is None
    assert dt.sample(pressed=True, count=8, modifiers=False, now_s=7.15) is None

    # SpaceKeyReader tracks transitions & modifiers
    state_map = {}
    reader = SpaceKeyReader(held_fn=lambda vk: -32768 if state_map.get(vk) else 0)
    assert reader.read() == {"pressed": False, "count": 0, "modifiers": False}
    state_map[SPACE_VK] = True
    assert reader.read() == {"pressed": True, "count": 1, "modifiers": False}
    state_map[SPACE_VK] = False
    state_map[0x11] = True  # Ctrl
    assert reader.read() == {"pressed": False, "count": 1, "modifiers": True}


# ----------------------------------------------------------------- 5. Command Bar, RPC & Settings UI
def test_command_bar_routing_rpc_and_overlay_contract(monkeypatch):
    import jini_assistant as ja
    from jini.ui.bridge import JiniBridge
    from jini.ui.settings_helpers import build_settings_response, process_save_settings
    from jini.ui.shell_rpc import ShellRpcServer

    drv = FakeDesktopDriver()
    drv._elements = [
        AxElement(index=1, role="button", name="OK", automation_id="ok", rect=(120, 120, 80, 32), hwnd=1001),
    ]
    monkeypatch.setattr(ja, "get_desktop_driver", lambda: drv)
    monkeypatch.setattr(ja, "_desktop_driver", drv)
    monkeypatch.setattr(ja, "_active_live_session", None)
    ja.get_kill_switch().reset()
    ja.clear_follow_ups()
    ja.get_numbered_badges().clear(drv)

    assert ja.submit_command_text("   ")["ok"] is False
    res_inst = ja.submit_command_text("show numbers")
    assert res_inst["ok"] is True and res_inst["route"] == "instant"
    assert ja.get_numbered_badges().active

    res_hide = ja.submit_command_text("hide numbers")
    assert res_hide["ok"] is True and res_hide["route"] == "instant"
    assert not ja.get_numbered_badges().active

    wake = threading.Event()
    monkeypatch.setattr(ja, "_active_wake_event", wake)
    res_q = ja.submit_command_text("what is the weather in Dhaka")
    assert res_q["ok"] is True and res_q["route"] == "queued"
    assert wake.is_set()
    assert ja.pop_follow_up() == "what is the weather in Dhaka"

    # Bridge & ShellRpcServer parity
    br = JiniBridge(threading.Event(), threading.Event(), on_text_command=lambda t: {"ok": True, "route": "test", "reply": t})
    rpc = ShellRpcServer(on_text_command=lambda t: {"ok": True, "route": "test", "reply": t})
    assert br.submit_text_command("hello") == {"ok": True, "route": "test", "reply": "hello"}
    assert rpc.dispatch("submit_text_command", ["hello"]) == {"ok": True, "route": "test", "reply": "hello"}

    # Settings helper exposes and coerces double_space_live_toggle
    mm = ModeManager()
    built = build_settings_response(mode_manager=mm, list_mics_fn=lambda: [])
    assert built["config"]["double_space_live_toggle"] is False
    saved = {}
    out = process_save_settings(
        {"double_space_live_toggle": 1},
        mode_manager=mm,
        has_hotkey_fn=lambda: False,
        reload_hotkey_fn=lambda _hk: (True, ""),
        save_config_fn=lambda upd: (saved.update(upd), True)[1],
        save_env_fn=lambda _env: True,
        sync_ui_mode_fn=lambda _m, _a: None,
    )
    assert out["success"] is True and saved["double_space_live_toggle"] is True

    # overlay.html contract + English-only Settings modal
    html = open(os.path.join(ROOT_DIR, "overlay.html"), "r", encoding="utf-8").read()
    for token in (
        'id="btn-cmd-bar"',
        'id="command-bar"',
        'id="cmd-bar-input"',
        'id="btn-cmd-bar-send"',
        'id="cfg-double-space"',
        "toggleCommandBar",
        "submitCommandBar",
        'ev.code === "Space"',
    ):
        assert token in html, f"missing {token} in overlay.html"

    modal_start = html.index('<div id="settings-modal"')
    modal_end = html.index("</div>\n\n  <script>", modal_start) if "</div>\n\n  <script>" in html[modal_start:] else html.index("<script", modal_start)
    modal_html = html[modal_start:modal_end]
    assert not re.search(r"[\u0980-\u09FF]", modal_html), "Bengali text leaked into #settings-modal"
    open_start = html.index("openSettings() {")
    open_end = html.index("playEnvelope(", open_start)
    assert not re.search(r"[\u0980-\u09FF]", html[open_start:open_end]), "Bengali text leaked into Settings JS"
