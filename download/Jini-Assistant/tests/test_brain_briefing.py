import pytest
import jini_assistant
from unittest.mock import MagicMock, patch


def test_briefing_tool_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_get_all_today_updates" in tool_names
    assert "get_all_today_updates" in jini_assistant.TOOLS


def test_run_briefing_tool():
    brain = jini_assistant.Brain()
    call = MagicMock()
    call.name = "get_all_today_updates"
    call.args = {"include_sources": "all"}

    with patch("tools.briefing_tool.tool_get_all_today_updates", return_value={"done": True, "highlights": ["1 update"]}):
        res = brain._run_tool(call, lambda t: None, lambda **k: None)
        assert res.get("done") is True
        assert "highlights" in res
