# LinkedIn Creator & Publisher Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate a LinkedIn Creator & Publisher tool into Project Jini to draft professional updates and publish directly to the user's LinkedIn profile via the REST API, guarded by Jini's spoken confirmation gate.

**Architecture:** A native module (`tools/linkedin_tool.py`) interacts with LinkedIn's modern REST API (`/rest/posts` and `/v2/userinfo`) using standard HTTP requests. It exposes `tool_draft_linkedin_post`, `tool_publish_linkedin_post`, and `tool_get_linkedin_status` to Gemini 3.5 Flash. `tool_publish_linkedin_post` is wired into Jini's confirmation gate (`CONFIRMED_ACTIONS`) so posts are never sent without an explicit spoken "হ্যাঁ" from the master.

**Tech Stack:** Python 3.13 (`urllib.request` / `requests`), `google-genai` (Gemini 3.5 Flash), `pytest`.

---

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- Minimal dependencies (`requests` or standard library `urllib.request`).
- `LINKEDIN_ACCESS_TOKEN` and `LINKEDIN_PERSON_URN` must reside exclusively in `.env`.
- `tool_publish_linkedin_post` MUST be registered in `CONFIRMED_ACTIONS`.
- Responses in Bengali addressing the user as "আকা".

---

### Task 1: Implement LinkedInManager and Core Tools (`tools/linkedin_tool.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/linkedin_tool.py`
- Create: `download/Jini-Assistant/tests/test_linkedin_tool.py`

**Interfaces:**
- Consumes: `os.environ.get("LINKEDIN_ACCESS_TOKEN")`, `os.environ.get("LINKEDIN_PERSON_URN")`
- Produces:
  - `LinkedInManager.is_configured() -> bool`
  - `LinkedInManager.get_profile_status() -> dict`
  - `LinkedInManager.resolve_author_urn() -> str`
  - `LinkedInManager.publish_post(commentary: str, visibility: str) -> dict`
  - `tool_draft_linkedin_post(topic: str, tone: str, language: str) -> dict`
  - `tool_publish_linkedin_post(content: str, visibility: str) -> dict`
  - `tool_get_linkedin_status() -> dict`

- [ ] **Step 1: Write unit tests for LinkedInManager and tools**

```python
# download/Jini-Assistant/tests/test_linkedin_tool.py
import pytest
from unittest.mock import patch, MagicMock
from tools.linkedin_tool import (
    LinkedInManager,
    tool_draft_linkedin_post,
    tool_publish_linkedin_post,
    tool_get_linkedin_status,
)

def test_linkedin_is_configured():
    mgr = LinkedInManager(access_token="test_token", person_urn="urn:li:person:123")
    assert mgr.is_configured() is True
    mgr_empty = LinkedInManager(access_token="", person_urn="")
    assert mgr_empty.is_configured() is False

def test_draft_linkedin_post():
    res = tool_draft_linkedin_post(topic="AI Desktop Assistant in Python", tone="enthusiastic")
    assert res.get("done") is True
    assert "draft" in res
    assert len(res["draft"]) > 20
    assert "#" in res["draft"]

def test_publish_linkedin_post_unconfigured():
    with patch.object(LinkedInManager, "is_configured", return_value=False):
        res = tool_publish_linkedin_post(content="Test post")
        assert res.get("done") is False
        assert res.get("configured") is False

def test_publish_linkedin_post_success():
    mgr = LinkedInManager(access_token="valid_token", person_urn="urn:li:person:12345")
    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.headers = {"x-restli-id": "urn:li:share:987654321"}
    mock_resp.json.return_value = {}

    with patch("requests.post", return_value=mock_resp):
        res = mgr.publish_post("Excited to share my project!")
        assert res.get("done") is True
        assert res.get("post_urn") == "urn:li:share:987654321"
```

- [ ] **Step 2: Implement `tools/linkedin_tool.py`**
- [ ] **Step 3: Run pytest to verify Task 1 passes**
- [ ] **Step 4: Commit Task 1**

---

### Task 2: Implement Setup & Onboarding Wizard (`tools/setup_linkedin.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/setup_linkedin.py`
- Create: `download/Jini-Assistant/tests/test_setup_linkedin.py`

**Interfaces:**
- Validates user input token against `https://api.linkedin.com/v2/userinfo`
- Writes `LINKEDIN_ACCESS_TOKEN` and `LINKEDIN_PERSON_URN` to `.env`

- [ ] **Step 1: Write unit tests for `setup_linkedin.py`**
- [ ] **Step 2: Implement `setup_linkedin.py`**
- [ ] **Step 3: Run pytest to verify Task 2 passes**
- [ ] **Step 4: Commit Task 2**

---

### Task 3: Register LinkedIn Tools in Brain & Confirmation Gate (`jini_assistant.py`)

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_brain_linkedin.py`

**Interfaces:**
- Add LinkedIn instructions to `SYSTEM_PROMPT`
- Import `tool_draft_linkedin_post`, `tool_publish_linkedin_post`, `tool_get_linkedin_status`
- Register in `TOOL_FUNCTIONS` and `TOOLS`
- Add `"publish_linkedin_post"` and `"tool_publish_linkedin_post"` to `CONFIRMED_ACTIONS`
- Test spoken confirmation gate: saying "না" cancels post, saying "হ্যাঁ" publishes post

- [ ] **Step 1: Write unit tests in `tests/test_brain_linkedin.py`**
- [ ] **Step 2: Update `jini_assistant.py`**
- [ ] **Step 3: Run pytest to verify Task 3 passes**
- [ ] **Step 4: Commit Task 3**

---

### Task 4: Full Subsystem Integration Suite (#11)

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

- [ ] **Step 1: Add `test_linkedin_integration` as check #11 in `test_all_subsystems.py`**
- [ ] **Step 2: Run full subsystem verification (11/11 PASS)**
- [ ] **Step 3: Run full pytest suite**
- [ ] **Step 4: Commit and merge feature branch into `main`**
