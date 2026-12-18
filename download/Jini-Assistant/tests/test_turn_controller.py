"""
Unit tests for TurnController (tools/turn_controller.py)
"""
import struct

from tools.turn_controller import (
    TurnController,
    TurnState,
    calculate_rms,
    split_sentences,
)


def test_split_sentences_bengali():
    text = "হুকুম করুন আকা! আজকের আবহাওয়া খুব সুন্দর। বাইরে কি যাবেন?"
    sentences = split_sentences(text)
    assert len(sentences) == 3
    assert sentences[0] == "হুকুম করুন আকা!"
    assert sentences[1] == "আজকের আবহাওয়া খুব সুন্দর।"
    assert sentences[2] == "বাইরে কি যাবেন?"

def test_split_sentences_english_and_newlines():
    text = "Hello Master!\nToday is Saturday. How can I help you?"
    sentences = split_sentences(text)
    assert len(sentences) == 3
    assert sentences[0] == "Hello Master!"
    assert sentences[1] == "Today is Saturday."
    assert sentences[2] == "How can I help you?"

def test_calculate_rms():
    # 0 bytes -> 0
    assert calculate_rms(b"") == 0.0

    # Constant amplitude
    samples = [1000] * 100
    pcm = struct.pack(f"{len(samples)}h", *samples)
    rms = calculate_rms(pcm)
    assert 999.0 <= rms <= 1001.0

def test_turn_controller_lifecycle():
    tc = TurnController(energy_threshold=500.0, min_speech_ms=100)
    assert tc.state == TurnState.IDLE
    assert not tc.is_interrupted()

    # Start talking
    tc.start_talking()
    assert tc.state == TurnState.TALKING
    assert not tc.is_interrupted()

    # Low noise chunk -> no barge-in
    silent_pcm = struct.pack("10h", *([10] * 10))
    interrupted = tc.process_audio_chunk(silent_pcm, duration_ms=50)
    assert not interrupted
    assert not tc.is_interrupted()
    assert tc.state == TurnState.TALKING

    # Loud speech chunks reaching min_speech_ms -> triggers barge-in
    loud_pcm = struct.pack("100h", *([2000] * 100))
    tc.process_audio_chunk(loud_pcm, duration_ms=60)
    interrupted = tc.process_audio_chunk(loud_pcm, duration_ms=60)

    assert interrupted is True
    assert tc.is_interrupted() is True
    assert tc.state == TurnState.LISTENING

def test_manual_trigger_barge_in():
    tc = TurnController()
    tc.start_talking()
    assert tc.trigger_barge_in() is True
    assert tc.is_interrupted() is True
    assert tc.state == TurnState.LISTENING

    # Triggering when not talking returns False
    assert tc.trigger_barge_in() is False


def test_calibrate_ambient_and_comma_not_incomplete():
    from tools.turn_controller import is_incomplete_thought

    tc = TurnController(energy_threshold=400.0, min_speech_ms=90)
    tc.calibrate_ambient(800.0)
    assert tc.idle_threshold >= 1160.0
    assert tc.talking_threshold >= 2240.0

    assert is_incomplete_thought("আযাযাযাযায়া,") is False
    assert is_incomplete_thought("আমি বলছিলাম...") is True
    assert is_incomplete_thought("আমি জানতে চাই এবং") is True
