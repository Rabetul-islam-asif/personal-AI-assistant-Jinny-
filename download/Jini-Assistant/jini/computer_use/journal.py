"""Rolling in-memory session action journal so planners know what Jini already opened/did."""

from __future__ import annotations

import threading
import time
from typing import Callable, List, Tuple


class Journal:
    """Thread-safe rolling memory of recent actions (default: 12 items, 30 min TTL)."""

    def __init__(
        self,
        *,
        max_entries: int = 12,
        keep_s: float = 30.0 * 60.0,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_entries = max(1, int(max_entries))
        self._keep_s = max(1.0, float(keep_s))
        self._clock_fn = clock_fn
        self._lock = threading.Lock()
        self._entries: List[Tuple[str, float]] = []

    def add(self, text: str) -> None:
        what = " ".join(str(text or "").split()).strip()[:160]
        if not what:
            return
        now = float(self._clock_fn())
        with self._lock:
            self._entries = [(w, t) for w, t in self._entries if w != what]
            self._entries.append((what, now))
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries :]

    def recent(self) -> List[Tuple[str, float]]:
        now = float(self._clock_fn())
        with self._lock:
            self._entries = [(w, t) for w, t in self._entries if (now - t) < self._keep_s]
            return list(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def describe(self) -> str:
        """Compact prompt block for planners, newest last, or '' if empty."""
        entries = self.recent()
        if not entries:
            return ""
        now = float(self._clock_fn())
        lines: List[str] = []
        for what, ts in entries:
            secs = max(0, int(round(now - ts)))
            ago = f"{secs} s ago" if secs < 60 else f"{int(round(secs / 60.0))} min ago"
            lines.append(f"- {what} ({ago})")
        return "Done by Jini earlier:\n" + "\n".join(lines)
