"""Tests for always-on rounded black cursor & ActionFx visualization config/shapes."""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.computer_use.loop import ComputerUseLoop
from jini.core.config import CONFIG
from jini.desktop.driver_base import FakeDesktopDriver, OverlayShape
from jini.desktop.elements import AxElement
from jini.safety.modes import ExecutionMode


def test_visualizer_defaults_and_overlay_kinds():
    assert CONFIG["visualize_actions"] is True
    assert CONFIG["cursor_style"] == "rounded_black"

    drv = FakeDesktopDriver()
    shapes = [
        OverlayShape(kind="cursor", point=(120, 140)),
        OverlayShape(kind="ripple", point=(120, 140), radius=24, color="#22c55e"),
        OverlayShape(kind="drag", point=(100, 100), end_point=(260, 180), color="#00f0ff"),
        OverlayShape(kind="scroll", point=(200, 200), color="#00f0ff"),
        OverlayShape(kind="typing", point=(200, 260), text="Typing: hello", color="#38bdf8"),
        OverlayShape(kind="keycap", point=(200, 320), text="Ctrl + Shift + P", color="#fbbf24"),
    ]
    assert drv.draw_overlay(shapes) is True


def test_loop_preserves_live_action_fx_after_execute():
    class _SpyDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self._elements = [AxElement(index=1, role="button", name="Two", automation_id="num2Button", rect=(100, 100, 80, 40), hwnd=10)]
            self.clears = 0
            self.draws = []

        def draw_overlay(self, shapes):
            self.draws.append(list(shapes))
            return True

        def clear_overlay(self):
            self.clears += 1
            return True

    drv = _SpyDriver()
    res = ComputerUseLoop(
        driver=drv,
        planner_fn=lambda _ctx: {"commands": ["el_press #1"], "done": True},
    ).run("click 2", mode=ExecutionMode.BACKGROUND, try_instant=False)
    assert res.ok
    # Loop must clear ONLY the static cue (draw_overlay([])), NOT wipe active ActionFx animations with clear_overlay()
    assert drv.clears == 0
    assert drv.draws and drv.draws[-1] == []
