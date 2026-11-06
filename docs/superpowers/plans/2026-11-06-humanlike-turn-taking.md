# Human-Like Turn-Taking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement full-duplex human-like turn-taking, instant barge-in interruption, adaptive pause detection (endpointing), and first-sentence streaming speech for Jini Assistant.

**Architecture:** A native Python module (`tools/turn_controller.py`) coordinates conversational turn states (`IDLE`, `LISTENING`, `THINKING`, `TALKING`), active microphone barge-in monitoring, and sentence chunking. `VoiceOut` in `jini_assistant.py` is upgraded to be non-blocking and interruptible within 20ms of user speech.

**Tech Stack:** Python 3.10–3.13, `pygame`, `speech_recognition`, `threading`, `pytest`.

---

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- Backward compatibility: Existing offline and hotkey workflows continue to function seamlessly.
- Audio interruptions must stop playback in under 100ms.
- Authentic Bengali voice synthesis (`bn-BD-PradeepNeural`) and Aladdin's Genie character remain intact.

---

### Task 1: Implement TurnController Core (`tools/turn_controller.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/turn_controller.py`
- Create: `download/Jini-Assistant/tests/test_turn_controller.py`

**Interfaces:**
- Produces:
  - `class TurnState(Enum): IDLE, LISTENING, THINKING, TALKING`
  - `class TurnController`:
    - `set_state(state: TurnState)`
    - `start_talking()`
    - `stop_talking()`
    - `trigger_barge_in()`
    - `is_interrupted() -> bool`
  - `split_sentences(text: str) -> List[str]`
  - `calculate_rms(pcm_data: bytes) -> float`

- [ ] **Step 1: Write unit tests in `tests/test_turn_controller.py`**
- [ ] **Step 2: Implement `tools/turn_controller.py`**
- [ ] **Step 3: Run pytest on `tests/test_turn_controller.py` to verify PASS**
- [ ] **Step 4: Commit Task 1**

---

### Task 2: Implement Interruptible Audio Playback in `VoiceOut`

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_interruptible_playback.py`

**Interfaces:**
- Upgrades `VoiceOut.stop()` and `VoiceOut.play_file(path, interrupt_event=None)`.
- Updates `speak_line` to support `turn_controller` and sentence-by-sentence streaming playback.

- [ ] **Step 1: Write unit tests in `tests/test_interruptible_playback.py`**
- [ ] **Step 2: Update `VoiceOut` and `speak_line` in `jini_assistant.py`**
- [ ] **Step 3: Run pytest on `tests/test_interruptible_playback.py` to verify PASS**
- [ ] **Step 4: Commit Task 2**

---

### Task 3: Integrate Background Barge-In Monitor & Adaptive Endpointing

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_barge_in_integration.py`

**Interfaces:**
- Attaches an active microphone listener during `TALKING` to trigger barge-in when user speaks.
- Configures adaptive pause threshold (0.45s) for natural human turn completion.

- [ ] **Step 1: Write unit test in `tests/test_barge_in_integration.py`**
- [ ] **Step 2: Wire `TurnController` and adaptive pause in `jini_assistant.py`**
- [ ] **Step 3: Run pytest on barge-in tests to verify PASS**
- [ ] **Step 4: Commit Task 3**

---

### Task 4: Subsystem Verification Suite (#18) & Full Regression

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

- [ ] **Step 1: Add check #18 (`test_turn_taking_and_barge_in`) to `test_all_subsystems.py`**
- [ ] **Step 2: Run full subsystem verification (18/18 PASS)**
- [ ] **Step 3: Run full pytest suite (all 75+ tests PASS)**
- [ ] **Step 4: Commit and merge `feature/humanlike-turn-taking` into `main`**
