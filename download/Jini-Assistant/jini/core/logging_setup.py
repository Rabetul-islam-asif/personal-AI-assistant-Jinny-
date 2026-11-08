"""Project Jini logging and millisecond performance instrumentation."""

import logging
import os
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


def log(msg):
    print(f"[jini] {msg}", flush=True)
    try:
        _file_logger.info(msg)
    except Exception:
        pass


class Perf:
    """Millisecond instrumentation per stage, one line per turn."""

    def __init__(self):
        self.t0 = time.perf_counter()
        self.marks = [self.t0]
        self.names = []

    def lap(self, name):
        now = time.perf_counter()
        if name in self.names:                      # repeated stage: accumulate
            i = self.names.index(name)
            self.marks[i + 1] = now
        else:
            self.names.append(name)
            self.marks.append(now)

    def stop(self):
        now = time.perf_counter()
        parts = []
        for i, name in enumerate(self.names):
            parts.append(f"{name}={1000 * (self.marks[i + 1] - self.marks[i]):.0f}ms")
        log(f"perf | {' '.join(parts)} | total={1000 * (now - self.t0):.0f}ms"
            "  (budgets: switch<=100 stt<=1500 tts<=1200 round<=4000)")
