import pytest
from tools.offline_intent_engine import parse_offline_intent, execute_offline_intent

def test_youtube_music_intents():
    queries = [
        "play youtube song",
        "play a song",
        "play music",
        "play lofi",
        "একটা গান প্লে করো তো",
        "ইউটিউব থেকে একটা গান প্লে করো",
        "গান বাজাও",
        "গান চালাও",
        "প্লে ইউটিউব সং",
        "ইউটিউবে হাবিবের গান চালাও",
    ]
    for q in queries:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "play_youtube", f"Wrong action for {q}: {intent}"
        assert "query" in intent

    # Open YouTube homepage
    open_intent = parse_offline_intent("open youtube")
    assert open_intent is not None
    assert open_intent["action"] == "open_youtube"

def test_weather_intents():
    queries = [
        "check weather",
        "what's the weather",
        "weather in Dhaka",
        "আজকের আবহাওয়া কেমন",
        "আজকে কি বৃষ্টি হবে",
        "চেক ওয়েদার",
        "আবহাওয়া কেমন",
    ]
    for q in queries:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_weather", f"Wrong action for {q}: {intent}"

def test_classroom_deadlines_intents():
    queries = [
        "check classroom deadlines",
        "any assignments due",
        "অ্যাসাইনমেন্ট কী আছে",
        "ক্লাসরুম ডেডলাইন",
        "আজকের ক্লাসরুম অ্যাসাইনমেন্ট",
    ]
    for q in queries:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_deadlines", f"Wrong action for {q}: {intent}"

def test_routine_and_schedule_changes_intents():
    # Regular schedule
    queries = [
        "check routine",
        "today's class schedule",
        "আজকে কী ক্লাস",
        "আজকের রুটিন",
        "কালকের ক্লাস রুটিন",
    ]
    for q in queries:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_routine", f"Wrong action for {q}: {intent}"

    # Changes / cancellations
    change_queries = [
        "check class changes",
        "any cancelled classes",
        "ক্লাসে কোনো পরিবর্তন আছে?",
        "রুটিন পরিবর্তন",
    ]
    for q in change_queries:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_class_changes", f"Wrong action for {q}: {intent}"

def test_email_and_messenger_intents():
    # Email
    for q in ["check emails", "read unread emails", "কোনো নতুন ইমেইল আছে?", "ইমেইল চেক করো"]:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_emails", f"Wrong action for {q}: {intent}"

    # Messenger
    for q in ["check messenger", "group updates", "মেসেঞ্জারে কোনো নোটিশ আছে?", "ক্লাস গ্রুপ মেসেজ"]:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_messenger", f"Wrong action for {q}: {intent}"

def test_briefing_and_news_intents():
    # Briefing
    for q in ["morning briefing", "give me today's briefing", "আজকের সব আপডেট বলো", "আজকের ব্রিফিং দাও"]:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_briefing", f"Wrong action for {q}: {intent}"

    # News
    for q in ["latest news", "headlines today", "আজকের খবর", "তাজা খবর বলো"]:
        intent = parse_offline_intent(q)
        assert intent is not None, f"Failed to parse: {q}"
        assert intent["action"] == "get_news", f"Wrong action for {q}: {intent}"

def test_system_and_app_intents():
    # Battery & PC status
    assert parse_offline_intent("battery status")["action"] == "get_battery"
    assert parse_offline_intent("পিসির অবস্থা কেমন")["action"] == "get_system_status"

    # Time & Date
    assert parse_offline_intent("what time is it")["action"] == "get_time"
    assert parse_offline_intent("আজকে কি বার")["action"] == "get_date"

    # Apps
    assert parse_offline_intent("open notepad") == {"action": "open_app", "app": "notepad"}
    assert parse_offline_intent("ক্রোম ওপেন করো") == {"action": "open_app", "app": "chrome"}

def test_execution_of_core_intents():
    # YouTube execution returns immediately with Genie spoken confirmation
    yt_res = execute_offline_intent({"action": "play_youtube", "query": "lofi"})
    assert "আকা" in yt_res
    assert "ইউটিউবে" in yt_res

    # Weather execution
    w_res = execute_offline_intent({"action": "get_weather", "city": "Dhaka"})
    assert "আকা" in w_res
    assert ("তাপমাত্রা" in w_res or "আবহাওয়া" in w_res or "তথ্য" in w_res)

    # Class changes execution
    c_res = execute_offline_intent({"action": "get_class_changes"})
    assert "আকা" in c_res

    # Time execution
    t_res = execute_offline_intent({"action": "get_time"})
    assert "আকা" in t_res
    assert "সময়" in t_res
