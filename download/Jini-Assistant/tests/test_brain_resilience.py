"""
Unit tests for Brain Resilience & Fallback in jini_assistant.py
"""
import pytest
from unittest.mock import patch, MagicMock

from jini_assistant import Brain

def test_brain_offline_fast_path():
    brain = Brain()
    # Volume intent should execute without calling genai_client
    with patch("jini_assistant.genai_client") as mock_client:
        reply = brain.ask("ভলিউম বাড়াও", speak=None, listen_once=None)
        assert not mock_client.called
        assert "ভলিউম" in reply
        assert "আকা" in reply

def test_brain_quota_exhausted_classified():
    brain = Brain()
    # General question that triggers genai_client, but API raises 429 and cloud failover is mocked out
    with patch("jini_assistant.genai_client") as mock_client,          patch("jini_assistant.model_manager", None):
        mock_models = MagicMock()
        mock_client.return_value.models = mock_models
        mock_models.generate_content.side_effect = Exception("429 RESOURCE_EXHAUSTED: quota exceeded")

        reply = brain.ask("পৃথিবীর ব্যাসার্ধ কত?", speak=None, listen_once=None)
        assert "কোটা শেষ" in reply
        assert "আকা" in reply

def test_brain_network_error_classified():
    brain = Brain()
    with patch("jini_assistant.genai_client") as mock_client,          patch("jini_assistant.model_manager", None):
        mock_models = MagicMock()
        mock_client.return_value.models = mock_models
        mock_models.generate_content.side_effect = Exception("ConnectionError: Failed to connect to generativelanguage.googleapis.com")

        reply = brain.ask("একটি মজার জোকস বলো", speak=None, listen_once=None)
        assert "ইন্টারনেট" in reply
        assert "আকা" in reply
