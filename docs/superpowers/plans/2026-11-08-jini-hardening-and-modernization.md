# Project Jini Hardening & Modernization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Completely harden, secure, modernize, and package Project Jini by eliminating committed secrets, sanitizing shell/app execution, removing dead code, resolving microphone device lock contention, unifying model configurations, creating a clean modular package facade, and setting up CI/packaging without breaking any of the 138 existing unit tests.

**Architecture:** Maintain `jini_assistant.py` as a high-level backward-compatible façade that re-exports all public symbols (`CONFIG`, `L`, `Brain`, `TTSEngine`, `VoiceOut`, `TOOL_FUNCTIONS`, `TOOLS`, etc.) while delegating implementation to decoupled subpackages (`jini/core`, `jini/audio`, `jini/brain`, `jini/tools`, `jini/ui`). Secure all tool boundaries with strict input sanitizers, align multi-model registries to verified production models, synchronize hardware audio streams, and establish modern packaging with `pyproject.toml` and GitHub Actions CI.

**Tech Stack:** Python 3.10–3.13, `google-genai` SDK, `edge-tts`, `pygame`, `pywebview`, `SpeechRecognition`, `PyAudio`, `openWakeWord`, `pytest`, `ruff`, Windows Win32 ctypes.

## Global Constraints

- **Zero Regression Principle:** All 138 existing tests in `download/Jini-Assistant/tests` must pass after every task.
- **Façade Compatibility:** Any external code or test importing `jini_assistant.<symbol>` or `tools.<module>` must continue working without import errors.
- **Windows-First Safety:** Do not introduce POSIX-only dependencies; ensure all subprocess and path calls run reliably on Windows 10/11.
- **Strict Secret Hygiene:** Never log, print, or commit API keys or private credentials.

---

## Inventory: Completed vs. Remaining Work

### Already Completed in Current Working Tree:
- [x] Command injection regex check (`[a-z0-9_.-]+`) and `subprocess.run(shell=False)` in `tool_control_applications` and `tools/offline_intent_engine.py`.
- [x] Dead import `tools.app_controller` replaced with `tool_control_applications`.
- [x] `pyautogui.FAILSAFE = True` re-enabled.
- [x] Local wake-word mismatch fixed (`build_wake` verifies model existence before attempting `LocalWake`, falling back to `CloudWake` "Hey Jini").
- [x] Multi-monitor cursor positioning (`_cursor_working_area` via Win32 `GetCursorPos` & `MonitorFromPoint`).
- [x] Background departure sentinel daemon (`AlertPoller` polling every 60s) wired into `pending_alerts`.
- [x] Rotating file logger (`logs/jini.log`) added.
- [x] `config.json` deep-merge configuration loader added at boot.
- [x] `test_seamless_idle_loop.py` guarded with `pytest.importorskip("imageio_ffmpeg")`.
- [x] Deprecated `gemini-3.5-flash` updated to `gemini-2.5-flash` in `model_manager.py` and `self_healing_engine.py`.

### Remaining Tasks To Execute:
- [ ] **Task 1 (Security & Git Scrubbing):** Untrack `.env`, remove tracked `.pyc` and `.jini_doctor_ok` from Git index, create pre-commit secret guard, and update `.gitignore`.
- [ ] **Task 2 (Spoken Confirmation Vocalization):** Make `Brain._run_tool` vocalize the exact PowerShell command or action name before requesting confirmation.
- [ ] **Task 3 (Hardware Audio Stream Synchronization):** Synchronize `BargeInListener` with `mic_lock` to eliminate hardware driver contention on Windows.
- [ ] **Task 4 (Model Registry Sanitation):** Purge synthetic Groq & OpenRouter models (`openai/gpt-oss-20b`, `gemma-4`, etc.) from `DEFAULT_REGISTRY`, `model_manager.py`, and `dynamic_model_registry.json`.
- [ ] **Task 5 (Thread-Safe Client & Watchdog Guards):** Add thread locking to `genai_client()`, runtime key refresh, and watchdog timeout in `VoiceOut.play_file`.
- [ ] **Task 6 (Central Tool Input Sanitization):** Add reusable `sanitize_app_name` and `sanitize_shell_command` helpers.
- [ ] **Task 7 (Modular Architecture & Façade):** Construct the `jini/` package structure (`core/`, `audio/`, `brain/`, `ui/`) with `jini_assistant.py` as backward-compatible façade.
- [ ] **Task 8 (Packaging & Modern Tooling):** Add `pyproject.toml` (Ruff, Pytest config, entry point), `requirements-dev.txt`, and document optional dependencies in `README_START_HERE.md`.
- [ ] **Task 9 (CI Automation):** Add `.github/workflows/ci.yml` running pytest and linting.
- [ ] **Task 10 (Full System Verification):** Run pytest on full test suite, execute `doctor.py`, and verify end-to-end functionality.

---

## Target File Structure

```
download/Jini-Assistant/
├── jini_assistant.py              # Façade entry point (backward-compatible)
├── doctor.py                      # Diagnostics & health reporter
├── pyproject.toml                 # Modern project config, ruff, pytest
├── requirements.txt               # Pinned dependencies with optional annotations
├── requirements-dev.txt           # Testing & linting tooling
├── config.json                    # User-level config overrides (gitignored)
├── .gitignore                     # Updated ignore rules
├── .git/hooks/pre-commit          # Secret prevention hook
├── jini/                          # New modular core package
│   ├── __init__.py                # Package exports
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py              # CONFIG, overrides, and environment loader
│   │   └── logging.py             # Rotating file logger setup
│   ├── audio/
│   │   ├── __init__.py
│   │   ├── tts.py                 # TTSEngine & VoiceOut with timeout guards
│   │   └── wake.py                # CloudWake, LocalWake, build_wake
│   ├── brain/
│   │   ├── __init__.py
│   │   ├── client.py              # Thread-safe genai_client with key refresh
│   │   └── engine.py              # Brain class with action-vocalizing confirmation
│   └── ui/
│       ├── __init__.py
│       ├── window.py              # Multi-monitor positioning & pywebview window
│       └── bridge.py              # JiniBridge JS-Python controller
├── tools/                         # Modular tool layer (existing + updated)
│   ├── model_manager.py           # Realigned with production models
│   ├── self_healing_engine.py     # Cleaned model registry defaults
│   └── turn_controller.py         # Thread-synchronized BargeInListener
└── .github/
    └── workflows/
        └── ci.yml                 # Automated Windows CI workflow
```

---

## Detailed Implementation Tasks

### Task 1: Security & Git Scrubbing

**Files:**
- Modify: `.gitignore`
- Remove from index: `.env`, `download/Jini-Assistant/.jini_doctor_ok`, `download/Jini-Assistant/**/__pycache__/*.pyc`
- Create: `scripts/pre_commit_secret_check.py`

**Interfaces:**
- Consumes: Git repository tracking state
- Produces: Clean Git index with zero tracked secrets or compiled artifacts

- [ ] **Step 1: Check tracked status of secrets and bytecode**
  Run: `git ls-files .env "*.pyc" "*doctor_ok*"` to confirm tracked files.

- [ ] **Step 2: Untrack files from Git index without deleting local files**
  ```powershell
  git rm --cached .env
  git rm --cached download/Jini-Assistant/.jini_doctor_ok
  git rm --cached download/Jini-Assistant/__pycache__/doctor.cpython-312.pyc
  git rm --cached download/Jini-Assistant/__pycache__/jini_assistant.cpython-312.pyc
  git rm --cached download/Jini-Assistant/tools/__pycache__/install_startup.cpython-312.pyc
  ```

- [ ] **Step 3: Update `.gitignore`**
  Ensure root `.gitignore` contains:
  ```gitignore
  .env
  *.env
  .jini_doctor_ok
  download/Jini-Assistant/.jini_doctor_ok
  __pycache__/
  *.pyc
  *.pyo
  ```

- [ ] **Step 4: Create pre-commit secret guard script**
  Create `scripts/pre_commit_secret_check.py` to prevent staging `.env` or files containing raw API keys (`AIzaSy`, `gsk_`, `sk-or-v1-`).

- [ ] **Step 5: Verify Git status and commit**
  Run: `git status` to ensure `.env` and `.pyc` are staged for removal, then commit:
  ```powershell
  git commit -m "security: untrack .env secrets, pyc artifacts, and add secret guard"
  ```

---

### Task 2: Spoken Confirmation Vocalization in `Brain._run_tool`

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py:820-850`
- Test: `download/Jini-Assistant/tests/test_persona.py`

**Interfaces:**
- Consumes: `call.name`, `call.args`, `CONFIRMED_ACTIONS`, `speak`
- Produces: Action-specific spoken confirmation prompt that informs the user of the exact command or action before asking for a "yes"

- [ ] **Step 1: Write unit test verifying confirmation prompt vocalizes the target command**
  In `tests/test_brain_safety.py`:
  ```python
  def test_confirmation_vocalizes_powershell_command():
      # Verify that when shell action is requested, the spoken confirmation text includes the command
      pass
  ```

- [ ] **Step 2: Implement command vocalization in `Brain._run_tool`**
  In `jini_assistant.py`:
  ```python
  if (clean_name == "system_power_and_shell" and str(args.get("action", "")).strip().lower() in CONFIRMED_ACTIONS) or clean_name in CONFIRMED_ACTIONS:
      act = str(args.get("action", clean_name)).strip().lower()
      cmd_snippet = str(args.get("command", "")).strip()
      if act == "shell" and cmd_snippet:
          prompt = f"আকা, আপনি পাওয়ারশেলে এই কমান্ডটি চালাতে চাচ্ছেন: '{cmd_snippet[:60]}'। {L['confirm']}"
      elif act in ("shutdown", "restart", "sleep", "lock"):
          prompt = f"আকা, আপনি পিসি {act} করতে চাচ্ছেন। {L['confirm']}"
      elif "email" in clean_name:
          prompt = f"আকা, আপনি '{args.get('to_address', '')}' ঠিকানায় ইমেইল পাঠাতে চাচ্ছেন। {L['confirm']}"
      elif "linkedin" in clean_name:
          prompt = f"আকা, আপনি লিঙ্কডইনে নতুন পোস্ট প্রকাশ করতে চাচ্ছেন। {L['confirm']}"
      else:
          prompt = L["confirm"]
      speak(prompt)
      answer = listen_once(timeout=CONFIG["command_max_s"])
      ...
  ```

- [ ] **Step 3: Run pytest on confirmation tests**
  Ensure all safety tests pass.

- [ ] **Step 4: Commit**
  ```powershell
  git commit -m "fix(brain): vocalize target command and action details in spoken confirmation"
  ```

---

### Task 3: Hardware Microphone Stream Synchronization

**Files:**
- Modify: `download/Jini-Assistant/tools/turn_controller.py:205-275`
- Modify: `download/Jini-Assistant/jini_assistant.py:980-1005`
- Test: `download/Jini-Assistant/tests/test_barge_in_integration.py`

**Interfaces:**
- Consumes: `mic_lock: threading.Lock`
- Produces: Thread-safe PyAudio streaming in `BargeInListener` that releases hardware ownership when active speech recognition runs

- [ ] **Step 1: Add unit test in `tests/test_barge_in_integration.py`**
  Verify `BargeInListener` can accept an optional `mic_lock` and pauses its stream read when the lock is held by `rec.listen()`.

- [ ] **Step 2: Update `BargeInListener.__init__` and `_run`**
  In `tools/turn_controller.py`:
  Pass `mic_lock: Optional[threading.Lock] = None` into `BargeInListener`.
  In `_run()`:
  Before reading from `self._stream`, check if `self.mic_lock` is held or acquire it non-blocking; if acquisition would block because a command is being recognized, sleep 0.05s and yield device handle.

- [ ] **Step 3: Wire `mic_lock` from `jini_worker` to `BargeInListener`**
  In `jini_assistant.py`:
  `barge_in_mon = BargeInListener(tc, mic_lock=mic_lock)`

- [ ] **Step 4: Run barge-in integration tests**
  Run: `pytest tests/test_barge_in_integration.py -v`

- [ ] **Step 5: Commit**
  ```powershell
  git commit -m "fix(audio): synchronize BargeInListener with mic_lock to prevent device contention"
  ```

---

### Task 4: Model Registry Realignment to Verified Production Endpoints

**Files:**
- Modify: `download/Jini-Assistant/tools/self_healing_engine.py:30-65`
- Modify: `download/Jini-Assistant/tools/model_manager.py:125-175, 310-365`
- Modify: `download/Jini-Assistant/data/dynamic_model_registry.json`
- Test: `download/Jini-Assistant/tests/test_model_manager.py`
- Test: `download/Jini-Assistant/tests/test_self_healing.py`

**Interfaces:**
- Consumes: Provider API catalogs
- Produces: Clean, valid model registries defaulting to verified models:
  - Groq: `llama-3.3-70b-versatile` (academic/complex), `llama-3.1-8b-instant` (reflex chat)
  - OpenRouter: `meta-llama/llama-3.3-70b-instruct:free`, `deepseek/deepseek-r1:free`, `google/gemini-2.0-flash-exp:free`
  - Gemini: `gemini-2.0-flash`, `gemini-1.5-flash`

- [ ] **Step 1: Update `DEFAULT_REGISTRY` in `tools/self_healing_engine.py`**
  Replace all synthetic `openai/gpt-oss-20b` and `gemma-4` with verified slugs.

- [ ] **Step 2: Update `ModelManager` default arguments and candidate lists in `tools/model_manager.py`**
  Change `query_groq(..., model="llama-3.1-8b-instant")`.
  Update candidate fallback lists.

- [ ] **Step 3: Update `data/dynamic_model_registry.json`**
  Rewrite with production models.

- [ ] **Step 4: Run model manager and self healing tests**
  Run: `pytest tests/test_model_manager.py tests/test_self_healing.py`
  Verify all assertions pass.

- [ ] **Step 5: Commit**
  ```powershell
  git commit -m "fix(models): realign default registries to active production endpoints"
  ```

---

### Task 5: Thread-Safe `genai_client()` and Audio Watchdog Guard

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py:270-285, 710-730`
- Test: `download/Jini-Assistant/tests/test_interruptible_playback.py`

**Interfaces:**
- Consumes: Environment variables, PyGame mixer state
- Produces: Thread-safe singleton `genai_client()` with runtime invalidation; playback watchdog timeout preventing infinite hangs

- [ ] **Step 1: Write unit test for `genai_client` key update**
  Verify that when `os.environ["GEMINI_API_KEY"]` changes, `genai_client()` invalidates the previous client instance.

- [ ] **Step 2: Implement thread lock and invalidation in `genai_client`**
  In `jini_assistant.py`:
  ```python
  _client_lock = threading.Lock()
  _client_cached_key = None
  def genai_client():
      global _client, _client_cached_key
      current_key = os.environ.get("GEMINI_API_KEY")
      with _client_lock:
          if _client is None or _client_cached_key != current_key:
              _client = genai.Client(api_key=current_key)
              _client_cached_key = current_key
      return _client
  ```

- [ ] **Step 3: Add watchdog timeout in `VoiceOut.play_file`**
  In `jini_assistant.py`:
  Add `max_play_s = max(10, len(path) // 100)` or 30s ceiling to prevent infinite loops if the Windows audio driver freezes.

- [ ] **Step 4: Run playback and core tests**
  Run: `pytest tests/test_interruptible_playback.py`

- [ ] **Step 5: Commit**
  ```powershell
  git commit -m "fix(core): thread-safe genai_client key refresh and VoiceOut watchdog guard"
  ```

---

### Task 6: Central Tool Input Sanitization

**Files:**
- Create: `download/Jini-Assistant/tools/sanitizers.py`
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Modify: `download/Jini-Assistant/tools/offline_intent_engine.py`

**Interfaces:**
- Produces: `sanitize_app_name(name: str) -> Optional[str]`, `sanitize_shell_command(cmd: str) -> bool`

- [ ] **Step 1: Write unit test for sanitizers**
  Test alphanumeric filtering, rejection of dangerous shell metacharacters (`&`, `|`, `;`, `>`, `<`, `` ` ``).

- [ ] **Step 2: Implement `tools/sanitizers.py`**
  Clean, well-tested functions for app names and power commands.

- [ ] **Step 3: Import and use across `tool_control_applications` and `offline_intent_engine`**

- [ ] **Step 4: Run full test suite to verify no regressions**

- [ ] **Step 5: Commit**
  ```powershell
  git commit -m "feat(security): add central tool input sanitizers for applications and system commands"
  ```

---

### Task 7: Modular Package Skeleton & Façade Pattern

**Files:**
- Create: `download/Jini-Assistant/jini/__init__.py`
- Create: `download/Jini-Assistant/jini/core/config.py`
- Create: `download/Jini-Assistant/jini/core/logging_setup.py`
- Create: `download/Jini-Assistant/jini/audio/tts.py`
- Create: `download/Jini-Assistant/jini/audio/wake.py`
- Create: `download/Jini-Assistant/jini/brain/engine.py`
- Create: `download/Jini-Assistant/jini/ui/window.py`
- Modify: `download/Jini-Assistant/jini_assistant.py` (Re-exports all symbols to preserve 100% test compatibility)

**Interfaces:**
- Consumes: Decomposed modules
- Produces: Clean modular package structure while maintaining `jini_assistant.py` as an identical public façade

- [ ] **Step 1: Create `jini/core/config.py` and `jini/core/logging_setup.py`**
  Extract configuration dictionary, JSON overrides, and rotating logger.

- [ ] **Step 2: Create `jini/audio/tts.py` and `jini/audio/wake.py`**
  Move `TTSEngine`, `VoiceOut`, `LocalWake`, `CloudWake`, `build_wake`.

- [ ] **Step 3: Create `jini/brain/engine.py` and `jini/ui/window.py`**
  Move `Brain`, `Perf`, `Overlay`, `JiniBridge`, window geometry functions.

- [ ] **Step 4: Update `jini_assistant.py` to import and re-export all symbols**
  `jini_assistant.py` remains the runnable CLI script and re-exports everything so existing tests do not break.

- [ ] **Step 5: Run full test suite (138 tests)**
  Run: `pytest tests/` and verify all tests pass.

- [ ] **Step 6: Commit**
  ```powershell
  git commit -m "refactor: modularize jini packages with backward-compatible facade"
  ```

---

### Task 8: Packaging & Modern Tooling Configuration

**Files:**
- Create: `download/Jini-Assistant/pyproject.toml`
- Create: `download/Jini-Assistant/requirements-dev.txt`
- Modify: `download/Jini-Assistant/requirements.txt`
- Modify: `download/Jini-Assistant/README_START_HERE.md`

**Interfaces:**
- Produces: Standardized PEP 621 / PEP 517 package configuration with Ruff, pytest, and development dependencies

- [ ] **Step 1: Create `pyproject.toml`**
  Define project metadata, CLI entry point `jini = "jini_assistant:main"`, Ruff linting/formatting rules, and pytest options.

- [ ] **Step 2: Create `requirements-dev.txt`**
  Include `pytest>=8.0.0`, `pytest-cov`, `ruff>=0.8.0`, `mypy>=1.13.0`.

- [ ] **Step 3: Document optional dependencies in `requirements.txt` and `README_START_HERE.md`**
  Add explicit notes for `pythonnet` (WinForms native styling) and `imageio_ffmpeg` (test asset validation).

- [ ] **Step 4: Run `ruff check .`**
  Verify code conforms to standard formatting and linting rules.

- [ ] **Step 5: Commit**
  ```powershell
  git commit -m "chore: add pyproject.toml packaging, dev dependencies, and updated docs"
  ```

---

### Task 9: GitHub Actions CI Workflow

**Files:**
- Create: `.github/workflows/ci.yml`

**Interfaces:**
- Produces: Automated Windows CI testing workflow

- [ ] **Step 1: Create `.github/workflows/ci.yml`**
  Define matrix for Python 3.10, 3.11, 3.12, 3.13 on `windows-latest`.
  Install dependencies via `doctor.py --fix` or `pip install -r requirements.txt`.
  Run `pytest tests/ -v`.

- [ ] **Step 2: Commit**
  ```powershell
  git commit -m "ci: add GitHub Actions workflow for Windows matrix testing"
  ```

---

### Task 10: Full System Verification & Regression Suite

**Files:**
- Test: All 138 unit tests across `download/Jini-Assistant/tests/`
- Test: `download/Jini-Assistant/doctor.py`

**Interfaces:**
- Produces: 100% passing test report and clean `doctor.py` health assessment

- [ ] **Step 1: Execute `pytest tests/` in virtual environment**
  Verify all 138+ tests pass.

- [ ] **Step 2: Run `python doctor.py`**
  Ensure all subsystem checks report `[OK]`.

- [ ] **Step 3: Run `python test_all_subsystems.py`**
  Verify diagnostic harness passes.

- [ ] **Step 4: Verify Git cleanliness**
  Run `git status` to verify clean working directory and no untracked secrets.

- [ ] **Step 5: Final commit & tag**
  ```powershell
  git commit -m "release: project jini v2.2 hardened and modernized"
  ```
