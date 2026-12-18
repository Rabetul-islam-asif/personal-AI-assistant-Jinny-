"""Tests for hardware KillSwitch (double-Esc, takeover, hook fail-safe) and RepeatGuard."""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_killswitch_double_escape_and_release_callbacks():
    from jini.safety.killswitch import KillSwitch

    released = []
    ks = KillSwitch(window_s=1.0)
    ks.register_release_callback(lambda: released.append("released"))

    # Single Esc or spaced-out Esc does not abort
    assert ks.on_escape(10.0) is False
    assert ks.stopped is False
    assert ks.on_escape(11.5) is False
    assert ks.stopped is False

    # Second Esc within 1.0s triggers abort and calls release_all
    assert ks.on_escape(12.2) is True
    assert ks.stopped is True
    assert ks.aborted is True
    assert released == ["released"]

    ks.reset()
    assert ks.aborted is False


def test_killswitch_takeover_modes_and_confirm_grace_window():
    from jini.safety.killswitch import KillSwitch
    from jini.safety.modes import ExecutionMode

    released = []
    ks = KillSwitch(takeover_grace_s=0.15)
    ks.register_release_callback(lambda: released.append("released"))

    # Background & Guide ignore normal user mouse/key work
    assert ks.on_user_input("mouse_click", ExecutionMode.BACKGROUND, ts=1.0) is False
    assert ks.on_user_input("key_down", ExecutionMode.GUIDE, ts=1.1) is False
    assert ks.taken_over is False

    # Within confirm grace window in Drive mode, Enter key closing prompt doesn't abort
    ks.mark_confirm_answered(ts=2.0)
    assert ks.on_user_input("key_down", ExecutionMode.DRIVE, ts=2.08) is False

    # After grace window in Drive mode, user input causes immediate takeover + release
    assert ks.on_user_input("mouse_click", ExecutionMode.DRIVE, ts=2.5) is True
    assert ks.taken_over is True
    assert ks.aborted is True
    assert released == ["released"]

    # Mouse motion deadband + reviewing mode + on_overlay exclusion
    ks.reset()
    released.clear()
    assert ks.on_user_input("mouse_move", ExecutionMode.DRIVE, ts=3.0, x=100, y=100) is False
    assert ks.on_user_input("mouse_move", ExecutionMode.DRIVE, ts=3.1, x=110, y=110) is False  # ~14.1px <= 24px
    ks.set_reviewing(True)
    assert ks.on_user_input("mouse_move", ExecutionMode.DRIVE, ts=3.2, x=400, y=400) is False  # user reaching Confirm pill
    ks.set_reviewing(False)
    assert ks.on_user_input("mouse_click", ExecutionMode.DRIVE, ts=3.3, on_overlay=True) is False
    assert ks.on_user_input("mouse_move", ExecutionMode.DRIVE, ts=3.4, x=100, y=100) is False  # new anchor
    assert ks.on_user_input("mouse_move", ExecutionMode.DRIVE, ts=3.5, x=200, y=200) is True  # > 24px
    assert ks.taken_over is True
    assert released == ["released"]


def test_killswitch_hooks_lost_fails_closed():
    from jini.safety.killswitch import KillSwitch

    released = []
    ks = KillSwitch()
    ks.register_release_callback(lambda: released.append(1))
    ks.on_hooks_lost()
    assert ks.stopped is True
    assert "hooks lost" in (ks.reason or "").lower()
    assert released == [1]


def test_repeat_guard_blocks_fourth_identical_or_near_identical_click():
    from jini.desktop.commands import parse_command
    from jini.safety.repeat_guard import RepeatGuard

    rg = RepeatGuard(limit=4, coord_tolerance=0.008)
    for step in range(5):
        off = step * 0.003
        cmd = parse_command({"verb": "click", "args": {"target": {"norm": (0.25 + off, 0.5 - off)}, "button": "left", "count": 1}})
        blocked = rg.blocks(cmd)
        assert blocked is (step >= 3)

    # Moving outside tolerance or changing button resets streak
    rg2 = RepeatGuard(limit=4, coord_tolerance=0.008)
    orig = parse_command("click 0.25 0.5")
    for _ in range(3):
        assert rg2.blocks(orig) is False
    assert rg2.blocks(parse_command("click 0.25 0.5 right")) is False
    assert rg2.blocks(orig) is False
