import pytest
from unittest.mock import MagicMock, patch
import jini_assistant


def test_messenger_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_get_class_messenger_updates" in tool_names
    assert "tool_summarize_messenger_announcements" in tool_names
    assert "get_class_messenger_updates" in jini_assistant.TOOLS
    assert "summarize_messenger_announcements" in jini_assistant.TOOLS


def test_run_messenger_tool():
    brain = jini_assistant.Brain()
    call = MagicMock()
    call.name = "get_class_messenger_updates"
    call.args = {"limit": 3}

    with patch("tools.messenger_tool.MessengerManager.get_important_updates", return_value=[{"text": "Quiz tomorrow"}]):
        with patch("tools.messenger_tool.MessengerManager.is_configured", return_value=True):
            res = brain._run_tool(call, lambda t: None, lambda **k: None)
            assert res.get("done") is True
            assert res.get("count") == 1
