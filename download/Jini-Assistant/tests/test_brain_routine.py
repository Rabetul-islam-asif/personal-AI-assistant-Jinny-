import pytest
import jini_assistant
from unittest.mock import MagicMock


def test_routine_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_get_today_class_schedule" in tool_names
    assert "tool_check_class_changes" in tool_names
    assert "get_today_class_schedule" in jini_assistant.TOOLS
    assert "check_class_changes" in jini_assistant.TOOLS


def test_run_routine_tool_saturday():
    brain = jini_assistant.Brain()
    call = MagicMock()
    call.name = "get_today_class_schedule"
    call.args = {"day": "Saturday"}

    res = brain._run_tool(call, lambda t: None, lambda **k: None)
    assert res.get("done") is True
    assert res.get("day") == "Saturday"
    assert res.get("class_count") == 4
    assert res.get("university") == "Stamford University Bangladesh"


def test_run_routine_tool_friday_off():
    brain = jini_assistant.Brain()
    call = MagicMock()
    call.name = "get_today_class_schedule"
    call.args = {"day": "Friday"}

    res = brain._run_tool(call, lambda t: None, lambda **k: None)
    assert res.get("done") is True
    assert res.get("day") == "Friday"
    assert res.get("is_off_day") is True
    assert res.get("class_count") == 0
