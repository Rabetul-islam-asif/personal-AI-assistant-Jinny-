# Resilient Brain & Offline Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a zero-token offline deterministic intent engine and precise failure classifier for Jini Assistant to ensure 100% offline availability for local PC commands and context-aware Bengali voice explanations on API failures.

**Architecture:** A native Python module (`tools/offline_intent_engine.py`) provides bilingual intent matching for volume, apps, routine, battery, time, and lab reports. It also classifies cloud API exceptions (429, ConnectionError, 503, 401) and returns context-aware Aladdin Genie Bengali replies. Integrated directly into `jini_assistant.py`'s `Brain.ask()` and `jini_worker`.

**Tech Stack:** Python 3.10–3.13, `psutil`, `pyautogui`, `re`, `pytest`.

---

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- Zero network reliance for local intents (Volume, Routine, Apps, Battery, Time).
- All voice messages strictly follow Aladdin's Genie persona ("আকা") with clean Bengali without raw markdown asterisks or emojis.

---

### Task 1: Implement Offline Intent Engine & Error Classifier (`tools/offline_intent_engine.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/offline_intent_engine.py`
- Create: `download/Jini-Assistant/tests/test_offline_intent_engine.py`

**Interfaces:**
- Produces:
  - `parse_offline_intent(text: str) -> Optional[Dict[str, Any]]`
  - `classify_model_error(error: Exception) -> str`
  - `execute_offline_intent(intent: Dict[str, Any]) -> str`

- [ ] **Step 1: Write unit tests in `tests/test_offline_intent_engine.py`**
- [ ] **Step 2: Implement `tools/offline_intent_engine.py`**
- [ ] **Step 3: Run pytest on `tests/test_offline_intent_engine.py` to verify PASS**
- [ ] **Step 4: Commit Task 1**

---

### Task 2: Integrate Fallback Engine into Brain & Worker Loop (`jini_assistant.py`)

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_brain_resilience.py`

**Interfaces:**
- Fast-path routing of deterministic local commands in `Brain.ask()` and `jini_worker`.
- Accurate classification of cloud exceptions with specific Bengali voice responses.

- [ ] **Step 1: Write unit test in `tests/test_brain_resilience.py`**
- [ ] **Step 2: Update `jini_assistant.py`**
- [ ] **Step 3: Run pytest on resilience tests to verify PASS**
- [ ] **Step 4: Commit Task 2**

---

### Task 3: Subsystem Verification Suite (#19) & Full Regression

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

- [ ] **Step 1: Add check #19 (`test_resilient_fallback_engine`) to `test_all_subsystems.py`**
- [ ] **Step 2: Run full subsystem verification (19/19 PASS)**
- [ ] **Step 3: Run full pytest suite (all 84+ tests PASS)**
- [ ] **Step 4: Commit and merge `feature/resilient-offline-fallback` into `main`**
