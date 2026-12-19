import datetime
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN_PATH = os.path.join(BASE_DIR, "token_classroom.json")
CREDENTIALS_PATH = os.path.join(BASE_DIR, "credentials_classroom.json")
SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
]


class ClassroomManager:
    def __init__(self, base_dir: str = BASE_DIR):
        self.base_dir = base_dir
        self.token_path = os.path.join(base_dir, "token_classroom.json")
        self.credentials_path = os.path.join(base_dir, "credentials_classroom.json")
        self._service = None

    def is_configured(self) -> bool:
        return os.path.exists(self.token_path)

    def get_service(self):
        if self._service is not None:
            return self._service
        if not self.is_configured():
            return None
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            with open(self.token_path, "w", encoding="utf-8") as token_file:
                token_file.write(creds.to_json())
        self._service = build("classroom", "v1", credentials=creds)
        return self._service

    def filter_pending_coursework(
        self,
        course_name,
        coursework_items,
        submissions_map,
        target_year,
        target_month,
        target_day,
        days_ahead,
    ):
        now = datetime.datetime(target_year, target_month, target_day)
        # days_ahead=0 means "due today" (through 23:59:59 local time), not midnight 00:00.
        if int(days_ahead) <= 0:
            limit = now.replace(hour=23, minute=59, second=59)
        else:
            limit = (now + datetime.timedelta(days=int(days_ahead))).replace(hour=23, minute=59, second=59)
        pending = []

        for cw in coursework_items:
            cw_id = cw.get("id")
            subs = submissions_map.get(cw_id, [])
            if any(s.get("state") in ("TURNED_IN", "RETURNED") for s in subs):
                continue

            due_d = cw.get("dueDate")
            if not due_d:
                continue
            due_t = cw.get("dueTime", {})
            due_dt = datetime.datetime(
                due_d.get("year", target_year),
                due_d.get("month", 1),
                due_d.get("day", 1),
                due_t.get("hours", 23),
                due_t.get("minutes", 59),
            )

            if now <= due_dt <= limit:
                pending.append({
                    "course": course_name,
                    "title": cw.get("title", "Untitled"),
                    "due_date": due_dt.strftime("%Y-%m-%d %H:%M"),
                    "points": cw.get("maxPoints", 100),
                })

        pending.sort(key=lambda x: x["due_date"])
        return pending

    def parse_announcements(self, course_name, items):
        parsed = []
        meet_re = re.compile(
            r"(https?://(?:meet\.google\.com/[a-z-]+|zoom\.us/[a-z0-9/?=]+))",
            re.IGNORECASE,
        )

        for a in items:
            text = a.get("text", "")
            links = []
            for m in a.get("materials", []):
                link_url = m.get("link", {}).get("url")
                if link_url:
                    links.append(link_url)
            found_in_text = meet_re.findall(text)
            all_links = list(set(links + found_in_text))
            has_meet = any("meet.google.com" in link or "zoom.us" in link for link in all_links)

            parsed.append({
                "course": course_name,
                "text": text[:300],
                "creation_time": a.get("creationTime", ""),
                "has_meeting_link": has_meet,
                "meeting_links": [
                    link for link in all_links if "meet.google" in link or "zoom.us" in link
                ],
            })
        return parsed

    def fetch_all_deadlines(self, days_ahead: int = 7) -> list[dict]:
        service = self.get_service()
        if not service:
            return []
        courses_res = (
            service.courses().list(studentId="me", courseStates=["ACTIVE"]).execute()
        )
        courses = courses_res.get("courses", [])
        all_deadlines = []
        now = datetime.datetime.now()

        for c in courses:
            c_id = c["id"]
            c_name = c["name"]
            cw_res = (
                service.courses()
                .courseWork()
                .list(courseId=c_id, courseWorkStates=["PUBLISHED"])
                .execute()
            )
            cw_list = cw_res.get("courseWork", [])
            subs_map = {}
            for cw in cw_list:
                cw_id = cw["id"]
                sub_res = (
                    service.courses()
                    .courseWork()
                    .studentSubmissions()
                    .list(courseId=c_id, courseWorkId=cw_id, userId="me")
                    .execute()
                )
                subs_map[cw_id] = sub_res.get("studentSubmissions", [])
            items = self.filter_pending_coursework(
                c_name, cw_list, subs_map, now.year, now.month, now.day, days_ahead
            )
            all_deadlines.extend(items)

        all_deadlines.sort(key=lambda x: x["due_date"])
        return all_deadlines

    def fetch_recent_announcements(
        self, course_filter: str = "", limit: int = 3
    ) -> list[dict]:
        service = self.get_service()
        if not service:
            return []
        courses_res = (
            service.courses().list(studentId="me", courseStates=["ACTIVE"]).execute()
        )
        courses = courses_res.get("courses", [])
        announcements = []

        for c in courses:
            c_name = c["name"]
            if course_filter and course_filter.lower() not in c_name.lower():
                continue
            ann_res = (
                service.courses()
                .announcements()
                .list(courseId=c["id"], pageSize=limit)
                .execute()
            )
            items = self.parse_announcements(
                c_name, ann_res.get("announcements", [])
            )
            announcements.extend(items)

        return announcements[: limit * 3]


_manager = ClassroomManager()


def tool_check_classroom_deadlines(days_ahead: int = 7) -> dict:
    """Check Google Classroom for pending homework, coursework, and assignments due soon."""
    if not _manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "why": (
                "Google Classroom is not configured yet. Run tools/setup_classroom.py"
                " to connect your Google account."
            ),
        }
    try:
        deadlines = _manager.fetch_all_deadlines(days_ahead=days_ahead)
        return {
            "done": True,
            "count": len(deadlines),
            "deadlines": deadlines,
            "note": (
                f"Found {len(deadlines)} unsubmitted assignments due in the"
                f" next {days_ahead} days."
            ),
        }
    except Exception as e:
        return {"done": False, "error": str(e)}


def tool_get_classroom_announcements(course_name: str = "", limit: int = 3) -> dict:
    """Check Google Classroom for recent announcements, teacher notices, and online class/meeting links."""
    if not _manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "why": (
                "Google Classroom is not configured yet. Run tools/setup_classroom.py"
                " to connect your Google account."
            ),
        }
    try:
        ann = _manager.fetch_recent_announcements(
            course_filter=course_name, limit=limit
        )
        return {"done": True, "count": len(ann), "announcements": ann}
    except Exception as e:
        return {"done": False, "error": str(e)}
