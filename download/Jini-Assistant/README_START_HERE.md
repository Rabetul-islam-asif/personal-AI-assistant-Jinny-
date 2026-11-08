# Project Jini — START HERE (local loading fix)

Jini still looked like he was "not loading" even when everything was fine,
because a successful start used to be **completely invisible**: the old
launcher ran `pythonw` (all errors silently swallowed), `pip install -r
requirements.txt` was all-or-nothing, and the genie window boots in "ghost
mode" (100% transparent) until you summon him. This build fixes all of that.

## Quick start (Windows)

1. Install **Python 3.10 – 3.13** from https://www.python.org/downloads/
   (tick **"Add python.exe to PATH"** during setup).
2. Double-click **`start_jini.bat`**.
   - First run: it creates a private `.venv`, installs every dependency
     **one at a time** (a single failure never blocks the rest), then
     **Jini summons himself for a demo** so you can see he works.
   - The console window shows what he is doing — keep it open, minimize it,
     or later switch to `start_jini_silent.bat`.
3. Give him a brain (one time, PowerShell):

   ```
   setx GEMINI_API_KEY "your key"
   ```

   Get a key at https://aistudio.google.com/apikey (free tier is fine).
   Close and reopen Jini afterwards.

## Everyday use

| Action | How |
|---|---|
| Summon | say **"Hey Jini"** · press **Ctrl+Alt+J** · tray icon → *Summon Jini* · or (no mic) type in the console |
| Command | speak Bengali / Banglish / English — "chrome open koro", "volume up", "ekta gaan bajao" |
| Dismiss | say **"bye"** / **"ekhon jao"** |
| Auto-start with Windows | `python tools/install_startup.py` (needs `pip install pywin32` first) |

At boot Jini appears for ~7 seconds with the hint
"জিনি প্রস্তুত! বলুন 'Hey Jini' বা চাপুন Ctrl+Alt+J", then ghosts himself and
waits for the wake word. That is normal — the window is transparent by design.

## Troubleshooting — symptom → cause → fix

| Symptom | Cause | Fix |
|---|---|---|
| Double-click → nothing at all | old launcher used `pythonw`; any error died invisibly | use the new `start_jini.bat`; console stays open and shows the reason |
| `[FAIL] pyaudio` | no PyAudio wheel for your Python build | fine — Jini switches to **typed chat mode** automatically; or install Python 3.10–3.13 |
| Window flashes / `[FAIL] WebView2` | pywebview needs the WebView2 runtime | `winget install Microsoft.EdgeWebView2Runtime` |
| Window opens but is invisible | ghost mode by design; Jini waits for the wake word | watch the 7-second boot hint, then say "Hey Jini" or press Ctrl+Alt+J |
| Genie appears, won't answer | `GEMINI_API_KEY` not set (see the WARNING at boot) | `setx GEMINI_API_KEY "your key"`, reopen Jini |
| He listens but never wakes | mic blocked by Windows privacy | Settings → Privacy → Microphone → allow desktop apps; verify with `python doctor.py --mic` |
| He hears nothing after wake | cloud speech needs internet; offline he still works | check connection, or `python doctor.py --fix` |
| Window stuck top-left | old geometry code queried screens before the GUI existed | fixed in this build (bottom-right again) |
| Bengali looks like ??? in the console | old Windows codepage | the new launcher sets UTF-8 (`chcp 65001`) automatically |
| `shutdown` etc. now asks "really?" | intentional — destructive commands need a spoken **yes** | say "ha" / "yes" to confirm, anything else cancels |

Run **`python doctor.py`** any time for a full health report
(`--fix` installs, `--mic` also probes the microphone).

## What was actually fixed in this build

1. `start_jini.bat` — auto-venv, tolerant per-package install, visible
   console, `pause` on crash, first-run `--demo`.
2. `doctor.py` (new) — answers "why is it not loading" with exact fixes:
   Python version, every package, asset clips, WebView2 runtime, API key,
   microphone.
3. `jini_assistant.py`
   - boot proof-of-life: summon animation + hint bubble, then ghost;
   - typed-chat fallback when there is no mic (or `--text`);
   - screen geometry now works before the GUI exists (bottom-right again);
   - `webview.start()` failures print the WebView2 fix instead of dying;
   - **safety fix**: the SDK's automatic function calling was disabled —
     it silently executed tools itself and bypassed the spoken
     confirmation gate for shutdown/restart/sleep/lock/shell;
   - pywhatkit/AppOpener are optional now (browser / `start` / `taskkill`
     fallbacks), so the overlay and voice never depend on them;
   - `--demo` flag for instant self-test.

## Architecture & Modularization (v2.2)

Project Jini is organized into clean, decoupled subpackages under `jini/`:
- `jini.core`: Configuration (`CONFIG`, `config.json` deep merge), logging (`logs/jini.log`), and `Perf` timing.
- `jini.audio`: `TTSEngine`, persistent `VoiceOut` mixer, `CloudWake`, and `LocalWake`.
- `jini.brain`: Thread-safe `genai_client`, `Brain` reasoning loop, spoken confirmation safety gate.
- `jini.ui`: Win32 multi-monitor geometry (`MonitorFromPoint`), `JiniBridge`, and transparent `Overlay`.
- `jini_assistant.py`: Backward-compatible public facade re-exporting all interfaces.
- `tools/sanitizers.py`: Strict command & application name sanitization against injection attacks.

Run the test suite:
```powershell
python -m pytest tests/ -v
```

## Files

```
start_jini.bat          double-click this one
start_jini_silent.bat   no-console launcher (after first success)
doctor.py               health report + tolerant installer
jini_assistant.py       the brain
overlay.html            the six-layer animation overlay
requirements.txt        pinned deps (installed by doctor.py --fix)
assets/                 the six webm clips + pose.png
tts_cache/              pre-generated Bengali speech lines
tools/build_assets.py   rebuild the clips from the original video
tools/install_startup.py  boot-with-Windows shortcut
```

> Security note: the `system_power_and_shell` tool can run PowerShell
> commands when *you* ask Jini to. Destructive ones always require a
> spoken/typed "yes". Do not install this project for people you do not trust.
