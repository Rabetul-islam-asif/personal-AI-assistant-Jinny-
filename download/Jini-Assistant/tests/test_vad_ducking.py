"""Tests for Neural VAD and Dynamic Audio Ducking Engine."""
import struct

from jini.audio.vad import DynamicAudioDucker, SileroVAD, calculate_rms


def test_calculate_rms_silence():
    silence = b"\x00" * 1024
    assert calculate_rms(silence) == 0.0


def test_calculate_rms_amplitude():
    # 512 samples with alternating +1000 and -1000
    samples = [1000, -1000] * 256
    pcm = struct.pack(f"{len(samples)}h", *samples)
    rms = calculate_rms(pcm)
    assert 990.0 <= rms <= 1010.0


def test_silero_vad_fallback():
    vad = SileroVAD(model_path="non_existent_path.onnx")
    assert not vad.is_available()

    silence = b"\x00" * 1024
    prob_silence = vad.predict(silence)
    assert prob_silence < 0.1

    # Loud speech sample
    samples = [4000, -4000] * 256
    pcm = struct.pack(f"{len(samples)}h", *samples)
    prob_loud = vad.predict(pcm)
    assert prob_loud > 0.9


def test_dynamic_audio_ducker_state_transitions():
    ducker = DynamicAudioDucker(trigger_ms=100.0, min_speech_ms=250.0)

    # Frame 1: Low speech prob -> no duck, no barge in
    should_duck, should_barge = ducker.update(speech_prob=0.2, frame_ms=30.0)
    assert not should_duck
    assert not should_barge

    # Frames 2-5: High speech prob accumulating to 120ms -> should duck
    for _ in range(4):
        should_duck, should_barge = ducker.update(speech_prob=0.9, frame_ms=30.0)
    assert should_duck
    assert not should_barge

    # Frames 6-10: Speech continues reaching 270ms -> triggers full barge-in
    for _ in range(5):
        should_duck, should_barge = ducker.update(speech_prob=0.9, frame_ms=30.0)
    assert should_barge
