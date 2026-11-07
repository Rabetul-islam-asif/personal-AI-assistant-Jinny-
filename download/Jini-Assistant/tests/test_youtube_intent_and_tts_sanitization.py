import pytest
from tools.offline_intent_engine import parse_offline_intent, execute_offline_intent
from tools.turn_controller import split_sentences, is_incomplete_thought

def test_youtube_and_music_offline_intent_matching():
    # User phrases from session logs
    p1 = "একটা গান প্লে করো তো"
    res1 = parse_offline_intent(p1)
    assert res1 is not None
    assert res1["action"] == "play_youtube"
    assert res1["query"] == "popular bangla songs"

    p2 = "ইউটিউব থেকে একটা গান প্লে করো"
    res2 = parse_offline_intent(p2)
    assert res2 is not None
    assert res2["action"] == "play_youtube"

    p3 = "ইউটিউব খোলো"
    res3 = parse_offline_intent(p3)
    assert res3 is not None
    assert res3["action"] == "open_youtube"

    p4 = "ইউটিউবে হাবিবের গান চালাও"
    res4 = parse_offline_intent(p4)
    assert res4 is not None
    assert res4["action"] == "play_youtube"
    assert "হাবিবের" in res4["query"]

def test_hesitation_words_does_not_block_to():
    # "তো" should NOT be flagged as incomplete sentence
    assert is_incomplete_thought("একটা গান প্লে করো তো") is False
    assert is_incomplete_thought("বল তো") is False
    # Conjunctions should still be detected
    assert is_incomplete_thought("আমি গান শুনব কিন্তু") is True
    assert is_incomplete_thought("গান প্লে করো এবং") is True

def test_split_sentences_sanitization():
    raw = "তবে কোনো চিন্তা নেই—পিসি ভলিউম, অ্যাপ চালানো, ক্লাস রুটিন আর ল্যাব রিপোর্ট আমি এখনো এক চুটকিতে করে দিতে পারব!"
    chunks = split_sentences(raw)
    assert len(chunks) >= 1
    # Check no bare punctuation chunks and no em-dashes
    for c in chunks:
        assert "—" not in c
        assert any(ch.isalnum() for ch in c)

    # Isolated punctuation or dashes should never produce standalone chunks
    assert split_sentences("—") == []
    assert split_sentences("...") == []
    assert split_sentences("   ") == []
