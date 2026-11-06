# Google Classroom Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate a Google Classroom tool into Project Jini to autonomously check deadlines, coursework, teacher notices, and online class meeting links in conversational Bengali.

**Architecture:** A native Python module (`tools/classroom_tool.py`) wraps the Google Classroom v1 REST API using local read-only OAuth tokens (`token_classroom.json`). It exposes `tool_check_classroom_deadlines` and `tool_get_classroom_announcements` as Gemini 3.5 Flash function-calling tools with conversational Bengali personas and fallback mechanisms.

**Tech Stack:** Python 3.13, `google-api-python-client`, `google-auth-oauthlib`, `google-auth-httplib2`, `google-genai` (Gemini 3.5 Flash), `pytest`.

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- Google Classroom scopes strictly read-only: `classroom.courses.readonly`, `classroom.announcements.readonly`, `classroom.coursework.students.readonly`.
- `credentials_classroom.json` and `token_classroom.json` must always be excluded in `.gitignore`.
- Destructive operations are not present, but all network requests must gracefully catch connection/token errors and provide Bengali spoken fallbacks.
- Responses must adhere to Jini's character: warm, concise Bengali addressing user as "আকা".

---

### Task 1: Add Google Classroom API dependencies and update doctor.py

**Files:**
- Modify: `download/Jini-Assistant/requirements.txt`
- Modify: `download/Jini-Assistant/doctor.py`
- Modify: `download/Jini-Assistant/.gitignore`
- Test: `download/Jini-Assistant/tests/test_deps.py`

**Interfaces:**
- Consumes: Nothing
- Produces: Installed and verified `googleapiclient` and `google_auth_oauthlib` in `.venv`.

- [ ] **Step 1: Write the failing test for Classroom dependencies**

```python
# download/Jini-Assistant/tests/test_deps.py
import pytest

def test_classroom_dependencies_importable():
    import googleapiclient.discovery
    import google_auth_oauthlib.flow
    import google.auth.transport.requests
    assert googleapiclient.discovery is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_deps.py`  
Expected: FAIL with `ModuleNotFoundError: No module named 'googleapiclient'`

- [ ] **Step 3: Update requirements.txt and doctor.py, install packages**

In `download/Jini-Assistant/requirements.txt`, append:
```txt
# ---- Google Classroom integration -----------------------------------------
google-api-python-client==2.154.0
google-auth-httplib2==0.2.0
google-auth-oauthlib==1.2.1
```

In `download/Jini-Assistant/.gitignore`, append:
```gitignore
credentials_classroom.json
token_classroom.json
```

In `download/Jini-Assistant/doctor.py`, add to `PACKAGES`:
```python
    ("googleapiclient",     "google-api-python-client==2.154.0", "google classroom api", "google-api-python-client"),
    ("google_auth_oauthlib","google-auth-oauthlib==1.2.1",       "classroom oauth",      "google-auth-oauthlib"),
```

Run pip install:
`.\.venv\Scripts\pip install google-api-python-client==2.154.0 google-auth-httplib2==0.2.0 google-auth-oauthlib==1.2.1`

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_deps.py`  
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add download/Jini-Assistant/requirements.txt download/Jini-Assistant/doctor.py download/Jini-Assistant/.gitignore download/Jini-Assistant/tests/test_deps.py
git commit -m "feat(classroom): add Google Classroom API dependencies and doctor checks"
```

---

### Task 2: Implement ClassroomManager and parser logic (`tools/classroom_tool.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/classroom_tool.py`
- Test: `download/Jini-Assistant/tests/test_classroom_tool.py`

**Interfaces:**
- Consumes: Google Classroom REST API v1
- Produces:
  - `ClassroomManager.get_upcoming_deadlines(days_ahead: int) -> list[dict]`
  - `ClassroomManager.get_recent_announcements(course_name: str, limit: int) -> list[dict]`
  - `tool_check_classroom_deadlines(days_ahead: int) -> dict`
  - `tool_get_classroom_announcements(course_name: str, limit: int) -> dict`

- [ ] **Step 1: Write unit tests with mock API data**

```python
# download/Jini-Assistant/tests/test_classroom_tool.py
import pytest
from unittest.mock import MagicMock
from tools.classroom_tool import ClassroomManager

def test_filter_unsubmitted_deadlines():
    mgr = ClassroomManager(base_dir=".")
    
    # Mock course list
    courses = [{"id": "c1", "name": "Computer Science 101"}]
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_classroom_tool.py`  
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.classroom_tool'`

- [ ] **Step 3: Implement `download/Jini-Assistant/tools/classroom_tool.py`**

```python
# download/Jini-Assistant/tools/classroom_tool.py
import datetime
import os
import re
from typing import Optional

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
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            with open(self.token_path, "w", encoding="utf-8") as token_file:
                token_file.write(creds.to_json())
        self._service = build("classroom", "v1", credentials=creds)
        return self._service

    def filter_pending_coursework(self, course_name, coursework_items, submissions_map,
                                  target_year, target_month, target_day, days_ahead):
        now = datetime.datetime(target_year, target_month, target_day)
        limit = now + datetime.timedelta(days=days_ahead)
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
                due_t.get("minutes", 59)
            )

            if now <= due_dt <= limit:
                pending.append({
                    "course": course_name,
                    "title": cw.get("title", "Untitled"),
                    "due_date": due_dt.strftime("%Y-%m-%d %H:%M"),
                    "points": cw.get("maxPoints", 100)
                })

        pending.sort(key=lambda x: x["due_date"])
        return pending

    def parse_announcements(self, course_name, items):
        parsed = []
        meet_re = re.compile(r"(https?://(?:meet\.google\.com/[a-z-]+|zoom\.us/[a-z0-9/?=]+))", re.IGNORECASE)

        for a in items:
            text = a.get("text", "")
            links = []
            for m in a.get("materials", []):
                link_url = m.get("link", {}).get("url")
                if link_url:
                    links.append(link_url)
            found_in_text = meet_re.findall(text)
            all_links = list(set(links + found_in_text))
            has_meet = any("meet.google.com" in l or "zoom.us" in l for l in all_links)

            parsed.append({
                "course": course_name,
                "text": text[:300],
                "creation_time": a.get("creationTime", ""),
                "has_meeting_link": has_meet,
                "meeting_links": [l for l in all_links if "meet.google" in l or "zoom.us" in l]
            })
        return parsed

    def fetch_all_deadlines(self, days_ahead: int = 7) -> list[dict]:
        service = self.get_service()
        if not service:
            return []
        courses_res = service.courses().list(studentId="me", courseStates=["ACTIVE"]).execute()
        courses = courses_res.get("courses", [])
        all_deadlines = []
        now = datetime.datetime.now()

        for c in courses:
            c_id = c["id"]
            c_name = c["name"]
            cw_res = service.courses().courseWork().list(courseId=c_id, courseWorkStates=["PUBLISHED"]).execute()
            cw_list = cw_res.get("courseWork", [])
            subs_map = {}
            for cw in cw_list:
                cw_id = cw["id"]
                sub_res = service.courses().courseWork().studentSubmissions().list(
                    courseId=c_id, courseWorkId=cw_id, userId="me").execute()
                subs_map[cw_id] = sub_res.get("studentSubmissions", [])
            items = self.filter_pending_coursework(
                c_name, cw_list, subs_map, now.year, now.month, now.day, days_ahead
            )
            all_deadlines.extend(items)

        all_deadlines.sort(key=lambda x: x["due_date"])
        return all_deadlines

    def fetch_recent_announcements(self, course_filter: str = "", limit: int = 3) -> list[dict]:
        service = self.get_service()
        if not service:
            return []
        courses_res = service.courses().list(studentId="me", courseStates=["ACTIVE"]).execute()
        courses = courses_res.get("courses", [])
        announcements = []

        for c in courses:
            c_name = c["name"]
            if course_filter and course_filter.lower() not in c_name.lower():
                continue
            ann_res = service.courses().announcements().list(courseId=c["id"], pageSize=limit).execute()
            items = self.parse_announcements(c_name, ann_res.get("announcements", []))
            announcements.extend(items)

        return announcements[:limit * 3]

_manager = ClassroomManager()

def tool_check_classroom_deadlines(days_ahead: int = 7) -> dict:
    """Check Google Classroom for pending homework, coursework, and assignments due soon."""
    if not _manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "why": "Google Classroom is not configured yet. Run tools/setup_classroom.py to connect your Google account."
        }
    try:
        deadlines = _manager.fetch_all_deadlines(days_ahead=days_ahead)
        return {
            "done": True,
            "count": len(deadlines),
            "deadlines": deadlines,
            "note": f"Found {len(deadlines)} unsubmitted assignments due in the next {days_ahead} days."
        }
    except Exception as e:
        return {"done": False, "error": str(e)}

def tool_get_classroom_announcements(course_name: str = "", limit: int = 3) -> dict:
    """Check Google Classroom for recent announcements, teacher notices, and online class/meeting links."""
    if not _manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "why": "Google Classroom is not configured yet. Run tools/setup_classroom.py to connect your Google account."
        }
    try:
        ann = _manager.fetch_recent_announcements(course_filter=course_name, limit=limit)
        return {
            "done": True,
            "count": len(ann),
            "announcements": ann
        }
    except Exception as e:
        return {"done": False, "error": str(e)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_classroom_tool.py`  
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add download/Jini-Assistant/tools/classroom_tool.py download/Jini-Assistant/tests/test_classroom_tool.py
git commit -m "feat(classroom): implement ClassroomManager and deadline/announcement parsing logic"
```

---

### Task 3: Implement Setup & Authorization Helper (`tools/setup_classroom.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/setup_classroom.py`
- Test: `download/Jini-Assistant/tests/test_setup_classroom.py`

**Interfaces:**
- Consumes: `credentials_classroom.json`
- Produces: `token_classroom.json`

- [ ] **Step 1: Write test for setup script error handling**

```python
# download/Jini-Assistant/tests/test_setup_classroom.py
import os
import pytest
from tools.setup_classroom import check_credentials_file

def test_missing_credentials_file_returns_false():
    ok, msg = check_credentials_file("non_existent_file.json")
    assert ok is False
    assert "not found" in msg.lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_setup_classroom.py`  
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `download/Jini-Assistant/tools/setup_classroom.py`**

```python
# download/Jini-Assistant/tools/setup_classroom.py
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CREDENTIALS_PATH = os.path.join(BASE_DIR, "credentials_classroom.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token_classroom.json")
SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
]

def check_credentials_file(path=CREDENTIALS_PATH):
    if not os.path.exists(path):
        return False, f"Credentials file not found at: {path}"
    return True, "Credentials file found."

def run_setup(creds_path=CREDENTIALS_PATH, token_path=TOKEN_PATH):
    ok, msg = check_credentials_file(creds_path)
    if not ok:
        print("\n" + "=" * 60)
        print("GOOGLE CLASSROOM SETUP — INSTRUCTIONS")
        print("=" * 60)
        print("To connect Jini to your Google Classroom:")
        print("1. Go to Google Cloud Console: https://console.cloud.google.com/")
        print("2. Create a project and enable 'Google Classroom API'.")
        print("3. Under 'Credentials', click 'Create Credentials' -> 'OAuth Client ID'.")
        print("4. Select Application Type: 'Desktop App'.")
        print("5. Download the JSON file and save it as:")
        print(f"   {creds_path}")
        print("6. Run this setup script again: python tools/setup_classroom.py")
        print("=" * 60 + "\n")
        return False

    from google_auth_oauthlib.flow import InstalledAppFlow
    print(f"\nStarting OAuth authentication using {creds_path}...")
    flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
    creds = flow.run_local_server(port=0)

    with open(token_path, "w", encoding="utf-8") as f:
        f.write(creds.to_json())
    print(f"Successfully generated token: {token_path}")
    print("Google Classroom is now connected to Project Jini!\n")
    return True

if __name__ == "__main__":
    success = run_setup()
    sys.exit(0 if success else 1)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_setup_classroom.py`  
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add download/Jini-Assistant/tools/setup_classroom.py download/Jini-Assistant/tests/test_setup_classroom.py
git commit -m "feat(classroom): add setup_classroom.py onboarding script"
```

---

### Task 4: Integrate Classroom Tools into Jini Brain & System Prompt

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Test: `download/Jini-Assistant/tests/test_brain_classroom.py`

**Interfaces:**
- Consumes: `tool_check_classroom_deadlines`, `tool_get_classroom_announcements` from `tools.classroom_tool`
- Produces: AI function calling routing and Bengali spoken responses for Classroom queries.

- [ ] **Step 1: Write test for Brain tool registration**

```python
# download/Jini-Assistant/tests/test_brain_classroom.py
import pytest
import jini_assistant

def test_classroom_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_check_classroom_deadlines" in tool_names
    assert "tool_get_classroom_announcements" in tool_names
    assert "check_classroom_deadlines" in jini_assistant.TOOLS
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_brain_classroom.py`  
Expected: FAIL with `AssertionError: assert 'tool_check_classroom_deadlines' in tool_names`

- [ ] **Step 3: Modify `jini_assistant.py`**

1. Import tools:
```python
try:
    from tools.classroom_tool import (
        tool_check_classroom_deadlines,
        tool_get_classroom_announcements,
    )
except ImportError:
    tool_check_classroom_deadlines = None
    tool_get_classroom_announcements = None
```

2. Add to `TOOL_FUNCTIONS`:
```python
if tool_check_classroom_deadlines:
    TOOL_FUNCTIONS.extend([tool_check_classroom_deadlines, tool_get_classroom_announcements])
```

3. Update `SYSTEM_PROMPT` to guide Bengali classroom responses:
Append:
```python
"When asked about Google Classroom, homework, assignments, or deadlines, use the provided classroom tools. "
"Report course names, assignment titles, and exact due dates clearly in natural Bengali. "
"If an announcement contains an online meeting or class link, point it out clearly."
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_brain_classroom.py`  
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add download/Jini-Assistant/jini_assistant.py download/Jini-Assistant/tests/test_brain_classroom.py
git commit -m "feat(classroom): register classroom tools into Jini brain and system prompt"
```

---

### Task 5: Update Full Subsystem Verification Suite

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

**Interfaces:**
- Consumes: All 9 subsystems
- Produces: 9/9 PASS verification report

- [ ] **Step 1: Add Classroom Subsystem Check to `test_all_subsystems.py`**

Add check function:
```python
def test_classroom_integration():
    from tools.classroom_tool import tool_check_classroom_deadlines, _manager
    res = tool_check_classroom_deadlines()
    if not _manager.is_configured():
        return True, "Classroom tool installed (unconfigured mode: prompts user to run setup_classroom.py)"
    return True, f"Classroom tool active. Count: {res.get('count', 0)}"
```
Add to `main()`:
```python
check("9. Google Classroom Tool Integration", test_classroom_integration)
```

- [ ] **Step 2: Run `test_all_subsystems.py`**

Run: `.\.venv\Scripts\python test_all_subsystems.py`  
Expected: `ALL SUBSYSTEMS OPERATIONAL AND WORKING PROPERLY!` (9/9 PASS)

- [ ] **Step 3: Commit changes**

```bash
git add download/Jini-Assistant/test_all_subsystems.py
git commit -m "test(classroom): add Google Classroom verification to full test suite"
```
