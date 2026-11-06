"""
Unit tests for BargeInListener and barge-in integration (tests/test_barge_in_integration.py)
"""
import struct
import time
from unittest.mock import patch, MagicMock
from tools.turn_controller import TurnController, TurnState, BargeInListener

def test_barge_in_listener_start_stop():
    tc = TurnController()
    listener = BargeInListener(tc)

    # Test thread lifecycle without actual audio devices
    with patch("pyaudio.PyAudio") as mock_pyaudio:
        mock_instance = MagicMock()
        mock_pyaudio.return_value = mock_instance
        mock_stream = MagicMock()
        mock_instance.open.return_value = mock_stream
        mock_stream.read.return_value = b"\x00" * 1024

        listener.start()
        time.sleep(0.05)
        listener.stop()
        assert not listener._thread.is_alive()

def test_barge_in_audio_triggering():
    tc = TurnController(energy_threshold=300.0, min_speech_ms=60)
    tc.start_talking()
    assert tc.state == TurnState.TALKING

    # Simulate 2 loud audio frames (each 40ms)
    loud_data = struct.pack("200h", *([1500] * 200))
    tc.process_audio_chunk(loud_data, duration_ms=40)
    assert not tc.is_interrupted()

    tc.process_audio_chunk(loud_data, duration_ms=40)
    # Now accumulated >= 60ms, should interrupt
    assert tc.is_interrupted()
    assert tc.state == TurnState.LISTENING
    assert tc.barge_in_count == 1
