"""Project Jini logging and millisecond performance instrumentation."""

import json
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler

from jini.core.config import BASE_DIR

_LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(_LOG_DIR, exist_ok=True)
_file_logger = logging.getLogger("jini")
_file_logger.setLevel(logging.INFO)
if not _file_logger.handlers:
    _fh = RotatingFileHandler(
        os.path.join(_LOG_DIR, "jini.log"),
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8"
    )
    _fh.setFormatter(logging.Formatter("%(asctime)s [jini] %(message)s"))
    _file_logger.addHandler(_fh)

_PERF_JSONL_PATH = os.path.join(_LOG_DIR, "perf.jsonl")
_LOG_TO_STDERR = os.environ.get("JINNI_LOG_STDERR", "") == "1"


def set_log_to_stderr(enabled: bool = True) -> None:
    """Route console log lines to stderr so stdio JSON-RPC / CLI JSON streams stay clean."""
    global _LOG_TO_STDERR
    _LOG_TO_STDERR = bool(enabled)


def log(msg):
    stream = sys.stderr if _LOG_TO_STDERR else sys.stdout
    print(f"[jini] {msg}", file=stream, flush=True)
    try:
        _file_logger.info(msg)
    except Exception:
        pass


class Perf:
    """Millisecond instrumentation per stage, one line per turn."""

    def __init__(self, session_id=""):
        self.session_id = session_id
        self.t0 = time.perf_counter()
        self._last = self.t0
        self.stages_ms = {}

    def lap(self, name):
        now = time.perf_counter()
        elapsed_ms = max(0.0, 1000.0 * (now - self._last))
        self._last = now
        self.stages_ms[name] = round(self.stages_ms.get(name, 0.0) + elapsed_ms, 1)

    def stop(self, extra=None):
        now = time.perf_counter()
        laps_ms = dict(self.stages_ms)
        parts = [f"{name}={ms:.0f}ms" for name, ms in laps_ms.items()]
        total_ms = round(1000 * (now - self.t0), 1)
        log(f"perf | {' '.join(parts)} | total={total_ms:.0f}ms"
            "  (budgets: switch<=100 stt<=1500 tts<=1200 round<=4000)")

        try:
            record = {
                "timestamp": time.time(),
                "session_id": self.session_id,
                "stages": laps_ms,
                "total_ms": total_ms,
            }
            if extra and isinstance(extra, dict):
                record.update(extra)
            with open(_PERF_JSONL_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return laps_ms
