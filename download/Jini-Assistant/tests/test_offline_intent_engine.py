"""
Unit tests for Offline Intent Engine and Error Classifier (tools/offline_intent_engine.py)
"""
import pytest
from unittest.mock import patch, MagicMock

from tools.offline_intent_engine import (
    parse_offline_intent,
    classify_model_error,
    execute_offline_intent,
)

def test_classify_model_error():
    # 1. Quota 429
    e_429 = Exception("429 RESOURCE_EXHAUSTED: quota exceeded for model gemini-2.5-flash")
    msg_429 = classify_model_error(e_429)
    assert "কোটা শেষ" in msg_429
    assert "আকা" in msg_429

    # 2. Connection / Network
    e_net = Exception("ConnectionError: HTTPSConnectionPool Failed to establish a new connection")
    msg_net = classify_model_error(e_net)
    assert "ইন্টারনেট" in msg_net
    assert "আকা" in msg_net

    # 3. Server 503
    e_503 = Exception("503 The model is overloaded. Please try again later.")
    msg_503 = classify_model_error(e_503)
    assert "সার্ভার সাময়িক ব্যস্ত" in msg_503

    # 4. Auth 401/403
    e_401 = Exception("401 API_KEY_INVALID: API key not valid. Please pass a valid API key.")
    msg_401 = classify_model_error(e_401)
    assert "এপিআই কি" in msg_401

def test_parse_offline_intent_volume():
    intent = parse_offline_intent("ভলিউম বাড়াও")
    assert intent is not None
    assert intent["action"] == "volume_up"

    intent_down = parse_offline_intent("ভলিউম কমাও")
    assert intent_down is not None
    assert intent_down["action"] == "volume_down"

    intent_mute = parse_offline_intent("সাউন্ড বন্ধ করো")
    assert intent_mute is not None
    assert intent_mute["action"] == "volume_mute"

def test_parse_offline_intent_time_and_date():
    intent_time = parse_offline_intent("কয়টা বাজে?")
    assert intent_time is not None
    assert intent_time["action"] == "get_time"

    intent_date = parse_offline_intent("আজকে কী বার?")
    assert intent_date is not None
    assert intent_date["action"] == "get_date"

def test_parse_offline_intent_routine():
    intent_routine = parse_offline_intent("আজকে কী ক্লাস আছে?")
    assert intent_routine is not None
    assert intent_routine["action"] == "get_routine"

def test_parse_offline_intent_battery():
    intent_battery = parse_offline_intent("পিসির চার্জ কত?")
    assert intent_battery is not None
    assert intent_battery["action"] == "get_battery"

def test_parse_offline_intent_app():
    intent_app = parse_offline_intent("নোটপ্যাড খোলো")
    assert intent_app is not None
    assert intent_app["action"] == "open_app"
    assert intent_app["app"] == "notepad"

def test_parse_offline_intent_unmatched():
    # General queries shouldn't trigger offline intent engine
    intent = parse_offline_intent("বাংলাদেশের রাজধানী কোথায়?")
    assert intent is None

    intent_general = parse_offline_intent("মহাকাশে কতটি গ্রহ আছে?")
    assert intent_general is None

def test_execute_offline_intent():
    intent_time = {"action": "get_time"}
    reply = execute_offline_intent(intent_time)
    assert "আকা" in reply
    assert "সময়" in reply

    intent_date = {"action": "get_date"}
    reply_d = execute_offline_intent(intent_date)
    assert "আকা" in reply_d
    assert "আজ" in reply_d
