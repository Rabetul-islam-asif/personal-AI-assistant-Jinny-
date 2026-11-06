# Jini Mobile Bridge (Telegram Remote Companion) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate a mobile Telegram Bridge into Project Jini to push real-time university class changes, daily briefings, and allow bidirectional phone control of the PC assistant.

**Architecture:** A native Python module (`tools/telegram_bridge.py`) implements an HTTPS client for the Telegram Bot API using `requests`. It provides outbound push alerts, inbound long-polling command execution (routine, screenshot, status, lock, Gemini chat), and registers `tool_send_telegram_message` in Jini's brain.

**Tech Stack:** Python 3.13 standard libraries + `requests` (no heavyweight external dependencies), `google-genai`, `pytest`.

---

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- Zero extra external package dependencies required (uses `requests`).
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` reside strictly in `.env`.
- Incoming commands are strictly restricted to `TELEGRAM_CHAT_ID` (unauthorized user IDs are rejected).
- Responses to phone adhere to Jini's warm Bengali persona ("আকা").

---

### Task 1: Implement TelegramBridge Core (`tools/telegram_bridge.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/telegram_bridge.py`
- Create: `download/Jini-Assistant/tests/test_telegram_bridge.py`

**Interfaces:**
- Produces:
  - `TelegramBridge.is_configured() -> bool`
  - `TelegramBridge.send_message(text: str) -> dict`
  - `TelegramBridge.send_photo(photo_bytes: bytes, caption: str) -> dict`
  - `TelegramBridge.send_daily_briefing() -> dict`
  - `TelegramBridge.send_class_alert(course: str, change_type: str, details: str) -> dict`
  - `TelegramBridge.handle_command(cmd: str, chat_id: int | str) -> str`
  - `tool_send_telegram_message(message: str) -> dict`
  - `tool_get_telegram_status() -> dict`

- [ ] **Step 1: Write unit tests in `tests/test_telegram_bridge.py`**
- [ ] **Step 2: Implement `tools/telegram_bridge.py`**
- [ ] **Step 3: Run pytest to verify Task 1 passes**
- [ ] **Step 4: Commit Task 1**

---

### Task 2: Implement Setup & Verification Wizard (`tools/setup_telegram.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/setup_telegram.py`
- Create: `download/Jini-Assistant/tests/test_setup_telegram.py`

**Interfaces:**
- Validates token with `getMe`
- Auto-detects chat ID from `getUpdates`
- Persists credentials to `.env`
- Sends a test greeting message to master's phone

- [ ] **Step 1: Write unit tests in `tests/test_setup_telegram.py`**
- [ ] **Step 2: Implement `tools/setup_telegram.py`**
- [ ] **Step 3: Run pytest to verify Task 2 passes**
- [ ] **Step 4: Commit Task 2**

---

### Task 3: Register Telegram Tools in Brain (`jini_assistant.py`)

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_brain_telegram.py`

**Interfaces:**
- Add Telegram phone messaging instructions to `SYSTEM_PROMPT`
- Import `tool_send_telegram_message` and `tool_get_telegram_status`
- Register in `TOOL_FUNCTIONS` and `TOOLS`

- [ ] **Step 1: Write unit tests in `tests/test_brain_telegram.py`**
- [ ] **Step 2: Update `jini_assistant.py`**
- [ ] **Step 3: Run pytest to verify Task 3 passes**
- [ ] **Step 4: Commit Task 3**

---

### Task 4: Subsystem Verification Suite (#14)

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

- [ ] **Step 1: Add check #14 (`test_telegram_integration`) to `test_all_subsystems.py`**
- [ ] **Step 2: Run full subsystem verification (14/14 PASS)**
- [ ] **Step 3: Run full pytest suite (all test files PASS)**
- [ ] **Step 4: Commit and merge feature branch into `main`**
