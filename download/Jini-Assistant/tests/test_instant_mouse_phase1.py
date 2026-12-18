"""Phase 1 tests: 0ms EN/BN instant mouse grammar, at_pointer/rel commands, cursor_pos, TCP_NODELAY, and fast-path routing."""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_commands_support_at_pointer_and_rel_validation():
    from jini.desktop.commands import CommandParseError, parse_command

    c_click = parse_command("click")
    assert c_click.verb == "click"
    assert c_click.args["target"] == {"at_pointer": True}
    assert c_click.args["button"] == "left"
    assert c_click.args["count"] == 1

    c_right = parse_command("click right")
    assert c_right.verb == "click" and c_right.args["target"] == {"at_pointer": True}
    assert c_right.args["button"] == "right"

    c_double = parse_command("double")
    assert c_double.verb == "double" and c_double.args["target"] == {"at_pointer": True}
    assert c_double.args["count"] == 2

    c_rclick = parse_command("right_click")
    assert c_rclick.verb == "right_click" and c_rclick.args["target"] == {"at_pointer": True}

    c_rel = parse_command("move rel 80 -45")
    assert c_rel.verb == "move"
    assert c_rel.args["target"] == {"rel": (80, -45)}

    c_scroll_ptr = parse_command("scroll @pointer -5")
    assert c_scroll_ptr.verb == "scroll"
    assert c_scroll_ptr.args["target"] == {"at_pointer": True}
    assert c_scroll_ptr.args["dy"] == -5

    with pytest.raises(CommandParseError):
        parse_command("move")

    with pytest.raises(CommandParseError):
        parse_command("click 1.5 0.5")

    with pytest.raises(CommandParseError):
        parse_command({"verb": "move", "args": {"target": {"rel": (99999, 0)}}})


def test_instant_en_bn_banglish_pointer_grammar_and_repeat():
    from jini.computer_use.instant import (
        execute_instant_command,
        parse_instant_command,
        reset_instant_repeat,
    )
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.safety.modes import ExecutionMode

    reset_instant_repeat()

    for phrase, expected_verb, expected_btn, expected_cnt in [
        ("click", "click", "left", 1),
        ("click here!", "click", "left", 1),
        ("ক্লিক করো।", "click", "left", 1),
        ("এখানে ক্লিক করো", "click", "left", 1),
        ("double click", "double", "left", 2),
        ("ডাবল ক্লিক করো", "double", "left", 2),
        ("right click", "right_click", "right", 1),
        ("রাইট ক্লিক করো", "right_click", "right", 1),
        ("middle click", "click", "middle", 1),
    ]:
        cmd = parse_instant_command(phrase)
        assert cmd is not None, phrase
        assert cmd.verb == expected_verb
        assert cmd.args["target"] == {"at_pointer": True}
        assert cmd.args["button"] == expected_btn
        assert cmd.args["count"] == expected_cnt

    m_en = parse_instant_command("move mouse right 120 px")
    assert m_en is not None and m_en.verb == "move" and m_en.args["target"] == {"rel": (120, 0)}

    m_bn = parse_instant_command("মাউস বামে ৮০ পিক্সেল সরাও")
    assert m_bn is not None and m_bn.verb == "move" and m_bn.args["target"] == {"rel": (-80, 0)}

    m_bgl = parse_instant_command("mouse upore 45")
    assert m_bgl is not None and m_bgl.verb == "move" and m_bgl.args["target"] == {"rel": (0, -45)}

    s_bn = parse_instant_command("নিচে যাও")
    assert s_bn is not None and s_bn.verb == "scroll" and s_bn.args["target"] == {"at_pointer": True}
    assert s_bn.args["dy"] == -3

    # Non-browser instant execution should NOT trigger an active_window() RPC call
    class CountingDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self.active_calls = 0

        def active_window(self):
            self.active_calls += 1
            return super().active_window()

    drv = CountingDriver()
    drv.start()
    res1 = execute_instant_command("move cursor right 100", driver=drv, mode=ExecutionMode.DRIVE)
    assert res1 is not None and res1.ok is True
    assert drv.active_calls == 0

    res_again = execute_instant_command("আবার করো", driver=drv, mode=ExecutionMode.DRIVE)
    assert res_again is not None and res_again.ok is True
    assert len(drv.executed) == 2
    assert drv.executed[1][0].verb == "move"
    assert drv.executed[1][0].args["target"] == {"rel": (100, 0)}
    reset_instant_repeat()


def test_computer_use_loop_starts_ease_from_real_cursor_pos(tmp_path):
    from jini.computer_use.loop import ComputerUseLoop
    from jini.core.telemetry import JsonlTelemetryLogger
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.safety.modes import ExecutionMode, ModeManager

    drv = FakeDesktopDriver()
    drv._cursor_norm = (0.12, 0.88)

    loop = ComputerUseLoop(
        driver=drv,
        planner_fn=lambda ctx: ["move 0.90 0.20", 'done "moved"'] if ctx["step"] == 1 else ['done "ok"'],
        mode_manager=ModeManager(ExecutionMode.DRIVE, drive_consent=True),
        telemetry=JsonlTelemetryLogger(str(tmp_path / "cursor_start.jsonl")),
        eased_motion=True,
    )
    res = loop.run("move cursor", try_instant=False)
    assert res.ok is True
    moves = [c.args["target"]["norm"] for c, _ in drv.executed if c.verb == "move"]
    assert len(moves) >= 2
    # Must begin near (0.12, 0.88) instead of warping toward hardcoded (0.5, 0.5)
    assert moves[0][0] < 0.25 and moves[0][1] > 0.70


def test_tool_keyboard_mouse_media_and_brain_instant_zero_llm(monkeypatch):
    import jini_assistant
    from jini.brain import engine as engine_mod
    from jini.computer_use.instant import reset_instant_repeat
    from jini.core.config import CONFIG
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.safety.modes import ExecutionMode

    reset_instant_repeat()
    fake_drv = FakeDesktopDriver()
    monkeypatch.setattr(jini_assistant, "_desktop_driver", fake_drv)
    mm = jini_assistant.get_mode_manager()
    mm.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)

    try:
        r_click = jini_assistant.tool_keyboard_mouse_media("click", "")
        assert r_click["done"] is True
        r_double = jini_assistant.tool_keyboard_mouse_media("double_click", "")
        assert r_double["done"] is True
        r_right = jini_assistant.tool_keyboard_mouse_media("right_click", "")
        assert r_right["done"] is True
        r_move = jini_assistant.tool_keyboard_mouse_media("move", "right 90")
        assert r_move["done"] is True
        r_drag = jini_assistant.tool_keyboard_mouse_media("drag", "0.2 0.2 0.6 0.6")
        assert r_drag["done"] is True

        verbs = [c.verb for c, _m in fake_drv.executed]
        assert verbs == ["click", "double", "right_click", "move", "drag"]

        # Brain.ask routes mouse commands locally without calling Gemini / Groq
        def _fail_llm():
            raise AssertionError("Cloud LLM must not be called for instant mouse commands")

        monkeypatch.setattr(engine_mod, "genai_client", _fail_llm)
        monkeypatch.setattr(jini_assistant, "genai_client", _fail_llm)
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        monkeypatch.setitem(CONFIG, "model", "gemini-3.5-flash")

        spoken = []
        brain = engine_mod.Brain(tools={}, tool_functions=[])
        reply = brain.ask("move mouse right 50", speak=lambda t, end_state="idle": spoken.append(t), listen_once=lambda: None)
        assert "হুকুম" in reply
        assert fake_drv.executed[-1][0].verb == "move"
        assert fake_drv.executed[-1][0].args["target"] == {"rel": (50, 0)}
    finally:
        mm.set_mode(ExecutionMode.BACKGROUND, grant_drive_consent=False)
        reset_instant_repeat()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native driver cursor RPC check")
def test_rust_driver_cursor_pos_and_fast_active_window():
    from jini.desktop.rust_client import RustDesktopDriver, find_rust_driver_binary

    bin_path = find_rust_driver_binary()
    if not bin_path:
        pytest.skip("jinni-driver.exe not built")

    drv = RustDesktopDriver(binary_path=bin_path, auto_fallback=False)
    assert drv.start() is True
    try:
        nx, ny = drv.cursor_pos()
        assert 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0
        _ = drv.active_window()
    finally:
        drv.stop()
