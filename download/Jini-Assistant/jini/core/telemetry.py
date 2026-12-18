"""Monotonic 6-clock telemetry and JSONL execution logging for computer-use loops."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Optional

from jini.core.config import CONFIG

CLOCKS = ("observation", "transport", "inference", "dispatch", "app_response", "feedback")


class SessionClock:
    """Monotonic seconds relative to session start with wall-clock conversion."""

    def __init__(self) -> None:
        self.t0_mono = time.monotonic()
        self.t0_wall = time.time()

    def now(self) -> float:
        return time.monotonic() - self.t0_mono

    def from_mono(self, mono_ts: float) -> float:
        return float(mono_ts) - self.t0_mono

    def wall(self, rel_ts: float) -> float:
        return self.t0_wall + float(rel_ts)


def elapsed_ms(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None:
        return None
    return round(max(0.0, (b - a) * 1000.0), 2)


@dataclass
class ActionTiming:
    """Six-clock session marks (seconds) for one planned desktop action."""

    turn: int
    index: int
    command: str
    frame_t: Optional[float] = None
    request_t: Optional[float] = None
    headers_t: Optional[float] = None
    line_start_t: Optional[float] = None
    line_done_t: Optional[float] = None
    dispatched_t: Optional[float] = None
    app_response_t: Optional[float] = None
    feedback_t: Optional[float] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def clocks(self) -> Dict[str, Optional[float]]:
        headers = self.headers_t if self.headers_t is not None else self.request_t
        return {
            "observation": elapsed_ms(self.frame_t, self.request_t),
            "transport": elapsed_ms(self.request_t, self.headers_t),
            "inference": elapsed_ms(headers, self.line_start_t),
            "dispatch": elapsed_ms(self.line_done_t, self.dispatched_t),
            "app_response": elapsed_ms(self.dispatched_t, self.app_response_t),
            "feedback": elapsed_ms(self.app_response_t, self.feedback_t),
            "line": elapsed_ms(self.line_start_t, self.line_done_t),
            "total": elapsed_ms(self.frame_t, self.dispatched_t),
        }

    def format(self) -> str:
        c = self.clocks()

        def _fmt(key: str, short: str) -> str:
            val = c.get(key)
            return f"{short}={'-' if val is None else f'{val:.1f}'}"

        return " ".join(
            [
                _fmt("observation", "obs"),
                _fmt("transport", "net"),
                _fmt("inference", "inf"),
                _fmt("line", "line"),
                _fmt("dispatch", "disp"),
                _fmt("app_response", "app"),
                _fmt("feedback", "fb"),
                _fmt("total", "total"),
            ]
        ) + " ms"

    def to_dict(self) -> Dict[str, Any]:
        out = asdict(self)
        out["clocks"] = self.clocks()
        return out


class JsonlTelemetryLogger:
    """Thread-safe append-only JSONL telemetry sink (defaults to logs/computer_use.jsonl)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = str(path or CONFIG.get("computer_use_log") or "logs/computer_use.jsonl")
        self._lock = threading.Lock()

    def write(self, record: Dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            parent = os.path.dirname(os.path.abspath(self.path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
