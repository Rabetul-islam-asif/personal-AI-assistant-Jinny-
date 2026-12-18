"""Phase 2 tests: single-RPC in-driver easing, hover_settle/ease_ms validation, and Background PostMessageW mouse parity."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_command_preserves_and_validates_motion_timing_args():
    from jini.desktop.commands import CommandParseError, parse_command

    c = parse_command({"verb": "click", "args": {"target": {"norm": (0.4, 0.5)}, "ease_ms": 140, "hover_settle_ms": 15}})
    assert c.args["ease_ms"] == 140
    assert c.args["hover_settle_ms"] == 15

    clamped = parse_command({"verb": "move", "args": {"target": {"rel": (80, 0)}, "ease_ms": 5000, "hover_settle_ms": -5}})
    assert clamped.args["ease_ms"] == 1000
    assert clamped.args["hover_settle_ms"] == 0

    with pytest.raises(CommandParseError):
        parse_command({"verb": "move", "args": {"target": {"norm": (0.5, 0.5)}, "ease_ms": True}})


def test_computer_use_loop_collapses_easing_to_single_rpc_on_rust_backend(tmp_path):
    from jini.computer_use.loop import ComputerUseLoop
    from jini.core.telemetry import JsonlTelemetryLogger
    from jini.desktop.driver_base import DriverCapabilities, FakeDesktopDriver
    from jini.safety.modes import ExecutionMode, ModeManager

    class RustCapableFake(FakeDesktopDriver):
        def capabilities(self) -> DriverCapabilities:
            return DriverCapabilities(
                backend="rust",
                capture_api="wgc-d3d11",
                wda_excluded=True,
                uia_available=True,
                hooks_available=True,
                private_mode=True,
                background_mode=True,
            )

    rust_like = RustCapableFake()
    loop = ComputerUseLoop(
        driver=rust_like,
        planner_fn=lambda ctx: ["move 0.85 0.25", 'done "ok"'] if ctx["step"] == 1 else ['done "ok"'],
        mode_manager=ModeManager(ExecutionMode.DRIVE, drive_consent=True),
        telemetry=JsonlTelemetryLogger(str(tmp_path / "rust_single_rpc.jsonl")),
        eased_motion=True,
    )
    res = loop.run("move cursor once", try_instant=False)
    assert res.ok is True
    moves = [c for c, _m in rust_like.executed if c.verb == "move"]
    # Collapses Python 18-step WS sweep down to 1 single RPC with ease_ms attached
    assert len(moves) == 1
    assert moves[0].args["target"] == {"norm": (0.85, 0.25)}
    assert moves[0].args["ease_ms"] == 140


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native driver + fixture required")
def test_rust_driver_background_mouse_move_click_double_right_and_scroll_parity():
    from jini.desktop.elements import AxElement
    from jini.desktop.rust_client import RustDesktopDriver, find_fixture_binary, find_rust_driver_binary
    from jini.safety.modes import ExecutionMode

    driver_bin = find_rust_driver_binary()
    fixture_bin = find_fixture_binary()
    if not driver_bin or not fixture_bin:
        pytest.skip("jinni-driver.exe and jinni-fixture.exe required")

    fix = subprocess.Popen([fixture_bin], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, shell=False)
    drv = RustDesktopDriver(binary_path=driver_bin, auto_fallback=False, target_app="Jinni Fixture")
    try:
        assert fix.stdout is not None
        ready_line = fix.stdout.readline().strip()
        assert ready_line.startswith("ready pid="), f"Unexpected fixture output: {ready_line!r}"
        time.sleep(0.25)

        assert drv.start() is True
        cursor_before = drv.cursor_pos()

        # Find visible fixture window & point inside it (excluding titlebar so WindowFromPoint hits fixture)
        wins = drv.list_windows()
        target_win = next((w for w in wins if "jinni fixture" in w.title.lower()), None)
        assert target_win is not None
        bx, by, br, bb = target_win.bounds
        cx_px = (bx + br) // 2
        cy_px = (by + bb) // 2
        displays = drv.displays()
        vx, vy, vw, vh = displays[0].bounds
        for d in displays[1:]:
            dx, dy, dw, dh = d.bounds
            x0, y0 = min(vx, dx), min(vy, dy)
            x1, y1 = max(vx + vw, dx + dw), max(vy + vh, dy + dh)
            vx, vy, vw, vh = x0, y0, max(1, x1 - x0), max(1, y1 - y0)
        nx = min(1.0, max(0.0, (cx_px - vx) / max(1.0, float(vw - 1))))
        ny = min(1.0, max(0.0, (cy_px - vy) / max(1.0, float(vh - 1))))

        # Background move, right_click, double, scroll must succeed via HWND PostMessageW without moving cursor
        for verb, extra in (
            ("move", {}),
            ("right_click", {"button": "right", "count": 1}),
            ("double", {"button": "left", "count": 2}),
            ("scroll", {"dx": 0, "dy": -3}),
        ):
            r = drv.execute(
                {"verb": verb, "args": {"target": {"norm": (nx, ny)}, **extra}},
                mode=ExecutionMode.BACKGROUND,
            )
            assert r.ok is True, f"{verb} failed in Background mode: {r}"
            assert r.via.startswith("bg-"), f"Expected bg-* via for {verb}, got {r.via!r}"

        # Hardware pointer position was NOT warped by any Background action
        cursor_after = drv.cursor_pos()
        assert abs(cursor_after[0] - cursor_before[0]) < 0.02
        assert abs(cursor_after[1] - cursor_before[1]) < 0.02

        # Off-target corner (0.0, 0.0) should fail closed with off_target_window if fixture is not covering (0,0)
        if bx > 5 or by > 5:
            off_res = drv.execute(
                {"verb": "right_click", "args": {"target": {"norm": (0.0, 0.0)}}},
                mode=ExecutionMode.BACKGROUND,
            )
            assert off_res.ok is False and off_res.error_code == "off_target_window"
    finally:
        drv.stop()
        fix.terminate()
        try:
            fix.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            fix.kill()
