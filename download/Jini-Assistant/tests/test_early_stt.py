"""Tests for speculative EarlyTranscriber and offline whisper-local / onnx-asr STT."""

import os
import struct
import sys
from types import SimpleNamespace

import httpx

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def _pcm_chunk(amp: int, ms: int = 30, rate: int = 16000) -> bytes:
    n = int(rate * ms / 1000)
    return struct.pack(f"<{n}h", *([amp] * n))


def test_early_enabled_modes():
    from jini.audio.early_stt import early_enabled, voice_stays_local

    assert voice_stays_local("whisper-local") is True
    assert voice_stays_local("onnx-asr") is True
    assert voice_stays_local("groq") is False

    assert early_enabled(stt_early="auto", stt_engine="whisper-local") is True
    assert early_enabled(stt_early="auto", stt_engine="groq") is False
    assert early_enabled(stt_early="on", stt_engine="groq") is True
    assert early_enabled(stt_early="off", stt_engine="whisper-local") is False


def test_early_transcriber_pause_hit_and_resume_invalidation():
    from jini.audio.early_stt import EarlyTranscriber

    calls = []

    def fake_stt(pcm: bytes, rate: int) -> str:
        calls.append((len(pcm), rate))
        return "নোটপ্যাড খোলো আকা"

    # Case 1: Voice -> 270ms quiet pause -> early transcription taken and returned
    et = EarlyTranscriber(fake_stt, rate=16000, pause_ms=250)
    buf = bytearray()
    voice_c = _pcm_chunk(6000, 30)
    quiet_c = _pcm_chunk(5, 30)
    for _ in range(4):
        buf.extend(voice_c)
        et.feed(voice_c, buf)
    for _ in range(9):  # 9 * 30ms = 270ms >= 250ms
        buf.extend(quiet_c)
        et.feed(quiet_c, buf)

    assert et.stats.started == 1
    assert et.take(timeout_s=2.0) == "নোটপ্যাড খোলো আকা"
    assert et.stats.used == 1
    assert et.stats.discarded == 0

    # Case 2: User resumes talking after pause -> speculative transcript discarded cleanly
    et2 = EarlyTranscriber(fake_stt, rate=16000, pause_ms=250)
    buf2 = bytearray()
    for _ in range(4):
        buf2.extend(voice_c)
        et2.feed(voice_c, buf2)
    for _ in range(9):
        buf2.extend(quiet_c)
        et2.feed(quiet_c, buf2)
    assert et2.stats.started == 1

    # Resume speaking softly/loudly above after_margin_db
    buf2.extend(voice_c)
    et2.feed(voice_c, buf2)
    assert et2.stats.discarded == 1
    assert et2.take(timeout_s=2.0) is None


def test_whisper_local_loopback_security_and_onnx_asr_offline(monkeypatch):
    from jini.audio import stt as stt_mod
    from jini.audio.stt import PcmAudioData, transcribe, transcribe_onnx_asr, transcribe_whisper_local
    from jini.core.config import CONFIG

    loud_audio = PcmAudioData(_pcm_chunk(3000, 300), sample_rate=16000)

    # Non-loopback whisper_local URL must fail closed without touching network
    assert transcribe_whisper_local(loud_audio, url="https://remote.example/inference") is None

    # Valid loopback HTTP works via httpx
    def handler(req: httpx.Request) -> httpx.Response:
        assert "127.0.0.1" in str(req.url)
        return httpx.Response(200, json={"text": "ক্লাস রুটিন দেখাও"})

    orig_client = httpx.Client

    class MockHttpxClient(httpx.Client):
        def __init__(self, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(**kwargs)

    monkeypatch.setattr(stt_mod.httpx, "Client", MockHttpxClient)
    monkeypatch.setitem(CONFIG, "stt_engine", "whisper-local")
    text, how = transcribe(None, loud_audio)
    assert text == "ক্লাস রুটিন দেখাও" and how == "whisper-local"
    monkeypatch.setattr(stt_mod.httpx, "Client", orig_client)

    # onnx-asr optional backend test with injected module
    fake_onnx = SimpleNamespace(
        load_model=lambda name: SimpleNamespace(recognize=lambda samples, sample_rate=16000: f"onnx:{name}:{len(samples)}")
    )
    monkeypatch.setitem(sys.modules, "onnx_asr", fake_onnx)
    monkeypatch.setattr(stt_mod, "_cached_onnx_model", None)
    monkeypatch.setattr(stt_mod, "_cached_onnx_name", None)
    monkeypatch.setitem(CONFIG, "stt_engine", "onnx-asr")
    text_ox, how_ox = transcribe(None, loud_audio)
    assert text_ox.startswith("onnx:whisper-base:") and how_ox == "onnx-asr"
    assert transcribe_onnx_asr(loud_audio) is not None
    monkeypatch.setitem(CONFIG, "stt_engine", "auto")
