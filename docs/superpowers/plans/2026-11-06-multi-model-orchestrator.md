# Multi-Model Management & Orchestrator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement task-specialized multi-model routing (Groq for reflex chat, OpenRouter DeepSeek-R1 for academic reasoning, Google Gemini for vision, and Local Engine for offline tasks) with zero-cost auto-failover in Project Jini.

**Architecture:** A native Python module (`tools/model_manager.py`) integrates Groq Cloud REST API, OpenRouter Free REST API, and Google GenAI SDK with task intent classification and an automated fallback cascade. Integrated with `jini_assistant.py`'s Brain and accompanied by `tools/setup_models.py`.

**Tech Stack:** Python 3.10–3.13, `requests`, `google-genai`, `pytest`.

---

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- 100% free providers: Groq free tier, OpenRouter `:free` tier, Google Gemini free tier.
- If Groq or OpenRouter keys are omitted, the system seamlessly defaults to Google Gemini + Local Fallback without error.
- All voice replies strictly maintain Aladdin's Genie character in natural Bengali.

---

### Task 1: Implement ModelManager Core & Task Classifier (`tools/model_manager.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/model_manager.py`
- Create: `download/Jini-Assistant/tests/test_model_manager.py`

**Interfaces:**
- Produces:
  - `class TaskType(Enum): LOCAL, VISION, ACADEMIC, CHAT, GENERAL`
  - `class ModelManager`:
    - `classify_task(text: str) -> TaskType`
    - `generate(prompt: str, task: str = None, system_instruction: str = None) -> Dict[str, Any]`
    - `query_groq(messages: List[Dict], model: str) -> str`
    - `query_openrouter(messages: List[Dict], model: str) -> str`
    - `is_groq_available() -> bool`
    - `is_openrouter_available() -> bool`
  - `tool_get_model_status() -> Dict[str, Any]`

- [ ] **Step 1: Write unit tests in `tests/test_model_manager.py`**
- [ ] **Step 2: Implement `tools/model_manager.py`**
- [ ] **Step 3: Run pytest on `tests/test_model_manager.py` to verify PASS**
- [ ] **Step 4: Commit Task 1**

---

### Task 2: Implement Model Setup Wizard (`tools/setup_models.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/setup_models.py`
- Create: `download/Jini-Assistant/tests/test_setup_models.py`

**Interfaces:**
- Guided wizard to check/configure `GROQ_API_KEY` and `OPENROUTER_API_KEY` in `.env`.
- Verifies connection with test ping and reports free quota status.

- [ ] **Step 1: Write unit tests in `tests/test_setup_models.py`**
- [ ] **Step 2: Implement `tools/setup_models.py`**
- [ ] **Step 3: Run pytest on `tests/test_setup_models.py` to verify PASS**
- [ ] **Step 4: Commit Task 2**

---

### Task 3: Integrate Multi-Model Orchestrator into Brain (`jini_assistant.py`)

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_brain_multimodel.py`

**Interfaces:**
- Routes task queries through `ModelManager`.
- Registers `tool_get_model_status` in Brain tool functions.
- Automatic failover cascade if any provider hits 429 quota.

- [ ] **Step 1: Write unit test in `tests/test_brain_multimodel.py`**
- [ ] **Step 2: Update `jini_assistant.py`**
- [ ] **Step 3: Run pytest on brain tests to verify PASS**
- [ ] **Step 4: Commit Task 3**

---

### Task 4: Subsystem Verification Suite (#20) & Full Regression

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

- [ ] **Step 1: Add check #20 (`test_multi_model_orchestrator`) to `test_all_subsystems.py`**
- [ ] **Step 2: Run full subsystem verification (20/20 PASS)**
- [ ] **Step 3: Run full pytest suite (all 95+ tests PASS)**
- [ ] **Step 4: Commit and merge `feature/multi-model-orchestrator` into `main`**
