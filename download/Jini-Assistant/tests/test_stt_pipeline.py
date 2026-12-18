"""Tests for Project Jini tiered STT pipeline and Banglish vocabulary priming."""
from unittest.mock import MagicMock, patch

from jini.audio.stt import (
    BANGLISH_PRIME_PROMPT,
    transcribe,
    transcribe_groq,
)


class MockAudioData:
    def __init__(self, data=b"RIFFmockwavdata"):
        self.data = data

    def get_wav_data(self):
        return self.data


def test_banglish_prime_prompt_contains_critical_keywords():
    assert "Stamford University" in BANGLISH_PRIME_PROMPT
    assert "CSE Batch 83B" in BANGLISH_PRIME_PROMPT
    assert "ল্যাব রিপোর্ট" in BANGLISH_PRIME_PROMPT
    assert "Chrome" in BANGLISH_PRIME_PROMPT


def test_transcribe_groq_success():
    mock_audio = MockAudioData()
    mock_client = MagicMock()
    mock_transcription = MagicMock()
    mock_transcription.text = "আকা আজকের রুটিন কী"
    mock_client.audio.transcriptions.create.return_value = mock_transcription

    with patch("jini.audio.stt.get_groq_client", return_value=mock_client):
        res = transcribe_groq(mock_audio)
        assert res == "আকা আজকের রুটিন কী"
        mock_client.audio.transcriptions.create.assert_called_once()
        kwargs = mock_client.audio.transcriptions.create.call_args.kwargs
        assert kwargs["prompt"] == BANGLISH_PRIME_PROMPT
        assert kwargs["model"] == "whisper-large-v3-turbo"


def test_transcribe_groq_unavailable():
    mock_audio = MockAudioData()
    with patch("jini.audio.stt.get_groq_client", return_value=None):
        res = transcribe_groq(mock_audio)
        assert res is None


def test_transcribe_tiered_fallback_groq_to_google():
    mock_audio = MockAudioData()
    mock_rec = MagicMock()
    mock_rec.recognize_google.return_value = "Chrome open koro"

    # Groq fails, falls back to Google
    with patch("jini.audio.stt.transcribe_groq", return_value=None):
        text, how = transcribe(mock_rec, mock_audio)
        assert text == "Chrome open koro"
        assert how == "google-bn-BD"


def test_transcribe_tiered_fallback_to_gemini():
    mock_audio = MockAudioData()
    mock_rec = MagicMock()
    mock_rec.recognize_google.side_effect = Exception("google error")

    with patch("jini.audio.stt.transcribe_groq", return_value=None):
        with patch("jini.audio.stt.transcribe_gemini", return_value="YouTube e gaan lagao"):
            text, how = transcribe(mock_rec, mock_audio)
            assert text == "YouTube e gaan lagao"
            assert how == "gemini"


def test_transcribe_all_tiers_fail_returns_none():
    mock_audio = MockAudioData()
    mock_rec = MagicMock()
    mock_rec.recognize_google.side_effect = Exception("offline")

    with patch("jini.audio.stt.transcribe_groq", return_value=None):
        with patch("jini.audio.stt.transcribe_gemini", return_value=None):
            text, how = transcribe(mock_rec, mock_audio)
            assert text is None
            assert how is None


def test_stt_filters_hallucinations_and_silent_wav():
    """Whisper noise loops, single ASCII letters, and silent WAV clips are filtered cleanly."""
    import io
    import wave

    from jini.audio.stt import _audio_is_effectively_silent, _looks_like_hallucination

    assert _looks_like_hallucination("A") is True
    assert _looks_like_hallucination("...") is True
    assert _looks_like_hallucination("আযাযাযাযায়া,") is True
    assert _looks_like_hallucination("হ্যাঁ") is False
    assert _looks_like_hallucination("1") is False
    assert _looks_like_hallucination("Hey Jini") is False

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 4000)
    assert _audio_is_effectively_silent(buf.getvalue()) is True

    mock_client = MagicMock()
    with patch("jini.audio.stt.get_groq_client", return_value=mock_client):
        assert transcribe_groq(MockAudioData(buf.getvalue())) is None
        mock_client.audio.transcriptions.create.assert_not_called()
