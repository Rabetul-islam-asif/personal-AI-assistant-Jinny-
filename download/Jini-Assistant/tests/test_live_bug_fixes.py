"""Regression tests for real-world bugs caught during live Calculator & VS Code desktop tests."""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.computer_use.instant import parse_instant_command
from jini.computer_use.loop import ComputerUseLoop, check_typing_focus
from jini.computer_use.numbers import parse_number_command
from jini.computer_use.resolver import match_ax
from jini.desktop.driver_base import FakeDesktopDriver, WindowInfo
from jini.desktop.elements import AxElement, AxElementTable
from jini.desktop.start_apps import InstalledApp, find_installed_app
from jini.safety.modes import ExecutionMode


def test_typing_guard_blocks_cross_window_drift():
    class _DriftDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self._active = WindowInfo(hwnd=10, pid=1, title="jini_calc_repo - Visual Studio Code", process_name="Code.exe")

        def active_window(self):
            return self._active

    drv = _DriftDriver()
    calls = [0]

    def _planner(_ctx):
        calls[0] += 1
        # Simulate another app stealing focus before the model's `type` executes
        drv._active = WindowInfo(hwnd=99, pid=2, title="Random Popup", process_name="Other.exe")
        return {"commands": [{"verb": "type", "args": {"text": "git init"}}], "done": True}

    res = ComputerUseLoop(driver=drv, planner_fn=_planner).run(
        "type git init", mode=ExecutionMode.DRIVE, try_instant=False
    )
    assert res.ok is False
    assert res.aborted_reason == "focus_changed"
    assert not any(cmd.verb == "type" for cmd, _ in drv.executed)


def test_typing_guard_blocks_same_window_pane_drift_and_password_focus():
    class _PaneDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self._active = WindowInfo(hwnd=10, pid=1, title="jini_calc_repo - Visual Studio Code", process_name="Code.exe")
            self._elements = [
                AxElement(index=1, role="field", name="Integrated Terminal", automation_id="term1", rect=(0, 600, 800, 200), hwnd=10, has_focus=True),
                AxElement(index=2, role="textarea", name="Claude Code Chat", automation_id="chat1", rect=(900, 100, 300, 400), hwnd=10, has_focus=False),
            ]

        def execute(self, command, **kwargs):
            res = super().execute(command, **kwargs)
            # Simulate sidebar extension stealing keyboard focus inside the SAME HWND after clicking terminal
            if command.verb == "el_focus":
                self._elements = [
                    AxElement(index=1, role="field", name="Integrated Terminal", automation_id="term1", rect=(0, 600, 800, 200), hwnd=10, has_focus=False),
                    AxElement(index=2, role="textarea", name="Claude Code Chat", automation_id="chat1", rect=(900, 100, 300, 400), hwnd=10, has_focus=True),
                ]
            return res

    drv = _PaneDriver()
    res = ComputerUseLoop(
        driver=drv,
        planner_fn=lambda _ctx: {
            "commands": [
                {"verb": "el_focus", "args": {"index": 1}},
                {"verb": "type", "args": {"text": "calculator.py"}},
            ],
            "done": True,
        },
    ).run("type in terminal", mode=ExecutionMode.DRIVE, try_instant=False)
    assert res.ok is False
    assert res.aborted_reason == "focus_changed"
    assert not any(cmd.verb == "type" for cmd, _ in drv.executed)

    # Password field focused -> refused before typing
    pw_tbl = AxElementTable([
        AxElement(index=5, role="field", name="", automation_id="", rect=(10, 10, 200, 30), hwnd=10, is_password=True, has_focus=True),
    ])
    err = check_typing_focus(drv, expected_hwnd=10, ax_table=pw_tbl)
    assert err is not None and err[0] == "password_protected"


def test_instant_single_digit_and_math_button_targets_preserve_badges():
    # Single-digit clicks & math button presses resolve cleanly
    c2 = parse_instant_command("click 2")
    assert c2 is not None and c2.verb == "click" and c2.args["target"] == {"query": "2"}
    cp = parse_instant_command("press plus")
    assert cp is not None and cp.verb == "click" and cp.args["target"] == {"query": "plus"}
    ce = parse_instant_command("press equals")
    assert ce is not None and ce.verb == "click" and ce.args["target"] == {"query": "equals"}

    # Coordinate pairs and floats must NOT be treated as named button clicks
    assert parse_instant_command("click 0.5 0.5") is None
    assert parse_instant_command("click 100 200") is None
    assert parse_instant_command("click 1.5") is None

    # Numbered-badge parser keeps its contract; try_instant_desktop_text tries real UIA buttons first when inactive
    assert parse_number_command("click 2", active=True) == 2
    assert parse_number_command("click 2", active=False) == 2

    # Calculator UIA names ("Two", "Plus", "Three", "Equals") match single-digit queries
    calc_tbl = AxElementTable([
        AxElement(index=1, role="button", name="Two", automation_id="num2Button", rect=(365, 796, 354, 101), hwnd=10),
        AxElement(index=2, role="button", name="Three", automation_id="num3Button", rect=(721, 796, 355, 101), hwnd=10),
        AxElement(index=3, role="button", name="Plus", automation_id="plusButton", rect=(1079, 797, 355, 100), hwnd=10),
        AxElement(index=4, role="button", name="Equals", automation_id="equalButton", rect=(1079, 901, 355, 102), hwnd=10),
    ])
    assert match_ax("2", calc_tbl)[0].automation_id == "num2Button"
    assert match_ax("3", calc_tbl)[0].automation_id == "num3Button"
    assert match_ax("plus", calc_tbl)[0].automation_id == "plusButton"
    assert match_ax("equals", calc_tbl)[0].automation_id == "equalButton"

    # End-to-end 0-LLM click 2 hits num2Button when badges are inactive
    import jini_assistant as ja

    drv = FakeDesktopDriver()
    drv._elements = list(calc_tbl)
    old_get = ja.get_desktop_driver
    ja.get_desktop_driver = lambda: drv
    ja.get_numbered_badges().clear()
    ja.get_kill_switch().reset()
    ja.get_mode_manager().set_mode(ExecutionMode.BACKGROUND)
    try:
        out = ja.try_instant_desktop_text("click 2")
        assert out is not None
        assert drv.executed[-1][0].verb == "el_press"
        assert drv.executed[-1][0].args["index"] == 1
    finally:
        ja.get_desktop_driver = old_get


def test_start_apps_vscode_and_calc_aliases():
    apps = [
        InstalledApp(name="Visual Studio Code", app_id="Microsoft.VisualStudioCode"),
        InstalledApp(name="Calculator", app_id="Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"),
    ]
    assert find_installed_app("vs code", apps=apps).app_id == "Microsoft.VisualStudioCode"
    assert find_installed_app("vs-code", apps=apps).app_id == "Microsoft.VisualStudioCode"
    assert find_installed_app("calc", apps=apps).app_id == "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"
    assert find_installed_app("ক্যালকুলেটর", apps=apps).app_id == "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"
