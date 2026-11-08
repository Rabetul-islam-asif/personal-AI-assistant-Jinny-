"""Jini Core configuration and logging package."""

from jini.core.config import (
    ASSETS,
    BASE_DIR,
    CONFIG,
    EXIT_PHRASES,
    L,
    PREWARM,
    TTS_CACHE,
    YES_WORDS,
)
from jini.core.logging_setup import Perf, log

__all__ = [
    "ASSETS",
    "BASE_DIR",
    "CONFIG",
    "EXIT_PHRASES",
    "L",
    "PREWARM",
    "TTS_CACHE",
    "YES_WORDS",
    "Perf",
    "log",
]
