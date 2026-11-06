"""
Unit tests for Brain Multi-Model Orchestration in jini_assistant.py
"""
import pytest
from unittest.mock import patch, MagicMock

from jini_assistant import Brain, TOOL_FUNCTIONS, TOOLS

def test_tool_get_model_status_registered():
    tool_names = [fn.__name__ for fn in TOOL_FUNCTIONS]
    assert "tool_get_model_status" in tool_names
    assert "tool_get_model_status" in TOOLS
    assert "get_model_status" in TOOLS

def test_brain_routes_chat_to_groq_when_available():
    brain = Brain()
    with patch("jini_assistant.model_manager") as mock_mm, \
         patch("jini_assistant.genai_client") as mock_genai:

        mock_mm.is_groq_available.return_value = True
        mock_mm.is_openrouter_available.return_value = False
        mock_mm.generate.return_value = {
            "status": "success",
            "provider": "groq",
            "model": "llama-3.1-8b-instant",
            "text": "আকা, আমি সবসময় আপনার সেবায় প্রস্তুত!",
        }

        reply = brain.ask("কেমন আছো জিমি?", speak=None, listen_once=None)
        assert mock_mm.generate.called
        assert not mock_genai.called
        assert "আকা" in reply

def test_brain_routes_academic_to_openrouter_when_available():
    brain = Brain()
    with patch("jini_assistant.model_manager") as mock_mm, \
         patch("jini_assistant.genai_client") as mock_genai:

        mock_mm.is_groq_available.return_value = False
        mock_mm.is_openrouter_available.return_value = True
        mock_mm.generate.return_value = {
            "status": "success",
            "provider": "openrouter",
            "model": "deepseek/deepseek-r1:free",
            "text": "অপারেটিং সিস্টেমে fork() সিস্টেম কল একটি নতুন চাইল্ড প্রসেস তৈরি করে।",
        }

        reply = brain.ask("অপারেটিং সিস্টেমে fork সিস্টেম কল কীভাবে কাজ করে?", speak=None, listen_once=None)
        assert mock_mm.generate.called
        assert not mock_genai.called
        assert "fork" in reply
