"""Phase 6 comprehensive unit & protocol tests covering EN/BN/Banglish grammar, repeat expiry, confirmation exclusion, UIA fast-hit, & Live/Safety guards."""

from __future__ import annotations

import os
import sys

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_instant_grammar_comprehensive_en_bn_banglish_and_drag():
    from jini.computer_use.instant import parse_instant_command, reset_instant_repeat
    from jini.desktop.commands import CommandParseError, parse_command

    reset_instant_repeat()

    for phrase, verb, check in [
        ("middle click", "click", lambda c: c.args["button"] == "middle" and c.args["target"] == {"at_pointer": True}),
        ("মিডল ক্লিক", "click", lambda c: c.args["button"] == "middle" and c.args["target"] == {"at_pointer": True}),
        ("scroll left 4", "scroll", lambda c: c.args["dx"] == 4 and c.args["dy"] == 0),
        ("scroll right 2", "scroll", lambda c: c.args["dx"] == -2 and c.args["dy"] == 0),
        ("scroll up 15", "scroll", lambda c: c.args["dx"] == 0 and c.args["dy"] == 15),
        ("tap Save", "click", lambda c: c.args["target"] == {"query": "save"} and c.args["button"] == "left"),
        ("নোটস এ রাইট ক্লিক করো", "right_click", lambda c: c.args["target"] == {"query": "নোটস"} and c.args["button"] == "right"),
        ("মাউস ডানে সরাও", "move", lambda c: c.args["target"] == {"rel": (60, 0)}),
        ("cursor down 75", "move", lambda c: c.args["target"] == {"rel": (0, 75)}),
        ("drag 0.1 0.2 to 0.8 0.9", "drag", lambda c: c.args["from_target"] == {"norm": (0.1, 0.2)} and c.args["to_target"] == {"norm": (0.8, 0.9)}),
    ]:
        cmd = parse_instant_command(phrase)
        assert cmd is not None, f"Failed to parse {phrase!r}"
        assert cmd.verb == verb
        assert check(cmd), f"Unexpected args for {phrase!r}: {cmd}"

    d_line = parse_command("drag 0.2 0.3 to 0.7 0.8")
    assert d_line.verb == "drag" and d_line.args["from_target"] == {"norm": (0.2, 0.3)}
    with pytest.raises(CommandParseError):
        parse_command("drag 0.2")


def test_instant_repeat_window_expiry_and_confirmation_exclusion():
    from jini.computer_use.instant import (
        REPEAT_WINDOW_S,
        _peek_safe_repeat,
        _record_safe_repeat,
        execute_instant_command,
        parse_instant_command,
        reset_instant_repeat,
    )
    from jini.desktop.commands import parse_command
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement
    from jini.safety.modes import ExecutionMode

    reset_instant_repeat()

    # 1) 15s repeat window expires cleanly
    _record_safe_repeat(parse_command("move rel 50 0"), now=100.0)
    assert _peek_safe_repeat(now=100.0 + REPEAT_WINDOW_S - 0.1) is not None
    assert _peek_safe_repeat(now=100.0 + REPEAT_WINDOW_S + 0.1) is None

    # 2) Confirmation-gated actions MUST NOT be cached for zero-confirm "again" replay
    del_el = AxElement(index=1, role="button", name="Delete Draft", automation_id="del", rect=(50, 50, 90, 30), hwnd=101)
    drv = FakeDesktopDriver(elements=[del_el])
    drv.start()
    res = execute_instant_command(
        "click Delete Draft",
        driver=drv,
        mode=ExecutionMode.BACKGROUND,
        confirm_fn=lambda *_a: True,
    )
    assert res is not None and res.ok is True
    assert parse_instant_command("again") is None
    reset_instant_repeat()
