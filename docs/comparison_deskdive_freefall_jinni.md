# DeskDive vs. Freefall vs. Jinni: Architectural Comparison & Upgrade Blueprint

> **Goal:** Evaluate the two open-source OpenAI Skydive alternatives — **DeskDive** ([`references/DeskDive`](../references/DeskDive)) and **Freefall** ([`references/freefall`](../references/freefall)) — against **Project Jini / Jinni** ([`download/Jini-Assistant`](../download/Jini-Assistant)), identify high-leverage capabilities to bring into Jinni, and lay out concrete framework/architecture choices before changing any application code.

---

## 1. Executive Summary

- **DeskDive** (`lymvista/DeskDive`) is a **~17 MB pure-Rust** cross-platform desktop computer-use agent built for **raw speed, local safety, and minimal footprint**. Its standout strengths are a Win32/X11/ScreenCaptureKit capture+overlay engine with **`WDA_EXCLUDEFROMCAPTURE`**, physical mouse/keyboard takeover detection (`dwExtraInfo` tagging), double-`Escape` instant stop, a local `Confirm` HUD gate unreachable over MCP, **Gemini Live bidirectional audio + 1 fps screen streaming**, TOML-based BYOM routing (DeepSeek, Gemini Live, Anthropic, Ollama, OpenAI-compatible, optional CUDA `Dexter`/`VLX`), and a built-in **`stdio` MCP server**.
- **Freefall** (`walidboulanouar/freefall`) is a **hybrid Python brain + native OS client** (Swift app on macOS, **Rust client on Windows**, preview Linux client) connected over a local WebSocket protocol (`protocol/freefall-protocol.v1.json`). Its standout strengths are **hybrid UI grounding** (full Windows **UI Automation** tree + `Windows.Graphics.Capture` D3D11 + vision fallback), **4 operating modes** (`Dry-run`, pointer-free `Background` via UIA/window messages, `Drive`, and annotate-only `Guide`), a **fast Decider model** separated from the streaming planner, **Private mode** (single-app window capture + password field masking), on-device ONNX STT (`parakeet`, `canary`, `whisper`), universal `vendor:model` adapters (15+ providers), and a **stdio + bearer-auth HTTP MCP server**.
- **Jinni** (`download/Jini-Assistant`) is already **far ahead of both projects as a personal & academic AI companion**: it has a rich Bengali/Banglish Aladdin's Genie + 3D Robot + Siri Orb HUD, full-duplex wake-word + Silero VAD + sub-100 ms barge-in + clause-pipelined `edge-tts`, SQLite WAL/FTS5 persistent memory, an offline 0 ms intent engine, self-healing model registry, and **15+ personal workflow tools** (Google Classroom, Email, LinkedIn, Messenger, Telegram, Lab Report `.docx` generation, Routine, Daily Briefing, Weather/News/Search, Proactive Reminders).
- **The Opportunity:** DeskDive and Freefall are *pure desktop operators* with almost no personal assistant ecosystem, whereas Jinni is a *rich personal assistant* whose desktop control is still basic (`pyautogui` + one-shot `tool_look_at_screen` + minimal `focus_window`/`click_control`). Merging DeskDive's native capture/HUD-exclusion/safety/Live-vision and Freefall's UIA grounding/4-mode execution/Decider/MCP architecture into Jinni turns Jinni into a **true Skydive-class autonomous desktop + voice + personal assistant**.

---

## 2. Side-by-Side Architecture & Feature Matrix (9 Dimensions)

| # | Dimension | DeskDive (`references/DeskDive`) | Freefall (`references/freefall`) | Jinni (`download/Jini-Assistant`) |
|---|---|---|---|---|
| **1** | **Tech Stack, Runtime & OS Support** | Pure **Rust** (`Cargo.toml`, ~17.1 MiB Linux ELF release binary; no Electron/Chromium). Optional Python CUDA servers (`engine/dexter`, `engine/vlx`, `engine/grounder`). Cross-platform: Linux (X11 primary, Wayland gated), **Windows**, macOS. | **Hybrid Python 3.11+ brain** (`src/freefall/`) + **Rust Windows client** (`clients/windows/` via `windows` `0.62.2`), Swift macOS app (`app/`), Linux preview. Communicates over local WebSocket (`protocol/freefall-protocol.v1.json`). | **Pure Python** + `pywebview==5.4` (WinForms + Edge WebView2) + `overlay.html` + Three.js 3D Robot (`assets/robot/robot3d.bundle.js`) + Win32 `ULW_ALPHA` sprite (`jini/ui/robot_window.py`). **Windows-focused** (Win32 ctypes, `pythonnet`, `pywin32`). |
| **2** | **Screen Capture & Visual Pipeline** | Win32 `BitBlt` + `PerMonitorAwareV2` (`src/desktop/win32/gdi.rs`); X11 `MIT-SHM` (~5.7 ms 1080p); macOS `ScreenCaptureKit`. **HUD excluded from capture** via `SetWindowDisplayAffinity(..., WDA_EXCLUDEFROMCAPTURE)` (`src/desktop/win32.rs`, `src/overlay/win32.rs`), falling back to hide + `DwmFlush`. | On Windows (`clients/windows/src/win/capture.rs`): **WinRT `Windows.Graphics.Capture`** (`Direct3D11CaptureFramePool` -> D3D11 staging -> WIC JPEG). Supports **Private Mode** (only bound app's windows, rest masked black). Python `diff_box` skips unchanged frames and sends ROI crops (`src/freefall/live/agent.py`). | One-shot `pyautogui.screenshot()` inside `tool_look_at_screen` (`jini_assistant.py`). **No** `WDA_EXCLUDEFROMCAPTURE` (Jini's own overlay can occlude screenshots), no continuous capture stream, no frame diffing or Private mode. |
| **3** | **UI Grounding & Input Execution** | Normalized `[0, 1]` coordinates or grounding model queries (`Qwen/Qwen3.5-4B`, `Dexter-1-0.8B` via msgpack). Win32 `SendInput` with `dwExtraInfo = MARKER`, pixel-center `MOUSEEVENTF_VIRTUALDESK`, 15 ms `TEXT_CHAR_GAP` Unicode pacing (`src/desktop/win32/input.rs`). **No UIA tree.** | **Hybrid UIA + Vision Grounding:** Windows `CUIAutomation` (`TreeScope_Subtree` cache up to 3,000 nodes / depth 40, `IsPassword` masked) in `clients/windows/src/win/ax.rs`. Supports **pointer-free Background Mode** (`Invoke`, `Toggle`, `Value`, `PostMessageW`) and **Drive Mode** (`SendInput` + `EVENT_TAG`). Live `@"target"` resolves UIA first (`src/freefall/live/resolve.py`). | `pyautogui` media keys/typing (`tool_keyboard_mouse_media`) + basic `tools/ui_automation.py` (`focus_window`, `click_control` for top-level `ButtonControl`, `list_open_windows`). **No** full UIA tree dump, no `@target`/`#N` element addressing, no mouse click/drag/scroll tools, no vision grounding. |
| **4** | **Computer-Use Agent Loop** | Turn-based & Live loops (`src/control/owner.rs`, `src/models/brain/tools.rs`): `FinishOnSuccess`, `ActionFeedback`, OS window/focus verification (`verify = "os"`) or `VLX-Decide-1.0-2B`, plus zero-LLM `instant` commands (`src/control/instant.rs`). | Streaming **line-by-line planner** (`src/freefall/brain/loop.py`) executing each command (`click`, `type`, `press #N`, `drag`, `scroll`, `open`, `draw`) as it streams, paired with a **fast Decider** (`src/freefall/decide/`) for yes/no/done/risky checks + `instant.py`. | Single-turn `Brain.ask()` (`jini/brain/engine.py`) with up to 5 Gemini function-call iterations + 0 ms `offline_intent_engine.py` for non-visual intents. **No** multi-step screen -> act -> verify visual loop, no streaming actions, no Decider. |
| **5** | **Voice & Multimodal Live Pipeline** | `cpal` audio + **Gemini Live** bidirectional WebSocket (`16 kHz` PCM in / `24 kHz` out + **1 fps JPEG screen frames** + tool calls in `src/models/brain/gemini_live.rs`) + `openai-transcribe` local Whisper STT. | Push-to-talk + **Live Mode** (`gemini-live`, `openai-realtime`, `qwen` in `src/freefall/live/`) with `act`/`find`/`check`/`say`/`draw`/`task(delegate)` tools while speaking. Supports on-device ONNX STT (`parakeet:v3`, `canary`, `whisper`) and local Whisper server. | Rich Bengali/Banglish stack: `openWakeWord` + cloud wake (`jini/audio/wake.py`), `SileroVAD` + `TurnController` barge-in (`tools/turn_controller.py`), Groq/Google/Gemini STT (`jini/audio/stt.py`), clause-pipelined `edge-tts` (`jini/audio/tts.py`). `LiveSession` (`jini/audio/live_session.py`) is **audio-only** (no screen frames or tools wired yet). |
| **6** | **Model / Provider Abstraction (BYOM)** | TOML `[profiles.*]` (`deskdive.example.toml`, `src/models/routing.rs`): `deepseek-chat`, `gemini-live`, `anthropic`, `cerebras`, `ollama`, `openai-compat`, `openai-responses`, `aggregate` router, `dexter`, `vlx`, `grounder`. | `vendor:model` registry (`src/freefall/providers/__init__.py`): `openai`, `openai-realtime`, `anthropic`, `gemini`, `gemini-live`, `gemini-computer-use`, `openrouter`, `deepseek`, `vercel`, `ollama`, `lmstudio`, `vllm`, `openai-compatible`, `chatgpt` (Codex CLI), `fake`. | `tools/model_manager.py` supports **Gemini**, **Groq**, **OpenRouter**, and **xAI**, plus `self_healing_engine.py`. **Missing:** local `ollama`/`lmstudio`/`vllm`, `anthropic`, `openai`, direct `deepseek`. |
| **7** | **Safety, Guardrails & Human-in-the-Loop** | `RepeatGuard` (>=4 repeats blocked), shell/UI destructive lists (`src/control/gate.rs`), local `Confirm` HUD button unreachable via MCP, physical mouse/key takeover via `is_own_input()`, double-`Escape` instant stop, `WDA_EXCLUDEFROMCAPTURE`. | **4 modes** (`Dry-run`, `Background`, `Drive`, `Guide`); 4-tier `SafetyGate` (`src/freefall/safety/gate.py` — shell/pipe deny regexes, close/quit always-confirm, Decider risk score, UI element-name floor); `KillSwitch` (`Esc` twice in 1s); physical input hooks; password field masking; first-run consent. | Spoken confirmation gate (`CONFIRMED_ACTIONS` in `jini/brain/engine.py` for `shutdown`, `restart`, `sleep`, `lock`, `shell`, `send_email`, `publish_linkedin_post`), `tools/sanitizers.py`, `pyautogui.FAILSAFE`. **Missing:** physical takeover hook, double-`Esc` kill switch, dry-run/background/guide modes, UI click risk gating. |
| **8** | **MCP Integration** | Native **stdio JSON-RPC MCP server** (`src/mcp.rs`): `desktop_observe`, `desktop_act`, `overlay_annotate`, `session_status`, `session_resume`, `session_stop`, plus `--headless`. | **FastMCP server** (`src/freefall/mcp/__init__.py`) over **stdio** or **bearer-auth HTTP** (`127.0.0.1:8766`): `freefall_observe`, `freefall_run_task`, `freefall_task_status`, `freefall_tasks`, `freefall_act`, `freefall_decide`, `freefall_point`, `freefall_stop`, `freefall_set_mode`. | **None** (neither MCP server nor MCP client). |
| **9** | **Personal Assistant Ecosystem & UX** | Minimalist floating pill + annotation canvas (`tiny-skia`). No memory DB, email, calendar, messaging, or document tools. | Menu-bar popover + floating companion + ink overlay (`circle`, `arrow`, `step`, `answer`). Lightweight `app_notes.py` & task list; no email/messaging/doc/memory ecosystem. | **Best-in-class personal UX:** Dual/triple-mode Genie + 3D Robot + Siri Orb HUD, Bengali/Banglish persona, SQLite WAL + FTS5 persistent memory (`tools/memory_store.py`), Classroom, Email, LinkedIn, Messenger, Telegram, Lab Reports (`.docx`), Routine, Briefing, Proactive Scheduler, 57 test files. |

---

## 3. What Jinni Already Does Better (Must Preserve)

Any upgrade or framework shift **must not regress** Jinni's existing strengths:
1. **Rich Personal & Academic Domain Tools** (`jini_assistant.py` lines 521–560): Classroom deadlines/announcements, Email read/search/send, LinkedIn draft/publish, Messenger class notice filtering, Telegram phone bridge, Stamford CSE `.docx` Lab Report generation, dynamic Class Routine, Daily Briefing, Weather/News/Wikipedia/Web search, and Proactive Departure/Voice Reminders.
2. **Bilingual Bengali / Banglish Conversational Experience**: `CHAT_PERSONA_PROMPT` (`jini/brain/engine.py`), `BANGLISH_PRIME_PROMPT` (`jini/audio/stt.py`), Bengali sentence chunking (`tools/turn_controller.py`), and `edge-tts` (`bn-BD-PradeepNeural`).
3. **Expressive Multi-Mode Avatar HUD**: Genie WebM animations, Siri Orb compact mode, and Three.js 3D Robot sprite window (`jini/ui/robot_window.py`).
4. **Zero-Dependency Local Memory & Resilience**: SQLite WAL + FTS5 profile facts and conversation search (`tools/memory_store.py`), 0 ms deterministic offline intents (`tools/offline_intent_engine.py`), and self-healing model registry (`tools/self_healing_engine.py`).

---

## 4. High-Impact Capabilities to Adopt from DeskDive & Freefall

### 1. Autonomous Computer-Use Loop (Perceive -> Plan -> Act -> Verify)
- **Current gap:** `tool_look_at_screen` only answers a one-shot question; `tool_keyboard_mouse_media` cannot click UI targets, drag, or scroll at coordinates.
- **Upgrade:** Add a bounded, streaming computer-use executor loop (like Freefall's `brain/loop.py` + DeskDive's `control/owner.rs`) with actions: `click`, `double_click`, `right_click`, `drag`, `scroll`, `type`, `press_chord`, `press_element`, `type_element`, `focus_element`, `open`, `wait`, `inspect`, `annotate`, `done`.
- **Verification & Anti-Looping:** Adopt DeskDive's `RepeatGuard` (stop after repeated identical clicks/actions) + OS focus/window-change check (`verify = "os"`) + optional fast Decider check (`"Did the dialog close?"`) before finishing.

### 2. Hybrid UI Grounding (Windows UIA Tree + Fast Capture + Vision Fallback)
- **Current gap:** `tools/ui_automation.py` only searches depth-3 `ButtonControl`s by exact name.
- **Upgrade (from Freefall `clients/windows/src/win/ax.rs` & `capture.rs`):**
  - Build a cached **Windows UIA tree reader** (`CUIAutomation` / `TreeScope_Subtree`) returning numbered interactive elements (`#1 Search field`, `#2 Submit button`, bounding boxes, roles, enabled state) while **never reading `IsPassword` fields**.
  - Support **Background Mode** where UIA patterns (`Invoke`, `Toggle`, `SelectionItem`, `Value.SetValue`) and `PostMessageW` act on a target window without stealing the user's cursor, alongside **Drive Mode** (`SendInput` with DPI-aware `PerMonitorAwareV2` virtual-desktop coordinates).
  - Resolve `@"target"` via UIA first (0 LLM cost, ~5 ms) and fall back to vision coordinates / grounding model only when UIA lacks the element (e.g., canvas/webgames/custom UI).
  - Upgrade screen capture from `pyautogui` to **`Windows.Graphics.Capture` (D3D11) or DXGI/Win32 DIB** with `diff_box` frame change gating so unchanged frames aren't re-sent.

### 3. Capture-Excluded HUD, Overlay Annotations & Hard Safety Harness
- **Current gap:** Jinni's overlay (`jini/ui/window.py`, `jini/ui/robot_window.py`) does not call `SetWindowDisplayAffinity(..., WDA_EXCLUDEFROMCAPTURE)`, so Jinni sees its own window when screenshotting. There is no double-`Esc` emergency stop or physical mouse/keyboard takeover detection.
- **Upgrade (from DeskDive `win32.rs` + Freefall `safety/gate.py`):**
  - Call `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` on Jinni's HUD and Robot sprite windows so Jinni is invisible to its own screen captures.
  - Add a **4-mode selector** in the HUD: `Dry-run` (plan & highlight, click nothing), `Background` (UIA/window messages), `Drive` (real cursor/keyboard), and `Guide` (draw arrows/circles/labels on a click-through transparent canvas, never click).
  - Add a **low-level Win32 input hook / `dwExtraInfo` tag** so physical mouse movement or keypresses immediately pause Drive automation, plus **double-`Escape` within 1 second** as a hardware-level kill switch.
  - Extend `CONFIRMED_ACTIONS` into a **4-tier Safety Gate**: (1) hard deny on dangerous shell/pipe patterns, (2) always-confirm close/quit/delete chords, (3) risk scoring on mutating actions, (4) UI element label floor (`Send`, `Delete`, `Pay`, `Purchase`, `Submit`, `Publish`, `Grant`) with a local `Confirm` / `Cancel` pill unreachable via remote/MCP callers.

### 4. Universal BYOM (Local Ollama + OpenAI + Anthropic + DeepSeek + OpenRouter)
- **Current gap:** `tools/model_manager.py` only covers Gemini, Groq, OpenRouter, and xAI.
- **Upgrade:** Adopt Freefall's `vendor:model` abstraction (`providers/`): add first-class **Ollama / LM Studio / vLLM** (`127.0.0.1` zero-cost offline mode), **Anthropic**, **OpenAI Responses**, and **DeepSeek**, plus optional local ONNX Whisper/Parakeet STT so Jinni can operate 100% offline with zero API keys if desired.

### 5. Dual-Direction MCP (Server + Client)
- **Current gap:** No MCP support.
- **Upgrade:**
  - **Jinni as an MCP Server** (`jini mcp` over `stdio` or bearer-token local HTTP): let Claude Code, Codex, Cursor, or Antigravity call `jinni_observe`, `jinni_act` (through Jinni's safety gate!), `jinni_annotate`, plus Jinni's personal tools (`classroom`, `email`, `lab_report`, `memory`).
  - **Jinni as an MCP Client**: allow Jinni's `Brain` to load external MCP servers from config, instantly expanding Jinni's toolset to GitHub, Playwright, Filesystem, Notion, etc.

### 6. Live Multimodal Voice + Screen Streaming
- **Current gap:** `jini/audio/live_session.py` streams 16 kHz mic audio in and 24 kHz audio out over Gemini Live WebSocket, but sends no video frames and wires no tool declarations.
- **Upgrade (from DeskDive `gemini_live.rs` + Freefall `live/agent.py`):**
  - Stream `1 fps` (change-gated) HUD-excluded JPEG frames alongside audio in `LiveSession`.
  - Register `act`, `find`, `check`, `draw`, and Jinni's personal tools in `setup_payload["tools"]`, routing `toolCall` / `toolCallCancellation` through Jinni's `SafetyGate` so you can talk to Jinni in Bengali/English while it watches your screen and operates apps in real time.

---

## 5. Major Architecture & Framework Options

Because Jinni is currently Python + `pywebview` (WinForms/WebView2) on Windows, while DeskDive is pure Rust and Freefall is Python Brain + Rust Windows Client, there are **4 concrete architectural paths** to choose from:

### Option A1 — Pure Python Upgrade (Keep `pywebview` + Python Brain, Upgrade Win32/UIA/DXGI via `ctypes`/`comtypes`/`mcp`)
- **How it works:** Keep Jinni's existing Python codebase and `overlay.html` / 3D Robot untouched as the shell. Add `WDA_EXCLUDEFROMCAPTURE` in `jini/ui/window.py`, build Python Win32 UIA (`comtypes` or `uiautomation`), `dxcam`/`mss` capture, Win32 low-level hook (`SetWindowsHookExW`) for double-`Esc`/takeover, `mcp` Python SDK, Ollama/OpenAI/Anthropic adapters, and a computer-use loop in `jini/brain/`.
- **Pros:** Fastest time-to-ship; zero new build toolchains (no Rust/Cargo required); preserves 100% of existing 57 pytest suites and all 15+ tools immediately.
- **Cons:** Higher idle RAM (~150–300 MB due to Python + WebView2 + `pygame`/`openWakeWord`); `comtypes` UIA tree traversal and ctypes Win32 hooks in Python are slower (~20–60 ms) and trickier with GIL/threading than Rust; `Windows.Graphics.Capture` Private Mode window compositing is hard in pure Python.

### Option A2 — Recommended: Hybrid Architecture (Keep Python Brain & Tools + Rust Native Desktop/MCP Sidecar)
- **How it works:** Keep Jinni's Python Brain, voice/STT/TTS, memory, and 15+ personal tools, **plus** extract/build a small Rust native daemon (modeled directly on Freefall's `clients/windows` + DeskDive's `desktop/win32` + `overlay/win32`) communicating over local WebSocket/JSON-RPC (`127.0.0.1`). The Rust sidecar owns: `Windows.Graphics.Capture` (with Private Mode), `CUIAutomation` cached UIA tree + Background Mode patterns, `SendInput` (`dwExtraInfo` tagging), low-level mouse/keyboard takeover + double-`Esc` kill switch, and the click-through annotation canvas (`circle`/`arrow`/`box`/`label`).
- **Pros:** Best of both worlds — sub-10 ms native capture/input/safety reliability from Rust **and** preserves 100% of Jinni's Python tools, Bengali voice stack, and tests without rewriting them. Can optionally embed/bundle a prebuilt `.exe` sidecar inside `download/Jini-Assistant/bin/`.
- **Cons:** Two languages in the repo (Python + Rust) when modifying low-level OS drivers; IPC boundary between Python Brain and Rust driver.

### Option B — Tauri v2 (Rust Shell + Native Driver) + Python Assistant Sidecar
- **How it works:** Replace `pywebview`/WinForms with **Tauri v2** (still uses Edge WebView2 on Windows, so `overlay.html` and the Three.js 3D Robot carry over, but hosted in a Rust core). Put capture, UIA, input, safety hooks, `WDA_EXCLUDEFROMCAPTURE`, global hotkeys, tray, and MCP server in Rust; run Jinni's Python tools/voice/memory as a managed sidecar over stdio/WebSocket/MCP.
- **Pros:** Cleaner desktop packaging (MSI/NSIS installer, no WinForms/`pythonnet` quirks), native cross-platform path (Windows + macOS + Linux), much tighter window/HUD lifecycle and lower baseline overhead than `pywebview` + `pythonnet` + `pystray`.
- **Cons:** Significant UI bridge rewrite (`pywebview.api` -> Tauri `invoke`/events) and packaging complexity (bundling Python venv/wheel inside Tauri).

### Option C — Full Rust Rewrite (DeskDive Architecture + Ported Jinni Tools)
- **How it works:** Rewrite Jinni entirely in Rust (like DeskDive: single ~17–25 MB binary with `tiny-skia` or Tauri UI), porting Classroom, Email, LinkedIn, Messenger, Telegram, Lab Report `.docx`, SQLite memory, and Bengali voice/TTS pipelines to Rust.
- **Pros:** Maximum performance, ~17–25 MB single binary, zero Python runtime dependency, lowest RAM/CPU.
- **Cons:** Huge multi-week rewrite effort; discards Python libraries (`python-docx`, `edge-tts`, `openwakeword`, `google-api-python-client`, `SpeechRecognition`) and all 57 existing pytest suites.

---

## 6. Proposed Phased Implementation Roadmap (Regardless of Option A1/A2/B)

1. **Phase 1 — Safety, HUD Exclusion & Capture Foundation**
   - Add `WDA_EXCLUDEFROMCAPTURE` to Jinni's overlay & robot windows.
   - Add physical mouse/keyboard takeover hook, double-`Esc` instant kill switch, `Dry-run` / `Background` / `Drive` / `Guide` modes, and the 4-tier Safety Gate.
   - Upgrade capture to `Windows.Graphics.Capture` / DXGI + frame diffing.
2. **Phase 2 — Hybrid UIA Grounding & Autonomous Computer-Use Loop**
   - Full Windows UIA cached element tree (`#N` targets, password masking, Background UIA pattern execution).
   - Streaming `Perceive -> Plan -> Act -> Verify` agent loop with `RepeatGuard` + fast Decider verification + click-through HUD annotations (`circle`, `arrow`, `label`).
3. **Phase 3 — Universal BYOM & Live Voice+Screen**
   - Add `ollama` / `lmstudio` / `vllm` / `openai` / `anthropic` / `deepseek` providers to `ModelManager`.
   - Upgrade `jini/audio/live_session.py` to stream `1 fps` changed screen frames and dispatch tool calls safely during live Bengali/English voice sessions.
4. **Phase 4 — Dual-Direction MCP**
   - Expose `jini mcp` (stdio + bearer-auth HTTP) and add an MCP Client adapter inside `Brain` so Jinni can connect to external MCP servers.
