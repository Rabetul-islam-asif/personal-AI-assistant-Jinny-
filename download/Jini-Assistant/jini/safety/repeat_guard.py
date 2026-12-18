"""RepeatGuard loop-breaker preventing stuck repetitive desktop actions."""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional

from jini.desktop.commands import Command


class RepeatGuard:
    """Blocks identical or near-identical consecutive desktop actions."""

    def __init__(self, limit: int = 4, coord_tolerance: float = 0.008):
        self.limit = max(2, int(limit))
        self.coord_tolerance = float(coord_tolerance) + 1e-9
        self._lock = threading.Lock()
        self._last: Optional[Command] = None
        self._streak: int = 0

    @property
    def streak(self) -> int:
        with self._lock:
            return self._streak

    def reset(self) -> None:
        with self._lock:
            self._last = None
            self._streak = 0

    def _identical(self, a: Command, b: Command) -> bool:
        if a.verb != b.verb:
            return False
        if a.verb in ("click", "double", "right_click", "move"):
            a_t: Dict[str, Any] = a.args.get("target", {})
            b_t: Dict[str, Any] = b.args.get("target", {})
            if "norm" in a_t and "norm" in b_t:
                ax, ay = a_t["norm"]
                bx, by = b_t["norm"]
                return (
                    a.args.get("button") == b.args.get("button")
                    and a.args.get("count") == b.args.get("count")
                    and abs(ax - bx) <= self.coord_tolerance
                    and abs(ay - by) <= self.coord_tolerance
                )
        return a.args == b.args

    def blocks(self, cmd: Command) -> bool:
        """Record `cmd` and return True when consecutive repeat streak reaches `limit`."""
        with self._lock:
            if self._last is not None and self._identical(self._last, cmd):
                self._streak += 1
            else:
                self._streak = 1
            self._last = cmd
            return self._streak >= self.limit
