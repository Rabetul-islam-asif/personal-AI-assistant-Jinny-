# Class Messenger Group Monitor Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate a Class Messenger Group Monitor tool into Project Jini to autonomously filter, extract, and brief the user on critical academic announcements (exams, schedule changes, assignment deadlines, meeting links) from their class Messenger group.

**Architecture:** A native Python module (`tools/messenger_tool.py`) implements a bilingual academic notice classifier (Bengali + English keyword & heuristic scoring) that ingests messages from a configured feed (`data/messenger_feed.json` or `.env` `MESSENGER_FEED_PATH`) or active window capture. It exposes `tool_get_class_messenger_updates` and `tool_summarize_messenger_announcements` to Gemini 3.5 Flash.

**Tech Stack:** Python 3.13 (`re`, `json`, `os`), `google-genai` (Gemini 3.5 Flash), `pytest`.

---

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- Zero extra external package dependencies required (standard library).
- Graceful fallbacks when unconfigured with sample notice generation.
- Spoken responses adhere to Jini's warm Bengali persona addressing user as "আকা".

---

### Task 1: Implement MessengerManager and Academic Classifier (`tools/messenger_tool.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/messenger_tool.py`
- Create: `download/Jini-Assistant/tests/test_messenger_tool.py`

**Interfaces:**
- Produces:
  - `MessengerManager.is_important_notice(text: str) -> tuple[bool, str, str]` (is_important, category, priority)
  - `MessengerManager.extract_links(text: str) -> list[str]`
  - `MessengerManager.load_messages() -> list[dict]`
  - `MessengerManager.get_important_updates(limit: int) -> list[dict]`
  - `tool_get_class_messenger_updates(limit: int, filter_important: bool) -> dict`
  - `tool_summarize_messenger_announcements(group_name: str) -> dict`

- [ ] **Step 1: Write unit tests for academic notice classification**
- [ ] **Step 2: Implement `tools/messenger_tool.py`**
- [ ] **Step 3: Run pytest to verify Task 1 passes**
- [ ] **Step 4: Commit Task 1**

---

### Task 2: Implement Setup Wizard & Sample Generator (`tools/setup_messenger.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/setup_messenger.py`
- Create: `download/Jini-Assistant/tests/test_setup_messenger.py`

**Interfaces:**
- Prompts user for class group name and feed path
- Writes configuration to `.env`
- Generates sample test notices in `data/messenger_feed.json`

- [ ] **Step 1: Write unit tests in `tests/test_setup_messenger.py`**
- [ ] **Step 2: Implement `tools/setup_messenger.py`**
- [ ] **Step 3: Run pytest to verify Task 2 passes**
- [ ] **Step 4: Commit Task 2**

---

### Task 3: Register Messenger Tools in Brain (`jini_assistant.py`)

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_brain_messenger.py`

**Interfaces:**
- Add class group instructions to `SYSTEM_PROMPT`
- Import `tool_get_class_messenger_updates` and `tool_summarize_messenger_announcements`
- Register in `TOOL_FUNCTIONS` and `TOOLS`

- [ ] **Step 1: Write unit tests in `tests/test_brain_messenger.py`**
- [ ] **Step 2: Update `jini_assistant.py`**
- [ ] **Step 3: Run pytest to verify Task 3 passes**
- [ ] **Step 4: Commit Task 3**

---

### Task 4: Full Subsystem Verification Suite (#12)

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

- [ ] **Step 1: Add check #12 (`test_messenger_integration`) to `test_all_subsystems.py`**
- [ ] **Step 2: Run full subsystem verification (12/12 PASS)**
- [ ] **Step 3: Run full pytest suite (all test files PASS)**
- [ ] **Step 4: Commit and merge feature branch into `main`**
