import pytest
import jini_assistant

def test_classroom_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_check_classroom_deadlines" in tool_names
    assert "tool_get_classroom_announcements" in tool_names
    assert "check_classroom_deadlines" in jini_assistant.TOOLS
