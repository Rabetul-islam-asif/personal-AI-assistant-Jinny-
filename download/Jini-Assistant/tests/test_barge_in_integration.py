"""
Unit tests for BargeInListener and barge-in integration (tests/test_barge_in_integration.py)
"""
import struct
import time
from unittest.mock import MagicMock, patch

from tools.turn_controller import BargeInListener, TurnController, TurnState


def test_barge_in_listener_start_stop():
    tc = TurnController()
    listener = BargeInListener(tc)

    # Test thread lifecycle without actual audio devices
    with patch("speech_recognition.Microphone.get_pyaudio") as mock_get_pa:
        mock_pa_mod = MagicMock()
        mock_get_pa.return_value = mock_pa_mod
        mock_instance = MagicMock()
        mock_pa_mod.PyAudio.return_value = mock_instance
        mock_stream = MagicMock()
        mock_instance.open.return_value = mock_stream
        mock_stream.read.return_value = b"\x00" * 1024

        listener.start()
        time.sleep(0.05)
        listener.stop()
        assert not listener._thread.is_alive()

def test_barge_in_audio_triggering():
    tc = TurnController(energy_threshold=300.0, min_speech_ms=60, talking_threshold=1000.0)
    tc.start_talking()
    assert tc.state == TurnState.TALKING

    # Simulate 2 loud audio frames (each 40ms, RMS 1500 > 1000 threshold)
    loud_data = struct.pack("200h", *([1500] * 200))
    tc.process_audio_chunk(loud_data, duration_ms=40)
    assert not tc.is_interrupted()

    tc.process_audio_chunk(loud_data, duration_ms=40)
    # Now accumulated >= 60ms, should interrupt
    assert tc.is_interrupted()
    assert tc.state == TurnState.LISTENING
    assert tc.barge_in_count == 1

def test_barge_in_thinking_state_and_queue():
    tc = TurnController(energy_threshold=400.0, min_speech_ms=50)
    tc.start_thinking()
    assert tc.state == TurnState.THINKING
    assert not tc.is_interrupted()

    # User speaks while thinking (RMS 600 > idle_threshold 400)
    speech_data = struct.pack("200h", *([600] * 200))
    tc.process_audio_chunk(speech_data, duration_ms=60)

    assert tc.is_interrupted()
    assert tc.state == TurnState.LISTENING

    # Test queue operations
    assert not tc.has_barge_in_audio()
    mock_audio = "dummy_captured_audio"
    tc.barge_in_audio_queue.put(mock_audio)
    assert tc.has_barge_in_audio()
    popped = tc.get_barge_in_audio()
    assert popped == mock_audio
    assert not tc.has_barge_in_audio()

