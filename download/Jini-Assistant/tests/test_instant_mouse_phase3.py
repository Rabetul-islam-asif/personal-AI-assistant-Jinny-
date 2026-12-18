"""Phase 3 tests: zero-VLM UIA direct-hit named clicks, ambiguity fallback, lightweight verify, and live Rust UIA click."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_match_ax_unambiguous_rejects_ties_and_bare_role_names():
    from jini.computer_use.resolver import match_ax_unambiguous
    from jini.desktop.elements import AxElement, AxElementTable

    tbl = AxElementTable(
        [
            AxElement(index=1, role="button", name="Submit Report", automation_id="sub_rep", rect=(10, 10, 120, 30), hwnd=1),
            AxElement(index=2, role="button", name="Submit Appeal", automation_id="sub_app", rect=(10, 50, 120, 30), hwnd=1),
            AxElement(index=3, role="button", name="Settings", automation_id="settings_btn", rect=(10, 90, 120, 30), hwnd=1),
            AxElement(index=4, role="field", name="Password", automation_id="pwd", rect=(10, 130, 120, 30), is_password=True, hwnd=1),
        ]
    )

    # Clear unique match passes cleanly
    hit = match_ax_unambiguous("Settings", tbl)
    assert hit is not None and hit[0].index == 3

    # Ambiguous "Submit" ties on both index 1 and index 2 -> must NOT guess
    assert match_ax_unambiguous("Submit", tbl) is None

    # Disambiguated ordinal or second keyword resolves cleanly
    hit_rep = match_ax_unambiguous("Submit Report", tbl)
    assert hit_rep is not None and hit_rep[0].index == 1
    hit_ord = match_ax_unambiguous("second Submit", tbl)
    assert hit_ord is not None and hit_ord[0].index == 2

    # Bare role without content words or password fields must never match
    assert match_ax_unambiguous("button", tbl) is None
    assert match_ax_unambiguous("Password", tbl) is None


def test_instant_named_click_zero_screenshot_and_zero_vlm_plus_safety(tmp_path):
    from jini.computer_use.instant import parse_instant_command, reset_instant_repeat
    from jini.computer_use.loop import ComputerUseLoop
    from jini.core.telemetry import JsonlTelemetryLogger
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement
    from jini.safety.modes import ExecutionMode, ModeManager

    reset_instant_repeat()

    class CountingDriver(FakeDesktopDriver):
        def __init__(self, elements):
            super().__init__(elements=elements)
            self.capture_calls = 0

        def capture_snapshot(self, **kwargs):
            self.capture_calls += 1
            return super().capture_snapshot(**kwargs)

    # English & Bengali named click parsing (normalized lowercase query)
    c_en = parse_instant_command("click Go")
    assert c_en is not None and c_en.verb == "click" and c_en.args["target"] == {"query": "go"}
    c_bn = parse_instant_command("সেটিংস ডাবল ক্লিক করো")
    assert c_bn is not None and c_bn.verb == "double" and c_bn.args["target"] == {"query": "সেটিংস"}

    els = [
        AxElement(index=1, role="button", name="Go", automation_id="go_btn", rect=(400, 200, 80, 32), hwnd=1001),
        AxElement(index=2, role="button", name="Delete Account", automation_id="del_btn", rect=(500, 200, 120, 32), hwnd=1001),
        AxElement(index=3, role="button", name="Save Local", automation_id="save1", rect=(100, 300, 90, 30), hwnd=1001),
        AxElement(index=4, role="button", name="Save Cloud", automation_id="save2", rect=(210, 300, 90, 30), hwnd=1001),
    ]

    drv = CountingDriver(els)
    planner_calls = []

    def _planner(ctx):
        planner_calls.append(ctx["goal"])
        return ['el_press #3', 'done "fallback worked"']

    loop = ComputerUseLoop(
        driver=drv,
        planner_fn=_planner,
        mode_manager=ModeManager(ExecutionMode.BACKGROUND),
        telemetry=JsonlTelemetryLogger(str(tmp_path / "phase3.jsonl")),
    )

    # 1) Unique UIA match "click Go" runs with 0 screenshots & 0 planner/VLM calls
    res_go = loop.run("click Go")
    assert res_go.ok is True
    assert drv.capture_calls == 0
    assert planner_calls == []
    assert any(c.verb == "el_press" and c.args.get("index") == 1 for c, _ in drv.executed)

    # 2) Risky UIA match ("click Delete Account") MUST trigger SafetyGate CONFIRM and fail closed if declined
    loop_decline = ComputerUseLoop(
        driver=CountingDriver(els),
        planner_fn=_planner,
        confirm_fn=lambda _p: False,
        telemetry=JsonlTelemetryLogger(str(tmp_path / "del.jsonl")),
    )
    res_del = loop_decline.run("click Delete Account")
    assert res_del.ok is False and res_del.aborted_reason == "confirmation_denied"
    assert planner_calls == []

    # 3) Ambiguous UIA target ("click Save") cleanly falls through to planner/VLM instead of guessing
    res_ambig = loop.run("click Save")
    assert res_ambig.ok is True
    assert len(planner_calls) == 1
    assert drv.capture_calls >= 1


def test_computer_use_loop_lightweight_verify_skips_extra_snapshot(tmp_path):
    from jini.computer_use.loop import ComputerUseLoop
    from jini.core.telemetry import JsonlTelemetryLogger
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.safety.modes import ExecutionMode, ModeManager

    class CountingDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self.capture_calls = 0
            self.ax_calls = 0

        def capture_snapshot(self, **kwargs):
            self.capture_calls += 1
            return super().capture_snapshot(**kwargs)

        def read_ax_tree(self, **kwargs):
            self.ax_calls += 1
            return super().read_ax_tree(**kwargs)

    drv = CountingDriver()
    loop = ComputerUseLoop(
        driver=drv,
        planner_fn=lambda _ctx: {"commands": ["scroll #2 -3"], "done": True, "summary": "scrolled"},
        mode_manager=ModeManager(ExecutionMode.DRIVE, drive_consent=True),
        telemetry=JsonlTelemetryLogger(str(tmp_path / "lightweight.jsonl")),
    )
    res = loop.run("do custom scroll", try_instant=False)
    assert res.ok is True
    # Only the pre-plan observation capture + AX read ran (skipped heavy post-verify!)
    assert drv.capture_calls == 1
    assert drv.ax_calls == 1
    assert res.records[0].verify is not None and res.records[0].verify.method == "driver-ack"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native driver + fixture required")
def test_rust_driver_instant_named_click_submit_zero_screenshot():
    from jini.computer_use.instant import execute_instant_command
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
        assert ready_line.startswith("ready pid="), f"Unexpected fixture line: {ready_line!r}"
        time.sleep(0.25)

        drv.start()
        # Tier 4 SafetyGate must catch 'submit' keyword even on 0-screenshot fast UIA path
        blocked = execute_instant_command(
            "click Submit",
            driver=drv,
            mode=ExecutionMode.BACKGROUND,
            target_app="Jinni Fixture",
        )
        assert blocked is not None and blocked.ok is False and blocked.error_code == "requires_confirm"

        # With explicit user confirmation approval, UIA direct-hit presses via ax-invoke without screenshot
        confirmed_reasons = []
        res = execute_instant_command(
            "click Submit",
            driver=drv,
            mode=ExecutionMode.BACKGROUND,
            target_app="Jinni Fixture",
            confirm_fn=lambda _c, reason, _tier: (confirmed_reasons.append(reason), True)[1],
        )
        assert len(confirmed_reasons) == 1 and "submit" in confirmed_reasons[0].lower()
        assert res is not None and res.ok is True
        assert res.via == "ax-invoke"
        pressed = fix.stdout.readline().strip()
        assert pressed.startswith("pressed ")
    finally:
        drv.stop()
        fix.terminate()
        try:
            fix.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            fix.kill()
