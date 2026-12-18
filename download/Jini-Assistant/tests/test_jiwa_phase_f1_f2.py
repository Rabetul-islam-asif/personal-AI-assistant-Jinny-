"""Tests for Phase F1 (scrubbing, SafetyGate context, aim-snap, hooks, SC_CLOSE) and Phase F2 (instant type/press/chaining, window control & reuse)."""

from __future__ import annotations

import pytest

import jini_assistant
from jini.computer_use.instant import (
    execute_instant_command,
    extract_follow_up,
    normalize_key_chord,
    parse_instant_command,
    parse_window_command,
    split_chained_command,
)
from jini.computer_use.resolver import HybridResolver, snap_click_to_ax
from jini.desktop.driver_base import FakeDesktopDriver, WindowInfo
from jini.desktop.elements import AxElement, AxElementTable, scrub_control_label
from jini.desktop.frame_ring import Frame
from jini.desktop.window_control import (
    compute_snap_rect,
    execute_window_op,
    find_app_window,
    find_site_window,
    verify_app_opened,
)
from jini.safety.gate import GateVerdict, SafetyGate, find_risky_label
from jini.safety.modes import ExecutionMode, ModeManager


class _FakeWin32Ops:
    def __init__(self, *, still_open_after_close: bool = True, iconic: bool = False) -> None:
        self.calls: list[tuple] = []
        self.still_open_after_close = still_open_after_close
        self.iconic = iconic

    def post_close(self, hwnd: int) -> bool:
        self.calls.append(("post_close", hwnd))
        return True

    def show(self, hwnd: int, cmd: int) -> bool:
        self.calls.append(("show", hwnd, cmd))
        self.iconic = False
        return True

    def set_pos(self, hwnd: int, x: int, y: int, w: int, h: int) -> bool:
        self.calls.append(("set_pos", hwnd, x, y, w, h))
        return True

    def focus(self, hwnd: int) -> bool:
        self.calls.append(("focus", hwnd))
        return True

    def is_window(self, hwnd: int) -> bool:
        return self.still_open_after_close

    def is_iconic(self, hwnd: int) -> bool:
        return self.iconic

    def is_zoomed(self, hwnd: int) -> bool:
        return False


def test_f1_scrub_control_label_and_prompt_redaction() -> None:
    assert scrub_control_label("Save changes") == "Save changes"
    assert scrub_control_label("sk-1234567890abcdefghij") == "[redacted]"
    assert scrub_control_label("ghp_abcdef1234567890") == "[redacted]"
    assert scrub_control_label("user@example.com") == "[redacted]"
    assert scrub_control_label("https://secret.local/reset") == "[redacted]"
    assert scrub_control_label("Your OTP is 482910") == "[redacted]"
    assert scrub_control_label("token123456789012345678901234") == "[redacted]"

    tbl = AxElementTable(
        [
            AxElement(index=1, role="button", name="Submit", automation_id="ok", rect=(0, 0, 80, 30)),
            AxElement(index=2, role="text", name="Code 492817", automation_id="otp_lbl", rect=(0, 40, 120, 24)),
        ]
    )
    prompt = tbl.format_for_prompt()
    assert "Submit" in prompt
    assert "492817" not in prompt
    assert "[redacted]" in prompt
    # Original local element name stays intact for local matching
    assert tbl.get(2).name == "Code 492817"


def test_f1_context_aware_safety_gate_rules() -> None:
    gate = SafetyGate()

    # Harmless nav / plural labels never trigger false confirms
    for safe_lbl in ("Bookmarks", "Orders", "Order by", "Payments", "Bookings", "Posts", "Move up", "Move down"):
        assert find_risky_label(safe_lbl) == "", f"False positive for {safe_lbl!r}"

    # High-risk multi-word phrases always match
    assert find_risky_label("Don't save") != ""
    assert find_risky_label("Empty Recycle Bin") != ""
    assert find_risky_label("Reset this PC") != ""

    # Calculator Delete key is safe; Explorer Delete still confirms
    assert find_risky_label("Delete", active_app="calculatorapp.exe") == ""
    assert find_risky_label("Delete", active_app="explorer.exe") == "delete"
    calc_el = AxElement(index=1, role="button", name="Delete", automation_id="backButton", rect=(0, 0, 40, 40))
    assert gate.evaluate({"verb": "el_press", "args": {"index": 1}}, target_el=calc_el, active_app="calculatorapp.exe").verdict == GateVerdict.ALLOW
    assert gate.evaluate({"verb": "el_press", "args": {"index": 1}}, target_el=calc_el, active_app="explorer.exe").verdict == GateVerdict.CONFIRM

    # Ctrl+V in terminal triggers Tier 2 confirmation; Notepad passes
    paste_cmd = {"verb": "press", "args": {"keys": ["control", "v"]}}
    assert gate.evaluate(paste_cmd, mode=ExecutionMode.DRIVE, active_app="powershell.exe").verdict == GateVerdict.CONFIRM
    assert gate.evaluate(paste_cmd, mode=ExecutionMode.DRIVE, active_app="notepad.exe").verdict == GateVerdict.ALLOW


def test_f1_aim_click_snap_and_hybrid_resolver() -> None:
    btn = AxElement(index=1, role="button", name="Search", automation_id="s_btn", rect=(500, 100, 80, 40))
    field = AxElement(index=2, role="field", name="Search box", automation_id="q", rect=(200, 100, 280, 40))
    tbl = AxElementTable([btn, field])

    # Slightly off-center click snaps cleanly onto Search button center (540, 120)
    snapped = snap_click_to_ax(595, 130, "Search", tbl, screen_w=1920, screen_h=1080)
    assert snapped is not None
    assert (snapped[0], snapped[1]) == (540, 120)
    assert snapped[2].index == 1

    # Click already inside text field preserves interior X for caret placement
    in_field = snap_click_to_ax(260, 112, "Search box", tbl, screen_w=1920, screen_h=1080)
    assert in_field is not None
    assert (in_field[0], in_field[1]) == (260, 120)

    # HybridResolver applies snap when grounder returns slightly shifted coordinates
    frame = Frame(seq=1, ts=0.0, width=1920, height=1080, scale=1.0, jpeg_bytes=b"", digest="d")
    resolver = HybridResolver(grounder_fn=lambda _t, _f: (598, 125), grounder_name="fake")
    # Force grounder branch using label that UIA fuzzy score doesn't match directly
    alt_tbl = AxElementTable([AxElement(index=3, role="button", name="Search", automation_id="x", rect=(500, 100, 80, 40))])
    found = resolver.resolve("magnifying", ax_table=alt_tbl, frame=frame)
    # No name match at 598,125 (outside 500..580) -> keeps raw grounder point
    assert found is not None and found.via == "grounder:fake"
    found_inside = resolver.resolve("magnifying", ax_table=alt_tbl, frame=Frame(seq=2, ts=0.0, width=1920, height=1080, scale=1.0, jpeg_bytes=b"", digest="d2"))
    assert found_inside is not None
    # Directly hits box center when grounder lands inside button corner
    r2 = HybridResolver(grounder_fn=lambda _t, _f: (505, 105), grounder_name="fake")
    hit = r2.resolve("magnifying", ax_table=alt_tbl, frame=frame)
    assert hit is not None and hit.via == "grounder:fake+snap"
    assert (hit.x, hit.y) == (540, 120)


def test_f2_window_control_reuse_and_verification() -> None:
    wins = [
        WindowInfo(hwnd=10, pid=100, title="Calculator", process_name="ApplicationFrameHost.exe", bounds=(0, 0, 320, 500)),
        WindowInfo(hwnd=20, pid=200, title="Lofi Beats - YouTube - Google Chrome", process_name="chrome.exe", bounds=(0, 0, 1280, 720)),
        WindowInfo(hwnd=30, pid=300, title="Downloads", process_name="explorer.exe", bounds=(0, 0, 900, 600)),
    ]
    assert find_app_window(wins, "calculator").hwnd == 10
    assert find_app_window(wins, "files").hwnd == 30
    assert find_site_window(wins, "https://www.youtube.com/results?search_query=lofi").hwnd == 20
    assert find_site_window(wins, "https://example.com/") is None

    assert compute_snap_rect("snap_left", (0, 0, 1920, 1040)) == (0, 0, 960, 1040)
    assert compute_snap_rect("snap_right", (0, 0, 1920, 1040)) == (960, 0, 960, 1040)

    ops = _FakeWin32Ops(still_open_after_close=True, iconic=True)
    snap_res = execute_window_op("calculator", "snap_left", hwnd=10, work_area=(0, 0, 1280, 720), win32_ops=ops)
    assert snap_res["ok"] is True and snap_res["bounds"] == [0, 0, 640, 720]
    close_res = execute_window_op("calculator", "close_window", hwnd=10, win32_ops=ops)
    assert close_res["ok"] is True and close_res["still_open"] is True
    assert "save prompt" in close_res["message"].lower()

    # verify_app_opened detects expected exe reaching foreground
    drv = FakeDesktopDriver()
    drv.start()
    calls = {"n": 0}
    def _active():
        calls["n"] += 1
        if calls["n"] >= 2:
            return WindowInfo(hwnd=44, pid=444, title="Untitled - Notepad", process_name="notepad.exe", bounds=(0, 0, 800, 600))
        return WindowInfo(hwnd=1, pid=10, title="Old", process_name="chrome.exe", bounds=(0, 0, 800, 600))

    drv.active_window = _active  # type: ignore[method-assign]
    v = verify_app_opened("notepad", drv, before_proc="chrome.exe", timeout_s=0.5, interval_s=0.01, sleep_fn=lambda _s: None)
    assert v is not None and v["ok"] is True and v["found"] == "notepad.exe"


def test_f2_instant_type_press_window_and_chaining() -> None:
    assert normalize_key_chord("Control + L") == ["ctrl", "l"]
    assert normalize_key_chord("windows+d") == ["win", "d"]
    assert normalize_key_chord("return") == ["enter"]
    assert normalize_key_chord("ctrl++bad") is None

    c_type = parse_instant_command("type Hello World!")
    assert c_type is not None and c_type.verb == "type" and c_type.args["text"] == "Hello World!"
    c_bn = parse_instant_command("লিখো কাল ১০টায় মিটিং")
    assert c_bn is not None and c_bn.verb == "type" and c_bn.args["text"] == "কাল ১০টায় মিটিং"
    c_desk = parse_instant_command("ডেস্কটপ দেখাও")
    assert c_desk is not None and c_desk.verb == "press" and c_desk.args["keys"] == ["win", "d"]
    c_press = parse_instant_command("press control+shift+t")
    assert c_press is not None and c_press.verb == "press" and c_press.args["keys"] == ["ctrl", "shift", "t"]

    assert parse_window_command("snap Chrome left") == ("snap_left", "chrome")
    assert parse_window_command("নোটপ্যাড ডানে রাখো") == ("snap_right", "notepad")
    assert parse_window_command("close vscode") == ("close_window", "vscode")
    assert parse_window_command("chrome মিনিমাইজ করো") == ("minimize_window", "chrome")

    assert split_chained_command("open notepad and type hello world") == ("open notepad", "type hello world")
    assert split_chained_command("নোটপ্যাড খোলো এবং লিখো হ্যালো") == ("নোটপ্যাড খোলো", "লিখো হ্যালো")
    # Never split literal text to type
    assert split_chained_command("type buy milk and eggs") == ("type buy milk and eggs", None)
    assert extract_follow_up("তারপর নিচে স্ক্রল করো") == "নিচে স্ক্রল করো"
    assert extract_follow_up("then click submit") == "click submit"

    # Terminal Ctrl+V via execute_instant_command asks for confirmation instead of blind paste
    drv = FakeDesktopDriver()
    drv.start()
    drv.active_window = lambda: WindowInfo(hwnd=9, pid=99, title="PowerShell", process_name="powershell.exe", bounds=(0, 0, 800, 600))  # type: ignore[method-assign]
    res = execute_instant_command("press ctrl+v", driver=drv, mode=ExecutionMode.DRIVE)
    assert res is not None and res.ok is False and res.error_code == "requires_confirm"


def test_f2_jini_assistant_chain_reuse_and_graceful_close(monkeypatch: pytest.MonkeyPatch) -> None:
    drv = FakeDesktopDriver()
    drv.start()
    yt_win = WindowInfo(hwnd=55, pid=500, title="Music - YouTube - Google Chrome", process_name="chrome.exe", bounds=(0, 0, 1280, 720))
    np_win = WindowInfo(hwnd=66, pid=600, title="Untitled - Notepad", process_name="notepad.exe", bounds=(0, 0, 800, 600))
    drv.list_windows = lambda: [yt_win, np_win]  # type: ignore[method-assign]
    drv.focus_window = lambda _title: True  # type: ignore[method-assign]

    mm = ModeManager(ExecutionMode.DRIVE, drive_consent=True)
    monkeypatch.setattr(jini_assistant, "get_desktop_driver", lambda: drv)
    monkeypatch.setattr(jini_assistant, "get_mode_manager", lambda: mm)
    jini_assistant.clear_follow_ups()

    # 1. Chained command opens/reuses Notepad and enqueues `type Hello Jini`
    reply = jini_assistant.try_instant_desktop_text("open notepad and type Hello Jini")
    assert reply is not None
    assert jini_assistant.pop_follow_up() == "type Hello Jini"
    assert jini_assistant.pop_follow_up() is None

    # 2. YouTube reuses existing Chrome YouTube tab in DRIVE mode
    yt_res = jini_assistant.tool_play_youtube_video("lofi beats")
    assert yt_res["done"] is True and yt_res["reused_tab"] is True
    assert any(c.verb == "press" and c.args["keys"] == ["ctrl", "l"] for c, _m in drv.executed)
    assert any(c.verb == "type" and "lofi" in c.args["text"] for c, _m in drv.executed)

    # 3. Close uses SC_CLOSE gracefully instead of taskkill /F
    fake_ops = _FakeWin32Ops(still_open_after_close=True)
    monkeypatch.setattr(
        "jini.desktop.window_control._Win32Ops",
        lambda: fake_ops,
    )
    close_out = jini_assistant.tool_control_applications("notepad", "close")
    assert close_out["done"] is True
    assert close_out["graceful"] is True
    assert close_out["still_open"] is True
    assert ("post_close", 66) in fake_ops.calls
