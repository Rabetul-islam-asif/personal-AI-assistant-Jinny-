# REA Parity Audit & Reconstruction Obligation Ledger: Can Jinni Work Like Freefall & DeskDive?

> **Audit Scope:** Evidence-backed forensic parity analysis comparing **Jinni** (`download/Jini-Assistant`) against **DeskDive** (`references/DeskDive`) and **Freefall** (`references/freefall`) using REA artifact inspection, static/structural analysis, and residual-unknown tracking.  
> **Date:** 2026-12-17 | **Target OS:** Windows-first (x64)

---

## 1. Direct Verdict: Can Jinni Currently Work Like Freefall & DeskDive?

**No — not yet.** While Jinni is **dramatically stronger** than both DeskDive and Freefall as a **Bengali/Banglish personal & academic companion** (SQLite FTS5 memory, 15+ Classroom/Email/Messenger/Telegram/LinkedIn/Lab-Report tools, wake-word, triple-mode Genie/Orb/3D Robot HUD), it **cannot operate as a Skydive/Freefall/DeskDive-class autonomous desktop agent** today:

| Capability Area | Current Jinni Capability | Freefall / DeskDive Parity | Verdict |
|---|---|---|---|
| **Visual Screen Observation** | One-shot `pyautogui.screenshot()` PNG (`tool_look_at_screen`); Jinni's own HUD occludes captures | Continuous change-gated (`diff_box`) capture excluded from HUD via `WDA_EXCLUDEFROMCAPTURE` + Private single-app D3D11 mode | **Fails — Rebuild (`OBL-REBUILD-01`)** |
| **Desktop UI Grounding & Control** | `pyautogui.typewrite` (ASCII) + depth-3 `ButtonControl` (`tools/ui_automation.py`) | Cached `CUIAutomation` (`#N` elements, `IsPassword` masked), pointer-free Background Mode UIA patterns/`PostMessageW`, tagged `SendInput` | **Fails — Rebuild (`OBL-REBUILD-02`, `OBL-REBUILD-03`)** |
| **Autonomous Computer-Use Loop** | Single-turn 5-step Gemini tool loop (`Brain.ask`) | Streaming `Perceive -> Plan -> Act -> Verify` loop, OS `µs` predicates, `RepeatGuard`, fast `Decider`, Hybrid `Resolver` | **Missing (`OBL-ADD-01..06`)** |
| **Hardware Safety & Guardrails** | 7-action spoken confirm (`CONFIRMED_ACTIONS`) + basic PS sanitizer | 4 modes (`dry-run`/`background`/`drive`/`guide`), 4-tier `SafetyGate`, double-`Esc` `KillSwitch`, physical takeover hook, local-only `Confirm` | **Fails — Rebuild (`OBL-REBUILD-08`)** |
| **Live Voice + Vision + Echo** | Audio-only `v1alpha` `LiveSession`; static RMS `talking_threshold=2200.0` | `v1beta` duplex audio + `1 fps` changed JPEG frames + gated tools + Time-Indexed `EchoGate` + `EarlyTranscriber` | **Partial / Inefficient — Rebuild (`OBL-REBUILD-04`, `05`) + Add (`OBL-ADD-07`)** |
| **BYOM & Local Offline Mode** | 4 cloud providers (`requests.post`, Gemini-only tool calling) | 15+ `vendor:model` providers (`Ollama`, `LM Studio`, `vLLM`, `OpenAI`, `Anthropic`, `DeepSeek`, `Gemini Computer Use`, `Codex`) + local STT | **Partial — Rebuild (`OBL-REBUILD-07`) + Add (`OBL-ADD-11`)** |
| **MCP Ecosystem** | None | `FastMCP` stdio + bearer-HTTP server + external MCP client | **Missing (`OBL-ADD-10`)** |
| **Personal/Academic Assistant** | 15+ tools, SQLite WAL+FTS5 memory, `.docx` reports, Bengali persona | Only lightweight `app_notes` & simple UI routines | **Jinni Leads (Keep & Extend `OBL-REBUILD-09`)** |

---

## 2. REA Evidence & Residual Unknowns Registry

All artifact claims below are anchored to recorded REA Evidence IDs. Consistent with REA discipline, **static analysis establishes structure and candidate relationships only — never runtime execution**.

### 2.1 Recorded REA Evidence

| Evidence ID | Target Artifact & Digest | Provider / Operation | Observed Facts & Declared Limitations |
|---|---|---|---|
| `ev_b117fccf0886a70e9c1d55f32944797cb20c5a6cecef26a9f6914da3eeab2bd8` | `download/Jini-Assistant/data/memory.db` (`9c84eb23484cce69a4782b102ebbd913acba089ff928608f6e3dadcb8ac0c5f5`, 131,072 B) + `memory.db-wal` (`68178fde27e249ca617a49303b475665157f3709c79e6d24baf40dc325c15c0b`, 82,432 B) | `sqlite` (SQLite 3.53.1) / `inspect_sqlite_database` (`schema_scope=database`) | Confirmed WAL-mode database with `profile_facts` (5 cols: `key`, `value`, `category`, `confidence`, `updated_at`) and `conversation_fts` (FTS5 virtual table + 5 shadow tables). **Confirmed absent:** no `app_notes` or `ui_routines` tables exist yet. Limitation: offline snapshot inspection; virtual-table column expansion unsupported. |
| `ev_a8b92934c8809ba03e84fee5390174ad96c76bd7ad141a216819e54eaf4041c0` *(parent: `ev_583b44e596d3abf1a6461c00ab20967b974442fac5d3b9718e1e5767c13a13f5`)* | `download/Jini-Assistant/tools/robot` (`c3da0610f4cfd742bd6b76783de5c6e852b7dd92648fa5d5c77a31fc8106d380`) | `rea-analysis-view` / `analyze_javascript_application` (`src/index.js`, `src/robotModel.js`, `src/stateMachine.js`) | Parsed 3 JS sources (8,727 AST nodes, 51 findings, 4 request relations, 4 timers, 0 parse failures). Confirms 3D Robot renders via browser bundle posting frames over local HTTP (`ThreadingHTTPServer` in `jini/ui/robot_window.py`). Limitation: `coverage.status=partial` (1,067 unselected `node_modules`/helper files excluded from source scope); static syntax does not prove runtime execution. |

### 2.2 Recorded REA Residual Unknowns (To Close via Controlled Replay)

| Unknown ID | Severity / Domain | Question | Closure Probe & Target Phase |
|---|---|---|---|
| `unk_65b57d4dd9d17cf31449c663816cfe8fdc24fe729c9259ffd60b5e18f3670eab` | **High** / `windows-desktop-driver` | Does the target Windows 10/11 desktop DWM environment honor `WDA_EXCLUDEFROMCAPTURE` (`0x11`) on both `pywebview` WinForms WebView2 HWNDs and Win32 `ULW_ALPHA` `RobotLayeredWindow` HWNDs without blanking or capture occlusion? | Probe `SetWindowDisplayAffinity` + `GetWindowDisplayAffinity` and inspect a live captured PNG in **Phase 1** verification (`test_window_capture_exclusion.py` + live check). |
| `unk_ae5e495e0406100075971d6213b405f8f89da44d48f1d6e0e9cfd7e1f2ab7706` | **High** / `windows-uia-grounding` | Which target Windows apps (Chrome/Edge, VS Code, Notepad, File Explorer, UWP Settings/Calculator) succeed with pointer-free Background Mode UIA patterns vs. requiring `Drive` Mode `SendInput` fallback? | Run **Phase 2** Windows `fixture.exe` + real-app UIA probe matrix in Background Mode and record observed `via` codes (`ax-press`, `ax-value`, `pid-events`, fallback). |
| `unk_d116802d350809417db5c14b6df79ffb373c288425347c05cfbf30b9d4f39a83` | **Medium** / `voice-and-live-api` | What is the measured end-to-end latency and Bengali/Banglish accuracy of Gemini Live `v1beta` bidirectional audio + `1 fps` JPEG video + tools vs. Jinni's rebuilt streaming STT/TTS pipeline? | Run `jini bench` and `logs/computer_use.jsonl` timing analysis during **Phase 5** verification. |

---

## 3. Reconstruction Obligation Ledger — Part A: 12 Missing Abilities to ADD (`OBL-ADD-01..12`)

| ID | Ability to Add | Reference Source (`DeskDive` / `Freefall`) | Target Jinni Module(s) | Phase |
|---|---|---|---|---|
| `OBL-ADD-01` | **Autonomous Streaming Computer-Use Loop:** `Perceive -> Plan -> Act -> Verify` with streaming line/tool dispatch, max 20 steps, bounded wall-clock, eased pointer motion, and stale-target re-check | `references/freefall/src/freefall/brain/loop.py`, `references/DeskDive/src/control/owner.rs`, `motion.rs` | `jini/computer_use/loop.py`, `jini/desktop/motion.py` | Phase 3 |
| `OBL-ADD-02` | **4 Explicit Execution Modes + Consent:** `dry-run` (CLI/MCP default), `background` (desktop default), `drive` (explicit opt-in), `guide` (annotate-only, never clicks), plus first-run remote screen-sharing consent | `references/freefall/protocol/freefall-protocol.v1.json`, `README.md` | `jini/safety/modes.py`, `jini/safety/consent.py`, `jini/ui/bridge.py`, `overlay.html` | Phase 1 |
| `OBL-ADD-03` | **Pointer-Free `Background` Mode + Private App Capture:** Cached `CUIAutomation` (`3000` nodes / depth `40`, UWP `CoreWindow` resolution, `Invoke`/`Toggle`/`SelectionItem`/`ExpandCollapse`/`Value`/`SetFocus`), `PostMessageW`, and `Windows.Graphics.Capture` Private single-app compositing | `references/freefall/clients/windows/src/win/ax.rs`, `capture.rs`, `input.rs`, `winlist.rs` | `jini/desktop/python_driver.py`, `native/jinni-driver/src/{ax,capture,input,winlist}.rs` | Phase 1–2 |
| `OBL-ADD-04` | **Click-Through `Guide` Annotation Canvas:** `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE` overlay drawing `circle`, `box`, `arrow`, `step`, `label`, `clear`, excluded from capture (`WDA_EXCLUDEFROMCAPTURE`) | `references/DeskDive/src/overlay/win32.rs`, `references/freefall/protocol/freefall-protocol.v1.json` | `native/jinni-driver/src/overlay.rs`, `jini/desktop/python_driver.py` | Phase 1–2 |
| `OBL-ADD-05` | **Fast Typed `Decider` + OS `µs` Verification Predicates:** Local `FocusChanged`, `WindowTitleContains`, cursor & ROI `xxh3` hash checks (`verify_os.py`) before spending vision tokens; typed `yes/no`, `choice`, `risk_score` `Decider` (`local` / `structured` / `openai-decisions`) | `references/DeskDive/src/models/verify/mod.rs`, `references/freefall/src/freefall/decide/` | `jini/computer_use/verify_os.py`, `jini/computer_use/decider.py` | Phase 3 |
| `OBL-ADD-06` | **Hybrid Target `Resolver`:** Resolve `@"target"` via UIA `#N` table first (~5 ms, $0) using role/ordinal scoring, falling back to vision grounder (`gemini`, `openrouter`, or local `Qwen`/`Dexter-1`) only when UIA lacks the element | `references/freefall/src/freefall/live/resolve.py` | `jini/computer_use/resolver.py` | Phase 3 |
| `OBL-ADD-07` | **Speculative `EarlyTranscriber`:** Begin STT during the trailing 250 ms pause before PTT release or VAD hangover closes, discarding cleanly if the user resumes speaking (`after_margin_db` guard) — cuts 250–600 ms perceived latency on local STT | `references/freefall/src/freefall/audio/early.py` | `jini/audio/early_stt.py`, `jini_assistant.py` | Phase 4 |
| `OBL-ADD-08` | **Replayable Learned UI Routines:** Record safe multi-step flows by `(role, label, action)` (never raw coordinates or secrets), replayable in 0 LLM tokens with strict live table verification & search-field safety checks | `references/freefall/src/freefall/tasks/routines.py` | `jini/computer_use/routines.py`, `tools/memory_store.py` | Phase 3 |
| `OBL-ADD-09` | **Per-App Contextual Notes:** Short user rules scoped strictly to exact active/target app (e.g., `"In Mail, sign as ..."`), capped (`10` apps × `5` lines × `200` chars), never weakening `SafetyGate` | `references/freefall/src/freefall/app_notes.py` | `jini/computer_use/app_notes.py`, `tools/memory_store.py` | Phase 3 |
| `OBL-ADD-10` | **Dual-Direction MCP (Server + Client):** `FastMCP` server (`stdio` + bearer-auth `127.0.0.1:8766` HTTP) exposing desktop + Jinni personal tools behind `SafetyGate`, PLUS MCP Client loader in `Brain` for external MCP servers | `references/freefall/src/freefall/mcp/__init__.py`, `references/DeskDive/src/mcp.rs` | `jini/mcp/server.py`, `jini/mcp/client.py`, `jini/brain/engine.py` | Phase 5 |
| `OBL-ADD-11` | **Native Gemini Computer Use + ChatGPT/Codex CLI + Optional Pointer Lane:** `gemini-computer-use` (`ENVIRONMENT_DESKTOP`, 0–999 grid), `chatgpt:` zero-key Codex CLI provider, optional `Dexter-1-0.8B` msgpack pointer client | `references/freefall/src/freefall/providers/{gemini_computer_use,chatgpt}.py`, `src/freefall/point/dexter.py` | `jini/providers/gemini_computer_use.py`, `jini/providers/chatgpt_codex.py` | Phase 4 |
| `OBL-ADD-12` | **6-Clock Telemetry + `doctor` + `bench` CLI:** Log `observe_ms`, `transport_ms`, `inference_ms`, `gate_ms`, `dispatch_ms`, `verify_ms` to `logs/computer_use.jsonl`, plus `jini doctor --json` and `jini bench` | `references/freefall/src/freefall/clock.py`, `references/DeskDive/src/{doctor,bench}.rs` | `jini/core/telemetry.py`, `jini_assistant.py` | Phase 3 & 5 |

---

## 4. Reconstruction Obligation Ledger — Part B: 10 Existing Jinni Abilities to REBUILD (`OBL-REBUILD-01..10`)

Every row below identifies an **existing Jinni ability** that is currently slower, shallower, or less safe than DeskDive/Freefall, and specifies how to rebuild it cleanly while preserving backward compatibility.

| ID | Existing Jinni Module & Symbol | Observed Inefficiency / Defect | Reference Benchmark | Concrete Rebuild Specification | Target Efficiency Gain |
|---|---|---|---|---|---|
| `OBL-REBUILD-01` | `jini_assistant.py:tool_look_at_screen` | Uses `pyautogui.screenshot()` (~80–150 ms), encodes full PNG, captures Jinni's own HUD on top of target apps, no frame diffing or Private mode | DeskDive `BitBlt` (`5.74 ms`) + `WDA_EXCLUDEFROMCAPTURE`; Freefall `WGC` D3D11 + `diff_box` | Route `tool_look_at_screen` through `DesktopDriver.capture_snapshot()` + `FrameRing` + `diff_box` ROI + verified `WDA_EXCLUDEFROMCAPTURE` | `< 15 ms` capture; zero HUD self-occlusion; skip unchanged frames |
| `OBL-REBUILD-02` | `tools/ui_automation.py` (`WindowsUIAutomation.click_control`) | Searches only `searchDepth=3` `ButtonControl` by exact `Name`; falls back to blind `pyautogui.press("enter")`; no element table, no UWP `CoreWindow`, no `IsPassword` block | Freefall `clients/windows/src/win/ax.rs` (`TreeScope_Subtree` cache, 3,000 nodes, depth 40) | Rebuild `WindowsUIAutomation` as a facade over `DesktopDriver.read_ax_tree()` + `AxElementTable` (`#N`), UWP `CoreWindow` traversal, UIA patterns, and strict `IsPassword` subtree blocking | Full app control trees in ~5–15 ms; zero blind `enter` clicks; password-safe |
| `OBL-REBUILD-03` | `jini_assistant.py:tool_keyboard_mouse_media` | Uses `pyautogui.typewrite(key, interval=0.03)` (drops Bengali/Unicode chars & breaks Win11 Notepad), no mouse click/drag/scroll coordinates, no self-tagging (`dwExtraInfo`) | DeskDive `src/desktop/win32/input.rs` (`SendInput`, `MARKER`, `15 ms` `TEXT_CHAR_GAP`, pixel-center quantization) | Rebuild input dispatch through `DesktopDriver.execute()`: `KEYEVENTF_UNICODE` with `15 ms` `TEXT_CHAR_GAP`, `EVENT_TAG = 0x4A49_4E49`, pixel-center `MOUSEEVENTF_VIRTUALDESK`, `KEYEVENTF_EXTENDEDKEY`, and `release_all()` | Reliable Bengali/English typing; DPI/multi-monitor exact clicks; takeover-aware |
| `OBL-REBUILD-04` | `jini/audio/live_session.py:LiveSession` | Hardcoded `v1alpha`, puts `?key=` in WebSocket URL, `gemini-2.5-flash-native-audio-latest`, `asyncio.sleep(0.01)` polling loop, **audio-only** (`response_modalities=["AUDIO"]` with zero video frames or tools wired) | DeskDive `src/models/brain/gemini_live.rs` (`v1beta`, `x-goog-api-key` header, `1 fps` JPEG, tool dispatch) + Freefall `live/agent.py` | Rebuild `LiveSession` on `v1beta` + `x-goog-api-key` header + `asyncio.Queue` + `diff_box`-gated `1 fps` JPEG video + `act`/`find`/`check`/`draw`/Jinni personal tools routed via `SafetyGate` + `EchoGate` + `toolCallCancellation` | Real-time voice + screen + action in one duplex WebSocket; zero URL key leaks |
| `OBL-REBUILD-05` | `tools/turn_controller.py`, `jini/audio/vad.py`, `jini/audio/stt.py`, `jini_assistant.py:listen_once` | Static `talking_threshold=2200.0` RMS causes false barge-in or missed interruptions across speaker volumes; blocking `rec.listen()` drops audio tail and waits full STT round-trip after silence; cloud-only STT | DeskDive `EchoGate` (`src/models/brain/echo.rs`: time-indexed playback power + `150 ms` tail + `2.25x` power gate) + Freefall `EarlyTranscriber` + `onnx-asr`/`whisper-local` | Rebuild barge-in gating with `jini/audio/echo_gate.py` (`EchoGate` fed by playback PCM chunks), add continuous PCM ring + `EarlyTranscriber` (`jini/audio/early_stt.py`), and add `whisper-local` + `onnx-asr` offline STT | Eliminates speaker echo false-triggers; shaves 250–600 ms/turn; 100% offline voice option |
| `OBL-REBUILD-06` | `jini/brain/engine.py:Brain.ask` | Non-streaming `generate_content` waits full reply before TTS begins; brittle `_TOOL_ACTION_HINTS` keyword list routes some tool requests to tool-less Groq; tool calling locked exclusively to Gemini | Freefall `brain/loop.py` (streaming clause/line dispatch) + `providers/` tool calling | Rebuild `Brain.ask` around streaming provider events: stream text deltas directly into clause-pipelined `TTSEngine` while dispatching tool calls on any tool-capable provider (`Gemini`, `OpenAI`, `Anthropic`, `DeepSeek`, `OpenRouter`, `Ollama`), replacing fragile `_TOOL_ACTION_HINTS` with structured intent/tool routing | Lower TTFA (first spoken audio arrives mid-generation); tool use works without Gemini |
| `OBL-REBUILD-07` | `tools/model_manager.py:ModelManager` | Uses blocking `requests.post` with per-call TCP/TLS handshakes, only 4 cloud providers, no local `Ollama`/`LM Studio`/`vLLM`, no streaming, no key redaction in errors | Freefall `providers/` (`httpx` pooled streaming, 15+ `vendor:model` adapters, `redact.py`) | Rebuild backend on `jini/providers/` (`httpx` pooled streaming, `vendor:model` registry, key scrubbing) while keeping `ModelManager` as a 100% backward-compatible facade for all existing callers/tests | Connection reuse + streaming + full local/offline BYOM + zero leaked keys in logs |
| `OBL-REBUILD-08` | `tools/sanitizers.py`, `jini/brain/engine.py:CONFIRMED_ACTIONS` | Only 7 hardcoded `CONFIRMED_ACTIONS`; `validate_shell_command` misses pipe-to-interpreter (`curl\|sh`, `iwr\|iex`, stdin python/node); zero UI click label protection, zero `RepeatGuard`, zero `Esc×2` kill switch | Freefall `safety/gate.py` + `killswitch.py` + DeskDive `control/gate.rs` | Rebuild into 4-tier `SafetyGate` + pipe-to-interpreter deny rules + English/Bengali destructive UI label floor + `RepeatGuard` + hardware `WH_KEYBOARD_LL`/`WH_MOUSE_LL` `KillSwitch` + local-only `ConfirmToken` | Protects every click/key/shell/MCP call; ~10 ms abort; remote MCP cannot spoof Confirm |
| `OBL-REBUILD-09` | `tools/memory_store.py` (`data/memory.db`, REA `ev_b117fccf...`) | Only stores `profile_facts` and `conversation_fts`; lacks structured tables for per-app notes (`app_notes`) and learned safe UI routines (`ui_routines`) | Freefall `app_notes.py` + `tasks/routines.py` | Add additive `app_notes` and `ui_routines` tables to `MemoryStore._init_db()` (keeping `profile_facts` and `conversation_fts` schemas untouched) with CRUD + safe redaction | Unifies personal facts, FTS history, per-app rules, and 0-token UI routines in one WAL DB |
| `OBL-REBUILD-10` | `jini/ui/window.py`, `jini/ui/robot_window.py` (REA `ev_a8b92934...` / `ev_583b44e5...`) | Neither WebView2 host nor `RobotLayeredWindow` sets `WDA_EXCLUDEFROMCAPTURE`; 3D Robot renders in hidden WebView2 and streams RGBA frames over loopback HTTP (`ThreadingHTTPServer`) per frame; WinForms + `pywebview` adds ~150–250 MB overhead | DeskDive `overlay/win32.rs` (`WDA_EXCLUDEFROMCAPTURE` + `tiny-skia`) / Tauri v2 | **Phase 1:** Add verified `WDA_EXCLUDEFROMCAPTURE` to both HWNDs immediately. **Phase 6:** Migrate shell to Tauri v2 + native shared-memory/direct WebGL surface, removing per-frame HTTP PNG/RGBA serialization | Immediate capture invisibility (Phase 1); lower RAM/CPU + clean MSI installer (Phase 6) |

---

## 5. Phase 1 Post-Implementation REA Verification, Comparison & 6-Perspective Double-Check

> **Verification Scope:** Post-Phase-1 verification after implementing HUD capture exclusion, 4-mode execution policy, 4-tier `SafetyGate`, hardware `KillSwitch`, `RepeatGuard`, `ConsentStore`, Pure-Python `DesktopDriver`, rebuilt `WindowsUIAutomation`, and HUD controls inside `download/Jini-Assistant`.  
> **Gate Result:** `250 passed, 1 warning in 26.29s` (`223` pre-existing baseline tests + `27` new Phase 1 tests across `5` suites), `py_compile` clean (`exit 0`). Single warning is the pre-existing `standard-aifc` `DeprecationWarning` in `speech_recognition/__init__.py`.

### 5.1 Live Windows Paired Capture-Exclusion Verification & REA Record Refresh

- **`rea:capture_process_scenario` availability:** Returned `capability_unavailable` on native Windows (`Windows PTY process capture is unavailable because this adapter does not yet verify descendant cleanup`), so live GUI/GDI verification ran directly via stationary paired control probes on the Windows x64 host (`1920x1080`, DPI scale `1.5`), while preserving REA's fail-closed distinction between host-observed probes and REA-attested process captures:
  - **`RobotLayeredWindow` (`ULW_ALPHA`) paired probe:** Control (`capture_exclude_hud=False`, HWND `1246836`, `GetWindowDisplayAffinity = 0x0`, `rect = [180, 180, 180, 180]`) captured `32400 / 32400` solid magenta `(255, 0, 255)` pixels. Treatment (`capture_exclude_hud=True`, HWND `1312372`, affinity `0x11` `WDA_EXCLUDEFROMCAPTURE`) captured `0 / 32400` magenta pixels (`center_rgb = [45, 48, 66]`, underlying background). `paired_pass = True`.
  - **`pywebview` Edge/WebView2 (`configure_native_window`, `transparent=False`) stationary paired probe:** Pre-placed stationary HWND `1705588` (`rect_before == rect_after == [1250, 155, 634, 837]`, interior `cap_rect = [1300, 205, 50, 582]`). Under `WDA_NONE` (`0x0`), GDI `BitBlt(SRCCOPY | CAPTUREBLT)` captured `29100 / 29100` magenta pixels; after `exclude_from_capture(hwnd)` (`0x11`) on the exact same stationary rect, GDI captured `0 / 29100` magenta pixels (`center_rgb = [36, 39, 58]`). `paired_pass = True`. *(Note: an earlier non-stationary WebView2 test run was discarded because `configure_native_window` moved the window before treatment capture.)*
- **Current-session REA evidence & unknowns (exported to `phase1_rea_evidence_bundle.json`, `15,437` bytes):**
  - `ev_a36db1a399e8cb722ed92028e24b1df603efab3389bf7cfbf90dfe8594d69423`: `inspect_sqlite_database` on `download/Jini-Assistant/data/memory.db` (`0be56fec6f5faa1a9643da519f8c6d4d241929c1b38221833542fc38dd6c2462`, 139,264 B) confirms `profile_facts` and `conversation_fts` remain intact before Phase 3/4 schema additions.
  - Residual unknowns tracked in REA:
    - `unk_7af104300371544d955779f141d45c14e8633bb909c9e0389f69e93ace54b7be` (Medium) — Phase 2 native Rust `jinni-driver` & full Windows UIA pattern matrix (`Invoke`/`Value`/`SelectionItem`) vs `PostMessageW`/`SendInput`.
    - `unk_078ad6aed3e37ab537a827f48b225438d1d50281352be5dad29d4f42113005c3` (Medium) — Phase 5 end-to-end capture -> `FrameRing` `diff_box` -> VLM -> action execution latency.
    - `unk_4424ef0a67a6e35c8fca1269575a6a931e8e5d8dc588b408cabb2b68cfda7c33` (Low) — Single-host Windows `WDA_EXCLUDEFROMCAPTURE` passed on both HUD hosts; multi-GPU, RDP, Virtual Desktops, and `< Windows 10 2004` hide-fallback verification remain open.

### 5.2 Phase 1 vs DeskDive & Freefall Parity Delta

| Capability Slice | DeskDive / Freefall Baseline | Jinni Post-Phase-1 State | Verdict |
|---|---|---|---|
| **Protocol & Binary Media** | Freefall `freefall-protocol.v1.json` + `>BdI` + HMAC proof | `protocol/jinni-driver.v1.json` + `jini/desktop/protocol.py` (`>BdI` 13B header, HMAC-SHA256 `"jinni driver\n"`, 14 message types) | **Parity Achieved (Phase 1)** |
| **Action Grammar & `#N` Elements** | Freefall `AxElement` + `stale_target` + password masking | `jini/desktop/{commands,elements}.py` (`19` verbs, `[0,1]` norm, `AxElementTable`, `is_password` strips name/id/value/patterns, `verify_still_valid`) | **Parity Achieved (Phase 1)** |
| **Execution Modes & Consent** | Freefall 4 modes (`dry-run`, `background`, `drive`, `guide`) + `ConsentStore` | `jini/safety/{modes,consent}.py` + `bridge.py` + `overlay.html` (`ModeManager` blocks `DRIVE` without `drive_consent`; loopback URLs exempt in `ConsentStore`) | **Parity Achieved (Phase 1)** |
| **4-Tier `SafetyGate` + Sanitizers** | Freefall `gate.py` + DeskDive `gate.rs` | `jini/safety/gate.py` + `tools/sanitizers.py` (Tier 1 pipe-to-interpreter/zero-width/password deny; Tier 2 normalized subset chords + newline + `CONFIRMED_TOOL_NAMES`; Tier 3 fast-path + fail-closed `1.5s` `decider_fn`; Tier 4 EN+BN floor; local-only `ConfirmRegistry`) | **Parity + BN Extension** |
| **Emergency KillSwitch & RepeatGuard** | Freefall `killswitch.py` + `hooks.rs` + `RepeatGuard` | `jini/safety/{killswitch,repeat_guard}.py` + `Win32InputMonitor` (`WH_KEYBOARD_LL`/`WH_MOUSE_LL`, `Esc×2` in `1.0s`, `24px` deadband, `0.15s` grace, `on_overlay` bypass, `hooks_lost` fail-closed, `RepeatGuard(limit=4, tol=0.008)`) | **Parity Achieved (Phase 1)** |
| **HUD Capture Exclusion** | DeskDive `WDA_EXCLUDEFROMCAPTURE` + `transparent=False` | `jini/ui/{window,robot_window}.py` (`exclude_from_capture` + `GetWindowDisplayAffinity` verify + `DwmFlush` hide fallback; verified via paired live GDI probes on both HUDs) | **Parity Achieved (Phase 1)** |
| **Desktop Capture & UIA Engine** | DeskDive `BitBlt` + `SendInput` (`15ms` gap) / Freefall WGC `D3D11` + `CUIAutomation` | `PythonDesktopDriver` (`BitBlt` + `PhysicalPixels`, `FrameRing` `diff_box`/`blake2b`, `SendInput` `EVENT_TAG`, `15ms` gap, UTF-16 pairs, `PostMessageW` Background); **`EnumChildWindows` fallback only** (`uiautomation`/`comtypes`/`rustc` absent) | **Partial (Phase 2 finishes native WGC + UIA)** |
| **Autonomous Loop, Live Audio+Vision, BYOM, MCP** | Full vision-action loop, `v1beta` `LiveSession`, `15+` providers, `FastMCP` | Not yet wired into `jini_assistant.py` / `jini/brain/engine.py` | **Planned (Phases 3–5)** |

### 5.3 Six-Perspective Double-Check & Bugs Fixed During Audit

1. **Perspective 1 — Functional Parity & Action Contracts:**
   - **Defect Found & Fixed:** In the initial Phase 1 pass, `PythonDesktopDriver.execute()` allowed `hold`, `release`, `scroll`, `press`, and `type` to call global `SendInput` even under `ExecutionMode.BACKGROUND`, silently returning `via="noop"` (`ok=True`) for `click`/`drag` in `BACKGROUND` and missing `drag` in `DRIVE`. Fixed in `jini/desktop/python_driver.py` so `BACKGROUND` strictly restricts mutating execution to HWND-backed `el_type`/`el_press`/`el_focus` (failing closed with `error_code="bad_command"` or `"stale_target"` otherwise) and `DRIVE` executes multi-step `drag`. Verified by new tests in `tests/test_python_driver_offline.py`.
2. **Perspective 2 — Security & Safety Invariants:**
   - **Defect Found & Fixed:** `SafetyGate.evaluate()` Tier 3 decider previously skipped `"right_click"`, `"el_type"` (non-fast-path, e.g., dialog fields), `"hold"`, and `"open_target"`. Added all four to the decider inspection tuple and verified with regression assertions in `tests/test_safety_gate_v3.py`. Confirmed `ConfirmRegistry.resolve()` rejects `source="mcp"` and `synthetic=True`, and `_SECRET_CONFIG_KEYS` strips `driver_token`, `mcp_bearer_token`, and provider keys from `config.json`.
3. **Perspective 3 — Windows Edge Cases & DPI/Unicode:**
   - **Defect Found & Fixed:** `PythonDesktopDriver.capture_snapshot()` hardcoded `Frame.scale = 1.0` instead of propagating primary monitor `DisplayInfo.scale_factor` (e.g., `1.5` on this host) adjusted by `scale_ratio` when resized to `max_edge=1600`. Fixed cleanly so Phase 3 coordinate grounding receives true DPI scaling. Verified UTF-16 surrogate pairs (`"জিনি🚀"` -> `12` key events) and negative-origin multi-monitor quantization (`[-1920..1919]`).
4. **Perspective 4 — Backward Compatibility & Regressions:**
   - All `223` pre-existing tests across existing suites (`test_ui_automation.py`, `test_sanitizers.py`, `test_robot_3d_mode.py`, `test_ui_improvements.py`, `test_audit_regressions.py`, etc.) pass alongside all `27` new tests (`250 passed, 1 warning in 26.29s`). Existing uncommitted 3D Robot assets/windows were preserved intact and verified capture-excluded.
5. **Perspective 5 — Resource, GDI, Threading & Dependency Hygiene:**
   - Zero new mandatory third-party packages required (`mss`, `uiautomation`, `comtypes`, `xxhash` degrade cleanly to Win32 `ctypes` GDI/UIA + `hashlib.blake2b`). `_capture_gdi_image` releases `mem_dc`/`hbmp`/`screen_dc` in `try/finally`, and `Win32InputMonitor` unhooks both `WH_KEYBOARD_LL`/`WH_MOUSE_LL` and joins pump/dispatch threads in `stop()`.
6. **Perspective 6 — Honest Scope Boundaries (Phase 2–6 Gaps Not Claimed Complete):**
   - `PythonDesktopDriver.draw_overlay()` / `clear_overlay()` are currently no-op `True` stubs until Phase 2/3 adds the click-through Win32/`tiny-skia` overlay canvas; full `CUIAutomation` (`InvokePattern`, `ValuePattern`, UWP `CoreWindow`) awaits Phase 2 Rust (`windows-rs`); autonomous computer-use loop, `EarlySTT`, `EchoGate`, BYOM `jini/providers/`, and `FastMCP` await Phases 3–5.

---

## 6. Phase 3 Post-Implementation REA Verification & Parity Update

> **Execution Path Note:** `rustc` / `cargo` are not yet installed on this host, so **Phase 2 (`native/jinni-driver/`)** remains deferred while **Phase 3** was implemented and verified directly atop `PythonDesktopDriver` (`260 passed, 1 warning in 31.66s`; `py_compile` exit `0`).

### 6.1 REA Evidence for Additive `memory.db` Upgrade (`OBL-REBUILD-09`)

- **`ev_016421195e4881eab1a2a9de21b997561be862f114cc2d63c5e80d5e8bc6cf0b`** (`sqlite` `3.53.1` / `inspect_sqlite_database`, `schema_scope=database` on scratch copy migrated from `data/memory.db`, SHA-256 `0d5289829ac78a57d79a858a06948477e69f567e0bf5ae3a3cdec5a178147bdc`, `159,744 B`):
  - **Legacy tables preserved:** `profile_facts` (5 cols, all 4 default facts preserved) and `conversation_fts` (6 cols + 5 FTS5 shadow tables).
  - **Additive Phase 3 tables verified:** `app_notes` (`app_key, display_name, line_index, note, updated_at` — 5 cols) and `ui_routines` (`name, request, target_app, steps_json, updated_at` — 5 cols).
  - Exported bundle: `phase3_rea_evidence_bundle.json` (`11,832 B`).

### 6.2 Phase 3 Obligations Closed & Audit Fix Caught

| Obligation | Implemented Artifact | Verification |
|---|---|---|
| `OBL-ADD-01` | `jini/computer_use/loop.py` (`ComputerUseLoop`), `jini/desktop/motion.py` (`minimum_jerk_points`, `drive_eased_move`) | `tests/test_computer_use_loop.py` (FakeDesktopDriver + Background/Drive/KillSwitch/Confirm tests) |
| `OBL-ADD-05` | `jini/computer_use/verify_os.py` (`WindowTitleContains`, `FocusChanged`, `RoiChanged`, `ElementStateChanged`, `HybridVerifier`), `decider.py` (`LocalHeuristicDecider`, `StructuredDecider`, `MalformedDecision`) | `tests/test_computer_use_loop.py` |
| `OBL-ADD-06` | `jini/computer_use/resolver.py` (`HybridResolver`, `match_ax`, EN+BN ordinals/roles -> Decider choice -> grounder fallback) | `tests/test_computer_use_loop.py` |
| `OBL-ADD-08` & `OBL-ADD-09` | `jini/computer_use/routines.py` (`RoutineRecorder`, `RoutineManager`, unique live `(role, label)` 0-token replay), `app_notes.py` (`AppNotesManager`: 10×5×200 caps, secret rejection) | `tests/test_routines_and_app_notes.py` |
| `OBL-ADD-12` (telemetry) | `jini/core/telemetry.py` (`SessionClock`, 6-clock `ActionTiming`, `JsonlTelemetryLogger` -> `logs/computer_use.jsonl`) | `tests/test_computer_use_loop.py` |
| `OBL-REBUILD-01`, `03`, `06` | Rebuilt `tool_look_at_screen` (HUD-excluded JPEG via `DesktopDriver`), `tool_keyboard_mouse_media` (`SafetyGate` + Drive consent + UTF-16 `DesktopDriver`), `Brain.ask(..., stream_speak=...)` clause streaming + `_call_speak`, registered `tool_computer_use` / `tool_annotate_screen` / `tool_run_ui_routine` / `tool_manage_app_note` | `tests/test_computer_use_loop.py` + `tests/test_audit_regressions.py` |
| `OBL-REBUILD-09` | Additive `app_notes` & `ui_routines` in `tools/memory_store.py` | `ev_01642119...`, `tests/test_memory_store.py`, `tests/test_routines_and_app_notes.py` |

- **Audit Defect Caught & Fixed During Full Regression Run:** The initial Phase 3 run hung at `test_groq_primary_routing_and_gemini_3_5_upgrade` because `get_desktop_driver()` called `get_kill_switch()` / `get_mode_manager()` while holding a non-reentrant `threading.Lock()`. Replaced `_desktop_lock` with `threading.RLock()` and resolved `ks`/`mm` prior to lock acquisition; full suite immediately passed (`260 passed, 1 warning in 31.66s`).
- **Remaining Honest Scope (Unchanged for Phases 2, 4, 5, 6):**
  - **Phase 2:** Native Rust `jinni-driver` (`WGC` Private Mode capture + full COM `CUIAutomation` pattern matrix + Win32 `tiny-skia` Guide overlay) still awaits Rust `rustc`/`cargo`.
  - **Phase 4:** Multi-provider `jini/providers/` (`httpx` BYOM, `gemini-computer-use`, `chatgpt:`, tool calling outside Gemini), `EchoGate` acoustic barge-in, `EarlyTranscriber`, and local offline `whisper-local`/`onnx-asr` STT.
  - **Phase 5–6:** `LiveSession` `v1beta` duplex audio + `1 fps` JPEG video + tools, `FastMCP` server/client, `doctor`/`bench` CLI, and optional Tauri v2 desktop shell.

---

## 7. Phase 4 Post-Implementation Verification & Parity Update

> **Gate Result:** `270 passed, 1 warning in 37.60s` (`260` existing/Phase 1/3 tests + `10` new Phase 4 tests across `test_providers_byom.py`, `test_echo_gate.py`, and `test_early_stt.py`), `py_compile` clean (`exit 0`). Single warning is the pre-existing `standard-aifc` `DeprecationWarning` in `speech_recognition/__init__.py`.

| Obligation | Implemented Artifact | Verification |
|---|---|---|
| `OBL-ADD-11` & `OBL-REBUILD-07` | `jini/core/redact.py` (`redact`), `jini/providers/{__init__,base,_http,openai_compat,openai_responses,anthropic,gemini,gemini_computer_use,chatgpt_codex,fake}.py` (`vendor:model` registry, pooled `httpx`, loopback proxy bypass, `x-goog-api-key` header, `ENVIRONMENT_DESKTOP` 0-999 grid, sandboxed `codex` CLI), `tools/model_manager.py` BYOM facade | `tests/test_providers_byom.py` + `tests/test_model_manager.py` (`httpx.MockTransport` + mock `requests.post` compatibility) |
| `OBL-REBUILD-06` (BYOM tools + streaming) | `jini/brain/engine.py`: provider-agnostic tool calling (`generate_with_provider` + `callable_to_tool_spec`) & BYOM clause-pipelined SSE streaming (`stream_with_provider`) | `tests/test_providers_byom.py::test_brain_byom_tool_calling_and_streaming_without_gemini` |
| `OBL-REBUILD-05` (`EchoGate` + offline STT) | `jini/audio/echo_gate.py` (`150 ms` `ECHO_TAIL_S`, `400 ms` `VOICE_HOLD_S`, `2.25x` power threshold, `speaker_envelope`), integrated into `tools/turn_controller.py` & `jini/audio/tts.py`; `jini/audio/stt.py` (`transcribe_whisper_local` loopback-enforced + optional `transcribe_onnx_asr`) | `tests/test_echo_gate.py`, `tests/test_turn_controller.py`, `tests/test_stt_pipeline.py` |
| `OBL-ADD-07` (`EarlyTranscriber`) | `jini/audio/early_stt.py` (`EarlyTranscriber`, `250 ms` pause trigger, `6 dB` `after_margin_db` invalidation, `"auto"`/`"on"`/`"off"`) | `tests/test_early_stt.py` |

- **Bugs Caught & Verified Fixed:**
  1. `Brain.ask()` initially referenced `needs_tools` inside the BYOM block before its assignment line — reordered `classify_task` + `needs_tools` ahead of the BYOM block in `jini/brain/engine.py`.
  2. `EchoGate` leading-silence test confirmed DeskDive's chronological queue behavior: activity stays permitted during leading silence (`t < chunk.start`) and suppresses bleed strictly across the active audible window plus `150 ms` tail.
- **Honest Remaining Scope (Phases 2, 5, 6):**
  - `onnx_asr` and `sounddevice` are not installed in `.venv` yet (`test_early_stt.py` verified `transcribe_onnx_asr` against an injected `onnx_asr` stub and verified `transcribe_whisper_local` via `httpx.MockTransport`).
  - Phase 2 native Rust `jinni-driver/` awaits `rustc`/`cargo`; Phase 5 (`LiveSession` `v1beta` duplex audio + `1 fps` JPEG video + tools, `FastMCP` server/client, `doctor`/`bench` CLI) and Phase 6 (Tauri v2 shell) remain next.

---

## 8. Phase 5 Post-Implementation Verification & Live Benchmark Summary

> **Gate Result:** **`284 passed, 1 warning in 29.10s`** (`270` existing/Phase 1/3/4 tests + `14` new Phase 5 tests across `test_live_session_multimodal.py`, `test_mcp_server_and_client.py`, and `test_cli_doctor_and_bench.py`), `py_compile` clean (`exit 0`). Single warning is the pre-existing `standard-aifc` `DeprecationWarning` in `speech_recognition/__init__.py`.

| Obligation | Implemented Artifact | Verification |
|---|---|---|
| `OBL-REBUILD-04` | `jini/audio/live_session.py`: Gemini Live `v1beta` `BidiGenerateContent` with `x-goog-api-key` header auth, `asyncio.Queue` upstream loop, `diff_box`-gated `<= 1 fps` HUD-excluded JPEG video (`private_mode` honored), `EchoGate` playback/echo gating, built-in `act`/`find`/`check`/`draw`/`task` + custom tool declarations routed through `SafetyGate` & `RepeatGuard`, and `toolCallCancellation` handling; `jini/core/config.py` (`live_model`, `live_video_fps`, `mcp_servers`) | `tests/test_live_session.py` (`4` passed) + `tests/test_live_session_multimodal.py` (`6` passed) |
| `OBL-ADD-10` | `jini/mcp/{__init__,server,client}.py` + `jini/providers/base.py`: zero-dep JSON-RPC 2.0 `JinniMCPServer` (`12` safety-gated tools, stdio `serve_stdio`, loopback `127.0.0.1` HTTP + constant-time `hmac.compare_digest` Bearer auth `>=32` ASCII chars, headless `dry-run` default refusing `drive` and failing closed on `CONFIRM`), optional `build_fastmcp()`, plus `MCPToolClient` (`stdio` + `http` pooled `httpx`) & `load_external_mcp_tools` preserving `inputSchema` via `_tool_spec` and `__signature__`; wired into `jini_assistant.py` & `pyproject.toml` `[mcp]` | `tests/test_mcp_server_and_client.py` (`4` passed, covering live loopback HTTP `401`/`404`/`200`, subprocess `stdio` E2E, `RepeatGuard`/`SafetyGate`/secret refusal) |
| `OBL-ADD-12` (CLI) | `jini/core/cli.py` + `jini_assistant.py:main()`: headless `doctor [--json]`, `bench [--iterations] [--output]`, `run --dry-run\|--live --text "..." [--mode] [--target-app] [--provider]`, and `mcp [--http] [--print-config]` dispatched before single-instance GUI mutex | `tests/test_cli_doctor_and_bench.py` (`4` passed) + live host runs (`doctor --json`, `mcp --print-config`, `run --text "scroll down" --dry-run`, `bench --iterations 5`) |

- **Bugs Caught & Verified Fixed During Phase 5 Testing:**
  1. **Stdio JSON-RPC / CLI JSON Stream Pollution:** Importing `jini` initialized `pygame` (printing its banner to `stdout`), and `jini.core.logging_setup.log()` printed `[jini] ...` to `stdout`. Fixed by setting `PYGAME_HIDE_SUPPORT_PROMPT=1` before all `pygame` imports (`jini/__init__.py`, `jini_assistant.py`, `jini/audio/{tts,envelope}.py`), adding `set_log_to_stderr(True)` in `jini/core/logging_setup.py` activated by `serve_stdio()` and `dispatch_cli()`, and switching `serve_stdio()` to unbuffered `readline()`.
  2. **Windows HTTP `401`/`404` `WinError 10053` TCP Reset:** `BaseHTTPRequestHandler.do_POST` closed responses before draining incoming `POST` bodies or setting `Content-Length: 0`, causing Winsock `WSAECONNABORTED` on `httpx` auth rejection tests. Upgraded `_Handler` to `HTTP/1.1` with `_drain_body()` + `Content-Length: 0` + `Connection: close` on `401`/`404`.
  3. **Live `GUIDE`-Mode Tool Gate & External Schema Loss:** `LiveSession._evaluate_tool_gate` previously evaluated read-only `find`/`check`/`draw`/`task` tools under mutating `open_target` (which `SafetyGate` rightly denies in `GUIDE` mode); changed read-only tools to non-mutating `inspect`/`draw` Tier-0/Tier-1 checks while keeping `act` and external/high-impact tools strictly gated (`DENY`/`CONFIRM`). Also preserved external MCP `inputSchema` parameters in `callable_to_tool_spec()` via `_tool_spec` and synthetic `__signature__`.
- **Host Live Diagnostics & Benchmark Measurements (`jini doctor --json` & `jini bench --iterations 5 --output logs\bench.json` on `win32`, Python `3.13.7`):**
  - Display & Capture: `\\\\.\\DISPLAY1` `[0, 0, 1920, 1080]` (`scale=1.5`), `backend="python"`, `capture_api="win32-gdi"`, `wda_excluded=true`, `12` audio inputs, secret keys reported as booleans only (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `XAI_API_KEY` `true`; zero secret strings emitted).
  - Measured Latency (`5` iterations, `335,740` avg JPEG bytes, `2` avg AX elements): `capture_ms` `p50=90.611 ms` / `p95=106.374 ms` / `mean=89.253 ms`; `uia_ms` `p50=0.145 ms` / `p95=0.185 ms` / `mean=0.143 ms`; `decider_ms` `p50=0.047 ms` / `p95=0.115 ms`.
- **Honest Remaining Scope (`unk_d11680...`, Phase 2, Phase 6):**
  - `unk_d11680...` is **partially narrowed** with real local Windows `capture`/`uia`/`decider` timings; live cloud Gemini `v1beta` `BidiGenerateContent` audio round-trip latency and Bengali/Banglish WER remain unmeasured without an interactive cloud voice session.
  - Optional Python extras `mcp` (`FastMCP`), `onnx_asr`, and `uiautomation` are not installed in `.venv` yet (zero-dep JSON-RPC 2.0 MCP and Win32 GDI/ctypes fallback cover all tests cleanly).
  - **Phase 2** (`native/jinni-driver/` Rust `WGC` + full COM UIA matrix for `unk_ae5e495...`, blocked on missing `rustc`/`cargo`) and optional **Phase 6** (Tauri v2 shell) remain next.

---

## 9. Phase 2 Post-Implementation Verification: Lightweight Native Rust Driver & Real-App Matrix

> **Toolchain:** Installed per-user **`Rustlang.Rustup`** (`rustc 1.100.1`, `stable-x86_64-pc-windows-gnu`) + portable **`BrechtSanders.WinLibs.POSIX.UCRT`** (`16.2.0-14.0.0-r3`) without administrator rights or Visual Studio IDE bloat.  
> **Gate Result:** **`10 passed; 0 failed`** (`cargo test`), release build clean (zero warnings; `jinni-driver.exe` `3,719,680` bytes, `jinni-fixture.exe` `288,256` bytes), and **`288 passed, 1 warning in 42.38s`** (`pytest -q`, including all `4` live E2E tests in `tests/test_rust_driver_e2e.py`).

| Obligation | Implemented Artifact | Verification |
|---|---|---|
| `OBL-ADD-03` & `OBL-REBUILD-01..03` (native tier) | `native/jinni-driver/` (`Cargo.toml`, `src/{main,protocol,winlist,probe,frame,jpeg,capture,uia,input,hooks}.rs`, `src/bin/fixture.rs`): `windows = "0.62.2"` WGC D3D11 persistent frame pools (`SetIsBorderRequired(false)` + Private Mode black-masked compositing failing closed on `no_target_app`), WIC hardware JPEG (`QUALITY = 0.72`), MTA COM `CUIAutomation` (`IUIAutomationCacheRequest`, depth `40`, `3000` nodes, `IsPassword` redaction + `UIA_Is*PatternAvailable` cached lookups), `Invoke`/`Toggle`/`SelectionItem`/`ExpandCollapse`/`Value`/`LegacyIAccessible` + `owned_by`-checked `PostMessageW`, `SendInput` (`EVENT_TAG = 0x4A49_4E49`, pixel-center virtual desktop math, `15 ms` `TEXT_CHAR_GAP`, `KEYEVENTF_EXTENDEDKEY`), `WH_KEYBOARD_LL`/`WH_MOUSE_LL` monitor (`hooks_lost` fail-safe); Python `jini/desktop/rust_client.py` (`RustDesktopDriver` + `create_desktop_driver` automatic fallback wired into `jini_assistant.py` & `jini/core/cli.py`) | `cargo test` (`10/10`), `tests/test_rust_driver_e2e.py` (`4/4`: missing-binary fallback, unauthorized HMAC rejection, live `jinni-fixture.exe` `ax-value`/`ax-invoke`/`password_protected`/Private Mode/overlay, `doctor`+`bench`) |
| `OBL-ADD-04` (native `tiny-skia` tier) | `native/jinni-driver/src/overlay.rs`: click-through `WS_EX_LAYERED \| WS_EX_TRANSPARENT \| WS_EX_TOPMOST \| WS_EX_NOACTIVATE` surface rendered via `tiny-skia` + `cosmic-text` + `UpdateLayeredWindow` + `WDA_EXCLUDEFROMCAPTURE` + `DwmFlush` | Verified in `tests/test_rust_driver_e2e.py::test_rust_driver_fixture_e2e_background_private_password_and_overlay` |

- **Benchmark Before vs. After Optimization (`jini_assistant.py bench --iterations 8`, Windows 11 `1920x1080` DPI `1.5`):**
  - **Capture:** `PythonDesktopDriver` (`win32-gdi`) `p50=90.611 ms` / `mean=89.253 ms` (`335,740` B) -> `RustDesktopDriver` (`wgc-d3d11` + WIC) **`p50=19.52 ms`** / `mean=23.476 ms` (**`158,225` B** — **4.64× faster capture**).
  - **Full UIA Read (`~2,528` Chrome/Electron IDE elements):** Initial `1,466.361 ms` `p50` (caused by `2,528 × 6` live `GetCurrentPatternAs` RPC calls per tree refresh) dropped **4.3×** to **`p50=341.683 ms`** / `p95=374.69 ms` after moving pattern availability into `IUIAutomationCacheRequest` (`UIA_Is*PatternAvailablePropertyId`).
  - **Decider:** `p50=0.043 ms`, `p95=0.125 ms`.
- **Controlled Real-App UIA & Private Mode Matrix (`unk_ae5e495...`):**
  - **`Jinni Fixture` (`jinni-fixture.exe`):** `uia_ms=39.74 ms` (`10` controls; `ax-value` + `ax-invoke` verified end-to-end emitting `pressed name=Rust E2E`, secret `"jinni-secret-9f2c"` masked + blocked with `password_protected`), Private WGC `98.66 ms` (`32,635 B`).
  - **`UWP Calculator` (`ApplicationFrameWindow` -> `Windows.UI.Core.CoreWindow` -> `CalculatorApp.exe`):** `uia_ms=38.54 ms` (`46` elements: `button`/`tab`/`text`/`window`; `invoke`/`select`/`default_action`), Private WGC `88.71 ms` (`50,124 B`).
  - **`Electron/IDE` (`antigravity.exe` Chromium tree):** `uia_ms=331.8 ms` (`2,524` elements; `invoke`/`toggle`/`value`/`expand`/`default_action`), Private WGC `81.18 ms` (`151,728 B`).
  - **`Chrome` (minimized `iconic` host tab):** Safely failed closed (`0` visible controls, Private Mode rejected with `no_target_app: no_target_app`).
- **Remaining Optional Scope:**
  - `unk_ae5e495...` is **narrowed** to real interactive Windows app click/type confirmation runs on non-minimized Chrome/Edge/Notepad/Explorer windows (`Calculator` UWP + `Jinni Fixture` live Background action verified).
  - Live Gemini `v1beta` cloud WebSocket audio RTT (`unk_d11680...`) and optional **Phase 6** (`Tauri v2` lightweight native WebView2 shell replacing `pywebview` + `pythonnet`/WinForms + `pystray` + per-frame HTTP pixel streaming, now buildable with the installed Rust + `WinLibs` + Node v24 toolchains) remain open next.

---

## 10. Phase 6 Post-Implementation Verification: Native Tauri v2 Desktop Shell (`OBL-REBUILD-10`)

> **Toolchain:** Compiled via lightweight per-user **`Rustlang.Rustup`** (`rustc 1.100.1`, `stable-x86_64-pc-windows-gnu`) + portable **`WinLibs`** with space-free `CARGO_TARGET_DIR` (`%LOCALAPPDATA%\jinni-build\jinni-shell`, bypassing GNU `windres.exe` space-quoting quirk).  
> **Gate Result:** **`2 passed; 0 failed`** (`jinni-shell` `cargo test`), **`10 passed; 0 failed`** (`jinni-driver` `cargo test`), **`293 passed, 1 warning in 57.66s`** (`pytest -q`, including all `5` tests in `tests/test_tauri_shell_rpc.py`), and live Windows 11 `jinni-shell.exe` + `shell-rpc` verification (`WDA_EXCLUDEFROMCAPTURE = 0x11`).

| Obligation | Implemented Artifact | Verification |
|---|---|---|
| `OBL-REBUILD-10` (Phase 6 Tauri v2 Shell) | `native/jinni-shell/` (`Cargo.toml`, `build.rs`, `tauri.conf.json`, `capabilities/default.json`, `src/main.rs` -> `jinni-shell.exe` `12,575,744` B embedding `overlay.html` + `robot3d.bundle.js` + WebM/PNG/ICO assets): native translucent borderless Edge WebView2 host (`WDA_EXCLUDEFROMCAPTURE = 0x11` + `DwmFlush`), native `TrayIconBuilder`, Win32 borderless drag/resize (`start_dragging` + `WM_NCLBUTTONDOWN`), OS cursor normalization (`GetCursorPos`), and managed Python NDJSON `shell-rpc` child process (`CREATE_NO_WINDOW`) | `cargo test` (`2/2`), live Windows 11 launch verified (`Project Jini` HWND `affinity=0x11`, Edge WebView2 + `python jini_assistant.py shell-rpc` child spawned cleanly) |
| Unified Host Adapter & Sidecar RPC | `overlay.html` (`window.jiniHost` dual adapter routing `__TAURI_INTERNALS__.invoke("jinni_rpc")` + `window.pywebview.api` shim + `jinni://push` event listener); `jini/ui/shell_rpc.py` (`ShellRpcServer`, `ShellOverlay`, `stage_shell_dist`, `find_tauri_shell_binary`, `list_pending()` local HUD confirm resolution, zero secret leaks); wired into `jini/core/cli.py` (`shell-rpc`, `shell`) | `tests/test_tauri_shell_rpc.py` (`5/5` passed including subprocess NDJSON `shell-rpc` E2E) & full `pytest -q` (`293 passed`) |

- **Note on Remaining Packaging & Interactive Tests:**
  - `tauri.conf.json` has `bundle.active = false` (no MSI/NSIS installer built yet, lightweight `jinni-shell.exe` runs directly via `python jini_assistant.py shell` with automatic `pywebview` fallback when absent).
  - Live interactive desktop voice-to-Gemini-Live latency (`unk_d11680...`) and signed distribution remain the only open post-build validation items.
