import os
import sys
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from tools.turn_controller import (
    TurnController,
    TurnState,
    is_backchannel,
    is_incomplete_thought,
    split_sentences
)

def test_backchannel_detection():
    assert is_backchannel("হুম") is True
    assert is_backchannel("হ্যাঁ") is True
    assert is_backchannel("ok") is True
    assert is_backchannel("yeah") is True
    assert is_backchannel("আজকের আবহাওয়া কেমন") is False

def test_incomplete_thought_detection():
    # Trailing conjunctions / hesitations
    assert is_incomplete_thought("আমি জানতে চাইছিলাম এবং") is True
    assert is_incomplete_thought("আজকের রুটিন আর") is True
    assert is_incomplete_thought("tell me the updates and") is True
    assert is_incomplete_thought("I wanted to know because...") is True
    # Complete sentences
    assert is_incomplete_thought("আজকের রুটিন কী?") is False
    assert is_incomplete_thought("হুকুম করুন আকা।") is False

def test_sentence_splitting_for_sub_second_tts():
    text = "আকা, শুভ সকাল! আজকের আবহাওয়া চমৎকার। আপনার ৩টি ক্লাস আছে।"
    sentences = split_sentences(text)
    assert len(sentences) == 3
    assert "শুভ সকাল!" in sentences[0]
