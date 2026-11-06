import os
import pytest
import jini_assistant
from unittest.mock import MagicMock


def test_academic_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_generate_lab_report" in tool_names
    assert "tool_set_voice_reminder" in tool_names
    assert "tool_get_active_reminders" in tool_names
    assert "generate_lab_report" in jini_assistant.TOOLS
    assert "set_voice_reminder" in jini_assistant.TOOLS


def test_run_generate_lab_report_tool():
    brain = jini_assistant.Brain()
    call = MagicMock()
    call.name = "generate_lab_report"
    call.args = {
        "course": "OS Lab",
        "experiment_title": "Process Synchronization with Mutex",
    }

    res = brain._run_tool(call, lambda t: None, lambda **k: None)
    assert res.get("done") is True
    docx_path = res.get("docx_path")
    assert docx_path and os.path.exists(docx_path)
    assert os.path.getsize(docx_path) > 1000
