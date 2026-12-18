# Deep Implementation Plan: Out-of-the-Box "Full Skydive-Like Feel" for Project Jini

**Date:** 2026-12-19  
**Target Codebase:** `download/Jini-Assistant/`  
**Prerequisite Completed:** `docs/instant_mouse_control_plan.md` (Phases 1–6 verified: `315 passed`, `cargo test 14/14` in `jinni-driver`, `2/2` in `jinni-shell`).

---

## 1. Root-Cause Audit: Why Manual "Quick Settings" Aren't Enough Today

Even after finishing Phases 1–6 of the instant mouse engine, flipping `"BG -> Drive"`, adding `GEMINI_API_KEY`, and setting `"voice_pipeline": "live"` exposes **six concrete gaps** verified directly in the current codebase:

1. **Settings UI & Tauri RPC Blind Spot (`overlay.html`, `jini/ui/bridge.py`, `jini/ui/shell_rpc.py`)**
   - `#settings-modal` in `overlay.html` (`lines 1164–1500`) has **no controls** for `voice_pipeline`, `live_model`, `live_video_fps`, `execution_mode`, `drive_consent`, `pointer_grounder_backend`, `pointer_grounder_url`, or `pointer_grounder_model`.
   - `ShellRpcServer.get_settings()` (`jini/ui/shell_rpc.py:191–228`) omits `voice_pipeline`, `live_model`, `live_video_fps`, and all `pointer_grounder_*` keys from its returned `config` payload, unlike `JiniBridge.get_settings()` (`dict(CONFIG)`).
   - Cycling `#btn-exec-mode` (`overlay.html:2808–2822`) steps sequentially through `dry-run -> background -> guide -> drive` with no dedicated **"Skydive Experience" preset**, no disclosure banner explaining `Drive` + Live screen streaming, and no feedback if `GEMINI_API_KEY` is missing.

2. **`"voice_pipeline": "live"` Is Missing Speaker Playback & Continuous Mic Capture (`jini_assistant.py`, `jini/audio/live_session.py`, `jini/audio/tts.py`)**
   - In `jini_assistant.py:1099–1106`, `create_live_desktop_session(...)` is called **without `on_audio_received`**. Meanwhile `LiveSession._send_setup()` (`jini/audio/live_session.py:403`) sets `"response_modalities": ["AUDIO"]`, so incoming 24 kHz PCM speech from Gemini Live hits `EchoGate.speaker()` and is then discarded (`on_audio_received is None`).
   - `jini_worker()` (`jini_assistant.py:1191–1329`) still relies solely on blocking `sr.Recognizer.listen()` + Whisper STT (`listen_once()`), calling `live_session.send_text(text)` only after STT finishes instead of streaming continuous `16 kHz` mono PCM chunks into `live_session.send_audio(pcm_chunk)` (`PyAudio` IS installed in `.venv`).
   - `LiveSession` (`jini/audio/live_session.py:225–382`) only connects once at boot: it lacks reconnect backoff after WebSocket timeouts, runtime hot-start/stop when `voice_pipeline` changes in Settings, and a `24 kHz` raw PCM audio sink queue that flushes immediately on `serverContent.interrupted`.

3. **`tool_computer_use` Has No Local Drive-Consent Escalation (`jini_assistant.py:940–980`)**
   - While 1-shot commands in `try_instant_desktop_text()` (`jini_assistant.py:199–269`) cleanly try `BACKGROUND` first and escalate via HUD/voice (`_confirm_drive_escalation`), multi-step `tool_computer_use()` (`jini_assistant.py:955–956`) still rejects `mode="drive"` unless `mm.drive_consent` is already `True`, and otherwise forces `ComputerUseLoop` into `BACKGROUND` where `type`/`press`/`move`/`drag` are blocked.
   - `LiveDesktopBridge._run_pointer_or_action()` (`jini/computer_use/live_bridge.py:143–195`) fails on `drive_consent=False` with `"requires_drive_consent": True` instead of optionally prompting the **local HUD** (`ConfirmRegistry`, never auto-approved by remote Live model calls).

4. **Opening Any App with the Mouse Cursor Misses Taskbar & Desktop UIA (`native/jinni-driver/src/uia.rs`, `jini/desktop/python_driver.py`, `jini/computer_use/instant.py`)**
   - `WinAx::refresh(None)` (`uia.rs:319–330`) traverses **only `GetForegroundWindow()`**. Saying `"click Chrome"` while Notepad is focused cannot see pinned/open apps on the Windows **Taskbar** (`Shell_TrayWnd` / `Shell_SecondaryTrayWnd`) or icons on the **Desktop** (`Progman` / `WorkerW`) without falling back to a full VLM vision loop.
   - There is no zero-VLM `@taskbar` / `@desktop` / `@shell` UIA scope or mouse-based Start-Search workflow (`Click Start` -> type app name -> click result).

5. **`PointerGrounder` & `_default_desktop_planner` Edge Cases (`jini/computer_use/grounder.py`, `jini_assistant.py:677–695`)**
   - Default `pointer_grounder_backend="auto"` resolves only to `dexter` (`pointer_grounder_url`) or `gemini-flash-point` (`GEMINI_API_KEY`). If a user configures OpenRouter/OpenAI/Ollama vision (`model="openrouter:..."` or `openai:...`) or lacks `GEMINI_API_KEY`, `build_default_grounder_fn()` returns `None`.
   - `_default_desktop_planner()` (`jini_assistant.py:677–695`) sends raw full-res WGC JPEG instead of compact `<=1280px, q=50` images and expects hand-crafted `#N` lines rather than robust normalized `[0..1]` / `[0..1000]` + structured JSON parsing.

6. **Hot-Reload Sync Between `ModeManager`, HUD Pill, Config Persistence & Worker Runtime**
   - Toggling `voice_pipeline`, `pointer_grounder_*`, or `drive_consent` in `JiniBridge.save_settings()` / `ShellRpcServer.save_settings()` currently saves to `config.json` without notifying `jini_worker()` to start/stop `LiveDesktopBridge` / `LiveSession`, refresh `_desktop_driver` hooks, or update the active `ModeManager`.

---

## 2. Target Architecture & Safety Guarantees

All enhancements MUST keep every Tier 1–4 safety boundary intact:
- **Safe Boot Default Preserved Unless User Opts In**: First launch remains `execution_mode="background"`, `drive_consent=False`, `voice_pipeline="modular"`. Switching to **Skydive Mode** requires one explicit local confirmation/click (or toggling switches inside Settings + clicking **Save Changes**).
- **No Remote Consent Bypass**: Neither Gemini Live `toolCall`, MCP clients, nor LLM text can call `ConfirmRegistry.resolve` or set `drive_consent=True`. Only `source="local_hud"`, `"local_cli"`, or `"local_voice"` (`synthetic=False`) may approve Drive or Tier 2/4 prompts.
- **Passwords & Critical Actions Protected**: `uia.rs` password redaction (`is_password` fails closed), Tier 1 `SafetyGate` hard denies, Tier 2/4 `CONFIRM` prompts (`Delete`, `Pay`, `Send`, `Submit`, `Alt+F4`, `\n`), and hardware `KillSwitch` (double-`Esc`, physical mouse/key takeover, HUD `Stop`) stay active at all times.

---

## 3. Phased Implementation Plan

### Phase A — Full-Duplex `LiveSession` PCM Audio Output, Mic Streaming & Hot-Reload
*Goal: Setting `"voice_pipeline": "live"` delivers real DeskDive/Freefall bidirectional voice + 1 fps vision with instant barge-in and zero dropped audio.*

1. **Add Non-Blocking 24 kHz PCM Output Sink (`jini/audio/tts.py` or `jini/audio/live_audio.py` [new])**
   - Implement `LiveAudioOutput` backed by `PyAudio` (`24000 Hz`, mono, `paInt16`, small ring `queue.Queue` on a dedicated writer thread) paired with `EchoGate`:
     - `write_pcm(pcm_bytes)` enqueues chunks cleanly (dropping stale tail if buffer exceeds `~4s` during network jitter) and applies `CONFIG["volume"]` scalar scaling cleanly in pure integer math or `numpy` without external deps.
     - `flush_interrupt()` empties the queue immediately when `LiveSession` receives `serverContent.interrupted` (`< 20 ms` audio stop on user barge-in!).
   - Clean fallback no-op when headless/no audio device is present.

2. **Add Continuous 16 kHz PCM Mic Pump (`jini/audio/live_audio.py` [new] + `jini/audio/live_session.py`)**
   - Implement `LiveMicStreamer` opening `PyAudio` input stream (`16000 Hz`, mono, `paInt16`, `20 ms` frames = `640 bytes`) honoring `CONFIG["microphone"]` index (`resolve_microphone_index`):
     - Reads chunks continuously while interactive session is active (or while mic is live/unmuted), sends them to `live_session.send_audio(pcm)` (which already enforces `EchoGate.microphone(pcm_chunk)` before queueing!).
     - Integrates with `KillSwitch`: double-`Esc` stops audio/video pumps cleanly; explicit mic mute button pauses upstream audio cleanly.
   - Add WebSocket reconnect guard + backoff (`1s -> 2s -> 5s`, max 3 retries before clean fallback notice) in `LiveSession._run_loop()`, plus `LiveSession.set_execution_mode(mode)` so live mode changes update `_evaluate_tool_gate()` dynamically!

3. **Wire Full-Duplex Audio + Hot-Reload into `jini_assistant.py`**
   - Update `create_live_desktop_session()` (`jini_assistant.py:637`) to wire `on_audio_received` -> `LiveAudioOutput.write_pcm`, `on_interrupted` -> `LiveAudioOutput.flush_interrupt()`, and pass `LiveSession` model/FPS from `CONFIG`.
   - Update `jini_worker()` (`jini_assistant.py:1055`):
     - When `voice_pipeline == "live"` and Live API is connected: run `LiveMicStreamer` during active session (`session_active`), keep local global hotkey/UI wake working cleanly, and sync `"execution_mode"` changes from `get_mode_manager()` -> `live_session.execution_mode`.
     - Add runtime helper `reload_voice_pipeline()` triggered via event/callback when `JiniBridge.save_settings()` or `ShellRpcServer.save_settings()` changes `voice_pipeline`, `live_model`, `live_video_fps`, or `GEMINI_API_KEY` — no manual restart needed!

---

### Phase B — One-Click Skydive Experience Preset & Full Settings UI (WebView + Tauri)
*Goal: Users can switch on full Skydive-like control cleanly from the HUD/Settings modal with clear status and zero hidden config-file editing.*

1. **Settings Backend Parity (`jini/ui/bridge.py`, `jini/ui/shell_rpc.py`, `jini/core/config.py`)**
   - Sync `ShellRpcServer.get_settings()` (`jini/ui/shell_rpc.py:191`) to expose `voice_pipeline`, `live_model`, `live_video_fps`, `pointer_grounder_backend`, `pointer_grounder_url`, `pointer_grounder_model`, `execution_mode`, `drive_consent`.
   - Add validated handling in BOTH `JiniBridge.save_settings()` and `ShellRpcServer.save_settings()` for:
     - `execution_mode` (`dry-run | background | guide | drive`) + `drive_consent` (delegating to `self._mode_manager.set_mode(..., grant_drive_consent=...)`, rejecting `drive` if `drive_consent` isn't explicitly `True`, syncing `onExecutionModeUpdated`).
     - `voice_pipeline` (`modular | live`), `live_model`, `pointer_grounder_backend` (`auto | dexter | openai-grounding | gemini-flash-point | none`), `pointer_grounder_url`, `pointer_grounder_model`.
   - Add one-shot RPC method `enable_skydive_preset()` on `JiniBridge` & `ShellRpcServer`: checks local prerequisites (`driver` available, `GEMINI_API_KEY` or `pointer_grounder_url` present), requires local HUD click / `ConfirmRegistry` opt-in if `drive_consent` was `False`, activates `execution_mode="drive"` + `drive_consent=True` + `"voice_pipeline": "live"` (if `GEMINI_API_KEY` + `websockets` ready, else keeps `"modular"` + local instant voice and reports exact readiness note cleanly!).
   - Extend `run_diagnostics()` (`bridge.py:1050` & `shell_rpc.py:283`) to include `driver_backend` (`rust` vs `python`), `hooks_available`, `voice_pipeline`, `live_ready`, and `grounder_backend`.

2. **HUD & Settings UI Upgrades (`overlay.html`)**
   - Add a **Desktop & Skydive Control** section inside Settings (e.g. `#tab-ai` and `#tab-voice`):
     - **One-Click "Skydive Live Control" Preset Card** (shows live status badge: `Background / Modular` vs `Drive + Live Active`, plus clear 1-sentence privacy disclosure *"Streams HUD-excluded desktop frames & audio to your chosen model; mouse moves stop immediately on double-Esc or touching the mouse."* and single **Enable Skydive Mode** toggle).
     - `Voice Pipeline` select (`cfg-voice-pipeline`: `modular` vs `live`) + `Live Video FPS` / `Pointer Grounder` controls (`cfg-grounder-backend`, `cfg-grounder-url`, `cfg-grounder-model`).
     - `Desktop Control Mode` select (`cfg-exec-mode`: `background`, `drive`, `guide`, `dry-run`) kept live-synced with top-bar `#btn-exec-mode` pill!
   - Update `#btn-exec-mode` pill (`overlay.html`) so left-clicking opens a compact quick-mode toggle (toggling safely between `BG` and `Drive` with clear label, or right-click/long-press for `Guide`/`Dry-Run`) OR clear tooltip, instead of trapping users in `dry-run` first.
   - Update `loadSettings()` and `saveSettings()` (`overlay.html:2540–2717`) and `stage_shell_dist()` check so pywebview + Tauri `jinni-shell` render identically.

---

### Phase C — Open *All* Apps via Mouse Cursor & Auto Consent on `tool_computer_use`
*Goal: Saying "open Chrome with mouse", "টাস্কবারে VS Code এ ক্লিক করো", or "open Spotify using cursor" works seamlessly—even from another focused window or when `drive_consent` starts `False`.*

1. **Shell-Scope UIA Enumeration (`native/jinni-driver/src/uia.rs`, `native/jinni-driver/src/main.rs`, `jini/desktop/python_driver.py`)**
   - Support special `target_app` sentinels `@taskbar` (enumerating `Shell_TrayWnd` + `Shell_SecondaryTrayWnd`), `@desktop` (enumerating desktop `Progman` / `WorkerW` icon items), and `@shell` (combining Taskbar + Start-button + Desktop shortcuts) inside `WinAx::refresh(...)` (`uia.rs:290`) and `PythonDesktopDriver.read_ax_tree(...)` (`python_driver.py:851`).
   - Add Rust unit tests in `uia.rs` for sentinel target classification & password filtering invariants; rebuild release `jinni-driver.exe`!

2. **Instant App-Click & Smart Start-Menu Mouse Launch (`jini/computer_use/instant.py`, `jini/brain/engine.py`)**
   - Add unambiguous EN/BN mouse-app-open patterns in `instant.py` when the user explicitly asks to open via mouse/cursor (`"click taskbar <app>"`, `"টাস্কবারে <app> ক্লিক করো"`, `"open <app> with mouse"`, `"মাউস দিয়ে <app> খোলো"`):
     - Step 1 (0 screenshots, ~20 ms): Query `@taskbar` UIA elements -> if unique app button found (`match_ax_unambiguous`), click it via `DRIVE` (`ease_ms=80`) or `BACKGROUND` (`ax-invoke`)!
     - Step 2: Query `@desktop` UIA elements -> if unique shortcut found, double-click (`DRIVE` via HUD/voice consent) to launch!
     - Step 3: Otherwise return `None` so it falls through smoothly to **`tool_computer_use`** (Start button -> search `<app>` -> click app result with cursor) or **`tool_control_applications`**.

3. **One-Tap HUD/Voice Drive Consent Inside `tool_computer_use` (`jini_assistant.py`, `jini/brain/engine.py`, `jini/computer_use/live_bridge.py`)**
   - Remove the dead-end rejection in `tool_computer_use()` (`jini_assistant.py:955`): when physical cursor action (`DRIVE`) is requested or `ComputerUseLoop` needs `DRIVE` (not `GUIDE`/`DRY_RUN`), invoke `_confirm_drive_escalation(...)` via HUD/voice when an interactive session (`_has_live_hud_surface` or `listen_once` from `Brain._run_tool`) is available!
   - Headless CLI (`run_cli_task("...", mode="drive")` without `drive_consent`) STILL fails closed as required by `test_cli_doctor_and_bench.py`.
   - In `LiveDesktopBridge._run_pointer_or_action()` (`jini/computer_use/live_bridge.py:160–194`), if `mode_manager.drive_consent` is `False` and physical `DRIVE` is needed while `confirm_fn` exists: never let the model approve consent on its own — prompt **only** through `ConfirmRegistry` (`"Enable Drive mode for live mouse control?"`, resolved exclusively by `local_hud` / `local_voice`).

---

### Phase D — Multi-Provider Visual `PointerGrounder` & Compact Vision Planner
*Goal: Non-UIA apps (games, Canvas, Electron, web video controls, system tray, Desktop wallpaper icons) ground reliably under `< 250 ms` local / `< 1.2s` cloud across Gemini, OpenRouter/OpenAI-compatible, or local GPU models.*

1. **Extend `parse_grounded_point()` & Fallback Backends (`jini/computer_use/grounder.py`)**
   - Support Gemini/Qwen normalized `[0..1000]` `point` / `box_2d` `[ymin, xmin, ymax, xmax]` center extraction (converting `[ymin, xmin, ymax, xmax]` / `[x1, y1, x2, y2]` centers accurately to screen pixels) in addition to existing `[0..1]` and pixel formats.
   - Add `pointer_grounder_backend="auto"` fallback chain when `GEMINI_API_KEY` is unavailable:
     `dexter` (`pointer_grounder_url`) -> `gemini-flash-point` (`GEMINI_API_KEY`) -> `openai-grounding` (`OPENROUTER_API_KEY` / `OPENAI_API_KEY` vision endpoint if configured).
   - Add lightweight grounder reachability check for `dexter` (`endpoint_url` probe without sending screen pixels) in `PointerGrounder.health_check()` for Settings Diagnostics.

2. **Upgrade `_default_desktop_planner()` (`jini_assistant.py:677–695`)**
   - Encode planning screenshots using compact `encode_grounding_jpeg(frame, max_edge=1280, quality=65)` (or dynamic JPEG resize) to slash cloud upload payload size.
   - Include Taskbar/Start-menu guidance (`press win`, `type "<app>"`, `press enter`, `click "<target>"`, `double ...`) and normalized `[0..1]` coordinates when a button isn't in the active UIA table.

---

### Phase E — Full E2E Hardware, Audio, UI, Native Rust & Safety Verification
1. **Unit & Integration Tests (`download/Jini-Assistant/tests/`)**:
   - `test_live_audio_pipeline.py`: mock `PyAudio` input/output + `EchoGate` + `LiveSession` verifying 24 kHz PCM playback, instant queue flush on `interrupted`, 16 kHz capture -> `send_audio`, and hot-reload on `voice_pipeline` switch (`modular <-> live`).
   - `test_skydive_settings_ui.py`: verify `overlay.html` IDs (`cfg-voice-pipeline`, `cfg-grounder-backend`, `btn-skydive-preset`, etc.), `JiniBridge.enable_skydive_preset()`, `ShellRpcServer.get_settings()` parity, and rejection of remote Drive consent.
   - `test_taskbar_desktop_app_mouse.py`: verify `@taskbar` / `@desktop` `@shell` UIA scoping, 0-VLM `"click Chrome"` on mocked Taskbar HWND, `"open chrome using mouse"` fallback sequence, and `tool_computer_use` Drive escalation with HUD/voice mock.
   - `test_grounder_box_formats.py`: verify `parse_grounded_point()` for `[0..1]`, `[0..1000]`, `box_2d`, OpenRouter vision fallback, and malformed output rejection.
2. **Native Rust Tests & Release Build**:
   - `native/jinni-driver`: add `uia.rs` / `winlist.rs` shell sentinel tests, run `cargo test` and `cargo build --release`, re-inspect release binary via REA.
   - `native/jinni-shell`: stage `dist/` cleanly (`stage_shell_dist()`), run `cargo test` with `CARGO_TARGET_DIR=%LOCALAPPDATA%\jinni-build\jinni-shell` and check release build cleanly.
3. **Full Suite Check**: Run full `.venv\Scripts\python.exe -m pytest -q` + live Win11 micro-benchmark on Taskbar `@taskbar` UIA lookup & PCM audio sink latency.

---

## 4. Recommended Rollout Sequence
1. **Phase A** (`LiveAudioOutput` + `LiveMicStreamer` + hot-reload) — fixes `"voice_pipeline": "live"` so Gemini Live actually hears and speaks back.
2. **Phase B** (`enable_skydive_preset()` + Settings UI controls in `overlay.html` & `shell_rpc.py`) — makes enabling the full Skydive feel genuinely **1 click**.
3. **Phase C** (`@taskbar`/`@desktop` UIA + `tool_computer_use` consent escalation) — unlocks opening any pinned/desktop/Start app purely via mouse cursor.
4. **Phase D & Phase E** (`PointerGrounder` box/BYOM support + compact planner + full verification).
