import pytest
from tools.messenger_tool import (
    MessengerManager,
    tool_get_class_messenger_updates,
    tool_summarize_messenger_announcements,
)


def test_classify_notice_exam():
    mgr = MessengerManager()
    is_imp, cat, prio = mgr.classify_notice("Next Monday we have our AI Midterm Exam on Chapters 1-3.")
    assert is_imp is True
    assert cat == "exam"
    assert prio == "HIGH"


def test_classify_notice_schedule_change_bengali():
    mgr = MessengerManager()
    is_imp, cat, prio = mgr.classify_notice("কালকের ১০টার ক্লাস ১২টায় রুম ৪০১ এ হবে, সবাই উপস্থিত থেকো।")
    assert is_imp is True
    assert cat == "schedule"
    assert prio in ("HIGH", "MEDIUM")


def test_classify_notice_casual_chat():
    mgr = MessengerManager()
    is_imp, cat, prio = mgr.classify_notice("kire mama ajke game khelbi naki? lol")
    assert is_imp is False
    assert cat == "casual"


def test_extract_links():
    mgr = MessengerManager()
    text = "Join class at 10 AM: https://meet.google.com/xyz-abcd-efg or zoom.us/j/123456"
    links = mgr.extract_links(text)
    assert len(links) >= 1
    assert any("meet.google.com" in link for link in links)


def test_get_class_messenger_updates_memory_feed(tmp_path):
    feed_file = tmp_path / "feed.json"
    feed_data = [
        {"sender": "Rahim", "timestamp": "10:00 AM", "text": "kire koi tora?"},
        {"sender": "CR Tanvir", "timestamp": "10:15 AM", "text": "Notice: Tomorrow AI Lab postponed to Sunday 2 PM."},
        {"sender": "Karim", "timestamp": "10:16 AM", "text": "ok bro thanks"},
    ]
    import json
    feed_file.write_text(json.dumps(feed_data), encoding="utf-8")

    mgr = MessengerManager(feed_path=str(feed_file))
    updates = mgr.get_important_updates(limit=5)
    assert len(updates) == 1
    assert updates[0]["sender"] == "CR Tanvir"
    assert updates[0]["category"] == "schedule"
