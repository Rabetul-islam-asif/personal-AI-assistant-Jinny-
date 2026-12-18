"""Minimum-jerk pointer trajectory interpolation for Drive mode."""

from __future__ import annotations

import math
import time
from typing import List, Optional, Tuple

from jini.desktop.driver_base import DesktopDriver
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode


def minimum_jerk_progress(t: float) -> float:
    """Standard 5th-order minimum-jerk polynomial s(t) = 10t^3 - 15t^4 + 6t^5 on [0, 1]."""
    u = min(1.0, max(0.0, float(t)))
    u3 = u * u * u
    return u3 * (10.0 + u * (-15.0 + 6.0 * u))


def minimum_jerk_points(
    start: Tuple[float, float],
    end: Tuple[float, float],
    *,
    steps: Optional[int] = None,
    min_steps: int = 4,
    max_steps: int = 18,
) -> List[Tuple[float, float]]:
    """Generate smooth intermediate normalized [0..1] pointer samples from start to end."""
    x0, y0 = float(start[0]), float(start[1])
    x1, y1 = float(end[0]), float(end[1])
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist <= 1e-4:
        return [(x1, y1)]
    if steps is None:
        count = max(min_steps, min(max_steps, int(round(dist * 24.0))))
    else:
        count = max(1, int(steps))
    points: List[Tuple[float, float]] = []
    for idx in range(1, count + 1):
        s = minimum_jerk_progress(idx / float(count))
        nx = min(1.0, max(0.0, x0 + (x1 - x0) * s))
        ny = min(1.0, max(0.0, y0 + (y1 - y0) * s))
        points.append((nx, ny))
    return points


def drive_eased_move(
    driver: DesktopDriver,
    start_norm: Tuple[float, float],
    end_norm: Tuple[float, float],
    *,
    kill_switch: Optional[KillSwitch] = None,
    duration_s: float = 0.14,
    sleep_fn=time.sleep,
) -> bool:
    """Issue smooth intermediate `move` samples in Drive mode, stopping early on KillSwitch."""
    pts = minimum_jerk_points(start_norm, end_norm)
    if len(pts) <= 1:
        return not (kill_switch and kill_switch.aborted)
    step_delay = max(0.0, float(duration_s)) / max(1, len(pts))
    for nx, ny in pts[:-1]:
        if kill_switch is not None and kill_switch.aborted:
            driver.release_all()
            return False
        res = driver.execute(
            {"verb": "move", "args": {"target": {"norm": (nx, ny)}}},
            mode=ExecutionMode.DRIVE,
        )
        if not res.ok:
            return False
        if step_delay > 0:
            sleep_fn(step_delay)
    return not (kill_switch and kill_switch.aborted)
