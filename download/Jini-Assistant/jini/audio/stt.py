"""
Project Jini - Multi-Tiered Speech-to-Text (STT) Engine.
Coordinates sub-200ms Groq Whisper transcription with Banglish vocabulary priming,
falling back to Google Web Speech API and Gemini Multimodal Audio.
"""
from __future__ import annotations

import io
import os
from typing import Any, Optional, Tuple

from jini.brain.client import brain_available, genai_client
from jini.core.config import CONFIG
from jini.core.logging_setup import log

try:
    from google.genai import types as gtypes
except Exception:
    gtypes = None

try:
    from groq import Groq
except Exception:
    Groq = None

# Vocabulary priming prompt to anchor Whisper against Banglish hallucinations
BANGLISH_PRIME_PROMPT = (
    "আকা, Stamford University Bangladesh, CSE Batch 83B, Chrome, YouTube, "
    "VS Code, Google Classroom, ল্যাব রিপোর্ট, রুটিন, অ্যাসাইনমেন্ট, "
    "ভলিউম, shutdown, restart, sleep, ekta gaan bajao, class ache kina, "
    "kemon acho, weather kemon, today update, lab report"
)

_cached_groq_client = None
_cached_groq_key = None


def get_groq_client() -> Optional[Any]:
    global _cached_groq_client, _cached_groq_key
    if Groq is None:
        return None
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        return None
    if _cached_groq_client is not None and _cached_groq_key == api_key:
        return _cached_groq_client
    try:
        _cached_groq_client = Groq(api_key=api_key)
        _cached_groq_key = api_key
        return _cached_groq_client
    except Exception as e:
        log(f"groq client initialization failed: {e}")
        return None


def transcribe_groq(audio_data, prompt: str = BANGLISH_PRIME_PROMPT) -> Optional[str]:
    """Transcribes AudioData using Groq Whisper-large-v3-turbo with vocabulary priming."""
    client = get_groq_client()
    if client is None:
        return None

    try:
        wav_bytes = audio_data.get_wav_data()
        bio = io.BytesIO(wav_bytes)
        bio.name = "audio.wav"

        model_name = CONFIG.get("groq_stt_model", "whisper-large-v3-turbo")
        transcription = client.audio.transcriptions.create(
            file=bio,
            model=model_name,
            prompt=prompt,
            temperature=0.0,
            response_format="text"
        )
        if isinstance(transcription, str):
            text = transcription.strip()
        elif hasattr(transcription, "text"):
            text = str(transcription.text).strip()
        else:
            text = str(transcription).strip()

        # Reject empty, punctuation-only, or non-alphanumeric noise hallucinations (e.g. '.', '...')
        if not text or not any(c.isalnum() for c in text):
            return None

        return text
    except Exception as e:
        log(f"groq stt failed: {e.__class__.__name__}: {e}")
        return None


def transcribe_google(rec, audio) -> Tuple[Optional[str], Optional[str]]:
    """Legacy tier: Google Web Speech API bn-BD -> en-IN."""
    if rec is None or audio is None:
        return None, None
    for lang in ("bn-BD", "en-IN"):
        try:
            return rec.recognize_google(audio, language=lang), f"google-{lang}"
        except Exception:
            continue
    return None, None


def transcribe_gemini(audio) -> Optional[str]:
    """Multimodal tier: Gemini direct audio understanding."""
    if not brain_available() or gtypes is None:
        return None
    try:
        wav = audio.get_wav_data()
        client = genai_client()
        model_name = CONFIG.get("model", "gemini-3.5-flash-lite")
        r = client.models.generate_content(
            model=model_name,
            contents=[
                gtypes.Part.from_bytes(data=wav, mime_type="audio/wav"),
                "Transcribe exactly what is said in this short voice command, "
                "in its original script (Bengali, English, or mixed Banglish). "
                "Output ONLY the transcription, nothing else."
            ]
        )
        text = (r.text or "").strip().strip('"')
        if not text or not any(c.isalnum() for c in text):
            return None
        return text
    except Exception as e:
        log(f"gemini stt fallback failed: {e.__class__.__name__}: {e}")
        return None


def transcribe(rec, audio) -> Tuple[Optional[str], Optional[str]]:
    """
    Unified multi-tiered transcription router:
    Tier 1 (Target <150ms): Groq Whisper (if available & enabled)
    Tier 2 (Fallback): Google Web STT (bn-BD -> en-IN)
    Tier 3 (Fallback): Gemini Multimodal Audio
    """
    if audio is None:
        return None, None

    engine_pref = CONFIG.get("stt_engine", "auto")

    # Tier 1: Groq Whisper
    if engine_pref in ("auto", "groq"):
        text = transcribe_groq(audio)
        if text and any(c.isalnum() for c in text):
            return text, "groq-whisper"
        if engine_pref == "groq":
            return None, None

    # Tier 2: Google Speech API
    if engine_pref in ("auto", "google") and rec is not None:
        text, how = transcribe_google(rec, audio)
        if text and any(c.isalnum() for c in text):
            return text, how
        if engine_pref == "google":
            return None, None

    # Tier 3: Gemini Multimodal Audio
    if engine_pref in ("auto", "google_or_gemini", "gemini"):
        text = transcribe_gemini(audio)
        if text and any(c.isalnum() for c in text):
            return text, "gemini"

    return None, None
