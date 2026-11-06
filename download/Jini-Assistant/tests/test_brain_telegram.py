import pytest
import jini_assistant
from unittest.mock import MagicMock, patch


def test_telegram_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_send_telegram_message" in tool_names
    assert "tool_get_telegram_status" in tool_names
    assert "send_telegram_message" in jini_assistant.TOOLS
    assert "get_telegram_status" in jini_assistant.TOOLS


def test_run_send_telegram_tool():
    brain = jini_assistant.Brain()
    call = MagicMock()
    call.name = "send_telegram_message"
    call.args = {"message": "Test notification to master's phone"}

    with patch("tools.telegram_bridge.TelegramBridge.send_message", return_value={"done": True, "message_id": 888}):
        res = brain._run_tool(call, lambda t: None, lambda **k: None)
        assert res.get("done") is True
        assert res.get("message_id") == 888
