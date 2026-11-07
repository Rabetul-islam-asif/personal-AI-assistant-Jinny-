# Jini Dual-Mode (Siri Orb + 3D Genie Expressions) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a dual-mode visual interface for Jini: a compact, animated Siri-like glowing orb in standby/minimized mode, expanding on click/voice into the full 3D Genie with realistic video expressions (summon, idle, listening, thinking, talking, dismiss) and on-screen window controls.

**Architecture:** 
- `overlay.html` houses both the animated SVG/CSS Siri acoustic orb and the 6-layer alpha WebM video stage.
- A Python-JS bridge (`JiniBridge`) handles bidirectional resizing between compact (80x80) and expanded (470x620) modes via `pywebview`.
- State transitions chain naturally: Orb click -> `expand()` -> `summon.webm` -> `idle.webm`; Minimize button `_` -> `dismiss.webm` -> `minimize()`.

**Tech Stack:** Python 3.10-3.13, pywebview, HTML5/CSS3 (GPU-accelerated animations, WebM VP8/VP9 alpha), EdgeChromium / WebView2.

## Global Constraints
- Transparent frameless window must preserve Windows click-through where transparent.
- No regression to the PyAudio singleton initialization fix.
- Full backward compatibility with Bengali voice interaction, keyboard hotkey (`Ctrl+Alt+J`), and system tray.

---

### Task 1: Design & Implement the Animated Siri Orb & UI Controls in `overlay.html`

- [ ] **Step 1.1**: Add CSS and HTML for `#siri-orb` in `download/Jini-Assistant/overlay.html`:
  - Multi-stop rotating radial gradient orb with organic pulsing breathing animation.
  - Hover glow and click ripple effects.
- [ ] **Step 1.2**: Add the Top Control Bar to the Genie stage:
  - Minimize button `_` (`#btn-min`) to collapse to orb.
  - Quick action indicators (Status badge, Drag handle).
- [ ] **Step 1.3**: Implement dual-mode CSS classes (`body.mode-compact` vs `body.mode-expanded`):
  - In `mode-compact`: Stage is hidden, `#siri-orb` is centered and fully visible.
  - In `mode-expanded`: `#siri-orb` is hidden, full Genie stage and subtitle bubble are visible.
- [ ] **Step 1.4**: Update the JavaScript state machine in `overlay.html`:
  - `jini.toCompact()`: Switches to `mode-compact` and informs Python bridge.
  - `jini.toExpanded()`: Switches to `mode-expanded`, plays `summon`, informs Python bridge.
  - `jini.onOrbClick()`: Handler for user clicking the Siri orb.
  - `jini.onMinClick()`: Handler for user clicking the minimize button.

---

### Task 2: Implement Bidirectional Python <-> JS Bridge in `jini_assistant.py`

- [ ] **Step 2.1**: Define `class JiniBridge` in `download/Jini-Assistant/jini_assistant.py`:
  - Method `expand()`: Resizes window to `(470, 620)` and moves window to bottom-right desktop margin.
  - Method `minimize()`: Resizes window to `(80, 80)` and moves to bottom-right desktop margin.
  - Method `on_orb_clicked()`: Wakes Jini and expands window.
  - Method `on_minimize_clicked()`: Plays dismiss and minimizes window.
- [ ] **Step 2.2**: Pass `js_api=bridge` to `webview.create_window(...)` in `make_window()`.
- [ ] **Step 2.3**: Update `Overlay` class in `jini_assistant.py` with `set_mode(mode)` and safe evaluation helpers.
- [ ] **Step 2.4**: Wire `Ctrl+Alt+J` hotkey and Tray click to auto-expand to full Genie if in compact mode.

---

### Task 3: Automated Testing & Verification

- [ ] **Step 3.1**: Create `download/Jini-Assistant/tests/test_dual_mode_overlay.py`:
  - Verify HTML/JS contains required elements (`#siri-orb`, `#btn-min`, `setState`, `toCompact`, `toExpanded`).
  - Verify Python `JiniBridge` method signatures and geometry calculations.
- [ ] **Step 3.2**: Run pytest to verify all existing and new tests pass:
  ```powershell
  cd "download\Jini-Assistant"
  .\.venv\Scripts\python.exe -m pytest tests/test_dual_mode_overlay.py tests/test_all_subsystems.py
  ```
- [ ] **Step 3.3**: Verify interactive launch on Windows.
