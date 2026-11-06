import pytest
from unittest.mock import patch, MagicMock
from tools.routine_tool import RoutineManager, tool_get_today_class_schedule, tool_check_class_changes


def test_routine_manager_load():
    mgr = RoutineManager()
    assert mgr.is_configured() is True
    assert mgr.data["batch"] == "83B"
    saturday_classes = mgr.get_classes_for_day("Saturday")
    assert len(saturday_classes) == 4
    assert saturday_classes[0]["code"] == "0611CSE327"
    assert saturday_classes[0]["name"] == "MMES"


def test_routine_thursday_off():
    mgr = RoutineManager()
    thu_classes = mgr.get_classes_for_day("Thursday")
    assert len(thu_classes) == 0


def test_cross_reference_cancellation():
    mgr = RoutineManager()
    sunday_classes = mgr.get_classes_for_day("Sunday")
    assert len(sunday_classes) == 3

    mock_notices = [
        {
            "sender": "CR Farhan",
            "text": "Notice: Tomorrow's OS Sessional class cancelled by NS sir.",
            "category": "schedule",
            "links": [],
        }
    ]

    with patch("tools.messenger_tool.tool_get_class_messenger_updates", return_value={"done": True, "updates": mock_notices}):
        with patch("tools.classroom_tool.tool_get_classroom_announcements", return_value={"done": True, "announcements": []}):
            annotated, changes = mgr.cross_reference_changes("Sunday", sunday_classes)
            assert len(changes) >= 1
            os_class = next(c for c in annotated if "314" in c["code"] or "OS" in c["name"])
            assert os_class["status"] == "CANCELLED"
            assert "cancelled" in changes[0]["change"].lower()


def test_tool_get_today_class_schedule():
    with patch.object(RoutineManager, "get_today_schedule", return_value={"done": True, "day": "Sunday", "class_count": 3}):
        res = tool_get_today_class_schedule(day="Sunday")
        assert res.get("done") is True
        assert res.get("class_count") == 3
