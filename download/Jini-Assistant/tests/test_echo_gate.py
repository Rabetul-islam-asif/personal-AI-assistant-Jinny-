"""Tests for time-indexed EchoGate and TurnController acoustic barge-in integration."""

import os
import struct
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_echo_gate_virtual_clock_tail_expiry_and_voice_hold():
    from jini.audio.echo_gate import EchoGate

    now = [100.0]
    gate = EchoGate(clock=lambda: now[0])

    # Play 100ms leading silence + 200ms loud chunk at amplitude 2000 (24kHz)
    gate.speaker([0] * 2400, sample_rate=24000)
    gate.speaker([2000] * 4800, sample_rate=24000)
    # During leading silent prefix, mic remains admitted
    assert gate.microphone([512] * 320) is True
    assert gate.allows_activity() is True

    # Advance into audible playback window (+110ms)
    now[0] += 0.110
    assert gate.has_active_playback() is True

    # Weaker speaker bleed (amp 1800 < 1.5 * 2000) must be suppressed
    assert gate.microphone([1800] * 320) is False
    assert gate.allows_activity() is False

    # Stronger near-end user interruption (amp 3500 > 1.5 * 2000 => power 2.25x+) admitted + holds 400ms
    assert gate.microphone([3500] * 320) is True
    assert gate.allows_activity() is True

    # Advance past chunk duration (200ms) + ECHO_TAIL (150ms) => suppression clears cleanly
    now[0] += 0.360
    assert gate.microphone([512] * 320) is True
    assert gate.allows_activity() is True


def test_echo_gate_bounded_queue_and_silent_tail_behavior():
    from jini.audio.echo_gate import MAX_CHUNKS, EchoGate

    now = [10.0]
    gate = EchoGate(clock=lambda: now[0])

    for _ in range(128):
        gate.speaker([1024] * 480, sample_rate=24000)  # 2.56s total audible playback
    for _ in range(256):
        gate.speaker([0] * 480, sample_rate=24000)    # trailing silence must NOT extend echo suppression

    assert len(gate._playback) == 128

    # Still blocked at t + 2.70s (2.56s + 0.14s < +0.15s ECHO_TAIL)
    now[0] += 2.700
    assert gate.allows_activity() is False

    # Past 2.56s + 0.15s tail => open
    now[0] += 0.020
    assert gate.allows_activity() is True

    # Queue remains capped at MAX_CHUNKS
    gate.interrupted()
    for _ in range(MAX_CHUNKS + 40):
        gate.speaker([1024] * 480, sample_rate=24000)
    assert len(gate._playback) <= MAX_CHUNKS


def test_turn_controller_uses_echo_gate_during_playback():
    from tools.turn_controller import TurnController, TurnState

    tc = TurnController(energy_threshold=400.0, min_speech_ms=60, talking_threshold=900.0)
    tc.start_talking()

    # Simulate loud speaker playback PCM
    sp_pcm = struct.pack("<4800h", *([4000] * 4800))
    tc.feed_speaker_pcm(sp_pcm, sample_rate=24000)

    # Even though 4500 > legacy talking_threshold(900), it is < 1.5x speaker RMS(4000) => suppressed as echo!
    bleed_pcm = struct.pack("<480h", *([4500] * 480))
    assert tc.process_audio_chunk(bleed_pcm, duration_ms=30) is False
    assert tc.process_audio_chunk(bleed_pcm, duration_ms=30) is False
    assert tc.state == TurnState.TALKING

    # True near-end speech (7000 > 1.5 * 4000) passes EchoGate and triggers barge-in cleanly
    near_pcm = struct.pack("<480h", *([7000] * 480))
    tc.process_audio_chunk(near_pcm, duration_ms=40)
    hit = tc.process_audio_chunk(near_pcm, duration_ms=40)
    assert hit is True
    assert tc.is_interrupted() is True
    assert tc.state == TurnState.LISTENING
