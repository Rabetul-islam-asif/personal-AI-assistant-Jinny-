# Technical Design: Google Classroom Tool for Project Jini

**Date:** 2026-11-06  
**Status:** Approved for Implementation  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Google Classroom Announcements, Deadlines, and Online Class Detection  

---

## 1. Overview & Objective

The Google Classroom Tool equips Jini with the capability to autonomously monitor enrolled Google Classroom courses for academic deadlines, homework/assignments, teacher announcements, and online class links (Google Meet / Zoom).

When summoned via voice (*"Hey Jini"*) or hotkey (`Ctrl + Alt + J`), the user can ask questions in Bengali or English such as:
- *"আমার ক্লাসরুমে কোনো নতুন অ্যাসাইনমেন্ট বা ডেডলাইন আছে কি?"* (Are there any new assignments or deadlines?)
- *"আজ বা কাল কি কোনো অনলাইন ক্লাস আছে?"* (Are there any online classes today or tomorrow?)
- *"ফিজিক্স ক্লাসের নতুন নোটিশ কী?"* (What is the new announcement in Physics?)

Jini queries the official Google Classroom API, analyzes and filters coursework submissions, extracts critical announcements and video call links, and speaks a natural, concise 1–2 sentence summary in Bengali with synchronized on-screen subtitles.

---

## 2. Architecture & Data Flow

```
                      +-----------------------------------+
                      |         User Voice / Hotkey       |
                      +-----------------+-----------------+
                                        |
                                        v
                      +-----------------+-----------------+
                      |     Jini Brain (Gemini 3.5 Flash) |
                      +-----------------+-----------------+
                                        |
               (Function Call: tool_check_classroom_deadlines)
                                        |
                                        v
+---------------------------------------+---------------------------------------+
|                       tools/classroom_tool.py                                 |
|                                                                               |
|  1. Authenticate with token_classroom.json (Auto-refresh on expiration)      |
|  2. courses().list(studentId='me', courseStates=['ACTIVE'])                   |
|  3. courseWork().list() -> Filter dueDate within N days                       |
|  4. studentSubmissions().list() -> Exclude 'TURNED_IN' / 'RETURNED'           |
|  5. announcements().list() -> Extract Google Meet / Zoom links from materials |
+---------------------------------------+---------------------------------------+
                                        |
                          (Structured JSON Results)
                                        |
                                        v
                      +-----------------+-----------------+
                      | Gemini 3.5 Flash Bengali Persona  |
                      |   Generates concise Bengali reply |
                      +-----------------+-----------------+
                                        |
                                        v
                      +-----------------+-----------------+
                      | Jini Overlay + Edge-TTS Voice Out |
                      |    (talking.webm + audio playback)|
                      +-----------------------------------+
```

---

## 3. Detailed Component Specifications

### 3.1 Dependencies
The feature requires the standard Google API client packages:
```txt
google-api-python-client>=2.150.0
google-auth-httplib2>=0.2.0
google-auth-oauthlib>=1.2.0
```
These will be added to `download/Jini-Assistant/requirements.txt` and checked by `doctor.py`.

### 3.2 Authentication & Security Architecture
* **OAuth 2.0 Scopes (Read-only):**
  * `https://www.googleapis.com/auth/classroom.courses.readonly`
  * `https://www.googleapis.com/auth/classroom.announcements.readonly`
  * `https://www.googleapis.com/auth/classroom.coursework.students.readonly`
* **Credential Files:**
  * `credentials_classroom.json`: Downloaded OAuth 2.0 Client ID (Desktop Application) from Google Cloud Console.
  * `token_classroom.json`: Generated upon first authorization, containing access token and long-lived refresh token.
  * Both files are explicitly added to `.gitignore` and never committed.
* **Auto-refresh Lifecycle:**
  * When tokens expire (every 60 minutes), `google.auth.transport.requests.Request()` automatically refreshes the token in memory and updates `token_classroom.json` without prompting the user.

### 3.3 Module: `tools/classroom_tool.py`

#### Class `ClassroomManager`
* **`__init__(base_dir: str)`**: Resolves paths to `credentials_classroom.json` and `token_classroom.json`.
* **`is_configured() -> bool`**: Returns `True` if `token_classroom.json` or `credentials_classroom.json` exists.
* **`get_service()`**: Returns authenticated Resource object for Classroom v1 API.
* **`get_upcoming_deadlines(days_ahead: int = 7) -> list[dict]`**:
  * Lists active courses where the user is enrolled.
  * Queries `courses().courseWork().list(courseId, courseWorkStates=['PUBLISHED'])`.
  * Computes due datetime from `dueDate` (year, month, day) and `dueTime` (hours, minutes).
  * Queries `studentSubmissions().list(courseId, courseWorkId)` for the current user.
  * Skips assignments whose submission state is `TURNED_IN` or `RETURNED`.
  * Returns list of pending assignments sorted chronologically by due date.
* **`get_recent_announcements(course_name: str = "", limit: int = 5) -> list[dict]`**:
  * Queries `courses().announcements().list(courseId)`.
  * Inspects `materials` array for `link.url` matching `meet.google.com` or `zoom.us`.
  * Flags entries with online class links.
  * Returns structured list with `course_name`, `text`, `creation_time`, and `meeting_links`.

#### Exposed Tools for Gemini 3.5 Flash
```python
def tool_check_classroom_deadlines(days_ahead: int = 7) -> dict:
    """Check Google Classroom for pending homework, coursework, and assignments due soon."""
    ...

def tool_get_classroom_announcements(course_name: str = "", limit: int = 3) -> dict:
    """Check Google Classroom for recent announcements, teacher notices, and online class/meeting links."""
    ...
```

### 3.4 Setup Utility: `tools/setup_classroom.py`
A standalone interactive script for first-time onboarding:
1. Detects `credentials_classroom.json`. If missing, prints step-by-step instructions for getting one from Google Cloud Console (APIs & Services > Credentials > Desktop App).
2. Runs `InstalledAppFlow.from_client_secrets_file(..., SCOPES).run_local_server(port=0)`.
3. Opens the system browser for one-click authorization.
4. Generates and validates `token_classroom.json`.
5. Performs a live test fetch of courses and prints confirmation.

### 3.5 Integration in `jini_assistant.py`
* Import `tool_check_classroom_deadlines` and `tool_get_classroom_announcements` from `tools.classroom_tool`.
* Add them to `TOOL_FUNCTIONS` and `TOOLS` dictionary.
* Append context instructions to `SYSTEM_PROMPT`:
  > *"When reporting Google Classroom deadlines or notices, mention the course name, assignment title, and exact due day/time in clean, conversational Bengali. Prioritize unsubmitted work."*

---

## 4. Error Handling & Edge Cases

| Scenario | Behavior |
|---|---|
| `token_classroom.json` not yet set up | Tool returns `{"configured": False, "instructions": "..."}`. Jini politely tells the user: *"আকা, গুগল ক্লাসরুম এখনো সংযুক্ত করা হয়নি। tools/setup_classroom.py চালিয়ে সংযোগ করে নিন।"* |
| No active enrolled courses | Returns `{"courses": 0}`. Jini says: *"আকা, কোনো সক্রিয় ক্লাসরুম কোর্স খুঁজে পাওয়া যায়নি।"* |
| No pending assignments in next N days | Returns `{"count": 0}`. Jini says: *"আকা, আগামী কয়েকদিনের মধ্যে কোনো বাকি অ্যাসাইনমেন্ট নেই! আপনি সব কাজ শেষ করেছেন।"* |
| Google API Rate Limit / Network down | Caught gracefully; Jini falls back to standard polite offline/error speech without crashing overlay. |

---

## 5. Verification Plan

1. **Unit & Mock Test (`test_classroom_mock.py`):**
   * Verifies filtering of `TURNED_IN` assignments.
   * Verifies sorting by `dueDate` and `dueTime`.
   * Verifies detection of Google Meet URLs in announcement materials.
2. **Setup Script Verification:**
   * Run `python tools/setup_classroom.py` with mock/real credentials.
3. **End-to-End Brain Test:**
   * Invoke `Brain().ask("আমার ক্লাসরুমে কী কী অ্যাসাইনমেন্ট বাকি আছে?", ...)` and confirm Bengali conversational reply.
