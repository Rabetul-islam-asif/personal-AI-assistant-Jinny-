# Jinni Visual Interface Improvements: Settings Panel, Floating Robot Mascot & Smooth Window Dragging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform Jinni's visual interface into an ultra-modern desktop assistant by adding:
1. A comprehensive, glassmorphic Settings Panel accessible from the top bar.
2. A standalone floating Cyber Robot Mascot mode with blinking eyes, hover animation, anywhere-on-screen dragging, and right-click dismissal (matching the user's reference robot doll).
3. A bulletproof fix for the window dragging bug so the Jinni window (and floating robot) can be freely moved anywhere across PC screens.
4. A complete suite of customizable settings suitable for Jinni (AI models, voice/TTS, STT, mascot appearance, memory, hotkeys, startup, and diagnostics).

**Architecture:**
- **Overlay HUD (`overlay.html`):** Expanded with dual visual avatars (3D Genie and Cyber Robot Mascot SVG), top-bar action buttons (`#btn-settings`, `#btn-robot`), a 5-tab obsidian glass Settings Panel, and native/JS mouse drag listeners.
- **Python Bridge (`jini/ui/bridge.py`):** Extended with `start_drag()`, `move_window(x, y)`, `to_robot_mode()`, `to_genie_mode()`, `hide_mascot()`, `get_settings()`, `save_settings()`, and `run_diagnostics()`.
- **Window Management (`jini/ui/window.py`):** Enhanced with native Win32 `WM_NCLBUTTONDOWN` drag interop, multi-monitor coordinate clipping prevention, and robot window geometry (`100x125`).
- **Configuration Engine (`jini/core/config.py`):** Enriched with schema-backed configuration defaults and disk persistence (`config.json`).

**Tech Stack:** Python 3.10-3.13, pywebview 5.4 (EdgeChromium/WebView2 WinForms), HTML5 / CSS3 (GPU transforms, backdrop-filter, SVG animations), Win32 API (`ctypes.windll.user32`).

## Global Constraints
- Transparent frameless window must preserve Windows click-through where transparent.
- Backward compatibility: Retain `class="drag-handle pywebview-drag-range"` while adding `.pywebview-drag-region` to satisfy existing tests and pywebview conventions.
- No regression to existing 182 tests across audio, brain, tools, and turn controller.
- All configuration changes must persist across application restarts in `config.json`.
- The floating robot mascot must look faithful to the user's reference image (Image 2: white/purple cyber armor, rounded glowing headphones, dark glossy visor with expressive glowing cyan LED eyes, floating bobbing motion).

---

## File Structure

- **Modify:** `download/Jini-Assistant/jini/core/config.py`
  - Purpose: Add new configuration defaults (robot dimensions, visual themes, AI parameters, settings persistence helper).
- **Modify:** `download/Jini-Assistant/jini/ui/window.py`
  - Purpose: Add robot window geometry (`robot`), configure native Win32 window properties for seamless dragging.
- **Modify:** `download/Jini-Assistant/jini/ui/bridge.py`
  - Purpose: Implement bridge methods for window dragging, settings fetch/save, mascot mode switching, and diagnostics.
- **Modify:** `download/Jini-Assistant/overlay.html`
  - Purpose: Top-bar buttons (`btn-settings`, `btn-robot`), Cyber Robot Mascot SVG component, 5-tab Glassmorphic Settings Modal, and drag event listeners.
- **Create:** `download/Jini-Assistant/tests/test_ui_improvements.py`
  - Purpose: Automated unit and integration tests verifying settings panel, robot mascot, dragging methods, and config persistence.

---

### Task 1: Core Configuration & Window Geometry Updates

**Files:**
- Modify: `download/Jini-Assistant/jini/core/config.py:34-75`
- Modify: `download/Jini-Assistant/jini/ui/window.py:59-70`
- Test: `download/Jini-Assistant/tests/test_ui_improvements.py`

**Interfaces:**
- Consumes: Existing `CONFIG` dictionary and `window_geometry()` function.
- Produces:
  - `CONFIG["robot_window"] = {"w": 105, "h": 130, "margin": 36}`
  - `CONFIG["active_avatar"] = "genie"` ("genie" | "robot")
  - `CONFIG["robot_blinking"] = True`
  - `CONFIG["robot_hover"] = True`
  - `CONFIG["accent_color"] = "#00f0ff"`
  - `CONFIG["always_on_top"] = True`
  - `CONFIG["temperature"] = 0.7`
  - `CONFIG["system_style"] = "genie"`
  - `save_config_file(updates: dict) -> bool`
  - `window_geometry(mode="robot") -> (x, y, w, h)`

- [ ] **Step 1.1: Write failing tests for configuration and robot geometry**
  - Verify `save_config_file()` correctly persists updates to `config.json`.
  - Verify `window_geometry("robot")` returns expected `(x, y, w, h)` dimensions.
  - Verify all new default configuration fields exist in `CONFIG`.

- [ ] **Step 1.2: Implement configuration schema & persistence helper in `config.py`**
  - Add missing defaults to `CONFIG` dictionary.
  - Implement `save_config_file(updates)` with atomic write and error handling.

- [ ] **Step 1.3: Update `window_geometry` in `window.py`**
  - Add support for `mode="robot"` using `CONFIG["robot_window"]`.

- [ ] **Step 1.4: Run tests to verify Task 1 passes**
  - Run `pytest download/Jini-Assistant/tests/test_ui_improvements.py -k test_config`.

---

### Task 2: Python Bridge Support for Dragging, Mascot & Settings

**Files:**
- Modify: `download/Jini-Assistant/jini/ui/bridge.py`
- Test: `download/Jini-Assistant/tests/test_ui_improvements.py`

**Interfaces:**
- Consumes: WinForms HWND, pywebview window, `save_config_file`.
- Produces:
  - `JiniBridge.start_drag() -> bool`: Releases capture and calls `SendMessageW(hwnd, 0xA1, 0x2, 0)` for native OS drag.
  - `JiniBridge.move_window(x: int, y: int) -> bool`: Coordinates update and persistence.
  - `JiniBridge.to_robot_mode() -> bool`: Resizes window to `(105, 130)` and switches state.
  - `JiniBridge.to_genie_mode() -> bool`: Restores window to `(470, 620)` and switches state.
  - `JiniBridge.hide_mascot() -> bool`: Minimizes or hides floating robot on right-click.
  - `JiniBridge.get_settings() -> dict`: Returns combined CONFIG, environment keys, and available mic names.
  - `JiniBridge.save_settings(settings_json: str) -> bool`: Validates and saves settings.
  - `JiniBridge.run_diagnostics() -> dict`: Returns status of Mic, Brain, STT, and TTS.

- [ ] **Step 2.1: Write failing tests for JiniBridge methods**
  - Test `bridge.to_robot_mode()`, `bridge.to_genie_mode()`, `bridge.hide_mascot()`.
  - Test `bridge.get_settings()` returns valid dictionary with audio and AI parameters.
  - Test `bridge.save_settings(...)` updates runtime config and persists to disk.
  - Test `bridge.start_drag()` and `bridge.move_window(x, y)` function without throwing exceptions.

- [ ] **Step 2.2: Implement native Win32 window dragging in `JiniBridge`**
  - Use `ctypes.windll.user32.ReleaseCapture()` and `SendMessageW(hwnd, 0xA1, 0x2, 0)`.
  - Add fallback coordinate `move_window(x, y)` using `ctypes.windll.user32.SetWindowPos`.

- [ ] **Step 2.3: Implement mode switching (`to_robot_mode` & `to_genie_mode`) in `JiniBridge`**
  - Dynamically resize the WinForms Form and notify WebView2 without reload.
  - Remember last screen position per mode.

- [ ] **Step 2.4: Implement settings serialization and diagnostic runner in `JiniBridge`**
  - `get_settings()` collects system mic names via `speech_recognition` (or `pyaudio` if available) and existing `CONFIG`.
  - `save_settings(json_data)` validates keys, updates `CONFIG`, writes to `config.json`, and triggers dynamic UI updates.
  - `run_diagnostics()` tests API key validity and returns structured health dictionary.

- [ ] **Step 2.5: Run tests to verify Task 2 passes**
  - Run `pytest download/Jini-Assistant/tests/test_ui_improvements.py -k test_bridge`.

---

### Task 3: Top-Bar Settings & Robot Buttons in `overlay.html`

**Files:**
- Modify: `download/Jini-Assistant/overlay.html`
- Test: `download/Jini-Assistant/tests/test_ui_improvements.py`

**Interfaces:**
- Consumes: `overlay.html` DOM and styles.
- Produces:
  - Button `#btn-robot` in `#top-bar` with robot icon (🤖) and hover tooltips.
  - Button `#btn-settings` in `#top-bar` with gear icon (⚙️) and hover tooltips.
  - Fix `.pywebview-drag-region` on `#top-bar` and `.drag-handle`.
  - Event listeners calling `jini.toRobotMode()`, `jini.openSettings()`, and `jini.startDrag()`.

- [ ] **Step 3.1: Write failing test verifying presence of new action buttons**
  - Assert `#btn-robot` and `#btn-settings` exist in `overlay.html`.
  - Assert `.pywebview-drag-region` class is present on the drag handle.

- [ ] **Step 3.2: Update `#top-bar` HTML and CSS in `overlay.html`**
  - Add `#btn-robot` and `#btn-settings` next to `#btn-mic`.
  - Add subtle neon hover effects matching the Obsidian glass style.
  - Add `pywebview-drag-region` and `mousedown` handler for native dragging.

- [ ] **Step 3.3: Wire JavaScript controllers in `overlay.html`**
  - Implement `jini.openSettings()`, `jini.closeSettings()`, `jini.toRobotMode()`, `jini.toGenieMode()`.
  - Connect drag events (`mousedown`) on `.drag-handle` and `#top-bar` to `window.pywebview.api.start_drag()`.

- [ ] **Step 3.4: Run tests to verify Task 3 passes**
  - Run `pytest download/Jini-Assistant/tests/test_ui_improvements.py -k test_top_bar`.

---

### Task 4: Interactive Floating Robot Mascot Doll Component

**Files:**
- Modify: `download/Jini-Assistant/overlay.html`
- Test: `download/Jini-Assistant/tests/test_ui_improvements.py`

**Interfaces:**
- Consumes: Reference robot doll (Image 2), assistant state (`idle`, `listening`, `thinking`, `talking`).
- Produces:
  - `#robot-container`: Standalone container displayed when `body.mode-robot` is active.
  - High-fidelity vector SVG Cyber Robot Mascot:
    - Rounded chibi helmet with white/purple armor plates.
    - Cyber headset ear-pads with glowing cyan ring pulsers.
    - Dark glossy visor with expressive glowing cyan LED eyes.
    - Eye blinking animation (`@keyframes robotBlink`) every 3.5s.
    - Levitation float animation (`@keyframes robotHover`).
    - State-reactive animations (eyes dilate when listening, spin when thinking, smile when talking).
  - Dragging support: Mouse drag on `#robot-container` calls `start_drag()`.
  - Right-click dismissal: `contextmenu` event hides the robot mascot and calls `jini.hideMascot()`.
  - Left-click wake: Clicking the robot triggers mic / wake interaction.
  - Holographic mini speech bubble for subtitle display in robot mode.

- [ ] **Step 4.1: Write failing test for robot mascot DOM elements and animations**
  - Assert `#robot-container` exists in `overlay.html`.
  - Assert robot SVG, eye elements, and CSS animations (`robotBlink`, `robotHover`) are present.
  - Assert `body.mode-robot` styling rules exist.

- [ ] **Step 4.2: Build the Cyber Robot Mascot SVG and CSS in `overlay.html`**
  - Craft precision SVG matching user's Image 2 reference.
  - Implement smooth keyframe animations: eye blinking, visor glow, floating wave.
  - Add state-reactive CSS classes: `.state-listening`, `.state-thinking`, `.state-talking`.

- [ ] **Step 4.3: Implement event handling for Robot Mascot**
  - Add `mousedown` -> `jini.startDrag()` for effortless desktop dragging.
  - Add `contextmenu` (right mouse click) -> `jini.onRobotRightClick()` (hides mascot as requested).
  - Add `click` (left click) -> wakes Jinni / toggles listening.
  - Add `#robot-speech-capsule` for compact subtitle feedback.

- [ ] **Step 4.4: Run tests to verify Task 4 passes**
  - Run `pytest download/Jini-Assistant/tests/test_ui_improvements.py -k test_robot_mascot`.

---

### Task 5: Comprehensive Glassmorphic Settings Panel

**Files:**
- Modify: `download/Jini-Assistant/overlay.html`
- Test: `download/Jini-Assistant/tests/test_ui_improvements.py`

**Interfaces:**
- Consumes: Configuration data from `window.pywebview.api.get_settings()`.
- Produces:
  - `#settings-modal`: Obsidian glass overlay with smooth spring slide-in.
  - 5 Navigation Tabs:
    1. 🧠 AI & Brain (Models, Temperature, System Persona prompt).
    2. 🎙️ Voice & Audio (TTS Voice dropdown, Rate slider, Volume slider, Pitch, STT choice, Mic selection, Wake Word).
    3. 🤖 Mascot & Visuals (Active avatar choice, Robot eye blinking toggle, Robot hover toggle, Accent glow color picker, Opacity slider, Always on top).
    4. ⚡ System & Memory (Windows Startup toggle, Global Hotkey, Sound effects, SQLite Memory facts viewer, Clear Memory).
    5. 🔑 API Keys & Diagnostics (Masked Gemini/Groq keys, Live connection & mic test runner).
  - Save button (`#btn-save-settings`), Cancel/Close button (`#btn-close-settings`), Reset defaults button.

- [ ] **Step 5.1: Write failing test for settings modal elements**
  - Verify `#settings-modal` exists with 5 tabs and corresponding form controls.
  - Verify save and close handlers are defined in `jini`.

- [ ] **Step 5.2: Create Settings Modal HTML & Glassmorphism CSS in `overlay.html`**
  - Build responsive dark obsidian HUD with smooth scroll, toggle switches, custom sliders, and styled selects.
  - Ensure styling harmonizes with Jinni's existing liquid glass aesthetic.

- [ ] **Step 5.3: Implement Settings JS Controller in `overlay.html`**
  - `jini.loadSettingsIntoUI(config)` populates all inputs.
  - Tab switching logic with smooth transition.
  - Live preview for accent glow and speech rate.
  - Save button gathers form data, sends to `window.pywebview.api.save_settings()`, displays a success toast.
  - Diagnostic test runner calls `window.pywebview.api.run_diagnostics()` and shows pass/fail badge.

- [ ] **Step 5.4: Run tests to verify Task 5 passes**
  - Run `pytest download/Jini-Assistant/tests/test_ui_improvements.py -k test_settings_modal`.

---

### Task 6: Full Integration, Dragging Verification & Test Suite

**Files:**
- Modify/Review: `download/Jini-Assistant/overlay.html`
- Modify/Review: `download/Jini-Assistant/jini/ui/bridge.py`
- Modify/Review: `download/Jini-Assistant/jini/ui/window.py`
- Test: All 182+ tests in `download/Jini-Assistant/tests/`

- [ ] **Step 6.1: Run complete test suite**
  - Execute all tests with PYTHONPATH set:
    ```powershell
    $env:PYTHONPATH="download\Jini-Assistant"; & "download\Jini-Assistant\.venv\Scripts\pytest.exe" download\Jini-Assistant\tests
    ```
  - Verify 100% pass rate with zero regressions.

- [ ] **Step 6.2: Verify window dragging across all modes**
  - Verify dragging works in Genie mode (`mode-expanded`).
  - Verify dragging works in Robot Mascot mode (`mode-robot`).
  - Verify dragging works in Siri Orb mode (`mode-compact`).

- [ ] **Step 6.3: Code quality and formatting check**
  - Verify no console syntax errors in `overlay.html`.
  - Verify clean Python code adhering to project conventions.
