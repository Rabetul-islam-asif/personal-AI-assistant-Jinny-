import pytest
from unittest.mock import patch, MagicMock
from tools.telegram_bridge import TelegramBridge, tool_send_telegram_message, tool_get_telegram_status


def test_telegram_is_configured():
    tb = TelegramBridge(bot_token="test_token", chat_id="123456789")
    assert tb.is_configured() is True
    tb_empty = TelegramBridge(bot_token="", chat_id="")
    assert tb_empty.is_configured() is False


def test_send_message_unconfigured():
    tb = TelegramBridge(bot_token="", chat_id="")
    res = tb.send_message("Hello Master")
    assert res.get("done") is False
    assert res.get("configured") is False


def test_send_message_success():
    tb = TelegramBridge(bot_token="valid_token", chat_id="123456789")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {"message_id": 999}}

    with patch("requests.post", return_value=mock_resp):
        res = tb.send_message("Test message")
        assert res.get("done") is True
        assert res.get("message_id") == 999


def test_send_photo_success():
    tb = TelegramBridge(bot_token="valid_token", chat_id="123456789")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {"message_id": 1000}}

    with patch("requests.post", return_value=mock_resp):
        res = tb.send_photo(photo_bytes=b"fake_image_bytes", caption="Screenshot")
        assert res.get("done") is True


def test_handle_command_unauthorized():
    tb = TelegramBridge(bot_token="valid_token", chat_id="123456789")
    reply = tb.handle_command("/status", sender_chat_id="999999999")  # unauthorized
    assert "Unauthorized" in reply or "অনুমোদিত নয়" in reply


def test_handle_command_routine():
    tb = TelegramBridge(bot_token="valid_token", chat_id="123456789")
    with patch("tools.routine_tool.tool_get_today_class_schedule", return_value={"done": True, "summary_bn": "রুটিন আপডেট"}):
        reply = tb.handle_command("/routine", sender_chat_id="123456789")
        assert "রুটিন" in reply


def test_tool_send_telegram_message():
    with patch.object(TelegramBridge, "send_message", return_value={"done": True, "message_id": 101}):
        res = tool_send_telegram_message("Hello from Jini voice")
        assert res.get("done") is True
