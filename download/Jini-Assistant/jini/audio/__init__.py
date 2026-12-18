"""Jini Audio processing package: TTS, audio output, and wake word detection."""

from jini.audio.live_audio import LiveAudioOutput, LiveMicStreamer
from jini.audio.live_session import LiveSession
from jini.audio.stt import (
    BANGLISH_PRIME_PROMPT,
    transcribe,
    transcribe_gemini,
    transcribe_google,
    transcribe_groq,
)
from jini.audio.tts import TTSEngine, VoiceOut, speak_line
from jini.audio.wake import CloudWake, LocalWake, build_wake

__all__ = [
    "TTSEngine",
    "VoiceOut",
    "speak_line",
    "CloudWake",
    "LocalWake",
    "build_wake",
    "LiveAudioOutput",
    "LiveMicStreamer",
    "LiveSession",
    "transcribe",
    "transcribe_groq",
    "transcribe_google",
    "transcribe_gemini",
    "BANGLISH_PRIME_PROMPT",
]
