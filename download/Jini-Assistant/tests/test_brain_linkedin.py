import pytest
from unittest.mock import MagicMock, patch
import jini_assistant


def test_linkedin_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_draft_linkedin_post" in tool_names
    assert "tool_publish_linkedin_post" in tool_names
    assert "tool_get_linkedin_status" in tool_names
    assert "draft_linkedin_post" in jini_assistant.TOOLS
    assert "publish_linkedin_post" in jini_assistant.TOOLS
    assert "get_linkedin_status" in jini_assistant.TOOLS


def test_publish_linkedin_in_confirmed_actions():
    assert (
        "publish_linkedin_post" in jini_assistant.CONFIRMED_ACTIONS
        or "tool_publish_linkedin_post" in jini_assistant.CONFIRMED_ACTIONS
    )


def test_publish_linkedin_confirmation_cancelled():
    brain = jini_assistant.Brain()
    spoken = []

    def mock_speak(text):
        spoken.append(text)

    def mock_listen(timeout=None):
        return "না, পোস্ট কোরো না"  # No

    call = MagicMock()
    call.name = "publish_linkedin_post"
    call.args = {"content": "Excited to share my project!"}

    res = brain._run_tool(call, mock_speak, mock_listen)
    assert res.get("done") is False
    assert res.get("cancelled") == "user did not confirm"
    assert len(spoken) == 2  # confirm prompt, then cancelled message


def test_publish_linkedin_confirmation_accepted():
    brain = jini_assistant.Brain()
    spoken = []

    def mock_speak(text):
        spoken.append(text)

    def mock_listen(timeout=None):
        return "হ্যাঁ, পোস্ট করে দাও"  # Yes

    call = MagicMock()
    call.name = "publish_linkedin_post"
    call.args = {"content": "Excited to share my project!"}

    with patch(
        "tools.linkedin_tool.LinkedInManager.publish_post",
        return_value={"done": True, "post_urn": "urn:li:share:12345"},
    ):
        res = brain._run_tool(call, mock_speak, mock_listen)
        assert res.get("done") is True
        assert res.get("post_urn") == "urn:li:share:12345"
