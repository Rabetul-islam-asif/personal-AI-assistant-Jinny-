"""Project Jini — AI Desktop Companion."""

__version__ = "2.2.0"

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
from jini.audio.tts import TTSEngine, VoiceOut, speak_line
from jini.audio.wake import CloudWake, LocalWake, build_wake
from jini.brain.client import brain_available, disable_afc, genai_client
from jini.brain.engine import CONFIRMED_ACTIONS, SYSTEM_PROMPT, Brain
from jini.ui.bridge import JiniBridge, Overlay
from jini.ui.window import (
    _cursor_working_area,
    configure_native_window,
    make_window,
    screen_size,
    start_hotkey,
    start_tray,
    window_geometry,
)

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
    "TTSEngine",
    "VoiceOut",
    "speak_line",
    "CloudWake",
    "LocalWake",
    "build_wake",
    "brain_available",
    "disable_afc",
    "genai_client",
    "CONFIRMED_ACTIONS",
    "SYSTEM_PROMPT",
    "Brain",
    "JiniBridge",
    "Overlay",
    "_cursor_working_area",
    "configure_native_window",
    "make_window",
    "screen_size",
    "start_hotkey",
    "start_tray",
    "window_geometry",
]
