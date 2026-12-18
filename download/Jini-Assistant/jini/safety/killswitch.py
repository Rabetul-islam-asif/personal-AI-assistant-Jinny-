"""Hardware emergency kill switch (double-Esc), physical user takeover, and hook fail-safe."""

from __future__ import annotations

import math
import threading
import time
from typing import Callable, List, Optional, Tuple

from jini.safety.modes import ExecutionMode


class KillSwitch:
    """Thread-safe abort & physical takeover controller.

    - Pressing Esc twice within `window_s` triggers a full abort in ANY mode.
    - Physical mouse/keyboard input (or mouse motion past `deadband_px`) during
      `DRIVE` or `DRY_RUN` triggers takeover, except while the user is moving to
      answer a local confirmation prompt (`reviewing=True`) or clicking Jinni HUD.
    - `on_hooks_lost()` fails closed by triggering a full abort and releasing held inputs.
    """

    def __init__(
        self,
        window_s: float = 1.0,
        takeover_grace_s: float = 0.15,
        deadband_px: float = 24.0,
    ):
        self.window_s = float(window_s)
        self.takeover_grace_s = float(takeover_grace_s)
        self.deadband_px = float(deadband_px)
        self._lock = threading.Lock()
        self._last_esc: Optional[float] = None
        self._confirm_grace_until: float = float("-inf")
        self._reviewing: bool = False
        self._motion_anchor: Optional[Tuple[int, int]] = None
        self._stop_event = threading.Event()
        self._takeover_event = threading.Event()
        self._reason: Optional[str] = None
        self._release_callbacks: List[Callable[[], None]] = []

    def set_reviewing(self, reviewing: bool) -> None:
        """Allow user pointer movement toward the HUD Confirm pill without false takeover."""
        with self._lock:
            self._reviewing = bool(reviewing)
            if self._reviewing:
                self._motion_anchor = None

    def register_release_callback(self, fn: Callable[[], None]) -> None:
        with self._lock:
            if fn not in self._release_callbacks:
                self._release_callbacks.append(fn)

    def _run_releases(self) -> None:
        with self._lock:
            callbacks = list(self._release_callbacks)
        for fn in callbacks:
            try:
                fn()
            except Exception:
                pass

    def mark_confirm_answered(self, ts: Optional[float] = None) -> None:
        now = time.monotonic() if ts is None else float(ts)
        with self._lock:
            self._reviewing = False
            self._motion_anchor = None
            self._confirm_grace_until = max(self._confirm_grace_until, now + self.takeover_grace_s)

    def on_escape(self, ts: Optional[float] = None) -> bool:
        """Record an Esc key-down timestamp; returns True when double-Esc triggers abort."""
        now = time.monotonic() if ts is None else float(ts)
        triggered = False
        with self._lock:
            if self._last_esc is not None and 0.0 <= (now - self._last_esc) <= self.window_s:
                self._last_esc = None
                triggered = True
            else:
                self._last_esc = now
        if triggered:
            self.trigger("Esc pressed twice")
        return triggered

    def on_user_input(
        self,
        kind: str,
        mode: ExecutionMode | str,
        ts: Optional[float] = None,
        *,
        x: Optional[int] = None,
        y: Optional[int] = None,
        on_overlay: bool = False,
    ) -> bool:
        """Record non-synthetic user input; returns True if it causes immediate takeover."""
        if on_overlay:
            return False
        now = time.monotonic() if ts is None else float(ts)
        active_mode = ExecutionMode(mode) if not isinstance(mode, ExecutionMode) else mode
        if active_mode not in (ExecutionMode.DRIVE, ExecutionMode.DRY_RUN):
            return False
        should_takeover = False
        with self._lock:
            if now <= self._confirm_grace_until:
                return False
            if kind == "mouse_move":
                if self._reviewing or x is None or y is None:
                    return False
                if self._motion_anchor is None:
                    self._motion_anchor = (int(x), int(y))
                    return False
                dist = math.hypot(int(x) - self._motion_anchor[0], int(y) - self._motion_anchor[1])
                if dist <= self.deadband_px:
                    return False
            self._takeover_event.set()
            if self._reason is None:
                self._reason = f"user takeover ({kind})"
            should_takeover = True
        if should_takeover:
            self._run_releases()
        return should_takeover

    def on_hooks_lost(self) -> None:
        """Fail closed immediately when low-level OS input hooks terminate unexpectedly."""
        self.trigger("input hooks lost (fail-safe stop)")

    def trigger(self, reason: str = "emergency stop") -> None:
        with self._lock:
            if self._reason is None:
                self._reason = str(reason)
            self._stop_event.set()
        self._run_releases()

    def reset(self) -> None:
        with self._lock:
            self._last_esc = None
            self._reason = None
            self._reviewing = False
            self._motion_anchor = None
            self._stop_event.clear()
            self._takeover_event.clear()

    @property
    def stopped(self) -> bool:
        return self._stop_event.is_set()

    @property
    def taken_over(self) -> bool:
        return self._takeover_event.is_set()

    @property
    def aborted(self) -> bool:
        return self._stop_event.is_set() or self._takeover_event.is_set()

    @property
    def reason(self) -> Optional[str]:
        with self._lock:
            return self._reason
