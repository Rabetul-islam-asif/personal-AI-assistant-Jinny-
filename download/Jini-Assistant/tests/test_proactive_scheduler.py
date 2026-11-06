import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime, timedelta
from tools.proactive_scheduler import (
    ProactiveScheduler,
    tool_set_voice_reminder,
    tool_get_active_reminders,
    tool_check_upcoming_departure_alerts,
)


def test_set_and_get_reminder():
    sched = ProactiveScheduler()
    res = sched.add_reminder(time_str="19:30", message="Study OS Sessional")
    assert res.get("done") is True
    active = sched.get_reminders()
    assert len(active) >= 1
    assert any(r["time"] == "19:30" for r in active)


def test_class_departure_check():
    sched = ProactiveScheduler()
    # Mock a class starting in 45 minutes
    target_time = (datetime.now() + timedelta(minutes=45)).strftime("%H:%M")
    mock_classes = [
        {
            "code": "0611CSE314",
            "name": "OS Sess.",
            "room": "A/MCL D",
            "start": target_time,
            "end": "12:00",
            "status": "SCHEDULED",
        }
    ]

    with patch("tools.routine_tool.tool_get_today_class_schedule", return_value={"done": True, "is_off_day": False, "classes": mock_classes}):
        alerts = sched.check_departure_alerts()
        assert len(alerts) >= 1
        assert "OS Sess." in alerts[0]["message"]
        assert "A/MCL D" in alerts[0]["message"]


def test_tool_set_voice_reminder():
    res = tool_set_voice_reminder(time_hh_mm="20:00", reminder_message="Project meeting")
    assert res.get("done") is True
    assert "20:00" in res.get("summary", "")
