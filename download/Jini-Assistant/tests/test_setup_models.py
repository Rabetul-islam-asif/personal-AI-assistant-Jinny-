"""
Unit tests for Model Setup Wizard (tools/setup_models.py)
"""
import pytest
from unittest.mock import patch, MagicMock

from tools.setup_models import (
    verify_groq_key,
    verify_openrouter_key,
    save_keys_to_env,
)

@patch("requests.post")
def test_verify_groq_key(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_post.return_value = mock_resp

    assert verify_groq_key("gsk_valid") is True

    mock_resp.status_code = 401
    assert verify_groq_key("gsk_invalid") is False

@patch("requests.post")
def test_verify_openrouter_key(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_post.return_value = mock_resp

    assert verify_openrouter_key("sk-or-valid") is True

    mock_resp.status_code = 401
    assert verify_openrouter_key("sk-or-invalid") is False

def test_save_keys_to_env(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=existing_key\n", encoding="utf-8")

    save_keys_to_env(
        env_path=str(env_file),
        groq_key="gsk_new123",
        openrouter_key="sk-or-new456",
    )

    content = env_file.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=existing_key" in content
    assert "GROQ_API_KEY=gsk_new123" in content
    assert "OPENROUTER_API_KEY=sk-or-new456" in content
