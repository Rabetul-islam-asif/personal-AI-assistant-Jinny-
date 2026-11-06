"""
Unit tests for interruptible audio playback (tests/test_interruptible_playback.py)
"""
import threading
import time
from unittest.mock import patch, MagicMock

from jini_assistant import VoiceOut
from tools.turn_controller import TurnController, TurnState

def test_voice_out_stop():
    vo = VoiceOut()
    if vo.mixer_ready:
        # Calling stop shouldn't raise
        vo.stop()

def test_voice_out_playback_interruption():
    vo = VoiceOut()
    interrupt = threading.Event()

    with patch("pygame.mixer.music.load") as mock_load, \
         patch("pygame.mixer.music.play") as mock_play, \
         patch("pygame.mixer.music.stop") as mock_stop, \
         patch("pygame.mixer.music.get_busy", side_effect=[True, True, True, False]):
        vo.mixer_ready = True

        # When interrupt is NOT set, finishes naturally
        res = vo.play_file("dummy.mp3", interrupt_event=interrupt)
        assert res is True
        assert not mock_stop.called

        # When interrupt IS set, halts playback and returns False
        interrupt.set()
        with patch("pygame.mixer.music.get_busy", side_effect=[True, True, True]):
            res2 = vo.play_file("dummy.mp3", interrupt_event=interrupt)
            assert res2 is False
            assert mock_stop.called
