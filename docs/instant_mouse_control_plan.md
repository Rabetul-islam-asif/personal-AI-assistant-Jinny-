# Instant Mouse Control Architecture & Implementation Plan (Skydive / DeskDive / Freefall Parity)

**Date:** 2026-12-18  
**Status:** Proposed Plan (Analysis & REA Verification Complete — Ready for Review)  
**Target Codebase:** `download/Jini-Assistant/` (`jini/*`, `native/jinni-driver/*`, `jini_assistant.py`)  
**Reference Baselines:** `references/DeskDive/` & `references/freefall/`  
**REA Evidence Bundle:** [instant_mouse_rea_evidence_bundle.json](file:///C:/Users/user/.gemini/antigravity/brain/3bae6058-6cb5-4460-b11e-8cce62ae1b5f/instant_mouse_rea_evidence_bundle.json) (`6` records, `3` tracked unknowns, `23,339` bytes)

---

## 1. Executive Summary

Why OpenAI Skydive / **DeskDive** / **Freefall** control the mouse seemingly **"in no time, instantly working"** whereas Jinni currently feels slow or refuses basic pointer requests comes down to **four architectural layers**, verified across DeskDive, Freefall, Jinni Python sources, and compiled Windows PE binaries via REA:

1. **0 ms Pre-LLM Local Execution:** Freefall (`freefall/instant.py`) and DeskDive (`control/instant.rs`) intercept common mouse, scroll, click-at-pointer, nudge, and repeat (`again`) utterances **before any cloud LLM or screenshot capture runs**. Jinni's voice worker (`jini_worker` in `jini_assistant.py`) never calls `jini/computer_use/instant.py`, `Brain.ask()` only checks `offline_intent_engine.py` (which has zero mouse intents), and `instant.py` itself lacks `click`, `double`, `right_click`, `move`, `drag`, nudges, and `again`.
2. **Resident Native Input Path (`< 5 ms` Hardware Actuation):** DeskDive keeps capture, low-level pointer hooks (`GetPhysicalCursorPos` + `WH_MOUSE_LL`), and warm motor connections (`TCP_NODELAY`) running continuously. Jinni lazily spawns `jinni-driver.exe` with `enable_hooks=False`, omits `stream.set_nodelay(true)` on the WebSocket server, hardcodes `last_cursor_norm = (0.5, 0.5)` at every `ComputerUseLoop.run()`, and sends 4–18 synchronous Python -> WebSocket `move` RPC round-trips (`drive_eased_move`) before every click.
3. **Sub-15 ms Target Resolution Without Cloud VLM Round-Trips:** Simple desktop targets like *"click Submit"* or *"double click Chrome"* do **not** require capturing a desktop screenshot + running `gemini-3.5-flash` + capturing a second verification screenshot + second UIA tree (`verify_os_enabled: True`). Jinni already has `HybridResolver.match_ax()` (`~5 ms`, `$0`), but `ComputerUseLoop.run()` only calls it *after* the cloud planner already ran a vision turn.
4. **Always-On Live / Direct Pointer Tools:** DeskDive streams 16 kHz audio + JPEG frames over Gemini Live `v1beta` with direct `move`/`click`/`drag`/`scroll` tools (`FinishOnSuccess = OnExecuted | OnConfirmed`), and Freefall pairs Live Audio with a fast 33 ms motor grounder lane (`point/dexter.py`, `JPEG_QUALITY = 50`). Jinni already has `LiveSession` (`jini/audio/live_session.py`), yet `jini_assistant.py` leaves it unwired (`voice_pipeline = "modular"`).

---

## 2. REA Static Binary Audit of Jinni's Native Binaries

Performed using REA (`rea-pe-resources`, `rust-auditable`, `gnu.objdump`, `ghidra`) on the release PE32+ artifacts in `download/Jini-Assistant/native/jinni-driver/target/release/`:

| Artifact | SHA-256 | Format / Size | REA Evidence IDs | Key Observed Facts |
| :--- | :--- | :--- | :--- | :--- |
| `jinni-driver.exe` | `d957edc0667d3806224b6d7c75bf1e9884456be07c845bb25e459bdffb1fba64` | PE32+ `x86_64` (`3,722,240` B, entry `0x14000105f`) | `ev_58456b437aac...` (`inspect_pe_resources`)<br>`ev_3802a984e4b4...` (`inspect_rust_binary`)<br>`ev_64c4710c5daa...` (`objdump -f`)<br>`ev_e7a836c52636...` (`objdump -h`)<br>`ev_022b2d4ba895...` (`objdump -t`) | `.text` code section is `0x2c3c00` bytes (`~2.88 MB`), `.idata` is `0x29d0` bytes, `.rsrc` contains 1 manifest entry (`type=24, id=1, lang=1033`); no `.dep-v0` auditable section (`auditable_metadata: null`); inferred `rustc` commit `20ddd017...`; release binary is stripped (`no symbols` in `objdump -t` and no `.pdb` next to `target/release/`). |
| `jinni-fixture.exe` | `cbab35ba2b8f58eaeeaf3d0847cee5cd344d4fe511e2dcba4da5dc8823e5890a` | PE32+ `x86_64` (`288,256` B) | `ev_d2fc8d036f8e...` (`inspect_pe_resources`) | Clean PE32+ test harness (`3` resource directory entries, 1 manifest). |

### REA Host & Analysis Constraints + Recorded Unknowns
- **Tool constraints observed:** `execute_rizin_command` returned `ERR_REA_WINDOWS_NATIVE` (Rizin CLI not installed on Windows host); headless Ghidra 12.1.4 auto-analysis exceeded the 3-minute per-call timeout on the stripped `0x2c3c00`-byte `.text` PE32+ image.
- **Tracked Unknowns (`rea:record_unknown`):**
  1. `unk_0ddfa4ec0064a3f21aeade9516509bc2f8b3501db93318eb1a446bdbf26a3bce` (**high**): Exact live cold-spawn vs resident WS+`TCP_NODELAY` vs single-RPC in-Rust easing latency on `Win11 x64`.
  2. `unk_528ca8094852da0677644590e191cedb80fac77bd7b816424851803690f441ca` (**high**): Whether local UIA direct-hit (`WinAx` + `HybridResolver.match_ax`) + optional local pointer grounder resolves arbitrary desktop targets below `150 ms` without cloud `generate_content`.
  3. `unk_0511566d1252c5180b1d34de7dc7da0a2a4806e7c953766ebf873ba5c60a8115` (**low**): PDB-backed static CFG disassembly for `WinInput::drive_move/drive_click/handle_socket`.

---

## 3. Code-Level Gap Matrix: DeskDive & Freefall vs. Jinni

| Capability / Hop | DeskDive Reference | Freefall Reference | Jinni Current State (Observed Gap) |
| :--- | :--- | :--- | :--- |
| **Pre-LLM 0 ms pointer parser** | `src/control/instant.rs` (`scroll`, `open_url`, chords straight to work gate) | `src/freefall/instant.py` (`click`, `double click`, `right click` at pointer, `scroll [N\|page]`, `again` within 15s, browser chords, EN/multi-lang) | `jini/computer_use/instant.py` has **only** `clear`, `open`, `scroll up/down`, `page up/down`, 8 browser chords. Missing `click`, `double`, `right_click`, `middle`, `move`, nudges (`move left/right/up/down N`), `drag`, `again`. |
| **Voice loop fast-path wiring** | Instant commands bypass model completely | `instant.py` intercepts before model turn | `jini_worker()` (`jini_assistant.py:1089-1173`) and `Brain.ask()` (`jini/brain/engine.py:326`) **never** call `jini.computer_use.instant`; `offline_intent_engine.py` has no mouse intents; `tool_keyboard_mouse_media()` returns `"unknown action"` for clicks/moves/drags (`jini_assistant.py:388`). |
| **At-pointer verbs (no coords needed)** | Tracks cursor via `WH_MOUSE_LL` + `GetPhysicalCursorPos` | `click` / `double` / `right` act at current `pointer_in_frame` (`instant.py`, `gestures.py`) | `commands.py:110-112` raises `CommandParseError("{verb} requires target")` if no coords/query given; `DesktopDriver` lacks `cursor_pos()`. |
| **Cursor readback & non-jumping start** | `Watch.cursor` initialized with `GetPhysicalCursorPos` (`win32/input.rs:346`) | Tracks `Executor.pointer` & reads `GetCursorPos` in Rust `WinInput::drive` (`win/input.rs:225`) | `loop.py:200` hardcodes `last_cursor_norm = (0.5, 0.5)` every run — eased move jumps toward screen center first! |
| **Hover-settle & minimum-jerk in native driver** | 30 Hz trajectory stream directly in Rust (`control/motion.rs`), releases held buttons on abort | `Executor._post_events` waits `0.015s` hover after `mouse_move` before `mouse_down` (`executor.py:112`); `release_all` drags held button back safely | `drive_eased_move` (`jini/desktop/motion.py`) sends **4–18 synchronous Python->WS RPCs**; `WinInput::drive_click` (`input.rs:222-241`) moves + slams `down+up` in one call with no 12–15ms hover settle and no smooth curve inside Rust. |
| **Loopback transport latency** | `TCP_NODELAY` (`models/motor/dexter/mod.rs`) | Direct local `ctypes SendInput` / local Rust IPC | `jinni-driver/src/main.rs:373` `accept_async(stream)` omits `stream.set_nodelay(true)`. |
| **Driver cold-start & hook monitoring** | Always-on daemon + hooks | Hooks & capture started on session boot | `get_desktop_driver()` (`jini_assistant.py:154-178`) initializes lazily on first desktop tool call AND passes `enable_hooks=False`; `PREWARM` only warms TTS phrases. |
| **0-token UIA direct click bypassing VLM** | Fast direct motor vs vision grounding | `live/agent.py` resolves `@"target"` -> pointer without extra VLM planner loop when possible | `ComputerUseLoop.run()` (`loop.py:252-275`) always snapshots + calls cloud `gemini-3.5-flash` even for `"click Settings"`, THEN takes post-action screenshot+AX (`loop.py:413-427`). |
| **Background mode mouse parity** | Virtual background actions vs Drive `SendInput` | `Msg::Mouse` + `Msg::Wheel` (`clients/windows/src/background.rs` & `win/input.rs:86-124`) via `PostMessageW` | `background_post_click` (`input.rs:376-394`) only handles left single-click (ignores right/double); `exec_one` refuses `scroll`/`move`/`drag` in `background` mode. |
| **Live multimodal & Dexter fast pointer lane** | `gemini_live.rs` (`move`/`click`/`drag`/`scroll` + `FinishOnSuccess`) + `vla-msgpack` | `point/dexter.py` (`JPEG_QUALITY = 50`, 33ms trajectory) + `live/agent.py` | `LiveSession` (`jini/audio/live_session.py`) is implemented with `_BUILTIN_LIVE_TOOLS` (`act`, `find`, `check`, `draw`, `task`) but **never started** in `jini_assistant.py`; `HybridResolver.grounder_fn` defaults to `None`. |

---

## 4. Target Latency Budgets (After Full Implementation)

| Mouse Action Class | Current End-to-End | Target Latency | Execution Path |
| :--- | :--- | :--- | :--- |
| **Click / Right-Click / Double-Click / Nudge / Scroll at cursor** | Fails or `~2–5s` | **`< 15 ms`** | `instant.py` (0 ms parse) -> warm WS (`TCP_NODELAY`) -> `jinni-driver.exe` `SendInput` / `PostMessageW` |
| **Named UI element click (`"click Send"`, `"লিখো..."`, `"Close বাটন চাপো"`)** | `~2.5–6s` (2 captures + AX + cloud VLM + verify) | **`< 60–120 ms`** | `instant.py` -> `WinAx::refresh()` + `HybridResolver.match_ax()` (score >= `0.85`, unambiguous) -> 1-step smooth click -> delta/AX light verify |
| **Visual / Canvas / Unlabelled target (`"click the red icon"`)** | `~3–7s` | **`150–450 ms`** (local grounder) or **`< 800 ms`** (Live mode) | Warm `point` / Dexter HTTP or OpenAI-grounding lane (JPEG q=50) / `LiveSession` direct `act` |
| **Drag / Custom multi-step UI flow** | `~3–8s` + center-jump glitch | **Smooth `120–180 ms` 60–120 Hz curve** | True `GetPhysicalCursorPos()` start -> single RPC in-Rust minimum-jerk trajectory (`120 Hz` / `8 ms` tick) with `KillSwitch` abort & `release_all` |

---

## 5. Phased Implementation Plan

### Phase 1 — Instant Win: Pre-Warming, `TCP_NODELAY`, At-Pointer Grammar & EN/BN Fast-Path (`< 15 ms`)
*Goal: Immediate day-one "Skydive speed" for voice and text commands without changing cloud prompts or breaking safety.*

1. **Resident Pre-Warm + Hook Activation (`jini_assistant.py`, `jini/core/config.py`)**
   - In `jini_assistant.py`, add pre-warming of `get_desktop_driver()` in `jini_worker()` (or `PREWARM` background thread on startup when `CONFIG.get("driver_prewarm", True)` is enabled) so `jinni-driver.exe`, WGC, UIA, and the authenticated WebSocket are hot before the user speaks.
   - Change `create_desktop_driver(prefer_native=True, enable_hooks=False)` at `jini_assistant.py:163` -> `enable_hooks=True` when in `drive` or `background` desktop-control mode (fallback gracefully if hooks fail), keeping `KillSwitch` Esc×2 and physical-user takeover active from ms zero.

2. **Loopback Zero-Delay Sockets (`native/jinni-driver/src/main.rs`, `jini/desktop/rust_client.py`)**
   - In `main.rs` (`handle_socket`, line 372), call `let _ = stream.set_nodelay(true);` *before* `accept_async(stream)`.
   - In `rust_client.py` (`start`), set `TCP_NODELAY = 1` on the connected WebSocket underlying socket (`ws.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)` when accessible).

3. **At-Pointer Syntax & Relative Cursor Deltas (`jini/desktop/commands.py`, `jini/desktop/driver_base.py`)**
   - Extend `TargetSpec` in `commands.py` to permit `{"at_pointer": True}` or `{"rel": (dx_px, dy_px)}` in addition to `{"norm": ...}`, `{"query": ...}`, `{"element": ...}`:
     - `click`, `click right`, `double`, `right_click`, `middle_click` with **no** trailing target resolve to `target={"at_pointer": True}`.
     - `move rel <dx> <dy>` (pixel offset from current OS cursor, clamped cleanly to virtual desktop bounds).
   - Add `cursor_pos(self) -> Tuple[float, float]` (normalized `[0..1]` + pixel coords) to `DesktopDriver` (`driver_base.py`), implemented via `cursor.get` RPC in `RustDesktopDriver` and `GetPhysicalCursorPos` / `GetCursorPos` in `PythonDesktopDriver`.
   - Replace hardcoded `last_cursor_norm = (0.5, 0.5)` in `jini/computer_use/loop.py:200` with `self.driver.cursor_pos()`!

4. **Expanded EN/BN 0 ms Instant Pointer Parser (`jini/computer_use/instant.py` + `jini/brain/engine.py`)**
   - Add bilingual English + Bengali/Banglish deterministic phrase parsing to `parse_instant_command()`:
     - Click at cursor: `"click"`, `"click here"`, `"left click"`, `"ক্লিক করো"`, `"এখানে ক্লিক করো"`, `"double click"`, `"ডাবল ক্লিক"`, `"right click"`, `"রাইট ক্লিক"`, `"middle click"`.
     - Directional cursor nudges: `"move [mouse|cursor] left|right|up|down [<N> [px]]"`, `"মাউস বামে/ডানে/উপরে/নিচে [N] সরাও"` (default step `60 px`, configurable).
     - Named single-target fast click (routed to Phase 3 UIA fast-hit without VLM!): `"click <target>"`, `"click on <target>"`, `"double click <target>"`, `"right click <target>"`, `"<target> এ ক্লিক করো"`.
     - Short-window repeat (`REPEAT_WINDOW_S = 15.0`, matching Freefall `instant.py`): `"again"`, `"a little more"`, `"আবার করো"`, `"আরো একটু"` repeats the last safe pointer scroll/nudge/click within 15s (never repeats confirmed Tier-2/Tier-4 destructive actions).
   - Expand `tool_keyboard_mouse_media()` (`jini_assistant.py:357-409`) to accept `"click"`, `"double_click"`, `"right_click"`, `"middle_click"`, `"move"`, `"move_rel"`, `"drag"` alongside `"type"`, `"press"`, `"scroll_up"`, `"scroll_down"`.
   - Wire `execute_instant_command()` directly at the top of `Brain.ask()` (`jini/brain/engine.py`, right after `parse_offline_intent`) AND in `jini_worker()` offline fallback (`jini_assistant.py:1136`) so instant mouse commands **never wait on Groq/Gemini**.

---

### Phase 2 — Native In-Rust Smooth Mouse Kinematics & Full Background Mode Parity
*Goal: Eliminate 4–18 WebSocket round-trips per move, prevent cursor jumps & missed Web hover clicks, and support full mouse actions cleanly in Background mode.*

1. **In-Rust Minimum-Jerk Trajectory & Hover-Settle (`native/jinni-driver/src/input.rs`, `src/main.rs`)**
   - Expose `cursor.get` RPC (`GetPhysicalCursorPos` + virtual bounds -> `(px, py, nx, ny)`).
   - Add `WinInput::drive_move_eased(&mut self, nx: f64, ny: f64, duration_ms: u64)` in `input.rs`:
     - Reads real current cursor `(cur_x, cur_y)` via `GetPhysicalCursorPos`.
     - Generates the 5th-order minimum-jerk polynomial (`10τ³ - 15τ⁴ + 6τ⁵`) directly inside the dedicated actor/motion thread at `120 Hz` (`8 ms` tick, clamped `50–160 ms` scaled by pixel distance via Fitts's Law: tiny `< 40 px` nudges complete in `16–40 ms`; full-screen sweeps take `120–160 ms`).
     - Checks `AtomicBool` user-interruption / `KillSwitch` flag on **every tick**; aborts instantaneously if user moves physical mouse or hits `Esc`.
   - Add `at_pointer` support to `"click"`, `"double"`, `"right_click"`, `"scroll"`: omit redundant `drive_move` when target is `at_pointer`.
   - Add a configurable `hover_settle_ms` (`12–15 ms` default when moving > 4 px before `LEFTDOWN`, disabled for tiny `<= 4 px` jitter or double-clicks) matching Freefall `Executor._post_events` (`0.015s`), preventing missed clicks on Chromium/Electron hover targets without slowing rapid clicks.
   - Ensure `drive_drag` supports continuous eased interpolation + safe `release_all` rollback (dragging back to origin on abort/error before `LEFTUP`, matching Freefall `executor.py:146-167`).
   - Collapse `ComputerUseLoop.run()` (`loop.py:365-389`): pass `"ease_ms"` inside the single `click`/`move`/`drag` RPC instead of calling Python `drive_eased_move()`!

2. **Full Background Mode Parity (`native/jinni-driver/src/input.rs`, `src/main.rs`)**
   - Upgrade `WinInput::background_post_click(target, px, py, button, count)` to dispatch:
     - `WM_MOUSEMOVE` hover priming at `(client_x, client_y)`.
     - Left (`WM_LBUTTONDOWN/UP` + `MK_LBUTTON`), Right (`WM_RBUTTONDOWN/UP` + `MK_RBUTTON`), Middle (`WM_MBUTTONDOWN/UP` + `MK_MBUTTON`), Double (`count == 2`: two click pairs or `WM_LBUTTONDBLCLK`), strictly checked against `owned_by(WindowFromPoint(screen), target)`.
   - Add `background_post_scroll(target, px, py, dy)` using `WM_MOUSEWHEEL` (`(dy * 120) << 16`, `WindowFromPoint` verified) so `"scroll"` works seamlessly even without taking over the foreground cursor in `Background` mode!
   - Guard Background cursor-only `"move"` cleanly: allow updating virtual session cursor state / UIA hover focus on target HWND without moving the physical OS pointer.

---

### Phase 3 — Zero-VLM UIA Direct-Hit Pointer Execution (`< 60–120 ms`)
*Goal: Turn `"click <Button>"` into a single local UIA lookup + click instead of screenshot + cloud VLM + verification screenshot.*

1. **Instant Direct UIA Fast-Hit Path (`jini/computer_use/instant.py` + `jini/computer_use/resolver.py`)**
   - When `parse_instant_command()` detects a named target intent (`click "Submit"`, `"সেটিংস ক্লিক করো"`, `right click "Downloads"`):
     1. Run `ax_table = driver.read_ax_tree()` (skip full desktop screenshot capture completely!).
     2. Score via `match_ax(target, ax_table, threshold=0.82)` and check ambiguity (second-best candidate score margin `>= 0.15`, matching `el.enabled and not el.is_password`).
     3. Evaluate `SafetyGate.evaluate(cmd, mode=mode, target_el=el)` (preserves Tier 1 password block, Tier 4 risky-word confirmation like `"delete"`/`"send"`/`"pay"`).
     4. Execute via single RPC: in `Background` mode use `el_press` (`UIA InvokePattern`) when supported or `background_post_click`; in `Drive` mode use `drive_click` with in-Rust fast easing (`<= 80 ms`).
   - If `match_ax` finds no high-confidence unambiguous match (`miss` or ambiguous tie), fall through cleanly to `ComputerUseLoop` (or Phase 4 local grounder) — zero false clicks!

2. **Split Heavy Verification from Instant Interactive Mouse Actions (`jini/computer_use/loop.py`)**
   - Currently `loop.py:413-427` always takes `capture_snapshot()` + `read_ax_tree()` after every mutating action when `verify_os_enabled=True`.
   - For single-step explicit pointer commands (`finish_on_success` / instant mode) and pure `move`/`scroll` verbs: skip synchronous post-action full screenshot + full UIA crawl (`DeskDive`'s `FinishOnSuccess::OnExecuted`), relying on lightweight OS delta / driver `changed` ACK (`< 2 ms`) instead of blocking the response for another `150–400 ms`. Retain full post-verification (`capture_snapshot` + `read_ax_tree`) for multi-step autonomous `ComputerUseLoop` plans!

---

### Phase 4 — Wire `LiveSession` Direct Pointer Tools + Fast Local Vision Grounder Lane
*Goal: DeskDive-style real-time audio+screen mouse control AND `< 200 ms` fallback for non-UIA UIs (browsers/Canvas/games).*

1. **Wire `LiveSession` Direct Mouse Execution (`jini/audio/live_session.py`, `jini_assistant.py`)**
   - Connect `jini_assistant.py` `"voice_pipeline": "live"` mode to instantiate `LiveSession` with `tool_executor` wired directly to a fast `LiveDesktopBridge` (`driver = get_desktop_driver()`, `HybridResolver`, `SafetyGate`, `KillSwitch`, `ModeManager`).
   - Add first-class low-latency pointer declarations to `_BUILTIN_LIVE_TOOLS` (mirroring DeskDive `models/brain/tools.rs`):
     - `click(target: str, point?: [x,y], button?: left|right|middle, count?: 1|2, finish_on_success?: bool)`
     - `move(target?: str, point?: [x,y], finish_on_success?: bool)`
     - `drag(from_target: str, to_target: str)`
     - `scroll(target?: str, dy: int, dx?: int)`
   - Enforce `SafetyGate` + `ExecutionMode` inside `LiveDesktopBridge` before every `driver.execute()` call, honoring `toolCallCancellation` immediately via `driver.release_all()`.

2. **Add Warm Low-Res Pointer Grounder Backend (`jini/computer_use/grounder.py` [new] + `jini/computer_use/resolver.py`)**
   - Mirror Freefall `point/dexter.py` and DeskDive `models/motor/{dexter,grounding}.rs`:
     - Support configurable `pointer_grounder_url` / `pointer_grounder_backend` (`"none" | "dexter" | "openai-grounding" | "gemini-flash-point"`) in `CONFIG`.
     - Capture downscaled fast frame (`JPEG_QUALITY = 50`, `<= 1280px` long edge for grounding lane only; keep persistent TCP/WS keep-alive + `TCP_NODELAY`).
     - Hook into `HybridResolver.grounder_fn` (`_default_planner` in `jini_assistant.py`) so targets missing from UIA (images, canvas buttons, web video players) resolve in a single focused point lookup before falling back to full multi-step VLM planning.

---

### Phase 5 — Frictionless Safe Drive Mode Consent & Multilingual Voice UX
*Goal: Eliminate silent Drive-mode failures on explicit user mouse commands while preserving every safety invariant.*

1. **Explicit User Mouse Intent -> Fast One-Tap / Voice Consent Escalation (`jini_assistant.py`, `jini/safety/modes.py`, `jini/safety/gate.py`)**
   - Currently: `ExecutionMode.BACKGROUND` + `drive_consent=False` causes `tool_keyboard_mouse_media` to reject clicks/moves without activating Drive, leaving users confused.
   - Fix safely (never bypassing `SafetyGate` or `ModeManager`!):
     - Keep `ExecutionMode.BACKGROUND` as the safe default for autonomous background tasks.
     - For **direct 1-shot user-spoken instant mouse requests** (`"move mouse right"`, `"click"`, `"double click"`):
       - In `BACKGROUND` mode, attempt safe HWND-bound action first (`background_post_click` / `background_post_scroll`) when hovering over an accessible non-password target — **zero cursor hijacking**.
       - When physical OS pointer movement is strictly required (`move`, `drag`, desktop background, taskbar, off-target window) and `mode != DRIVE`: if `drive_consent` is already granted -> switch to `DRIVE` automatically for that explicit user command; if `drive_consent == False` -> prompt once in EN/BN via HUD + voice confirmation (`ConfirmRegistry`), call `mode_manager.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)` upon approval, and execute immediately!
     - Never weaken Tier 1 (`is_password`, shell injection), Tier 2 (`Alt+F4`, `Ctrl+W`, `Ctrl+Alt+Del`, `\n` enter submission), Tier 4 (`risky_label` like `delete`/`purchase`/`send`), or `KillSwitch` (`Esc` twice / physical mouse takeover).

---

### Phase 6 — End-to-End Benchmarks, Hardware/Offline Tests & REA Re-Verification
1. **Unit & Protocol Tests (`download/Jini-Assistant/tests/`)**:
   - `test_instant_mouse_grammar.py` (new): EN + BN + Banglish parsing (`click`, `double click`, `right click`, `middle`, `move left/right/up/down N`, `drag`, `again` repeat window expiry & confirmation exclusion), `at_pointer` & `rel` validation in `commands.py`.
   - `test_resolver_fast_hit.py` / updates to `test_computer_use_loop.py`: verify zero-screenshot UIA direct click path hits `< 1` planner call (`0` VLM calls), skips heavy post-verify for instant `move`/`scroll`, and reads `driver.cursor_pos()` instead of `(0.5, 0.5)`.
   - `test_live_session_multimodal.py`: verify `LiveDesktopBridge` direct `click`/`move`/`drag`/`scroll` tool dispatch + `toolCallCancellation` + `release_all`.
   - `test_safety_gate_v3.py`: confirm Tier 1/2/4 blocks and `drive_consent` gating still hold on all fast-path & instant routes.
2. **Native Rust Tests (`native/jinni-driver`)**:
   - Add Rust tests for pixel-center quantization edge cases, in-Rust minimum-jerk monotonic progression + early `AtomicBool` cancellation, `background_post_click` button/double dispatch & negative-origin `LPARAM` handling, and `TCP_NODELAY` socket acceptance.
3. **Live Host Latency Benchmark & REA Closeout**:
   - Build release `jinni-driver.exe` (with optional `.pdb` or separate symbol verification build if needed for Ghidra follow-up), run live timed micro-benchmarks resolving REA Unknowns `unk_0ddfa4ec...` and `unk_528ca809...`:
     - Measure P50/P95 ms for: (a) cold start vs pre-warmed driver `cursor.get` + `move_rel`, (b) `click` at pointer, (c) UIA direct-hit click, and (d) Live `tool_act` vs VLM fallback.
   - Run full `pytest -q` + `cargo test` in `native/jinni-driver` & `native/jinni-shell` with zero regressions.
