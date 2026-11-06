import pytest
from unittest.mock import MagicMock, patch
import jini_assistant

def test_email_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_read_unread_emails" in tool_names
    assert "tool_search_emails" in tool_names
    assert "tool_send_email" in tool_names
    assert "read_unread_emails" in jini_assistant.TOOLS
    assert "send_email" in jini_assistant.TOOLS

def test_send_email_in_confirmed_actions():
    assert "send_email" in jini_assistant.CONFIRMED_ACTIONS or "tool_send_email" in jini_assistant.CONFIRMED_ACTIONS

def test_send_email_confirmation_cancelled():
    brain = jini_assistant.Brain()
    spoken = []
    def mock_speak(text):
        spoken.append(text)

    def mock_listen(timeout=None):
        return "না, পাঠিও না" # No

    call = MagicMock()
    call.name = "send_email"
    call.args = {"to": "someone@example.com", "subject": "Test", "body": "Body"}

    res = brain._run_tool(call, mock_speak, mock_listen)
    assert res.get("done") is False
    assert res.get("cancelled") == "user did not confirm"
    assert len(spoken) == 2 # confirm prompt, then cancelled message

def test_send_email_confirmation_accepted():
    brain = jini_assistant.Brain()
    spoken = []
    def mock_speak(text):
        spoken.append(text)

    def mock_listen(timeout=None):
        return "হ্যাঁ, পাঠিয়ে দাও" # Yes

    call = MagicMock()
    call.name = "send_email"
    call.args = {"to": "someone@example.com", "subject": "Test", "body": "Body"}

    with patch("tools.email_tool.EmailManager.send_email", return_value={"done": True, "to": "someone@example.com", "subject": "Test"}):
        res = brain._run_tool(call, mock_speak, mock_listen)
        assert res.get("done") is True
        assert res.get("to") == "someone@example.com"
