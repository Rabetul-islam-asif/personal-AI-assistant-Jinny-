import pytest
from tools.classroom_tool import ClassroomManager

def test_filter_unsubmitted_deadlines():
    mgr = ClassroomManager(base_dir=".")

    # Mock coursework
    coursework = [
        {
            "id": "cw1",
            "title": "Algorithms HW 1",
            "dueDate": {"year": 2026, "month": 11, "day": 10},
            "dueTime": {"hours": 23, "minutes": 59}
        },
        {
            "id": "cw2",
            "title": "Essay 1",
            "dueDate": {"year": 2026, "month": 11, "day": 8},
            "dueTime": {"hours": 17, "minutes": 0}
        }
    ]
    # Mock submissions: cw1 is unsubmitted, cw2 is TURNED_IN
    submissions_cw1 = [{"state": "NEW"}]
    submissions_cw2 = [{"state": "TURNED_IN"}]

    deadlines = mgr.filter_pending_coursework(
        course_name="Computer Science 101",
        coursework_items=coursework,
        submissions_map={"cw1": submissions_cw1, "cw2": submissions_cw2},
        target_year=2026, target_month=11, target_day=6, days_ahead=7
    )
    assert len(deadlines) == 1
    assert deadlines[0]["title"] == "Algorithms HW 1"
    assert deadlines[0]["due_date"] == "2026-11-10 23:59"

def test_extract_online_meeting_links():
    mgr = ClassroomManager(base_dir=".")
    announcements = [
        {
            "id": "a1",
            "text": "Tomorrow class will be online at 10 AM",
            "creationTime": "2026-11-06T08:00:00Z",
            "materials": [
                {"link": {"url": "https://meet.google.com/abc-defg-hij", "title": "Class Meet Link"}}
            ]
        }
    ]
    parsed = mgr.parse_announcements("Physics", announcements)
    assert len(parsed) == 1
    assert parsed[0]["has_meeting_link"] is True
    assert "https://meet.google.com/abc-defg-hij" in parsed[0]["meeting_links"]
