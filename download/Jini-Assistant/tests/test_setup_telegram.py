import os
import pytest
from unittest.mock import patch, MagicMock
from tools.setup_telegram import setup_telegram_credentials


def test_setup_telegram_credentials_success(tmp_path):
    env_file = tmp_path / ".env"
    mock_get_me = MagicMock()
    mock_get_me.status_code = 200
    mock_get_me.json.return_value = {"ok": True, "result": {"username": "JiniAssistantBot"}}

    mock_send = MagicMock()
    mock_send.status_code = 200
    mock_send.json.return_value = {"ok": True}

    def fake_post(url, *args, **kwargs):
        if "sendMessage" in url:
            return mock_send
        return mock_send

    def fake_get(url, *args, **kwargs):
        if "getMe" in url:
            return mock_get_me
        return mock_get_me

    with patch("requests.get", side_effect=fake_get):
        with patch("requests.post", side_effect=fake_post):
            ok = setup_telegram_credentials(
                bot_token="test_bot_token_123",
                chat_id="987654321",
                env_path=str(env_file),
            )
            assert ok is True
            env_content = env_file.read_text(encoding="utf-8")
            assert "TELEGRAM_BOT_TOKEN=test_bot_token_123" in env_content
            assert "TELEGRAM_CHAT_ID=987654321" in env_content


def test_setup_telegram_invalid_token(tmp_path):
    env_file = tmp_path / ".env"
    mock_get_me = MagicMock()
    mock_get_me.status_code = 401
    mock_get_me.json.return_value = {"ok": False}

    with patch("requests.get", return_value=mock_get_me):
        ok = setup_telegram_credentials(
            bot_token="invalid_token",
            chat_id="987654321",
            env_path=str(env_file),
        )
        assert ok is False
