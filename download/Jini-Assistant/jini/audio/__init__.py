"""Jini Audio processing package: TTS, audio output, and wake word detection."""

from jini.audio.tts import TTSEngine, VoiceOut, speak_line
from jini.audio.wake import CloudWake, LocalWake, build_wake

__all__ = [
    "TTSEngine",
    "VoiceOut",
    "speak_line",
    "CloudWake",
    "LocalWake",
    "build_wake",
]
