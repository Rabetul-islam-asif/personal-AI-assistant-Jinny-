# Project Jini v3 (Skydive-Class Upgrade) — REA-Audited Implementation Plan (v2.0)

> **Execution Model Target:** Hydrogen Extra High  
> **Companion Audit:** [`docs/rea_parity_and_rebuild_audit.md`](rea_parity_and_rebuild_audit.md)  
> **Workspace Root:** `d:\current projects\jinni_Ai_assistant`  
> **Application Root:** `d:\current projects\jinni_Ai_assistant\download\Jini-Assistant`  
> **Reference Repositories:** `references/DeskDive` (Rust) & `references/freefall` (Python Brain + Rust Windows Client)  
> **Target OS:** Windows-first (Windows 10/11 x64, Per-Monitor DPI v2, Edge WebView2)  
> **Python Runtime:** Python 3.13.7 (`download/Jini-Assistant/.venv`) | **Node:** v24.18.0 | **Rust:** Installed in Phase 0/2 (`rustup` + VS Build Tools), with full Pure-Python fallback driver (`jini/desktop/python_driver.py`) so Phases 1, 3, 4, and 5 execute immediately even before Rust is installed.

---

## 0. REA Obligation Traceability Matrix

Every feature added (`OBL-ADD-01..12`), every inefficient Jinni subsystem rebuilt (`OBL-REBUILD-01..10`), and every REA residual unknown (`unk_*`) from [`docs/rea_parity_and_rebuild_audit.md`](rea_parity_and_rebuild_audit.md) maps to a concrete phase, module, and test gate below:

| Obligation / Unknown | Summary | Target Module(s) | Phase | Verification Test / Gate |
|---|---|---|---|---|
| `OBL-ADD-01` | Streaming `Perceive -> Plan -> Act -> Verify` Computer-Use Loop + eased motion | `jini/computer_use/loop.py`, `jini/desktop/motion.py` | Phase 3 | `tests/test_computer_use_loop.py` |
| `OBL-ADD-02` | 4 Execution Modes (`dry-run`, `background`, `drive`, `guide`) + consent | `jini/safety/modes.py`, `consent.py`, `bridge.py`, `overlay.html` | Phase 1 | `tests/test_safety_gate_v3.py` |
| `OBL-ADD-03` | Pointer-free `Background` Mode (UIA patterns + `PostMessageW`) + Private single-app capture | `jini/desktop/python_driver.py`, `native/jinni-driver/src/{ax,capture,input,winlist}.rs` | Phase 1–2 | `tests/test_python_driver_offline.py`, `tests/test_rust_driver_e2e.py` |
| `OBL-ADD-04` | Click-through `Guide` Annotation Canvas (`circle`/`box`/`arrow`/`step`/`label`/`clear`) | `native/jinni-driver/src/overlay.rs`, `jini/desktop/python_driver.py` | Phase 1–2 | `tests/test_desktop_commands_and_elements.py`, `cargo test` |
| `OBL-ADD-05` | Fast Typed `Decider` + OS `µs` Verification Predicates (`FocusChanged`, `WindowTitleContains`, ROI `xxh3`) | `jini/computer_use/verify_os.py`, `jini/computer_use/decider.py` | Phase 3 | `tests/test_computer_use_loop.py` |
| `OBL-ADD-06` | Hybrid `Resolver` (UIA `#N` first ~5ms/$0 -> Vision/Grounder/`Dexter-1` fallback) | `jini/computer_use/resolver.py` | Phase 3 | `tests/test_computer_use_loop.py` |
| `OBL-ADD-07` | Speculative `EarlyTranscriber` (starts STT during trailing 250ms pause) | `jini/audio/early_stt.py`, `jini_assistant.py` | Phase 4 | `tests/test_stt_pipeline.py`, `tests/test_early_stt.py` |
| `OBL-ADD-08` | Replayable Learned UI Routines (`(role, label, action)` 0-token replay) | `jini/computer_use/routines.py`, `tools/memory_store.py` | Phase 3 | `tests/test_routines_and_app_notes.py` |
| `OBL-ADD-09` | Per-App Contextual Notes (strict active-app scoping, never weakens gate) | `jini/computer_use/app_notes.py`, `tools/memory_store.py` | Phase 3 | `tests/test_routines_and_app_notes.py` |
| `OBL-ADD-10` | Dual-Direction MCP (`FastMCP` stdio + bearer HTTP server + Brain MCP client) | `jini/mcp/server.py`, `jini/mcp/client.py`, `jini/brain/engine.py` | Phase 5 | `tests/test_mcp_server_and_client.py` |
| `OBL-ADD-11` | Native `gemini-computer-use`, `chatgpt:` Codex CLI, optional `Dexter-1` pointer | `jini/providers/{gemini_computer_use,chatgpt_codex}.py` | Phase 4 | `tests/test_providers_byom.py` |
| `OBL-ADD-12` | 6-Clock JSONL Telemetry + `jini doctor --json` + `jini bench` | `jini/core/telemetry.py`, `jini_assistant.py` | Phase 3 & 5 | `tests/test_cli_doctor_and_bench.py` |
| `OBL-REBUILD-01` | Rebuild `tool_look_at_screen` -> `DesktopDriver` + `FrameRing` + `diff_box` + `WDA` | `jini_assistant.py`, `jini/desktop/frame_ring.py` | Phase 1 & 3 | `tests/test_window_capture_exclusion.py` |
| `OBL-REBUILD-02` | Rebuild `tools/ui_automation.py` -> Cached `CUIAutomation` (`#N`, UWP `CoreWindow`, `IsPassword` block) | `tools/ui_automation.py`, `jini/desktop/elements.py` | Phase 1–2 | `tests/test_ui_automation.py`, `tests/test_rust_driver_e2e.py` |
| `OBL-REBUILD-03` | Rebuild `tool_keyboard_mouse_media` -> Tagged `SendInput` (`KEYEVENTF_UNICODE`, 15ms gap, `release_all`) | `jini_assistant.py`, `jini/desktop/{python_driver.py,commands.py}` | Phase 1–2 | `tests/test_desktop_commands_and_elements.py` |
| `OBL-REBUILD-04` | Rebuild `LiveSession` -> `v1beta`, `x-goog-api-key` header, `1fps` JPEG + gated tools + `EchoGate` | `jini/audio/live_session.py` | Phase 5 | `tests/test_live_session_multimodal.py` |
| `OBL-REBUILD-05` | Rebuild static RMS barge-in & blocking `rec.listen()` -> Time-Indexed `EchoGate` + local STT (`whisper-local`/`onnx-asr`) | `jini/audio/echo_gate.py`, `tools/turn_controller.py`, `jini/audio/stt.py` | Phase 4 | `tests/test_turn_controller.py`, `tests/test_echo_gate.py` |
| `OBL-REBUILD-06` | Rebuild `Brain.ask` -> Streaming text-to-TTS + provider-agnostic tool calling (drop Gemini-only lock) | `jini/brain/engine.py` | Phase 3–4 | `tests/test_brain_resilience.py`, `tests/test_computer_use_loop.py` |
| `OBL-REBUILD-07` | Rebuild `ModelManager` -> `httpx` pooled streaming + 12+ `vendor:model` providers + secret scrubbing (facade preserved) | `jini/providers/*`, `tools/model_manager.py` | Phase 4 | `tests/test_model_manager.py`, `tests/test_providers_byom.py` |
| `OBL-REBUILD-08` | Rebuild `sanitizers.py` + `CONFIRMED_ACTIONS` -> 4-tier `SafetyGate` + `RepeatGuard` + `KillSwitch` + `ConfirmToken` | `jini/safety/*`, `tools/sanitizers.py` | Phase 1 | `tests/test_safety_gate_v3.py`, `tests/test_killswitch_and_repeat_guard.py` |
| `OBL-REBUILD-09` | Extend `data/memory.db` (`ev_b117fccf...`) with additive `app_notes` and `ui_routines` tables | `tools/memory_store.py` | Phase 3 | `tests/test_memory_store.py`, `tests/test_routines_and_app_notes.py` |
| `OBL-REBUILD-10` | Add `WDA_EXCLUDEFROMCAPTURE` to `window.py` & `robot_window.py` (Phase 1); Tauri v2 shell (Phase 6) | `jini/ui/{window,robot_window}.py`, `native/jinni-shell/` | Phase 1 & 6 | `tests/test_window_capture_exclusion.py`, `tests/test_robot_3d_mode.py` |
| `unk_65b57d...` | Probe & verify `WDA_EXCLUDEFROMCAPTURE` on `pywebview` WebView2 + `ULW_ALPHA` `RobotLayeredWindow` | `jini/ui/{window,robot_window}.py` | Phase 1 | Live capture verification + `tests/test_window_capture_exclusion.py` |
| `unk_ae5e49...` | Probe per-app Windows Background Mode UIA pattern matrix vs `Drive` fallback | `native/jinni-driver/src/uia.rs`, `tests/test_rust_driver_e2e.py` | Phase 2 | Fixture + real-app probe matrix log |
| `unk_d11680...` | Measure Gemini Live `v1beta` audio+1fps video+tools vs rebuilt streaming STT/TTS latencies | `jini/audio/live_session.py`, `jini/core/telemetry.py` | Phase 5 | `jini bench` + `logs/computer_use.jsonl` comparison |

---

## 1. Execution Brief & Architecture Overview

### 1.1 Target Windows-First Hybrid Dual-Layer Architecture

```text
+-----------------------------------------------------------------------------------+
| Layer 1: Jinni Python 3.13 Brain, Voice & Personal Ecosystem (download/Jini-Assistant)
|  - jini_assistant.py + jini/brain/engine.py (Streaming text->TTS + ComputerUseLoop)
|  - jini/audio/ (wake.py, vad.py, echo_gate.py, early_stt.py, stt.py, tts.py, live_session.py)
|  - jini/providers/ (vendor:model: Ollama, OpenAI, Anthropic, DeepSeek, Gemini CUA, Codex, Groq, OpenRouter)
|  - jini/safety/ (ExecutionMode, 4-tier SafetyGate, RepeatGuard, KillSwitch, Consent)
|  - jini/computer_use/ (Resolver, Decider, OS Verify, Streaming Loop, Instant, Routines, AppNotes)
|  - jini/mcp/ (FastMCP Server [stdio + bearer HTTP] & Brain MCP Client)
|  - tools/ (Classroom, Email, LinkedIn, Messenger, Telegram, Lab Report, Memory DB, Routine, Briefing)
+-----------------------------------------+-----------------------------------------+
                                          |
                 DesktopDriver Interface (jini/desktop/driver_base.py)
                   Local WebSocket + Binary Media (>BdI) + HMAC Proof
                                          |
         +--------------------------------+--------------------------------+
         | (Primary: Phase 2 — Rust)                                       | (Fallback: Phase 1 — Python)
+--------v----------------------------------------+   +--------------------v--------------------+
| Layer 2A: native/jinni-driver/ (jinni-driver.exe)|   | Layer 2B: jini/desktop/python_driver.py |
|  - WinRT Windows.Graphics.Capture (D3D11+Private)|   |  - mss / GDI BitBlt + diff_box        |
|  - CUIAutomation cached tree (#N, no IsPassword) |   |  - uiautomation / comtypes UIA        |
|  - Background Mode (UIA patterns + PostMessageW) |   |  - ctypes SendInput (EVENT_TAG)       |
|  - Drive Mode (SendInput + EVENT_TAG + 15ms gap) |   |  - ctypes WH_KEYBOARD_LL / WH_MOUSE_LL|
|  - WH_KEYBOARD_LL + WH_MOUSE_LL (Escx2, takeover)|   |    (failsafe timeout -> auto-stop)    |
|  - UpdateLayeredWindow HUD + WDA_EXCLUDEFROMCAPTURE  |                                         |
+--------------------------------------------------+   +-----------------------------------------+
```

### 1.2 Reference Codebase Study Map (Read Before Coding Each Module)

| Capability | Exact Reference Files to Inspect |
|---|---|
| Win32 `WDA_EXCLUDEFROMCAPTURE`, `PhysicalPixels` RAII, `Dib` | `references/DeskDive/src/desktop/win32.rs`, `src/desktop/win32/gdi.rs`, `src/overlay/win32.rs` |
| Win32 `SendInput`, virtual-desktop pixel-center quantization, `TEXT_CHAR_GAP = 15ms` | `references/DeskDive/src/desktop/win32/input.rs`, `references/freefall/clients/windows/src/win/input.rs` |
| WinRT `Windows.Graphics.Capture` D3D11 + Private Mode compositing | `references/freefall/clients/windows/src/win/capture.rs`, `clients/windows/src/win/jpeg.rs` |
| Windows `CUIAutomation` cached tree + `IsPassword` blocking + UIA Patterns | `references/freefall/clients/windows/src/win/ax.rs`, `clients/windows/src/uia.rs` |
| Low-level `WH_KEYBOARD_LL` / `WH_MOUSE_LL` takeover + double-`Esc` | `references/freefall/clients/windows/src/win/monitor.rs`, `clients/windows/src/hooks.rs`, `src/freefall/safety/killswitch.py` |
| Client-Brain WS Protocol + Binary `>BdI` Framing + HMAC Proof | `references/freefall/protocol/freefall-protocol.v1.json`, `references/freefall/src/freefall/server/session.py` |
| 4-Tier `SafetyGate` + Regex Shell Guards + Element Label Floor | `references/freefall/src/freefall/safety/gate.py`, `references/DeskDive/src/control/gate.rs` |
| Streaming Loop + `RepeatGuard` + Eased Motion + OS `µs` Verifier | `references/freefall/src/freefall/brain/loop.py`, `references/DeskDive/src/control/{owner,motion}.rs`, `src/models/verify/mod.rs` |
| Hybrid `Resolver` + `Decider` + `EarlyTranscriber` + `EchoGate` | `references/freefall/src/freefall/live/resolve.py`, `src/freefall/decide/`, `src/freefall/audio/early.py`, `references/DeskDive/src/models/brain/echo.rs` |
| Learned `Routines` + `AppNotes` | `references/freefall/src/freefall/tasks/routines.py`, `src/freefall/app_notes.py` |
| Universal `vendor:model` + `gemini_computer_use` + `chatgpt` + Key Scrubbing | `references/freefall/src/freefall/providers/{__init__,openai_compatible,anthropic,deepseek,gemini_computer_use,chatgpt}.py`, `src/freefall/redact.py` |
| Gemini Live Audio + `1 fps` Video + Tools | `references/DeskDive/src/models/brain/gemini_live.rs`, `references/freefall/src/freefall/live/agent.py` |
| `FastMCP` Stdio + Bearer-Auth HTTP Server | `references/freefall/src/freefall/mcp/__init__.py`, `references/DeskDive/src/mcp.rs` |

### 1.3 Non-Negotiable Invariants
1. **Preserve Active Work & Tests:** Keep existing uncommitted 3D Robot files (`jini/ui/robot_window.py`, `assets/robot/`, `tools/robot/`, `jini/audio/envelope.py`) and keep all **57 existing pytest test files** passing at every phase boundary.
2. **Never Read Password Fields:** In both Python and Rust UIA traversal, if `IsPassword` is `true` (or unreadable/unknown), mask the node AND its entire subtree — never expose values or draw/inspect over it.
3. **Local-Only Human Confirmation:** Destructive confirmations (`Confirm` / `Cancel`) MUST be resolved only by local HUD button clicks, local CLI stdin, or local spoken confirmation — **never** via MCP calls or synthetic inputs tagged with `EVENT_TAG`.
4. **Safe Default Modes:** CLI (`jini run`) and headless MCP (`jini mcp`) default to `dry-run`; `Drive` mode requires explicit opt-in (`drive_consent`).
5. **Guaranteed Input Release:** Every error, cancel, takeover, or double-`Esc` kill switch MUST invoke `driver.release_all()`.
6. **Zero Secret Leaks:** Expand `_SECRET_CONFIG_KEYS` in `jini/core/config.py`; never write API keys/tokens to `config.json` or logs, and scrub secrets from all provider error messages.
7. **Windows `pywebview` Hit-Testing Rule:** In `jini/ui/window.py`, NEVER set `transparent=True` or `Form.TransparencyKey` on the main WebView2 host window.
8. **Additive `memory.db` Schema Only:** Preserve `profile_facts` and `conversation_fts` in `data/memory.db` (`ev_b117fccf...`) untouched; only add new tables (`app_notes`, `ui_routines`).

---

## 2. Target Directory & Module Layout

```text
download/Jini-Assistant/
├── jini/
│   ├── core/
│   │   ├── config.py                  [REBUILD: add driver, safety, computer_use, providers, mcp, echo_gate, early_stt + secret keys]
│   │   └── telemetry.py               [ADD: OBL-ADD-12 SessionClock 6-clock JSONL -> logs/computer_use.jsonl]
│   ├── desktop/                       [ADD/REBUILD: Layer 2 contract + Pure-Python fallback]
│   │   ├── __init__.py
│   │   ├── protocol.py                [JSON envelope + >BdI binary frame codec + HMAC-SHA256 proof]
│   │   ├── driver_base.py             [Abstract DesktopDriver interface]
│   │   ├── elements.py                [AxElement, AxElementTable (#1..#N), hit-testing, IsPassword stripping]
│   │   ├── commands.py                [Unified Command grammar parser, coordinate mapper, MUTATING/POINTER sets]
│   │   ├── motion.py                  [ADD: OBL-ADD-01 eased minimum-jerk pointer travel]
│   │   ├── frame_ring.py              [Thread-safe latest-frame ring + diff_box ROI detector + xxh3 frame hash]
│   │   ├── python_driver.py           [Pure Python 3.13 fallback (mss/GDI + UIA + tagged SendInput + LL hooks)]
│   │   └── rust_client.py             [Managed jinni-driver.exe spawner, WS client, auto-fallback]
│   ├── safety/                        [REBUILD: OBL-REBUILD-08 + OBL-ADD-02]
│   │   ├── __init__.py
│   │   ├── modes.py                   [ExecutionMode: DRY_RUN | BACKGROUND | DRIVE | GUIDE]
│   │   ├── killswitch.py              [Double-Esc within 1.0s + physical takeover + release_all]
│   │   ├── repeat_guard.py            [RepeatGuard: blocks >=4 identical/near-identical actions]
│   │   ├── gate.py                    [4-tier SafetyGate + English/Bengali label floor + local ConfirmToken]
│   │   └── consent.py                 [First-run remote screen/audio disclosure & consent store]
│   ├── computer_use/                  [ADD: OBL-ADD-01, 05, 06, 08, 09]
│   │   ├── __init__.py
│   │   ├── verify_os.py               [ADD: OBL-ADD-05 µs OS predicates (FocusChanged, WindowTitleContains, ROI xxh3)]
│   │   ├── resolver.py                [ADD: OBL-ADD-06 Hybrid Resolver (UIA #N -> Vision/Grounder/Dexter-1)]
│   │   ├── decider.py                 [ADD: OBL-ADD-05 Fast Decider (LocalHeuristic / Structured / OpenAI Decisions)]
│   │   ├── instant.py                 [ADD: 0ms desktop/browser/scroll/open fast-path]
│   │   ├── routines.py                [ADD: OBL-ADD-08 Safe learned UI routines ((role, label, action))]
│   │   ├── app_notes.py               [ADD: OBL-ADD-09 Per-app contextual notes (max 10 apps x 5 lines)]
│   │   └── loop.py                    [ADD: OBL-ADD-01 Streaming Perceive -> Plan -> Act -> Verify loop]
│   ├── providers/                     [REBUILD: OBL-REBUILD-07 + OBL-ADD-11]
│   │   ├── __init__.py                [vendor:model registry & get_provider()]
│   │   ├── base.py                    [Provider ABC, Message, FrameAttachment, ToolSpec, redact_secrets()]
│   │   ├── _http.py                   [Pooled httpx streaming SSE + connection reuse]
│   │   ├── gemini.py                  [Google Gemini streaming + vision + tool calling]
│   │   ├── gemini_computer_use.py     [ADD: OBL-ADD-11 Native Gemini Computer Use (0-999 grid)]
│   │   ├── openai_compat.py           [Ollama, LM Studio, vLLM, Groq, OpenRouter, xAI, generic]
│   │   ├── openai_responses.py        [OpenAI Responses API]
│   │   ├── anthropic.py               [Anthropic Messages API streaming + vision + tools]
│   │   ├── deepseek.py                [DeepSeek Chat + ASR]
│   │   └── chatgpt_codex.py           [ADD: OBL-ADD-11 Zero-key Codex CLI provider]
│   ├── mcp/                           [ADD: OBL-ADD-10]
│   │   ├── __init__.py
│   │   ├── server.py                  [FastMCP server: stdio + bearer-auth HTTP (127.0.0.1:8766)]
│   │   └── client.py                  [External MCP server connector -> dynamic Brain tool registration]
│   ├── audio/
│   │   ├── echo_gate.py               [REBUILD: OBL-REBUILD-05 Time-Indexed EchoGate (150ms tail, 2.25x power)]
│   │   ├── early_stt.py               [ADD: OBL-ADD-07 Speculative EarlyTranscriber]
│   │   ├── stt.py                     [REBUILD: add whisper-local loopback + optional onnx-asr offline STT]
│   │   └── live_session.py            [REBUILD: OBL-REBUILD-04 v1beta + x-goog-api-key + 1fps video + tools + EchoGate]
│   ├── brain/
│   │   └── engine.py                  [REBUILD: OBL-REBUILD-06 streaming text->TTS + provider-agnostic tools + ComputerUse]
│   └── ui/
│       ├── window.py                  [REBUILD: OBL-REBUILD-10 WDA_EXCLUDEFROMCAPTURE + verify]
│       ├── robot_window.py            [REBUILD: OBL-REBUILD-10 apply WDA_EXCLUDEFROMCAPTURE to RobotLayeredWindow]
│       └── bridge.py                  [EDIT: mode switcher, Confirm/Cancel pill RPC, Stop switch]
├── native/
│   └── jinni-driver/                  [ADD: Phase 2 Rust native Windows driver]
│       ├── Cargo.toml
│       └── src/
│           ├── main.rs                [WS loopback server + CLI + --doctor + --bench]
│           ├── protocol.rs            [Envelope serde, HMAC owner proof, binary >BdI frames]
│           ├── winlist.rs             [Process/window ownership, UWP CoreWindow owner resolution]
│           ├── capture.rs             [WinRT Windows.Graphics.Capture D3D11 + Private Mode + WIC JPEG]
│           ├── uia.rs                 [CUIAutomation cached TreeScope_Subtree + Background UIA patterns]
│           ├── input.rs               [Background PostMessageW + Drive SendInput (EVENT_TAG, 15ms gap)]
│           ├── hooks.rs               [WH_KEYBOARD_LL + WH_MOUSE_LL on dedicated pump thread]
│           ├── overlay.rs             [UpdateLayeredWindow tiny-skia click-through annotations + WDA]
│           └── bin/fixture.rs         [Offline Win32 test window (text field, password field, button)]
├── protocol/
│   └── jinni-driver.v1.json           [Formal JSON Schema for driver wire protocol]
├── tools/
│   ├── model_manager.py               [REBUILD: OBL-REBUILD-07 backward-compatible facade over jini.providers]
│   ├── ui_automation.py               [REBUILD: OBL-REBUILD-02 backward-compatible facade over DesktopDriver]
│   ├── memory_store.py                [REBUILD: OBL-REBUILD-09 additive app_notes + ui_routines tables]
│   ├── turn_controller.py             [REBUILD: OBL-REBUILD-05 integrate EchoGate + EarlyTranscriber hook]
│   └── sanitizers.py                  [REBUILD: OBL-REBUILD-08 add pipe-to-interpreter & encoded PS deny rules]
├── overlay.html                       [EDIT: mode badge/switcher, local Confirm/Cancel pill, Stop pill, BYOM settings]
├── jini_assistant.py                  [REBUILD/EDIT: wire DesktopDriver, EchoGate, EarlySTT, SafetyGate, CLI subcommands]
├── pyproject.toml                     [EDIT: add httpx, mcp, optional onnx-asr extras]
└── tests/                             [NEW SUITES alongside existing 57 suites]
    ├── test_safety_gate_v3.py
    ├── test_killswitch_and_repeat_guard.py
    ├── test_desktop_commands_and_elements.py
    ├── test_python_driver_offline.py
    ├── test_window_capture_exclusion.py
    ├── test_rust_driver_e2e.py
    ├── test_computer_use_loop.py
    ├── test_routines_and_app_notes.py
    ├── test_providers_byom.py
    ├── test_echo_gate.py
    ├── test_early_stt.py
    ├── test_live_session_multimodal.py
    ├── test_mcp_server_and_client.py
    └── test_cli_doctor_and_bench.py
```

---

## 3. Core Protocols, Schemas & Data Contracts

### 3.1 Four Operating Modes (`jini/safety/modes.py`, `OBL-ADD-02`)

| Mode | Capture Scope | Input Injection | UIA / AX | User Input Behavior |
|---|---|---|---|---|
| `dry-run` (CLI/MCP default) | Screen & UIA tree | **None** — prints/annotates planned steps only | Read-only (`IsPassword` masked) | Any user input cancels plan |
| `background` (Desktop default) | Screen OR `Private` (bound app only) | **No cursor move.** UIA patterns (`Invoke`, `Toggle`, `Value`, `SelectionItem`, `ExpandCollapse`) + `PostMessageW` | Full cached tree + pattern execution | User keeps working in other apps; `Esc×2` stops everything |
| `drive` (Explicit opt-in) | Screen OR `Private` | Real `SendInput` (`EVENT_TAG = 0x4A49_4E49`), 15ms Unicode gap, DPI virtual-desktop coords | `#N` targeting & verification | **Physical mouse move > deadband or any key press immediately pauses/takes over** + `Esc×2` stops |
| `guide` | Screen | **Never clicks or types.** Draws click-through `circle`/`box`/`arrow`/`step`/`label` | Read-only for `#N` anchors | Single `Esc` clears drawings |

### 3.2 Driver Wire Protocol (`protocol/jinni-driver.v1.json`)
- **Transport:** Loopback WebSocket `ws://127.0.0.1:<ephemeral_port>/v1/driver` (lock file `~/.jinni/driver.lock.json` with `port`, `pid`, `nonce`).
- **Authentication:** `owner_proof = HMAC-SHA256(driver_token, "jinni driver\n" + owner_nonce)`. Raw token never crosses JSON envelopes.
- **Binary Frames:** `struct.pack(">BdI", kind, ts, seq)` (`13` bytes big-endian header) + JPEG bytes (`kind=1` full frame, `kind=2` ROI delta).
- **Text JSON Envelopes:** `session.init`, `session.ready`, `capture.snapshot`, `capture.frame.meta`, `ax.refresh`, `ax.elements`, `command.exec`, `command.result`, `overlay.draw`, `overlay.clear`, `input.release_all`, `hook.event` (`takeover`, `escape_double`, `escape_single`, `hooks_lost`), `driver.shutdown`.

### 3.3 Unified Action Grammar & `AxElement` (`jini/desktop/commands.py`, `elements.py`)
- `AxElement(index, role, name, automation_id, rect, enabled, is_password, in_dialog, hwnd, patterns)` — when `is_password=True`, `name` is masked if sensitive and value is **never** read or serialized.
- **Verbs:** `click`, `double`, `right_click`, `move`, `drag`, `scroll`, `type`, `press`, `hold`, `release`, `el_press`, `el_type`, `el_focus`, `open_target`, `wait`, `inspect`, `draw`, `say`, `done`.
- **Targeting:** `{"element": int}` (`#N` re-verified live before click -> `stale_target` if moved/disabled), `{"query": str}` (Hybrid Resolver), or `{"norm": [x, y]}` (`[0, 1]` mapped via `DisplayInfo`).

### 3.4 4-Tier `SafetyGate` (`jini/safety/gate.py`, `OBL-REBUILD-08`)
1. **Tier 1 — Hard Deny:** Extends `tools/sanitizers.py` (`validate_shell_command`) + Freefall pipe-to-interpreter rules (`curl|sh`, `iwr|iex`, `pwsh -EncodedCommand`, stdin `python`/`node`), any `is_password=True` inspection/leak, and unguarded agent self-launch.
2. **Tier 2 — Always Confirm:** `alt+f4`, `ctrl+w`, `ctrl+q`, `ctrl+shift+w`, `shift+delete`, multiline `type`, plus all `CONFIRMED_ACTIONS` (`shutdown`, `restart`, `sleep`, `lock`, `shell`, `send_email`, `publish_linkedin_post`).
3. **Tier 3 — Fast Decider Risk Check:** Skipped only on safe single-line `el_press`/`el_type` into ordinary non-dialog text/search fields (`fast_name_ok`). Otherwise `Decider.assess_risk(frame, cmd, target_el)` (`timeout=1.5s`; timeout/error fails closed to `confirm`).
4. **Tier 4 — Element / Label Risk Floor:** Forces `confirm` on English + Bengali destructive words (`delete`, `remove`, `send`, `pay`, `buy`, `checkout`, `publish`, `submit`, `approve`, `grant`, `মুছে`, `ডিলিট`, `পাঠান`, `সেন্ড`, `পেমেন্ট`, `কিনুন`, `পাবলিশ`, `সাবমিট`, `অনুমোদন`), ignoring back-out buttons (`Cancel`, `বাতিল`).
- **Local-Only `ConfirmToken`:** Random per-prompt `confirm_id` accepted **only** from local HUD JS bridge, local CLI stdin, or local STT — never from MCP or `EVENT_TAG` synthetic input.

---

## 4. Detailed Phase-by-Phase Implementation Blueprint

### Phase 0: Baseline Lock & Toolchain Preparation
1. Run full existing baseline suite in `download/Jini-Assistant`:
   ```powershell
   cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant"
   .\.venv\Scripts\python.exe -m pytest
   ```
2. Optional Rust toolchain installation (required for Phase 2; Phases 1, 3, 4, 5 work immediately on Pure-Python fallback):
   ```powershell
   winget install --id Rustlang.Rustup -e
   winget install --id Microsoft.VisualStudio.2022.BuildTools -e --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
   ```

---

### Phase 1: Capture-Excluded HUD, Safety Harness & Pure-Python Desktop Driver
**Satisfies:** `OBL-ADD-02`, `OBL-ADD-03` (Python tier), `OBL-ADD-04` (Python tier), `OBL-REBUILD-01` (foundation), `OBL-REBUILD-02` (Python UIA), `OBL-REBUILD-03` (SendInput), `OBL-REBUILD-08`, `OBL-REBUILD-10` (Phase 1 HUD exclusion), closes **`unk_65b57d...`**.

1. **Rebuild HUD Capture Exclusion (`jini/ui/window.py`, `jini/ui/robot_window.py`):**
   - Implement `exclude_from_capture(hwnd: int) -> bool`: call `SetWindowDisplayAffinity(hwnd, 0x11)` (`WDA_EXCLUDEFROMCAPTURE`) and verify via `GetWindowDisplayAffinity(hwnd, &actual)`.
   - Invoke on `configure_native_window()`, `park_host_window(..., parked=False)`, and `RobotLayeredWindow` creation (`jini/ui/robot_window.py`).
   - Implement hide+`DwmFlush()` fallback (`capture_exclude_fallback_hide`) if `GetWindowDisplayAffinity` fails on older Windows.
   - **Close `unk_65b57d...`:** Run a live desktop probe capturing a screenshot while both Genie HUD and 3D Robot HUD are visible and verify neither appears in the captured frame.
2. **Build `jini/safety/` (`modes.py`, `killswitch.py`, `repeat_guard.py`, `gate.py`, `consent.py`) + Rebuild `tools/sanitizers.py`:**
   - Wire `validate_shell_command` + pipe-to-interpreter rules + 4-tier `SafetyGate` + `RepeatGuard(limit=4, tol=0.008)` + `KillSwitch(window_s=1.0)`.
3. **Build `jini/desktop/` (`protocol.py`, `driver_base.py`, `elements.py`, `commands.py`, `frame_ring.py`, `python_driver.py`) + `protocol/jinni-driver.v1.json`:**
   - `python_driver.py`: scoped `SetThreadDpiAwarenessContext(-4)` RAII, `mss`/GDI capture, `diff_box` ROI detector + `xxh3`/sha256 frame hash, `uiautomation` cached tree (`IsPassword` subtree blocked), `SendInput` with `EVENT_TAG = 0x4A49_4E49` + virtual-desktop pixel-center math + `15ms` `TEXT_CHAR_GAP`, dedicated `WH_KEYBOARD_LL`/`WH_MOUSE_LL` thread (`hooks_lost` fail-safe).
   - Rebuild `tools/ui_automation.py` (`WindowsUIAutomation`) as a backward-compatible facade delegating to `DesktopDriver` / `AxElementTable` (eliminating blind `pyautogui.press("enter")`).
4. **Update HUD (`jini/ui/bridge.py`, `overlay.html`):**
   - Add 4-mode pill (`Dry-run` / `BG` / `Drive` / `Guide`), Stop (`Esc×2`) button, and local-only `Confirm` / `Cancel` 30s countdown card.
5. **Phase 1 Verification *(COMPLETED — 2026-12-17)*:**
   - Full suite verified after all Phase 1 & double-check audit fixes: **`250 passed, 1 warning in 26.29s`** (`223` baseline + `27` new tests across the 5 Phase 1 test suites), `py_compile` exit `0`.
   - Paired live Windows GDI capture-exclusion probes passed on both HUD hosts (`RobotLayeredWindow`: `32400/32400 -> 0/32400` magenta pixels; stationary `pywebview` Edge WebView2 `transparent=False`: `29100/29100 -> 0/29100`). Open Phase 2+ items and remaining multi-monitor/RDP edge cases are tracked in [`docs/rea_parity_and_rebuild_audit.md`](rea_parity_and_rebuild_audit.md).
   ```powershell
   cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant"
   .\.venv\Scripts\python.exe -m pytest tests/test_safety_gate_v3.py tests/test_killswitch_and_repeat_guard.py tests/test_desktop_commands_and_elements.py tests/test_python_driver_offline.py tests/test_window_capture_exclusion.py
   .\.venv\Scripts\python.exe -m pytest
   ```

---

### Phase 2: Native Rust Windows Driver (`native/jinni-driver/`)
**Satisfies:** `OBL-ADD-03` (native tier), `OBL-ADD-04` (native `tiny-skia` tier), `OBL-REBUILD-01..03` (native `< 10ms` tier), closes **`unk_ae5e49...`**.

1. **Crate Setup (`native/jinni-driver/Cargo.toml`):** Pin `windows = "0.62.2"` (exact features from `references/freefall/clients/windows/Cargo.toml`), `tokio`, `tokio-tungstenite`, `serde`, `serde_json`, `hmac`, `sha2`, `tiny-skia`, `cosmic-text`, `clap`.
2. **Rust Modules (`native/jinni-driver/src/`):**
   - `winlist.rs`: PID + start time `TargetBinding` + UWP `CoreWindow` owner resolution.
   - `capture.rs`: Persistent D3D11 `Windows.Graphics.Capture` (`Direct3D11CaptureFramePool`) + Private Mode black-masked single-window compositing (`no_target_app` error, never falls back to monitor) + WIC JPEG.
   - `uia.rs`: MTA COM `CUIAutomation` + `IUIAutomationCacheRequest` (`3000` nodes, depth `40`, `IsPassword` subtree blocked) + Background Mode UIA patterns (`Invoke`, `Toggle`, `SelectionItem`, `ExpandCollapse`, `Value.SetValue`, `SetFocus`, `LegacyIAccessible`).
   - `input.rs`: Background `PostMessageW` (checked via `owned_by`) + Drive `SendInput` (`EVENT_TAG`, pixel-center virtual desktop, `KEYEVENTF_EXTENDEDKEY`, `15ms` `TEXT_CHAR_GAP`, `HeldState` + `release_all()`).
   - `hooks.rs`: Dedicated `WH_KEYBOARD_LL` + `WH_MOUSE_LL` pump thread (`LOST` atomic fail-safe).
   - `overlay.rs`: Click-through `UpdateLayeredWindow` (`tiny-skia` + `cosmic-text`) with `WDA_EXCLUDEFROMCAPTURE`.
   - `bin/fixture.rs`: Offline Win32 test window (text box, password box, button, status label).
3. **Python Manager (`jini/desktop/rust_client.py`):** Spawn `jinni-driver.exe --port 0 --parent-pid <pid>`, HMAC `session.ready` handshake, graceful fallback to `python_driver.py`.
4. **Close `unk_ae5e49...`:** Run E2E probe matrix against `fixture.exe` and real Windows apps (Chrome/Edge, Notepad, VS Code, Explorer, UWP Calculator) recording `ax-press`, `ax-value`, `pid-events`, or `drive` fallback behavior.
5. **Phase 2 Verification *(COMPLETED — 2026-12-18)*:**
   - Built via lightweight per-user **`Rustlang.Rustup`** (`rustc 1.100.1`, `stable-x86_64-pc-windows-gnu`) + portable **`BrechtSanders.WinLibs.POSIX.UCRT`** (`GCC 16.2` / `MinGW-w64 14.0`, zero admin UAC / zero bloated VS IDE).
   - Release binaries compiled cleanly (`cargo test`: **`10 passed; 0 failed`**, `cargo build --release`: zero warnings): `jinni-driver.exe` (`3.55 MB` / `3,719,680 B`) + `jinni-fixture.exe` (`281 KB` / `288,256 B`).
   - Python full suite after wiring `RustDesktopDriver` (`create_desktop_driver()` in `jini_assistant.py` and `jini/core/cli.py`): **`288 passed, 1 warning in 42.38s`** (including `tests/test_rust_driver_e2e.py` `4` passed: missing-binary fallback, unauthorized HMAC proof rejection, live `jinni-fixture.exe` Background `ax-value`/`ax-invoke`/`password_protected`/Private Mode/`tiny-skia` overlay, and `doctor`/`bench`).
   - Live Windows 11 host `bench --iterations 8` speedup (`backend="rust"`, `capture_api="wgc-d3d11"`): `capture_ms` dropped **4.64×** (`90.611 ms` -> **`19.52 ms` p50**, `158,225` avg JPEG bytes), `uia_ms` (`2,528` Chrome/Electron IDE nodes) dropped **4.3×** after caching `UIA_Is*PatternAvailablePropertyId` inside `IUIAutomationCacheRequest` (`1,466 ms` -> **`341.683 ms` p50**), and real-app probes (`Jinni Fixture`, `UWP Calculator` `CoreWindow`, `Electron/IDE`, minimized `Chrome` fail-closed `no_target_app`) verified.
   - Only optional **Phase 6** (`Tauri v2` desktop shell replacing `pywebview`/`pythonnet`/WinForms) remains open; see [`docs/rea_parity_and_rebuild_audit.md`](rea_parity_and_rebuild_audit.md) Section 9.
   ```powershell
   cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant\native\jinni-driver"
   cargo test
   cargo build --release
   cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant"
   .\.venv\Scripts\python.exe -m pytest tests/test_rust_driver_e2e.py
   .\.venv\Scripts\python.exe -m pytest -q
   ```

---

### Phase 3: Autonomous Computer-Use Loop, OS Verifier, Routines & Memory Upgrade
**Satisfies:** `OBL-ADD-01`, `OBL-ADD-05`, `OBL-ADD-06`, `OBL-ADD-08`, `OBL-ADD-09`, `OBL-ADD-12` (telemetry), `OBL-REBUILD-01`, `OBL-REBUILD-06` (streaming loop), `OBL-REBUILD-09`.

1. **Instant Desktop Commands (`jini/computer_use/instant.py`):** 0ms deterministic `scroll`, `next/prev tab`, `zoom`, `refresh`, `back`, `clear annotations`, `open_target` (routed via `SafetyGate` + current `ExecutionMode`).
2. **OS `µs` Verifier & Fast `Decider` (`jini/computer_use/verify_os.py`, `decider.py`):**
   - `verify_os.py`: `FocusChanged`, `WindowTitleContains`, `CursorMoved`, and ROI `xxh3`/digest hash comparison before calling any cloud vision verifier.
   - `decider.py`: typed `yes/no`, `choice`, `risk_score` over `local` heuristic, `structured:<provider:model>`, or `openai-decisions`.
3. **Hybrid `Resolver` (`jini/computer_use/resolver.py`) & Eased Motion (`jini/desktop/motion.py`):**
   - UIA `#N` ordinal/role scoring first (~5ms, $0) -> vision/grounder/`Dexter-1` fallback.
4. **Learned UI Routines & Per-App Notes (`jini/computer_use/routines.py`, `app_notes.py`, `tools/memory_store.py`):**
   - Add additive `app_notes` and `ui_routines` tables to `MemoryStore._init_db()` (`data/memory.db`, keeping `profile_facts` and `conversation_fts` intact — `OBL-REBUILD-09`).
   - `routines.py`: record/replay safe `(role, label, action)` sequences with live table validation and zero secret capture.
   - `app_notes.py`: inject active-app notes strictly when `target_app` or frontmost app matches (`app_key`), max `10` apps × `5` lines × `200` chars.
5. **Streaming `ComputerUseLoop` (`jini/computer_use/loop.py`) & `SessionClock` (`jini/core/telemetry.py`):**
   - Bounded 20-step streaming `Perceive -> Plan -> Gate -> Act -> Verify` loop writing 6-clock timings (`observe_ms`, `transport_ms`, `inference_ms`, `gate_ms`, `dispatch_ms`, `verify_ms`) to `logs/computer_use.jsonl`.
6. **Rebuild `Brain.ask` (`jini/brain/engine.py`) & `jini_assistant.py`:**
   - Stream text deltas into clause-pipelined `TTSEngine` (`OBL-REBUILD-06`); replace brittle `_TOOL_ACTION_HINTS` with structured routing; register `tool_computer_use`, `tool_annotate_screen`, `tool_run_ui_routine`, `tool_manage_app_note`; rebuild `tool_look_at_screen` & `tool_keyboard_mouse_media` onto `DesktopDriver`.
7. **Phase 3 Verification *(COMPLETED — 2026-12-17)*:**
   - Full suite verified after all Phase 3 implementations & lock-reentrancy fix: **`260 passed, 1 warning in 31.66s`** (`250` Phase 1/baseline tests + `10` new Phase 3 tests across `test_computer_use_loop.py` and `test_routines_and_app_notes.py`).
   - Additive SQLite schema (`profile_facts` + `conversation_fts` intact alongside `app_notes` & `ui_routines`) verified via REA `inspect_sqlite_database` (`ev_016421195e4881eab1a2a9de21b997561be862f114cc2d63c5e80d5e8bc6cf0b`). Phase 2 remains queued behind `rustc`/`cargo` installation.
   ```powershell
   cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant"
   .\.venv\Scripts\python.exe -m pytest tests/test_computer_use_loop.py tests/test_routines_and_app_notes.py tests/test_memory_store.py
   .\.venv\Scripts\python.exe -m pytest
   ```

---

### Phase 4: Universal BYOM, Time-Indexed EchoGate & Speculative Local Voice
**Satisfies:** `OBL-ADD-07`, `OBL-ADD-11`, `OBL-REBUILD-05`, `OBL-REBUILD-06` (provider-agnostic tools), `OBL-REBUILD-07`.

1. **Universal `jini/providers/` + Rebuild `tools/model_manager.py`:**
   - `httpx` pooled streaming adapters (`base.py`, `_http.py`, `registry.py`): `ollama:`, `lmstudio:`, `vllm:`, `openai-compatible:`, `openai:`, `anthropic:`, `deepseek:`, `openrouter:`, `groq:`, `gemini:`, `gemini-computer-use:` (`ENVIRONMENT_DESKTOP`, 0–999 grid), `chatgpt:` (zero-key Codex CLI).
   - `redact_secrets()` scrubs API keys/tokens from all logs and UI errors; expand `_SECRET_CONFIG_KEYS` in `jini/core/config.py`.
   - Enable tool calling in `Brain.ask()` across **any** tool-capable provider (not just Gemini). Keep `ModelManager` 100% backward-compatible for all existing callers/tests.
2. **Rebuild Acoustic Barge-In (`jini/audio/echo_gate.py`, `tools/turn_controller.py`) — `OBL-REBUILD-05`:**
   - Implement DeskDive's time-indexed `EchoGate`: `speaker(pcm_24k)` tracks playback chunk timestamps, `150 ms` `ECHO_TAIL`, and `400 ms` `VOICE_HOLD`; `microphone(pcm_16k)` admits near-end speech only when `power(mic) > speaker_power * 2.25` (`1.5x` RMS) while speaker is active.
   - Replace static `talking_threshold=2200.0` heuristics in `TurnController` with `EchoGate` + `SileroVAD` while keeping legacy constructor/test signatures intact.
3. **Speculative `EarlyTranscriber` (`jini/audio/early_stt.py`) + Local Offline STT (`jini/audio/stt.py`) — `OBL-ADD-07`, `OBL-REBUILD-05`:**
   - Continuous 16kHz PCM ring buffer replaces blocking `rec.listen()`; `EarlyTranscriber` triggers STT during trailing `250 ms` pause and discards cleanly if speech resumes (`after_margin_db` noise-floor tracker).
   - Add `whisper-local` (loopback `127.0.0.1` / `::1`, `allow_redirects=False`, proxy-bypassed) and optional `onnx-asr` (`parakeet:v3` / `whisper:small`) to `jini/audio/stt.py` with `BANGLISH_PRIME_PROMPT` / ISO `bn` hint.
4. **Phase 4 Verification *(COMPLETED — 2026-12-18)*:**
   - Full suite verified after all Phase 4 implementations: **`270 passed, 1 warning in 37.60s`** (`260` pre-Phase-4 tests + `10` new Phase 4 tests across `test_providers_byom.py`, `test_echo_gate.py`, and `test_early_stt.py`). Phase 2 remains queued behind `rustc`/`cargo` installation; Phase 5 (`LiveSession`, `FastMCP`, CLI `doctor`/`bench`/`run`) is next.
   ```powershell
   cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant"
   .\.venv\Scripts\python.exe -m pytest tests/test_providers_byom.py tests/test_echo_gate.py tests/test_early_stt.py tests/test_model_manager.py tests/test_turn_controller.py tests/test_stt_pipeline.py
   .\.venv\Scripts\python.exe -m pytest
   ```

---

### Phase 5: Multimodal Live Voice+Screen, Dual-Direction MCP & CLI Suite
**Satisfies:** `OBL-ADD-10`, `OBL-ADD-12`, `OBL-REBUILD-04`, closes **`unk_d11680...`**.

1. **Rebuild `jini/audio/live_session.py` (`OBL-REBUILD-04`):**
   - Switch to `v1beta` `BidiGenerateContent` with `x-goog-api-key` header (remove URL `?key=`).
   - Replace `asyncio.sleep(0.01)` queue polling with `asyncio.Queue` + coalesced observation handling.
   - Stream `diff_box`-gated `1 fps` HUD-excluded JPEG frames (`realtime_input.video`, honoring Private mode).
   - Register `act`, `find`, `check`, `draw`, `task`, plus Jinni's personal tools in `setup.tools`; route `toolCall` through `SafetyGate` + `RepeatGuard`; support `toolCallCancellation` and `EchoGate` barge-in.
2. **Build Dual-Direction MCP (`jini/mcp/server.py`, `jini/mcp/client.py`, `OBL-ADD-10`):**
   - **Server (`FastMCP`):** `jini mcp` (`stdio`) + `jini mcp --http 127.0.0.1:8766` (bearer token `>=32` ASCII chars verified with `hmac.compare_digest`). Exposes `jinni_observe`, `jinni_run_task`, `jinni_task_status`, `jinni_act`, `jinni_decide`, `jinni_annotate`, `jinni_set_mode`, `jinni_stop`, `jinni_memory`, `jinni_briefing`, `jinni_routine`, `jinni_lab_report`.
   - **Client:** Connect `Brain` to configured external `mcp_servers` (`stdio`/HTTP) in `config.json`.
3. **CLI Subcommands (`jini_assistant.py`, `OBL-ADD-12`):**
   - `jini doctor [--json]` (displays, `WDA_EXCLUDEFROMCAPTURE` probe, UIA probe, driver backend, configured key names only, audio/mic readiness).
   - `jini mcp [--http 127.0.0.1:8766] [--print-config]`
   - `jini run --dry-run|--live --text "..." [--mode ...] [--provider vendor:model]`
   - `jini bench [--output logs/bench.json]` (measures capture p50/p95, UIA read, and STT/Live TTFA to **close `unk_d11680...`**).
4. **Phase 5 Verification *(COMPLETED — 2026-12-18)*:**
   - Full suite verified after all Phase 5 implementations: **`284 passed, 1 warning in 29.10s`** (`270` pre-Phase-5 tests + `14` new Phase 5 tests across `test_live_session_multimodal.py`, `test_mcp_server_and_client.py`, and `test_cli_doctor_and_bench.py`), plus `jini_assistant.py doctor --json`, `jini_assistant.py mcp --print-config`, `jini_assistant.py run --text "scroll down" --dry-run`, and `jini_assistant.py bench --iterations 5 --output logs\bench.json` (live Windows host `1920x1080` Win32 GDI: `capture_ms p50=90.611ms / p95=106.374ms`, `uia_ms p50=0.145ms / p95=0.185ms`, `decider_ms p50=0.047ms / p95=0.115ms`, `wda_excluded=true`). Zero-dependency native JSON-RPC 2.0 MCP server/client runs offline while optional `mcp>=1.2.0` (`FastMCP`) extra is declared in `pyproject.toml`. Local capture/UIA/Decider latencies for `unk_d11680...` are now measured; live cloud Gemini `v1beta` audio RTT/Banglish WER remains unmeasured until interactive cloud voice testing. Phase 2 (`native/jinni-driver/`, awaiting `rustc`/`cargo`) and optional Phase 6 (`Tauri v2`) remain pending.
   ```powershell
   cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant"
   .\.venv\Scripts\python.exe -m pytest tests/test_live_session.py tests/test_live_session_multimodal.py tests/test_mcp_server_and_client.py tests/test_cli_doctor_and_bench.py
   .\.venv\Scripts\python.exe jini_assistant.py doctor --json
   .\.venv\Scripts\python.exe jini_assistant.py bench --iterations 5 --output logs\bench.json
   .\.venv\Scripts\python.exe -m pytest -q
   ```

---

### Phase 6: Tauri v2 Desktop Shell (`OBL-REBUILD-10`) *(COMPLETED — 2026-12-18)*
- Built lightweight native Tauri v2 + Edge WebView2 shell (`native/jinni-shell/` -> `jinni-shell.exe`, `12,575,744` bytes / `11.99 MB` self-contained with embedded `overlay.html`, Three.js `robot3d.bundle.js`, and WebM assets — zero Electron bundle, zero `.NET` `pythonnet` CLR, zero WinForms `RobotLayeredWindow` pixel streaming).
- Verified live Windows 11 launch spawning `jini_assistant.py shell-rpc` NDJSON stdio sidecar ([jini/ui/shell_rpc.py](file:///d:/current%20projects/jinni_Ai_assistant/download/Jini-Assistant/jini/ui/shell_rpc.py)), native `SetWindowDisplayAffinity` `0x11` (`WDA_EXCLUDEFROMCAPTURE`) + `DwmFlush` on `"Project Jini"`, native `TrayIconBuilder`, Win32 native drag (`start_dragging`) / resize (`WM_NCLBUTTONDOWN`) / cursor tracking (`get_cursor_pos_normalized`), and unified `window.jiniHost` dual adapter in `overlay.html` (`pywebview` + `__TAURI_INTERNALS__`).
- `jini_assistant.py shell` stages `native/jinni-shell/dist/` and launches `jinni-shell.exe` cleanly (falling back seamlessly to `pywebview` if unavailable). Notice Windows MSI/NSIS bundle installers remain disabled (`bundle.active = false`) until signed distribution is needed.
  ```powershell
  cd "d:\current projects\jinni_Ai_assistant\download\Jini-Assistant"
  .\.venv\Scripts\python.exe -m pytest tests/test_tauri_shell_rpc.py -v
  .\.venv\Scripts\python.exe -m pytest -q   # 293 passed, 1 warning
  ```

---

## 5. Windows Engineering Pitfalls & Hardening Checklist

1. **Win11 Notepad `VK_PACKET` Drops:** Pace consecutive `KEYEVENTF_UNICODE` packets by `15ms` (`TEXT_CHAR_GAP`, `references/DeskDive/src/desktop/win32.rs`).
2. **Thread-Scoped DPI Awareness:** Wrap Win32 capture/metric calls in RAII `SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)` restoring previous context (`references/DeskDive/src/desktop/win32/gdi.rs`).
3. **Negative-Origin Multi-Monitor `SendInput`:** Quantize virtual desktop coords using pixel-center math `((2 * (px - origin) + 1) * 32768) // extent` (`references/DeskDive/src/desktop/win32/input.rs`).
4. **UWP / Store Apps (`ApplicationFrameHost`):** Resolve UIA & focus from child `Windows.UI.Core.CoreWindow` (`references/freefall/clients/windows/src/win/ax.rs`).
5. **UIPI / Elevated Admin Windows:** `WH_KEYBOARD_LL` cannot intercept `Esc` while an Admin window has focus — disclose in HUD tooltip and `jini doctor` (`references/freefall/clients/windows/src/lib.rs`).
6. **`pywebview` Hit-Testing:** Keep `transparent=False` in `jini/ui/window.py`; never re-enable `Form.TransparencyKey`.
7. **`WDA_EXCLUDEFROMCAPTURE` Verification:** Always verify via `GetWindowDisplayAffinity`, with `SW_HIDE` + `DwmFlush()` fallback.
8. **`KEYEVENTF_EXTENDEDKEY`:** Always set for Arrow/Home/End/PageUp/PageDown/Insert/Delete keys (`references/DeskDive/src/desktop/win32/input.rs`).

---

## 6. Copy-Paste Kickoff Prompts for Hydrogen Extra High

Execute **one prompt at a time**, confirming all phase tests pass and residual unknowns are recorded before proceeding:

### Prompt 1 — Phase 0 + Phase 1 (Safety Harness, WDA Exclusion & Python Driver)
> Read `docs/rea_parity_and_rebuild_audit.md` and `docs/jinni_skydive_v3_implementation_plan.md` (Sections 0–4, Phase 0 & Phase 1) plus the cited reference files in `references/DeskDive/` and `references/freefall/`. First run the baseline `pytest` suite in `download/Jini-Assistant`. Then implement Phase 1 to satisfy `OBL-ADD-02`, `OBL-REBUILD-02`, `OBL-REBUILD-03`, `OBL-REBUILD-08`, `OBL-REBUILD-10` (Phase 1), and close `unk_65b57d4dd9d17cf31449c663816cfe8fdc24fe729c9259ffd60b5e18f3670eab`: (1) add verified `WDA_EXCLUDEFROMCAPTURE` + `DwmFlush` fallback to `jini/ui/window.py` and `jini/ui/robot_window.py`; (2) create `jini/safety/` (`modes.py`, `killswitch.py`, `repeat_guard.py`, `gate.py`, `consent.py`) and rebuild `tools/sanitizers.py`; (3) create `jini/desktop/` (`protocol.py`, `driver_base.py`, `elements.py`, `commands.py`, `frame_ring.py`, `python_driver.py`) + `protocol/jinni-driver.v1.json` and rebuild `tools/ui_automation.py` as a facade; (4) add the 4-mode switcher, Stop button, and local Confirm/Cancel pill to `jini/ui/bridge.py` and `overlay.html`. Write all Phase 1 tests and verify the entire `pytest` suite passes.

### Prompt 2 — Phase 2 (Native Rust Windows Driver — after Rust + VS Build Tools are installed)
> Read `docs/jinni_skydive_v3_implementation_plan.md` (Phase 2 & Section 5) and `references/freefall/clients/windows/` + `references/DeskDive/src/overlay/win32.rs`. Build `download/Jini-Assistant/native/jinni-driver/` (`winlist.rs`, `capture.rs`, `uia.rs`, `input.rs`, `hooks.rs`, `overlay.rs`, `protocol.rs`, `main.rs`, `bin/fixture.rs`) implementing `protocol/jinni-driver.v1.json`, plus `jini/desktop/rust_client.py` with fallback to `python_driver.py`. Satisfy `OBL-ADD-03`, `OBL-ADD-04`, and close `unk_ae5e495e0406100075971d6213b405f8f89da44d48f1d6e0e9cfd7e1f2ab7706` with a Windows fixture + real-app probe matrix. Run `cargo test`, `cargo build --release`, and `pytest`.

### Prompt 3 — Phase 3 (Autonomous Computer-Use Loop, OS Verifier, Routines & Memory)
> Read `docs/jinni_skydive_v3_implementation_plan.md` (Phase 3). Implement `jini/computer_use/` (`instant.py`, `verify_os.py`, `resolver.py`, `decider.py`, `routines.py`, `app_notes.py`, `loop.py`), `jini/desktop/motion.py`, and `jini/core/telemetry.py`. Add additive `app_notes` and `ui_routines` tables to `tools/memory_store.py` (`OBL-REBUILD-09` preserving `profile_facts` and `conversation_fts`). Rebuild `jini/brain/engine.py` (`OBL-REBUILD-06` streaming text->TTS + `tool_computer_use` / `tool_annotate_screen` / `tool_run_ui_routine`) and `jini_assistant.py` (`OBL-REBUILD-01`, `03`). Write `tests/test_computer_use_loop.py` and `tests/test_routines_and_app_notes.py` and verify full `pytest` passes.

### Prompt 4 — Phase 4 (Universal BYOM, Time-Indexed EchoGate & Speculative Local STT)
> Read `docs/jinni_skydive_v3_implementation_plan.md` (Phase 4). Satisfy `OBL-ADD-07`, `OBL-ADD-11`, `OBL-REBUILD-05`, `OBL-REBUILD-06`, and `OBL-REBUILD-07`: (1) create `jini/providers/` (`base.py`, `_http.py`, `registry.py`, `gemini.py`, `gemini_computer_use.py`, `openai_compat.py`, `openai_responses.py`, `anthropic.py`, `deepseek.py`, `chatgpt_codex.py`) with secret scrubbing, refactor `tools/model_manager.py` as a compatible facade, expand `_SECRET_CONFIG_KEYS` in `jini/core/config.py`, and enable tool calling across all tool-capable providers in `jini/brain/engine.py`; (2) create `jini/audio/echo_gate.py` (150ms tail, 2.25x power threshold) and integrate into `tools/turn_controller.py`; (3) create `jini/audio/early_stt.py` (`EarlyTranscriber`) and add `whisper-local` + optional `onnx-asr` to `jini/audio/stt.py`. Write tests and verify full `pytest` passes.

### Prompt 5 — Phase 5 (Multimodal Live Voice+Screen, Dual-Direction MCP & CLI)
> Read `docs/jinni_skydive_v3_implementation_plan.md` (Phase 5). Satisfy `OBL-ADD-10`, `OBL-ADD-12`, `OBL-REBUILD-04`, and close `unk_d116802d350809417db5c14b6df79ffb373c288425347c05cfbf30b9d4f39a83`: (1) rebuild `jini/audio/live_session.py` to `v1beta` with `x-goog-api-key` header, `asyncio.Queue`, `diff_box`-gated `1 fps` HUD-excluded JPEG frames, `EchoGate`, and gated `act`/`find`/`check`/`draw`/personal tool calls; (2) build `jini/mcp/server.py` (`FastMCP` stdio + bearer-auth HTTP) and `jini/mcp/client.py`; (3) add `doctor`, `mcp`, `run`, and `bench` CLI subcommands to `jini_assistant.py`. Write Phase 5 tests and run full `pytest` + `jini bench`.
