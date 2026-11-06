"""
Unit tests for ModelManager and Multi-Model Task Orchestration (tools/model_manager.py)
"""
import pytest
from unittest.mock import patch, MagicMock

from tools.model_manager import (
    TaskType,
    ModelManager,
    classify_task,
    tool_get_model_status,
)

def test_classify_task():
    # 1. Local
    assert classify_task("ভলিউম বাড়াও") == TaskType.LOCAL
    assert classify_task("কয়টা বাজে?") == TaskType.LOCAL

    # 2. Vision
    assert classify_task("আমার স্ক্রিনে কী আছে দেখো তো") == TaskType.VISION
    assert classify_task("take a screenshot of my screen") == TaskType.VISION

    # 3. Academic
    assert classify_task("অপারেটিং সিস্টেম ল্যাব ১ এর কোড বানিয়ে দাও") == TaskType.ACADEMIC
    assert classify_task("Binary Search Tree এর অ্যালগরিদম কেমন?") == TaskType.ACADEMIC
    assert classify_task("Explain QuickSort algorithm in Python") == TaskType.ACADEMIC

    # 4. Chat
    assert classify_task("কেমন আছো জিমি?") == TaskType.CHAT
    assert classify_task("Hello Jini, how are you?") == TaskType.CHAT
    assert classify_task("একটা মজার জোকস শোনাও") == TaskType.CHAT

    # 5. General
    assert classify_task("বাংলাদেশের বর্তমান অর্থনীতির অবস্থা কেমন?") == TaskType.GENERAL

def test_model_manager_status():
    with patch.dict("os.environ", {"GEMINI_API_KEY": "dummy_gemini", "GROQ_API_KEY": "dummy_groq"}, clear=True):
        mgr = ModelManager()
        assert mgr.is_gemini_available() is True
        assert mgr.is_groq_available() is True
        assert mgr.is_openrouter_available() is False

        status = mgr.get_status()
        assert status["gemini"]["configured"] is True
        assert status["groq"]["configured"] is True
        assert status["openrouter"]["configured"] is False

@patch("requests.post")
def test_query_groq_success(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [{"message": {"content": "হুকুম করুন আকা! আমি খুব ভালো আছি।"}}]
    }
    mock_post.return_value = mock_resp

    with patch.dict("os.environ", {"GROQ_API_KEY": "gsk_test"}):
        mgr = ModelManager()
        reply = mgr.query_groq([{"role": "user", "content": "কেমন আছো?"}])
        assert "আকা" in reply

@patch("requests.post")
def test_query_openrouter_success(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [{"message": {"content": "বাইনারি সার্চের টাইম কমপ্লেক্সিটি O(log n)।"}}]
    }
    mock_post.return_value = mock_resp

    with patch.dict("os.environ", {"OPENROUTER_API_KEY": "sk-or-test"}):
        mgr = ModelManager()
        reply = mgr.query_openrouter([{"role": "user", "content": "Binary search complexity"}])
        assert "O(log n)" in reply

def test_tool_get_model_status():
    status = tool_get_model_status()
    assert "status" in status
    assert "providers" in status
