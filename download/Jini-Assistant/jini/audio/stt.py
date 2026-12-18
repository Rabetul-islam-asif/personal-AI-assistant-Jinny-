"""
Project Jini - Multi-Tiered Speech-to-Text (STT) Engine.
Coordinates sub-200ms Groq Whisper transcription with Banglish vocabulary priming,
falling back to Google Web Speech API and Gemini Multimodal Audio.
"""
from __future__ import annotations

import io
import math
import os
import re
import struct
import wave
from typing import Any, Optional, Tuple
from urllib.parse import urlparse

import httpx

from jini.brain.client import brain_available, genai_client
from jini.core.config import _RETIRED_GEMINI_MODELS, CONFIG
from jini.core.logging_setup import log
from jini.providers._http import is_loopback_host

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
_cached_onnx_model = None
_cached_onnx_name = None


def pcm_to_wav_bytes(pcm: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM into a standard WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm)
    return buf.getvalue()


class PcmAudioData:
    """Minimal SpeechRecognition AudioData-compatible adapter for EarlyTranscriber & local STT."""

    def __init__(self, pcm: bytes, sample_rate: int = 16000) -> None:
        self._wav = pcm_to_wav_bytes(pcm, sample_rate=sample_rate)

    def get_wav_data(self) -> bytes:
        return self._wav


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


_REPEATED_SYLLABLE_RE = re.compile(r"(.{2,3})\1{3,}")


def _audio_is_effectively_silent(wav_bytes: bytes) -> bool:
    """Return True if a real WAV clip has negligible RMS energy (silence/noise floor)."""
    if not isinstance(wav_bytes, (bytes, bytearray)) or len(wav_bytes) < 2000:
        return False
    if wav_bytes[:4] != b"RIFF":
        return False
    data_idx = wav_bytes.find(b"data")
    if data_idx < 0 or data_idx + 8 >= len(wav_bytes):
        return False
    pcm = wav_bytes[data_idx + 8:]
    count = len(pcm) // 2
    if count < 100:
        return False
    try:
        shorts = struct.unpack(f"{count}h", pcm[: count * 2])
        rms = math.sqrt(sum(s * s for s in shorts) / count)
        return rms < 45.0
    except Exception:
        return False


def _looks_like_hallucination(text: Optional[str]) -> bool:
    """Filter Whisper empty/punctuation-only/single-letter noise or syllable loops."""
    if not text:
        return True
    cleaned = str(text).strip()
    if not cleaned:
        return True
    alnum = "".join(c for c in cleaned if c.isalnum())
    if not alnum:
        return True
    if len(alnum) == 1 and alnum.isascii() and not alnum.isdigit():
        return True
    compact = re.sub(r"[\s,.;:!?'\"]+", "", cleaned)
    if len(compact) >= 8 and _REPEATED_SYLLABLE_RE.search(compact):
        return True
    return False


def transcribe_groq(audio_data, prompt: str = BANGLISH_PRIME_PROMPT) -> Optional[str]:
    """Transcribes AudioData using Groq Whisper-large-v3-turbo with vocabulary priming."""
    client = get_groq_client()
    if client is None:
        return None

    try:
        wav_bytes = audio_data.get_wav_data()
        if _audio_is_effectively_silent(wav_bytes):
            return None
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

        # Reject empty, punctuation-only, or degenerate Whisper noise hallucinations
        if _looks_like_hallucination(text):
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


def _iter_input_devices():
    """Return list of (device_index, name) pairs for available input microphones."""
    try:
        import speech_recognition as sr
        names = list(sr.Microphone.list_microphone_names() or [])
    except Exception:
        return []

    if not names:
        return []

    pa = None
    try:
        import speech_recognition as sr
        pa_mod = sr.Microphone.get_pyaudio()
        pa = pa_mod.PyAudio()
        count = pa.get_device_count()
        if isinstance(count, int) and count == len(names) and count > 0:
            inputs = []
            for idx in range(count):
                try:
                    info = pa.get_device_info_by_index(idx)
                    if int(info.get("maxInputChannels", 0) or 0) > 0:
                        dev_name = str(info.get("name") or names[idx]).strip()
                        if dev_name:
                            inputs.append((idx, dev_name))
                except Exception:
                    continue
            if inputs:
                return inputs
    except Exception:
        pass
    finally:
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass

    return [(idx, str(name).strip()) for idx, name in enumerate(names) if str(name).strip()]


def list_input_microphones() -> list[str]:
    """Return deduplicated list of human-readable input microphone device names."""
    seen = set()
    result = []
    for _idx, name in _iter_input_devices():
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            result.append(name)
    return result or ["Default System Microphone"]


def resolve_microphone_index(mic_name: Optional[str] = None) -> Optional[int]:
    """Resolve a configured microphone name to its PyAudio input device index, or None for system default."""
    raw = CONFIG.get("microphone", "default") if mic_name is None else mic_name
    target = str(raw or "").strip()
    if not target or target.lower() in ("default", "default system microphone", "auto"):
        return None

    devices = _iter_input_devices()
    t_lower = target.lower()
    for idx, name in devices:
        if name.lower() == t_lower:
            return idx
    for idx, name in devices:
        nl = name.lower()
        if nl.startswith(t_lower) or t_lower.startswith(nl) or t_lower in nl:
            return idx
    return None


def transcribe_gemini(audio) -> Optional[str]:
    """Multimodal tier: Gemini direct audio understanding."""
    if not brain_available() or gtypes is None:
        return None
    try:
        client = genai_client()
        if client is None:
            return None
        wav = audio.get_wav_data()
        raw_model = str(CONFIG.get("model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite").strip()
        if not raw_model.startswith("gemini-"):
            model_name = "gemini-3.5-flash-lite"
        else:
            model_name = _RETIRED_GEMINI_MODELS.get(raw_model, raw_model)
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
        if _looks_like_hallucination(text):
            return None
        return text
    except Exception as e:
        log(f"gemini stt fallback failed: {e.__class__.__name__}: {e}")
        return None


def transcribe_whisper_local(
    audio_data,
    prompt: str = BANGLISH_PRIME_PROMPT,
    *,
    url: Optional[str] = None,
    language: str = "bn",
) -> Optional[str]:
    """Transcribe WAV clip via loopback whisper.cpp server (redirect-disabled, proxy-bypassed)."""
    target_url = str(url or CONFIG.get("whisper_local_url") or "http://127.0.0.1:8178/inference").strip()
    parsed = urlparse(target_url)
    if parsed.scheme.lower() not in ("http", "https") or not is_loopback_host(parsed.hostname):
        log(f"whisper-local refused non-loopback URL: {target_url!r}")
        return None
    try:
        wav_bytes = audio_data.get_wav_data()
        if _audio_is_effectively_silent(wav_bytes):
            return None
        with httpx.Client(timeout=8.0, trust_env=False, follow_redirects=False) as client:
            resp = client.post(
                target_url,
                files={"file": ("audio.wav", wav_bytes, "audio/wav")},
                data={"response_format": "json", "temperature": "0.0", "language": language, "prompt": prompt},
            )
        if resp.status_code != 200:
            return None
        data = resp.json()
        text = str(data.get("text") or "").strip() if isinstance(data, dict) else str(data).strip()
        return None if _looks_like_hallucination(text) else text
    except Exception as e:
        log(f"whisper-local failed: {e.__class__.__name__}: {e}")
        return None


def transcribe_onnx_asr(audio_data, model_name: Optional[str] = None) -> Optional[str]:
    """Offline on-device STT via optional `onnx-asr` package."""
    global _cached_onnx_model, _cached_onnx_name
    try:
        import onnx_asr
    except Exception:
        return None
    try:
        wav_bytes = audio_data.get_wav_data()
        if _audio_is_effectively_silent(wav_bytes):
            return None
        desired = str(model_name or CONFIG.get("onnx_asr_model") or "whisper-base").strip()
        if _cached_onnx_model is None or _cached_onnx_name != desired:
            _cached_onnx_model = onnx_asr.load_model(desired)
            _cached_onnx_name = desired
        import numpy as np

        data_idx = wav_bytes.find(b"data")
        pcm = wav_bytes[data_idx + 8 :] if data_idx >= 0 else wav_bytes
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        text = str(_cached_onnx_model.recognize(samples, sample_rate=16000) or "").strip()
        return None if _looks_like_hallucination(text) else text
    except Exception as e:
        log(f"onnx-asr failed: {e.__class__.__name__}: {e}")
        return None


def transcribe(rec, audio) -> Tuple[Optional[str], Optional[str]]:
    """
    Unified multi-tiered transcription router:
    Supports explicit offline tiers (`onnx-asr`, `whisper-local`, `local`),
    plus cloud tiers (`groq`, `google`, `gemini`).
    """
    if audio is None:
        return None, None

    engine_pref = str(CONFIG.get("stt_engine", "auto") or "auto").strip().lower()

    if engine_pref in ("onnx-asr", "local"):
        text = transcribe_onnx_asr(audio)
        if not _looks_like_hallucination(text):
            return text, "onnx-asr"
        if engine_pref == "onnx-asr":
            return None, None

    if engine_pref in ("whisper-local", "local"):
        text = transcribe_whisper_local(audio)
        if not _looks_like_hallucination(text):
            return text, "whisper-local"
        return None, None

    # Tier 1: Groq Whisper
    if engine_pref in ("auto", "groq"):
        if engine_pref == "groq" and not os.environ.get("GROQ_API_KEY", "").strip():
            log("stt_engine='groq' selected, but GROQ_API_KEY is not configured")
            return None, None
        text = transcribe_groq(audio)
        if not _looks_like_hallucination(text):
            return text, "groq-whisper"
        if engine_pref == "groq":
            return None, None

    # Tier 2: Google Speech API
    if engine_pref in ("auto", "google") and rec is not None:
        text, how = transcribe_google(rec, audio)
        if not _looks_like_hallucination(text):
            return text, how
        if engine_pref == "google":
            return None, None

    # Tier 3: Gemini Multimodal Audio
    if engine_pref in ("auto", "google_or_gemini", "gemini"):
        text = transcribe_gemini(audio)
        if not _looks_like_hallucination(text):
            return text, "gemini"

    return None, None
