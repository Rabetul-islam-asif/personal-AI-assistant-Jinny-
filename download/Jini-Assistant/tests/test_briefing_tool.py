import pytest
from unittest.mock import patch, MagicMock
from tools.briefing_tool import tool_get_all_today_updates, BriefingManager


def test_briefing_manager_aggregate():
    mgr = BriefingManager()
    with patch("tools.classroom_tool.tool_check_classroom_deadlines", return_value={"done": True, "count": 1, "deadlines": [{"title": "AI Assignment", "due_date": "Tomorrow"}]}):
        with patch("tools.email_tool.tool_read_unread_emails", return_value={"done": True, "count": 2, "emails": [{"from": "Prof", "subject": "Exam"}]}):
            with patch("tools.messenger_tool.tool_get_class_messenger_updates", return_value={"done": True, "count": 1, "updates": [{"sender": "CR", "text": "Lab at 2PM"}]}):
                with patch("tools.linkedin_tool.tool_get_linkedin_status", return_value={"connected": True, "name": "Asif"}):
                    briefing = mgr.collect_all_updates()
                    assert briefing.get("done") is True
                    assert "classroom" in briefing
                    assert "email" in briefing
                    assert "messenger" in briefing
                    assert "linkedin" in briefing
                    assert len(briefing.get("highlights", [])) >= 3


def test_tool_get_all_today_updates():
    with patch.object(BriefingManager, "collect_all_updates", return_value={"done": True, "status": "ok", "highlights": ["Update 1"]}):
        res = tool_get_all_today_updates()
        assert res.get("done") is True
        assert "highlights" in res
