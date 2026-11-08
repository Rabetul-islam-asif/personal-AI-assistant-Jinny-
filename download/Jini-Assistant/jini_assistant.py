#!/usr/bin/env python3
"""
Project Jini — the brain, V2 (implements the Optimized Build Plan).

Modularized architecture with backward-compatible facade:
  * jini.core: Configuration, environment fallback, logging, millisecond instrumentation
  * jini.audio: TTS engine, persistent mixer audio playback, local & cloud wake-words
  * jini.brain: Gemini LLM client, automatic function calling gate, reasoning brain
  * jini.ui: Win32 native window styles, transparent HUD, JS bridge, hotkeys, tray
  * tools/*: Academic, communication, system control, internet, and self-healing tools
"""

import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time

# ----------------------------------------------------------------- Single instance mutex
_SINGLE_INSTANCE_MUTEX = None
if sys.platform == "win32" and "pytest" not in sys.modules and "PYTEST_CURRENT_TEST" not in os.environ and not any("pytest" in arg for arg in sys.argv):
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("project.jini.ai.assistant.v2")
        kernel32 = ctypes.windll.kernel32
        _SINGLE_INSTANCE_MUTEX = kernel32.CreateMutexW(None, False, "ProjectJini_SingleInstance_Mutex")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Jini")
            if hwnd:
                user32.ShowWindow(hwnd, 9)
                user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                user32.SetForegroundWindow(hwnd)
            sys.exit(0)
    except Exception:
        pass

# ----------------------------------------------------------------- Core & Config Exports
from jini.core.config import (
    ASSETS,
    BASE_DIR,
    CONFIG,
    EXIT_PHRASES,
    L,
    PREWARM,
    TTS_CACHE,
    YES_WORDS,
    _CONFIG_PATH,
    _load_env_fallback,
)
from jini.core.logging_setup import (
    Perf,
    _LOG_DIR,
    _file_logger,
    log,
)

# ----------------------------------------------------------------- Audio Exports
from jini.audio.tts import (
    TTSEngine,
    VoiceOut,
    speak_line,
)
from jini.audio.wake import (
    CloudWake,
    LocalWake,
    build_wake,
)

# ----------------------------------------------------------------- Brain & Client Exports
from jini.brain.client import (
    _client,
    _client_cached_key,
    _client_lock,
    brain_available,
    disable_afc,
    genai_client,
)
from jini.brain.engine import (
    CONFIRMED_ACTIONS,
    SYSTEM_PROMPT,
    Brain,
)

# ----------------------------------------------------------------- UI & Window Exports
from jini.ui.bridge import (
    JiniBridge,
    Overlay,
)
from jini.ui.window import (
    _cursor_working_area,
    configure_native_window,
    make_window,
    screen_size,
    start_hotkey,
    start_tray,
    window_geometry,
)

# ----------------------------------------------------------------- Optional 3rd party libs
try:
    import webview
except Exception:
    webview = None

try:
    import pygame
except Exception:
    pygame = None

try:
    import edge_tts
except Exception:
    edge_tts = None

try:
    from google import genai
    from google.genai import types as gtypes
except Exception:
    genai = None
    gtypes = None

try:
    import speech_recognition as sr
except Exception:
    sr = None

try:
    import pyautogui
    pyautogui.FAILSAFE = True
except Exception:
    pyautogui = None

try:
    import psutil
except Exception:
    psutil = None


# ================================================================== Built-in Tools
def tool_play_youtube_video(query: str) -> dict:
    """Play a video or song on YouTube. Use for music, songs, videos, trailers."""
    try:
        from tools.offline_intent_engine import _play_youtube_async
        _play_youtube_async(query)
    except Exception:
        import urllib.parse
        import webbrowser
        webbrowser.open("https://www.youtube.com/results?search_query="
                        + urllib.parse.quote_plus(query))
    return {"done": True, "played": query}


def tool_control_applications(app_name: str, action: str = "open") -> dict:
    """Open or close an installed application, e.g. notepad, chrome, calculator, vscode."""
    try:
        from tools.sanitizers import sanitize_app_name
        name = sanitize_app_name(app_name)
    except Exception:
        name = app_name.strip().lower() if re.fullmatch(r"[a-z0-9_.-]+", app_name.strip().lower()) else None
    if not name:
        return {"done": False, "why": "invalid or unsafe app name"}
    if os.name == "nt" and action != "close" and \
            name in ("notepad", "paint", "calculator", "explorer"):
        subprocess.run(["cmd", "/c", "start", "", name], shell=False)
        return {"done": True, "app": name, "action": action}
    try:
        import AppOpener                       # best app matching when present
        if action == "close":
            AppOpener.close(name, match_depth=2, throw_error=False, output=False)
        else:
            AppOpener.open(name, match_depth=2, throw_error=False, output=False)
    except ImportError:                        # fallback: shell start / taskkill
        if os.name != "nt":
            return {"done": False, "why": "app control needs Windows"}
        if action == "close":
            subprocess.run(["taskkill", "/IM", f"{name}.exe", "/F"], shell=False)
        else:
            subprocess.run(["cmd", "/c", "start", "", name], shell=False)
    return {"done": True, "app": name, "action": action}


def tool_keyboard_mouse_media(key_action: str, key: str = "") -> dict:
    """Media and keys: volume up/down/mute, play/pause, next/previous track, or type text."""
    if pyautogui is None:
        return {"done": False, "why": "pyautogui missing"}
    act = key_action.strip().lower()
    presses = {
        "volumeup": "volumeup", "volume up": "volumeup",
        "volumedown": "volumedown", "volume down": "volumedown",
        "mute": "volumemute", "play": "playpause", "pause": "playpause",
        "play/pause": "playpause", "next": "nexttrack",
        "previous": "prevtrack", "prev": "prevtrack"
    }
    if act in presses:
        n = 10 if "volume" in act else 1
        for _ in range(n):
            pyautogui.press(presses[act])
    elif act == "type" and key:
        pyautogui.typewrite(key, interval=0.03)
    elif act == "press" and key:
        pyautogui.press(key)
    else:
        return {"done": False, "why": "unknown action"}
    return {"done": True, "action": act, "key": key}


def tool_system_power_and_shell(action: str, command: str = "") -> dict:
    """System control. action: shutdown | restart | sleep | lock | status | shell.
    'shell' runs a PowerShell command from `command`. Destructive actions are
    confirmed by the harness with a spoken yes before this runs."""
    action = action.strip().lower()
    if action == "shutdown":
        os.system("shutdown /s /t 20")
        return {"done": True, "action": "shutdown", "note": "20 s delay"}
    if action == "restart":
        os.system("shutdown /r /t 20")
        return {"done": True, "action": "restart", "note": "20 s delay"}
    if action == "sleep":
        os.system("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
        return {"done": True, "action": "sleep"}
    if action == "lock":
        os.system("rundll32.exe user32.dll,LockWorkStation")
        return {"done": True, "action": "lock"}
    if action == "status":
        if psutil is None:
            return {"done": False, "why": "psutil missing"}
        b = psutil.sensors_battery()
        return {
            "cpu": psutil.cpu_percent(interval=0.4),
            "memory": psutil.virtual_memory().percent,
            "battery": f"{b.percent}%" + (" (charging)" if b.power_plugged else " (on battery)") if b else None
        }
    if action in ("abort_shutdown", "cancel_shutdown"):
        os.system("shutdown /a")
        return {"done": True, "action": "abort_shutdown", "note": "shutdown cancelled"}
    if action == "shell" and command:
        try:
            from tools.sanitizers import validate_shell_command
            is_safe, reason = validate_shell_command(command)
            if not is_safe:
                return {"done": False, "why": reason}
        except Exception:
            pass
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True, text=True, timeout=25
        )
        return {"done": out.returncode == 0, "output": (out.stdout or out.stderr)[-800:]}
    return {"done": False, "why": "unknown action"}


def tool_look_at_screen(question: str) -> dict:
    """Capture the screen and answer a question about what is visible (screen vision)."""
    if pyautogui is None or genai is None:
        return {"done": False, "why": "screen vision not available"}
    buf = io.BytesIO()
    try:
        im = pyautogui.screenshot()
        im.save(buf, format="PNG")
    except Exception as e:
        return {"done": False, "why": f"screen capture unavailable: {e}"}
    try:
        r = genai_client().models.generate_content(
            model=CONFIG["model"],
            contents=[
                gtypes.Part.from_bytes(data=buf.getvalue(), mime_type="image/png"),
                f"Look at this screenshot and answer in Bengali, briefly: {question}"
            ]
        )
        return {"done": True, "answer": r.text or ""}
    except Exception as e:
        return {"done": False, "why": str(e)}


# ----------------------------------------------------------------- External Tools Import
try:
    from tools.classroom_tool import (
        tool_check_classroom_deadlines,
        tool_get_classroom_announcements,
    )
except Exception:
    tool_check_classroom_deadlines = None
    tool_get_classroom_announcements = None

try:
    from tools.email_tool import (
        tool_read_unread_emails,
        tool_search_emails,
        tool_send_email,
    )
except Exception:
    tool_read_unread_emails = None
    tool_search_emails = None
    tool_send_email = None

try:
    from tools.linkedin_tool import (
        tool_draft_linkedin_post,
        tool_publish_linkedin_post,
        tool_get_linkedin_status,
    )
except Exception:
    tool_draft_linkedin_post = None
    tool_publish_linkedin_post = None
    tool_get_linkedin_status = None

try:
    from tools.messenger_tool import (
        tool_get_class_messenger_updates,
        tool_summarize_messenger_announcements,
    )
except Exception:
    tool_get_class_messenger_updates = None
    tool_summarize_messenger_announcements = None

try:
    from tools.briefing_tool import tool_get_all_today_updates
except Exception:
    tool_get_all_today_updates = None

try:
    from tools.routine_tool import (
        tool_get_today_class_schedule,
        tool_check_class_changes,
    )
except Exception:
    tool_get_today_class_schedule = None
    tool_check_class_changes = None

try:
    from tools.telegram_bridge import (
        tool_send_telegram_message,
        tool_get_telegram_status,
    )
except Exception:
    tool_send_telegram_message = None
    tool_get_telegram_status = None

try:
    from tools.lab_report_tool import tool_generate_lab_report
except Exception:
    tool_generate_lab_report = None

try:
    from tools.proactive_scheduler import (
        tool_set_voice_reminder,
        tool_get_active_reminders,
        tool_check_upcoming_departure_alerts,
    )
except Exception:
    tool_set_voice_reminder = None
    tool_get_active_reminders = None
    tool_check_upcoming_departure_alerts = None

try:
    from tools.internet_tool import (
        tool_get_weather,
        tool_get_live_news,
        tool_search_web,
        tool_lookup_wikipedia,
    )
except Exception:
    tool_get_weather = None
    tool_get_live_news = None
    tool_search_web = None
    tool_lookup_wikipedia = None

try:
    from tools.turn_controller import (
        TurnController,
        TurnState,
        BargeInListener,
        split_sentences,
        is_backchannel,
        is_incomplete_thought,
    )
except Exception:
    TurnController = None
    TurnState = None
    BargeInListener = None
    split_sentences = None
    is_backchannel = lambda x: False
    is_incomplete_thought = lambda x: False

try:
    from tools.offline_intent_engine import (
        parse_offline_intent,
        execute_offline_intent,
        classify_model_error,
    )
except Exception:
    parse_offline_intent = None
    execute_offline_intent = None
    classify_model_error = None

try:
    from tools.model_manager import (
        ModelManager,
        TaskType,
        classify_task,
        tool_get_model_status,
        tool_run_system_self_diagnostic,
        tool_heal_model_registry,
    )
    model_manager = ModelManager()
except Exception:
    ModelManager = None
    TaskType = None
    classify_task = None
    tool_get_model_status = None
    tool_run_system_self_diagnostic = None
    tool_heal_model_registry = None
    model_manager = None


TOOL_FUNCTIONS = [
    tool_play_youtube_video,
    tool_control_applications,
    tool_keyboard_mouse_media,
    tool_system_power_and_shell,
    tool_look_at_screen,
]
if tool_check_classroom_deadlines:
    TOOL_FUNCTIONS.extend([tool_check_classroom_deadlines, tool_get_classroom_announcements])
if tool_read_unread_emails:
    TOOL_FUNCTIONS.extend([tool_read_unread_emails, tool_search_emails, tool_send_email])
if tool_draft_linkedin_post:
    TOOL_FUNCTIONS.extend([tool_draft_linkedin_post, tool_publish_linkedin_post, tool_get_linkedin_status])
if tool_get_class_messenger_updates:
    TOOL_FUNCTIONS.extend([tool_get_class_messenger_updates, tool_summarize_messenger_announcements])
if tool_get_all_today_updates:
    TOOL_FUNCTIONS.append(tool_get_all_today_updates)
if tool_get_today_class_schedule:
    TOOL_FUNCTIONS.extend([tool_get_today_class_schedule, tool_check_class_changes])
if tool_send_telegram_message:
    TOOL_FUNCTIONS.extend([tool_send_telegram_message, tool_get_telegram_status])
if tool_generate_lab_report:
    TOOL_FUNCTIONS.append(tool_generate_lab_report)
if tool_set_voice_reminder:
    TOOL_FUNCTIONS.extend([tool_set_voice_reminder, tool_get_active_reminders, tool_check_upcoming_departure_alerts])
if tool_get_weather:
    TOOL_FUNCTIONS.extend([tool_get_weather, tool_get_live_news, tool_search_web, tool_lookup_wikipedia])
if tool_get_model_status:
    TOOL_FUNCTIONS.append(tool_get_model_status)
if tool_run_system_self_diagnostic:
    TOOL_FUNCTIONS.extend([tool_run_system_self_diagnostic, tool_heal_model_registry])

TOOLS = {fn.__name__: fn for fn in TOOL_FUNCTIONS}
for fn in TOOL_FUNCTIONS:
    if fn.__name__.startswith("tool_"):
        TOOLS[fn.__name__[5:]] = fn


# ================================================================== Recognition
def transcribe(rec, audio):
    """Google bn-BD (fast, free, 0 token quota) -> Gemini audio -> Google en-IN."""
    for lang in ("bn-BD", "en-IN"):
        try:
            return rec.recognize_google(audio, language=lang), f"google-{lang}"
        except sr.UnknownValueError:
            continue
        except Exception as e:
            log(f"google stt ({lang}) failed: {e.__class__.__name__}")

    if brain_available():
        try:
            wav = audio.get_wav_data()
            r = genai_client().models.generate_content(
                model=CONFIG["model"],
                contents=[
                    gtypes.Part.from_bytes(data=wav, mime_type="audio/wav"),
                    "Transcribe exactly what is said in this short voice command, "
                    "in its original script (Bengali, English, or mixed). "
                    "Output ONLY the transcription, nothing else."
                ]
            )
            text = (r.text or "").strip().strip('"')
            if text:
                return text, "gemini"
        except Exception as e:
            log(f"gemini stt failed: {e.__class__.__name__}")

    return None, None


def is_exit(text):
    t = text.lower().strip()
    return any(p in t for p in EXIT_PHRASES)


# ================================================================== Worker Loop
def jini_worker(stop_event, wake_event, overlay, engine, session_active):
    voice_out = VoiceOut()
    rec = sr.Recognizer() if sr is not None else None
    if rec:
        rec.dynamic_energy_threshold = True
        rec.pause_threshold = 0.8
        rec.non_speaking_duration = 0.4

    tc = TurnController() if TurnController else None
    mic_lock = threading.Lock()
    barge_in_mon = BargeInListener(tc, mic_lock=mic_lock) if (BargeInListener and tc) else None
    mic = None
    for _attempt in range(3):
        try:
            mic = sr.Microphone()
            with mic_lock:
                with mic as source:
                    try:
                        rec.adjust_for_ambient_noise(source, duration=0.6)
                    except Exception as ae:
                        rec.energy_threshold = 3000.0
                        log(f"ambient noise calibration notice: {ae} (default threshold {rec.energy_threshold})")
            if mic is not None:
                log("microphone active and calibrated")
                break
        except Exception:
            mic = None
            time.sleep(0.3)
    if mic is None:
        log("microphone unavailable at boot — hotkey/tray/gui mic still work")
    if barge_in_mon and mic is not None:
        barge_in_mon.start()

    console_mode = "--text" in sys.argv or (
        mic is None and sys.stdin is not None and sys.stdin.isatty()
    )
    typed = queue.Queue()
    pending = []
    if console_mode:
        def console_reader():
            log("typed chat mode: type a command after each 'you> ' prompt")
            while not stop_event.is_set():
                try:
                    typed.put(input("you> ").strip())
                except (EOFError, RuntimeError, OSError):
                    time.sleep(5)
        threading.Thread(target=console_reader, daemon=True).start()

    brain = Brain() if brain_available() else None
    if brain is None:
        log("brain disabled: set GEMINI_API_KEY (setx GEMINI_API_KEY \"key\")")

    pending_alerts = []

    def alert_poller():
        while not stop_event.is_set():
            time.sleep(60)
            try:
                from tools.proactive_scheduler import _scheduler
                alerts = _scheduler.check_departure_alerts()
                for a in (alerts or []):
                    msg = a.get("message") if isinstance(a, dict) else None
                    if msg and msg not in pending_alerts:
                        pending_alerts.append(msg)
                if pending_alerts and not session_active.is_set():
                    wake_event.set()
            except Exception as e:
                log(f"alert poller error: {e.__class__.__name__}: {e}")

    threading.Thread(target=alert_poller, daemon=True, name="AlertPoller").start()

    voice_hit = threading.Event()

    if mic is not None:
        wake = build_wake(rec, mic, mic_lock, session_active)

        def wake_listener():
            while not stop_event.is_set():
                if session_active.is_set():
                    time.sleep(0.3)
                    continue
                try:
                    wake.wait(stop_event=stop_event)
                    if not session_active.is_set() and not stop_event.is_set():
                        voice_hit.set()
                except Exception as e:
                    log(f"wake engine stopped: {e.__class__.__name__}: {e}")
                    time.sleep(2)
        threading.Thread(target=wake_listener, daemon=True).start()

    def speak(text, end_state="idle"):
        return speak_line(text, overlay, voice_out, engine, end_state, turn_controller=tc)

    def listen_once(timeout=None):
        if console_mode:
            if pending:
                return pending.pop(0)
            try:
                text = typed.get(timeout=timeout or CONFIG["command_max_s"])
            except queue.Empty:
                return None
            log(f"typed: {text!r}")
            return text or None

        if tc and tc.has_barge_in_audio() and rec is not None:
            audio = tc.get_barge_in_audio()
            if audio is not None:
                log("processing preemptively captured barge-in audio...")
                overlay.set_state("thinking", L["thinking_hint"])
                text, how = transcribe(rec, audio)
                log(f"interruption heard ({how}): {text!r}")
                if text:
                    return text

        if mic is None:
            return None
        timeout = timeout or CONFIG["command_max_s"]
        overlay.set_state("listening", "")
        try:
            with mic_lock:
                with mic as source:
                    audio = rec.listen(source, timeout=timeout, phrase_time_limit=timeout)
        except sr.WaitTimeoutError:
            overlay.set_state("idle")
            return None
        except Exception as e:
            log(f"listen error: {type(e).__name__}: {e}")
            overlay.set_state("idle")
            return None
        overlay.set_state("thinking", L["thinking_hint"])
        text, how = transcribe(rec, audio)
        log(f"heard ({how}): {text!r}")

        if text and is_incomplete_thought and is_incomplete_thought(text):
            log(f"incomplete thought detected ({text!r}) -> listening for continuation...")
            overlay.set_state("listening", text + " ...")
            try:
                with mic_lock:
                    with mic as source:
                        cont_audio = rec.listen(source, timeout=3.5, phrase_time_limit=timeout)
                overlay.set_state("thinking", L["thinking_hint"])
                cont_text, _ = transcribe(rec, cont_audio)
                if cont_text:
                    log(f"continuation heard: {cont_text!r}")
                    text = f"{text} {cont_text}".strip()
            except Exception:
                pass

        return text

    def wait_for_summon():
        while not stop_event.is_set():
            if console_mode:
                try:
                    line = typed.get(timeout=0.4)
                except queue.Empty:
                    pass
                else:
                    if line:
                        pending.append(line)
                        return "typed"
            if voice_hit.is_set():
                voice_hit.clear()
                return "voice"
            if wake_event.is_set():
                wake_event.clear()
                return "manual"
            time.sleep(0.04)
        return None

    while not stop_event.is_set():
        source = wait_for_summon()
        if source is None:
            break
        perf = Perf()
        session_active.set()
        overlay.set_state("summon")
        perf.lap("wake->summon")
        speak(L["greeting"])
        perf.lap("greeting")
        if pending_alerts:
            for am in list(pending_alerts):
                speak(am)
            pending_alerts.clear()
        misses = 0
        session_open = True
        while session_open and not stop_event.is_set():
            text = listen_once()
            if text is None:
                misses += 1
                if misses == 1:
                    continue
                elif misses == 2:
                    speak("আকা, আমি শুনছি, হুকুম করুন...")
                    continue
                elif misses >= 4:
                    overlay.set_state("idle", "")
                    session_open = False
                    session_active.clear()
                    perf.stop()
                    continue
                continue
            misses = 0
            if is_exit(text):
                speak(L["farewell"])
                overlay.set_state("dismiss")
                session_open = False
                session_active.clear()
                perf.stop()
                continue
            if brain is None:
                intent = parse_offline_intent(text) if parse_offline_intent else None
                if intent:
                    reply = execute_offline_intent(intent)
                else:
                    reply = "আকা, ক্লাউড এআই ব্রেন সংযোগ নেই, তবে লোকাল পিসি ও ক্লাস রুটিনের মতো অফলাইন কমান্ড আমি চালাতে পারছি!"
                speak(reply)
                continue
            perf.lap("stt")
            overlay.set_state("thinking", L["thinking_hint"])
            if tc:
                tc.start_thinking()
            try:
                reply = brain.ask(text, speak, listen_once)
            except Exception as e:
                log(f"brain error: {e.__class__.__name__}: {e}")
                intent = parse_offline_intent(text) if parse_offline_intent else None
                if intent:
                    reply = execute_offline_intent(intent)
                elif classify_model_error:
                    reply = classify_model_error(e)
                else:
                    reply = L["sorry"]
            perf.lap("brain")
            if tc and tc.is_interrupted():
                log("interruption occurred during thinking phase; aborting old response")
                overlay.set_state("listening", "")
                continue
            speak(reply or L["not_understood"])
            perf.lap("speak")
            perf.stop()


# ================================================================== Main / Lifecycle
def quick_self_check():
    """The lines that answer 'why is nothing loading'. Read them first."""
    log(f"python {sys.version.split()[0]} on {sys.platform}")
    if webview is None:
        log("BLOCKER: pywebview missing ->  pip install pywebview   "
            "(or run:  python doctor.py --fix)")
    missing = [
        f for f in ("summon", "idle", "listening", "magic", "talking", "dismiss")
        if not os.path.exists(os.path.join(ASSETS, f + ".webm"))
    ]
    if missing:
        log(f"BLOCKER: overlay clips missing in assets/: {missing}")
    if not os.path.exists(os.path.join(BASE_DIR, "overlay.html")):
        log("BLOCKER: overlay.html missing next to jini_assistant.py")
    if not os.environ.get("GEMINI_API_KEY"):
        log("WARNING: GEMINI_API_KEY not set — brain disabled.  "
            "PowerShell:  setx GEMINI_API_KEY \"your key\"  (then reopen Jini)")
    else:
        log("brain: GEMINI_API_KEY found")


def on_window_loaded(overlay, session_active, wake_event):
    """Show Jini immediately at boot in full 3D Genie mode and keep him visible."""
    log("overlay window loaded — Jini full 3D Genie active")
    if overlay and overlay.win:
        configure_native_window(overlay.win)
    if "--demo" in sys.argv:
        wake_event.set()
    if CONFIG["boot_hint"]:
        overlay.set_state(
            "summon",
            "জিনি প্রস্তুত! বলুন 'Hey Jini' বা চাপুন Ctrl+Alt+J"
        )


def main():
    log("boot")
    quick_self_check()
    try:
        import speech_recognition as sr_mod
        sr_mod.Microphone.get_pyaudio()
    except Exception:
        pass
    engine = TTSEngine(CONFIG["voice"], CONFIG["rate"])
    stop_event = threading.Event()
    wake_event = threading.Event()
    session_active = threading.Event()
    bridge = JiniBridge(wake_event, session_active)
    window = make_window(bridge)
    bridge.set_window(window)
    overlay = Overlay(window, bridge)
    start_hotkey(wake_event, bridge)
    tray = start_tray(wake_event, stop_event, window, bridge)

    def on_window_restored(*a):
        log("window restored from taskbar — Jini ready")
        if bridge:
            bridge.bring_to_front()
        if overlay:
            overlay.set_state("idle", "আকা, আমি উপস্থিত আছি!")

    if window is not None:
        try:
            window.events.loaded += \
                lambda *a: on_window_loaded(overlay, session_active, wake_event)
            window.events.restored += on_window_restored
        except Exception as e:
            log(f"window loaded-hook unavailable ({e})")
    elif "--demo" in sys.argv:
        wake_event.set()

    threading.Thread(
        target=jini_worker,
        args=(stop_event, wake_event, overlay, engine, session_active),
        daemon=True
    ).start()

    if window is not None:
        try:
            webview.start()
        except Exception as e:
            log(f"window failed to start: {e.__class__.__name__}: {e}")
            if os.name == "nt":
                log("FIX on Windows: install the WebView2 runtime ->")
                log("   winget install Microsoft.EdgeWebView2Runtime")
            else:
                log("FIX on this system: install pywebview's GUI bindings, e.g.")
                log("   sudo apt install python3-gi gir1.2-webkit2-4.1")
            log("   (or run:  python doctor.py)")
            try:
                input("Press Enter to close...")
            except Exception:
                pass
    else:
        stop_event.wait()
    log("shutting down")
    if tray:
        tray.stop()
    try:
        import keyboard
        keyboard.unhook_all()
    except Exception:
        pass
    if pygame is not None:
        try:
            pygame.mixer.quit()
        except Exception:
            pass


if __name__ == "__main__":
    main()
