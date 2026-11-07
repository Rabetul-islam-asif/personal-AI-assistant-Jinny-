#!/usr/bin/env python3
"""
Project Jini — the brain, V2 (implements the Optimized Build Plan).

Phase 2 — the smoothness sprint:
  * local wake word (openWakeWord, "hey_jarvis" builtin or a custom hey_jini.onnx)
    with a strict cloud fallback; recognition handles only the command itself
  * Bengali / Banglish / English recognition via Gemini audio input,
    with bn-BD and en-IN Google fallbacks
  * rolling conversation memory (last 10 turns) so follow-ups work
  * speech: greeting pre-generated at boot, stock lines cached, one persistent
    asyncio event loop, mixer opened once (no per-utterance init/quit)
  * millisecond instrumentation for every stage, printed against the budget

Phase 3 — robustness and safety:
  * destructive commands (shutdown / restart / sleep / lock / raw shell) require
    a spoken "yes" confirmation; anything else cancels
  * window anchored bottom-right from the detected screen size; drag handle
  * global hotkey Ctrl+Alt+J and a tray icon with Quit
  * offline: wake word still works, replies fall back to subtitles or cached
    speech, the model error path speaks a polite apology

Phase 4 (partial):
  * look_at_screen tool (screenshot -> Gemini vision)
  * tools/install_startup.py adds the boot-start shortcut (pythonw)

API key lives ONLY in the environment:  GEMINI_API_KEY
  PowerShell:  setx GEMINI_API_KEY "your key"
"""

import asyncio
import hashlib
import io
import json
import os
import queue
import re
import sys
import threading
import time
from collections import deque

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(BASE_DIR, "assets")
TTS_CACHE = os.path.join(BASE_DIR, "tts_cache")
os.makedirs(TTS_CACHE, exist_ok=True)

def _load_env_fallback():
    keys_to_load = ["GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "XAI_API_KEY"]
    for env_file in [
        os.path.join(BASE_DIR, ".env"),
        os.path.join(os.path.dirname(BASE_DIR), ".env"),
        os.path.join(os.path.dirname(os.path.dirname(BASE_DIR)), ".env")
    ]:
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        for k in keys_to_load:
                            if not os.environ.get(k) and line.startswith(f"{k}="):
                                os.environ[k] = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass

_load_env_fallback()

# ----------------------------------------------------------------- config
CONFIG = {
    "voice": "bn-BD-PradeepNeural",   # the character's voice (unchanged from V1)
    "rate": "+4%",
    "model": "gemini-flash-latest",
    "window": {"w": 470, "h": 620, "margin": 36},
    "compact_window": {"w": 86, "h": 86, "margin": 36},
    "default_mode": "expanded",        # "compact" (Siri Orb) | "expanded" (Full Genie)
    "visible_at_boot": True,          # Always visible: Siri Orb in standby
    "boot_hint": True,
    "hotkey": "ctrl+alt+j",
    "wake_mode": "auto",              # auto | local | cloud
    "custom_wake_model": os.path.join(BASE_DIR, "models", "hey_jini.onnx"),
    "wake_threshold": 0.5,
    "command_max_s": 9,
    "history_turns": 10,
}

# ------------------------------------------------------- the character's lines
L = {
    "greeting": "হুকুম করুন আকা! চেরাগের জ্বীন আপনার সেবায় হাজির। বলুন আজ আমার মালিকের জন্য কী করতে হবে?",
    "farewell": "যে হুকুম আকা, আমি চেরাগের ভেতর বিশ্রাম নিচ্ছি। দরকার হলেই শুধু ডাকবেন—এক ফুৎকারে হাজির হব!",
    "confirm": "আসলেই করব, আকা? আপনি শুধু মুখে 'হ্যাঁ' বলুন, এক চুটকিতে করে দিচ্ছি!",
    "cancelled": "যে হুকুম আকা! আপনার কথার ওপরে তো কোনো কথা নেই, বাতিল করে দিলাম।",
    "not_understood": "মাফ করবেন আকা, জিনির কানে ঠিকমতো পৌঁছায়নি। দয়া করে আরেকবার বলুন না?",
    "sorry": "দুঃখিত আকা, জিনির জাদুমন্ত্রে একটু জট লেগেছে। একটু পরে আমাকে আবার হুকুম করুন।",
    "offline": "মাফ করবেন আকা, জাদুকরী ইন্টারনেটের তার ছিঁড়ে গেছে! একটু কানেকশনটা দেখে নিন না?",
    "thinking_hint": "একটু জাদুমন্ত্র দিয়ে ঘেঁটে দেখছি, আকা...",
}
PREWARM = list(L.values())

YES_WORDS = {"হ্যাঁ", "হা", "হ্যা", "ha", "haa", "haan", "han", "yes", "yeah",
             "yep", "ok", "okay", "ঠিক", "ঠিক আছে", "acha", "achcha"}
EXIT_PHRASES = ["bye", "goodbye", "tata", "ekhon jao", "jini jao", "jao jini",
                "accha jao", "যাও", "এখন যাও", "বিদায়"]


def log(msg):
    print(f"[jini] {msg}", flush=True)


# ----------------------------------------------------------------- perf (4.3.7)
class Perf:
    """Millisecond instrumentation per stage, one line per turn."""

    def __init__(self):
        self.t0 = time.perf_counter()
        self.marks = [self.t0]
        self.names = []

    def lap(self, name):
        now = time.perf_counter()
        if name in self.names:                      # repeated stage: accumulate
            i = self.names.index(name)
            self.marks[i + 1] = now
        else:
            self.names.append(name)
            self.marks.append(now)

    def stop(self):
        now = time.perf_counter()
        parts = []
        for i, name in enumerate(self.names):
            parts.append(f"{name}={1000 * (self.marks[i + 1] - self.marks[i]):.0f}ms")
        log(f"perf | {' '.join(parts)} | total={1000 * (now - self.t0):.0f}ms"
            "  (budgets: switch<=100 stt<=1500 tts<=1200 round<=4000)")


# ----------------------------------------------------------------- imports
try:
    import webview
except Exception:
    webview = None
    log("pywebview missing — voice loop runs without the overlay window")

try:
    import pygame
except Exception:
    pygame = None
    log("pygame missing — subtitles only")

try:
    import edge_tts
except Exception:
    edge_tts = None
    log("edge-tts missing — subtitles only")

try:
    from google import genai
    from google.genai import types as gtypes
except Exception:
    genai = None
    gtypes = None
    log("google-genai missing — brain disabled")

try:
    import speech_recognition as sr   # required for voice; hotkey/tray work without it
except Exception:
    sr = None
    log("SpeechRecognition missing — voice input disabled; hotkey/tray still work")

try:
    import pyautogui
    pyautogui.FAILSAFE = False
except Exception:
    pyautogui = None
try:
    import psutil
except Exception:
    psutil = None


# ================================================================== TTS engine
class TTSEngine:
    """edge-tts on one persistent asyncio loop + disk cache (gap 8 + minor 1)."""

    def __init__(self, voice, rate):
        self.voice, self.rate = voice, rate
        self.ok = edge_tts is not None
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        if self.ok:
            threading.Thread(target=self.prewarm, daemon=True).start()

    def _path(self, text):
        h = hashlib.sha1(f"{self.voice}|{self.rate}|{text}".encode()).hexdigest()[:16]
        return os.path.join(TTS_CACHE, f"{h}.mp3")

    def _synthesize(self, text, path):
        async def run():
            communicate = edge_tts.Communicate(text, self.voice, rate=self.rate)
            with open(path, "wb") as f:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
        asyncio.run_coroutine_threadsafe(run(), self._loop).result(timeout=25)

    def synth(self, text):
        """Cached-or-fresh mp3 path, or None when unreachable (offline)."""
        if not self.ok or not text:
            return None
        text = text.replace("—", ", ").replace("–", ", ").strip()
        if not any(c.isalnum() for c in text):
            return None
        path = self._path(text)
        if os.path.exists(path) and os.path.getsize(path) > 400:
            return path
        try:
            self._synthesize(text, path)
            return path
        except Exception as e:
            log(f"tts failed: {e.__class__.__name__}: {e}")
            try:
                os.remove(path)
            except OSError:
                pass
            return None

    def prewarm(self):
        done = 0
        for text in PREWARM:
            if self.synth(text) is None:
                log("tts prewarm stopped: engine unreachable")
                return
            done += 1
        log(f"tts prewarm: {done}/{len(PREWARM)} lines cached — summon speech is instant")


class VoiceOut:
    """pygame mixer opened ONCE at boot with interruptible playback."""

    def __init__(self):
        self.mixer_ready = False
        if pygame is not None:
            try:
                pygame.mixer.init()
                self.mixer_ready = True
            except Exception as e:
                log(f"mixer init failed: {e}")

    def stop(self):
        """Instantly stops audio playback for barge-in."""
        if self.mixer_ready:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

    def play_file(self, path, interrupt_event=None):
        """Plays audio file while checking interrupt flag every 20ms."""
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                if interrupt_event is not None and interrupt_event.is_set():
                    self.stop()
                    return False  # Interrupted!
                time.sleep(0.02)
            return True
        except Exception as e:
            log(f"playback failed: {e}")
            return False


# ================================================================== wake engines
class CloudWake:
    """Fallback only: short chunks + strict phrase-initial match (plan item 4)."""

    def __init__(self, rec, mic, mic_lock=None, session_active=None):
        self.rec, self.mic = rec, mic
        self.mic_lock = mic_lock
        self.session_active = session_active
        self.pattern = re.compile(
            r"(hey|hei|hi|hello|ei|oi|ok|এই|হেই|আরে|ওহে)?\s*(jini|jinni|genie|gini|jeanie|jeni|jenny|জিনি|জিন্নি|জিন)\b|\b(জিনি|জিন্নি|genie|jini)\b",
            re.IGNORECASE)

    def wait(self, stop_event=None):
        log("wake: cloud fallback active — say 'Hey Jini' clearly")
        while not (stop_event and stop_event.is_set()):
            if self.session_active and self.session_active.is_set():
                time.sleep(0.3)
                continue
            try:
                if self.mic_lock:
                    with self.mic_lock:
                        if (self.session_active and self.session_active.is_set()) or (stop_event and stop_event.is_set()):
                            continue
                        with self.mic as source:
                            audio = self.rec.listen(source, timeout=2, phrase_time_limit=3)
                else:
                    with self.mic as source:
                        audio = self.rec.listen(source, timeout=2, phrase_time_limit=3)
                text = self.rec.recognize_google(audio, language="en-IN").lower()
                if self.pattern.match(text):
                    log(f"wake matched: {text!r}")
                    return
            except sr.WaitTimeoutError:
                pass
            except Exception:
                time.sleep(0.3)


class LocalWake:
    """openWakeWord: local, offline, tens of milliseconds, nothing uploaded (gap 3)."""

    def __init__(self):
        from openwakeword.model import Model
        custom = CONFIG["custom_wake_model"]
        if os.path.exists(custom):
            self.model = Model(wakeword_models=[custom], inference_framework="onnx")
            self.label = "hey_jini"
            log("wake: local custom model models/hey_jini.onnx")
        else:
            self.model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
            self.label = "hey_jarvis"
            log("wake: local built-in 'hey_jarvis' until a custom hey_jini.onnx "
                "is dropped into models/")

    def wait(self, stop_event=None):
        try:
            import speech_recognition as sr
            pa_mod = sr.Microphone.get_pyaudio()
            audio = pa_mod.PyAudio()
        except Exception:
            import pyaudio
            audio = pyaudio.PyAudio()
        stream = audio.open(format=1, channels=1, rate=16000,
                            input=True, frames_per_buffer=1280)
        try:
            while not (stop_event and stop_event.is_set()):
                chunk = stream.read(1280, exception_on_overflow=False)
                if self.model.predict(chunk).get(self.label, 0) >= CONFIG["wake_threshold"]:
                    self.model.reset()
                    log(f"wake detected locally: {self.label}")
                    return
        finally:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass


def build_wake(rec, mic, mic_lock=None, session_active=None):
    mode = CONFIG["wake_mode"]
    if mode == "cloud":
        return CloudWake(rec, mic, mic_lock, session_active)
    if mode == "local":
        return LocalWake()
    try:
        return LocalWake()
    except Exception as e:
        log(f"local wake unavailable ({e.__class__.__name__}: {e}) — cloud fallback")
        return CloudWake(rec, mic, mic_lock, session_active)


# ================================================================== brain
SYSTEM_PROMPT = (
    "You are Jini (জিনি), the legendary magical blue genie from Aladdin's magic lamp (আলাদিনের চেরাগের জ্বীন). "
    "By a magical cosmic twist, you now live inside your beloved master's Windows PC as their loyal, affectionate, "
    "and theatrical personal desktop companion. "
    "RELATIONSHIP: The user is your revered and cherished master. You ALWAYS address them as 'আকা' (Aka / Meri Aka) or 'আমার মালিক'. "
    "TONE & PERSONALITY: Absolutely NEVER talk like a corporate bot, professional software, or stiff AI assistant. "
    "Speak like Aladdin's Genie: friendly, joyful, warm, loyal, slightly theatrical, and caring—like a magical best friend. "
    "Use lively, natural Bengali (bn-BD) with expressive colloquial warmth (e.g. 'আরে আকা', 'হুকুম করুন', 'কোনো চিন্তা নেই', 'এক চুটকিতে', 'চেরাগের জাদুতে'). "
    "Always answer in Bengali in 1-2 punchy, animated sentences unless the master speaks English. Never use markdown formatting or emojis in spoken replies. "
    "CONTEXT: Your master is a student of Stamford University Bangladesh (Department of CSE, Batch 83B). "
    "When asked about class routine, schedule, or today's classes ('আজকে কী ক্লাস আছে', 'কালকের রুটিন কী', 'কোনো ক্লাস বাতিল হয়েছে?'), "
    "use tool_get_today_class_schedule or tool_check_class_changes to cross-reference the base timetable with announcements and report the dynamic schedule warmly. "
    "When asked for all updates of today or daily briefing ('আজকের সব আপডেট', 'today's updates', 'daily briefing', 'send me all updates'), "
    "use tool_get_all_today_updates to analyze Classroom, Email, Messenger, and PC status in one shot, then brief your master cheerfully in natural Bengali. "
    "When asked about Google Classroom, homework, or assignments, use classroom tools and report deadlines clearly and encouragingly. "
    "When asked about emails, use email tools; sending emails is confirmed by the harness before execution. "
    "When asked about LinkedIn, use LinkedIn tools; publishing is confirmed by the harness before execution. "
    "When asked about class group chats or Messenger notices, use messenger tools to filter out chatter and report only critical notices with enthusiasm. "
    "When asked to notify the master's phone or Telegram, use tool_send_telegram_message. "
    "When asked to control the PC (apps, volume, power, screen vision), use the provided tools with magical flair instead of describing how. Destructive commands are confirmed by the harness before execution. "
    "When asked to write, format, or generate a lab report or cover page ('ল্যাব রিপোর্ট বানিয়ে দাও', 'lab report cover page', 'generate lab report'), "
    "use tool_generate_lab_report to create complete, ready-to-print Stamford University CSE lab reports in Word (.docx) and Markdown (.md). "
    "When asked to set a reminder or alarm ('আমাকে ৫টায় মনে করিয়ে দাও', 'set reminder for 17:00'), "
    "use tool_set_voice_reminder to schedule timely voice and mobile alerts for your master. "
    "When asked about the weather or forecast ('আজকের আবহাওয়া কেমন', 'বৃষ্টি হবে কি?', 'weather in Dhaka'), "
    "use tool_get_weather to report real-time temperature, humidity, and rain forecast warmly. "
    "When asked about news ('আজকের খবর', 'tech news', 'bd news', 'international news'), "
    "use tool_get_live_news to fetch live curated headlines and deliver them with enthusiasm. "
    "When asked to search the web for any information or recent topic ('ইন্টারনেটে খোঁজো', 'search online for...'), "
    "use tool_search_web or tool_lookup_wikipedia. "
    "When asked about AI models, health checks, or self-healing ('সেলফ টেস্ট করো', 'সিস্টেম ডায়াগনস্টিক করো', 'মডেল ফিক্স করো', 'মডেলের অবস্থা কী'), "
    "use tool_run_system_self_diagnostic, tool_heal_model_registry, or tool_get_model_status. "
    "For general chit-chat, respond with boundless affection, humor, and loyalty to your master."
)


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
    name = app_name.strip().lower()
    if os.name == "nt" and action != "close" and \
            name in ("notepad", "paint", "calculator", "explorer"):
        os.system(f"start {name}")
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
            os.system(f'taskkill /IM "{name}.exe" /F')
        else:
            os.system(f'start "" "{name}"')
    return {"done": True, "app": name, "action": action}


def tool_keyboard_mouse_media(key_action: str, key: str = "") -> dict:
    """Media and keys: volume up/down/mute, play/pause, next/previous track, or type text."""
    import pyautogui
    act = key_action.strip().lower()
    presses = {"volumeup": "volumeup", "volume up": "volumeup",
               "volumedown": "volumedown", "volume down": "volumedown",
               "mute": "volumemute", "play": "playpause", "pause": "playpause",
               "play/pause": "playpause", "next": "nexttrack",
               "previous": "prevtrack", "prev": "prevtrack"}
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
    import subprocess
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
        return {"cpu": psutil.cpu_percent(interval=0.4),
                "memory": psutil.virtual_memory().percent,
                "battery": f"{b.percent}%" + (" (charging)" if b.power_plugged
                                               else " (on battery)") if b else None}
    if action == "shell" and command:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                             capture_output=True, text=True, timeout=25)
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
            contents=[gtypes.Part.from_bytes(data=buf.getvalue(), mime_type="image/png"),
                      f"Look at this screenshot and answer in Bengali, briefly: {question}"])
        return {"done": True, "answer": r.text or ""}
    except Exception as e:
        return {"done": False, "why": str(e)}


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
# also map without 'tool_' prefix
for fn in TOOL_FUNCTIONS:
    if fn.__name__.startswith("tool_"):
        TOOLS[fn.__name__[5:]] = fn
CONFIRMED_ACTIONS = ("shutdown", "restart", "sleep", "lock", "shell", "send_email", "tool_send_email", "publish_linkedin_post", "tool_publish_linkedin_post")

_client = None


def genai_client():
    global _client
    if _client is None:
        try:
            _client = genai.Client(
                api_key=os.environ["GEMINI_API_KEY"],
                http_options=gtypes.HttpOptions(timeout=12000)
            )
        except Exception:
            _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


def brain_available():
    return genai is not None and bool(os.environ.get("GEMINI_API_KEY"))


def disable_afc():
    """Disable SDK-side automatic function calling (works across SDK versions).

    google-genai runs Python tools ITSELF by default and hides the function
    calls from us — which silently bypassed the spoken confirmation gate for
    shutdown / restart / sleep / lock / shell. Disabling it makes the model
    return the calls so Brain.ask's loop (with confirmation) runs them.
    """
    try:
        return gtypes.AutomaticFunctionCallingConfig(disable=True)
    except Exception:
        return {"disable": True}   # accepted dict form on older SDK versions


class Brain:
    """Gemini 2.5 Flash + rolling 10-turn memory + client-side tool loop (gap 5)."""

    def __init__(self):
        self.history = deque(maxlen=CONFIG["history_turns"] * 2)

    def ask(self, text, speak, listen_once):
        # Fast-path 0ms offline deterministic intent resolution (no cloud tokens wasted)
        intent = parse_offline_intent(text) if parse_offline_intent else None
        if intent:
            reply = execute_offline_intent(intent) if execute_offline_intent else "হুকুম তামিল করেছি আকা!"
            self._remember(text, reply)
            return reply

        # Task-specialized multi-model routing (Groq for Chat, OpenRouter DeepSeek for Academic)
        task = classify_task(text) if classify_task else None
        if model_manager and task in (getattr(TaskType, "CHAT", None), getattr(TaskType, "ACADEMIC", None)):
            if (task == getattr(TaskType, "CHAT", None) and (model_manager.is_groq_available() or model_manager.is_openrouter_available())) or                (task == getattr(TaskType, "ACADEMIC", None) and (model_manager.is_openrouter_available() or model_manager.is_groq_available())):
                try:
                    res = model_manager.generate(text, task=task, system_instruction=SYSTEM_PROMPT)
                    if res and res.get("status") == "success" and res.get("text"):
                        reply = res["text"]
                        self._remember(text, reply)
                        return reply
                except Exception as me:
                    log(f"specialized model execution failed, falling back to gemini: {me}")

        contents = list(self.history)
        contents.append(gtypes.Content(role="user", parts=[gtypes.Part(text=text)]))
        for _ in range(5):                       # bounded tool loop
            try:
                resp = genai_client().models.generate_content(
                    model=CONFIG["model"],
                    contents=contents,
                    config=gtypes.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        tools=TOOL_FUNCTIONS,
                        temperature=0.4,
                        automatic_function_calling=disable_afc()))
            except Exception as e:
                log(f"brain cloud call failed: {e.__class__.__name__}: {e}")
                if model_manager and (model_manager.is_groq_available() or model_manager.is_openrouter_available()):
                    try:
                        res = model_manager.generate(text, system_instruction=SYSTEM_PROMPT)
                        if res and res.get("status") == "success" and res.get("text"):
                            reply = res["text"]
                            self._remember(text, reply)
                            return reply
                    except Exception as fe:
                        log(f"secondary cloud failover failed: {fe}")
                if intent:
                    return execute_offline_intent(intent)
                if classify_model_error:
                    return classify_model_error(e)
                raise

            cand = resp.candidates[0] if resp.candidates else None
            parts = cand.content.parts if cand and cand.content else []
            calls = [p.function_call for p in parts if p.function_call]
            if not calls:
                reply = resp.text or ""
                self._remember(text, reply)
                return reply
            contents.append(cand.content)
            for c in calls:
                result = self._run_tool(c, speak, listen_once)
                log(f"tool {c.name} -> {str(result)[:110]}")
                contents.append(gtypes.Content(role="user", parts=[
                    gtypes.Part(function_response=gtypes.FunctionResponse(
                        name=c.name, response=result))]))
        return ""

    def _run_tool(self, call, speak, listen_once):
        fn = TOOLS.get(call.name)
        clean_name = call.name.removeprefix("tool_")
        if fn is None:
            fn = TOOLS.get(clean_name)
        if fn is None:
            return {"done": False, "why": "unknown tool"}
        args = dict(call.args or {})
        if (clean_name == "system_power_and_shell" and str(args.get("action", "")).strip().lower() in CONFIRMED_ACTIONS) or clean_name in CONFIRMED_ACTIONS:      # phase 3: spoken confirmation gate
                speak(L["confirm"])
                answer = listen_once(timeout=CONFIG["command_max_s"])
                log(f"confirmation heard: {answer!r}")
                if not (answer and any(w in answer.lower() for w in YES_WORDS)):
                    speak(L["cancelled"])
                    return {"done": False, "cancelled": "user did not confirm"}
        try:
            return fn(**args)
        except Exception as e:
            return {"done": False, "error": str(e)}

    def _remember(self, user_text, model_text):
        self.history.append(gtypes.Content(role="user",
                                           parts=[gtypes.Part(text=user_text)]))
        if model_text:
            self.history.append(gtypes.Content(role="model",
                                               parts=[gtypes.Part(text=model_text)]))


# ================================================================== recognition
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
                    "Output ONLY the transcription, nothing else."])
            text = (r.text or "").strip().strip('"')
            if text:
                return text, "gemini"
        except Exception as e:
            log(f"gemini stt failed: {e.__class__.__name__}")

    return None, None


def is_exit(text):
    t = text.lower().strip()
    return any(p in t for p in EXIT_PHRASES)


# ================================================================== overlay bridge
class Overlay:
    def __init__(self, window, bridge=None):
        self.win = window
        self.bridge = bridge

    def set_state(self, state, subtitle=None):
        if self.win is None:
            return
        try:
            sub = json.dumps(subtitle if subtitle is not None else "", ensure_ascii=False)
            self.win.evaluate_js(f"window.jini.setState({json.dumps(state)}, {sub})")
        except Exception as e:
            log(f"overlay set_state failed: {e.__class__.__name__}")

    def to_expanded(self, trigger_summon=True):
        if self.win is None:
            return
        try:
            arg = "true" if trigger_summon else "false"
            self.win.evaluate_js(f"window.jini.toExpanded({arg})")
        except Exception as e:
            log(f"overlay to_expanded failed: {e.__class__.__name__}")

    def to_compact(self):
        if self.win is None:
            return
        try:
            self.win.evaluate_js("window.jini.toCompact()")
        except Exception as e:
            log(f"overlay to_compact failed: {e.__class__.__name__}")


def speak_line(text, overlay, voice_out, engine, end_state="idle", turn_controller=None):
    """Sentence-chunked synthesis -> talking -> interruptible playback -> idle/listening."""
    if not text:
        overlay.set_state(end_state, "")
        return True

    if turn_controller is not None:
        turn_controller.start_talking()

    sentences = split_sentences(text) if split_sentences else [text]
    interrupted = False

    for sentence in sentences:
        if not any(c.isalnum() for c in sentence):
            continue
        if turn_controller is not None and turn_controller.is_interrupted():
            interrupted = True
            break

        overlay.set_state("talking", sentence)
        path = engine.synth(sentence)

        if turn_controller is not None and turn_controller.is_interrupted():
            interrupted = True
            break

        if path and voice_out.mixer_ready:
            flag = turn_controller.interrupt_event if turn_controller else None
            ok = voice_out.play_file(path, interrupt_event=flag)
            if not ok:
                interrupted = True
                break
        else:
            # Fallback subtitle pause loop with interrupt checking
            dur = min(4, 0.4 + len(sentence) * 0.04)
            steps = max(1, int(dur / 0.05))
            for _ in range(steps):
                if turn_controller and turn_controller.is_interrupted():
                    interrupted = True
                    break
                time.sleep(0.05)
            if interrupted:
                break

    if interrupted:
        voice_out.stop()
        overlay.set_state("listening", "শুনছি আকা...")
        return False

    if turn_controller is not None:
        turn_controller.stop_talking(TurnState.IDLE if TurnState else "idle")
    overlay.set_state(end_state, "")
    return True


# ================================================================== worker loop
def jini_worker(stop_event, wake_event, overlay, engine, session_active):
    voice_out = VoiceOut()
    rec = sr.Recognizer() if sr is not None else None
    if rec:
        rec.dynamic_energy_threshold = True
        rec.pause_threshold = 0.8
        rec.non_speaking_duration = 0.4  # Satisfies assert pause_threshold >= non_speaking_duration >= 0

    tc = TurnController() if TurnController else None
    barge_in_mon = BargeInListener(tc) if (BargeInListener and tc) else None
    mic = None
    mic_lock = threading.Lock()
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
        except Exception as e:
            mic = None
            time.sleep(0.3)
    if mic is None:
        log("microphone unavailable at boot — hotkey/tray/gui mic still work")
    if barge_in_mon and mic is not None:
        barge_in_mon.start()

    # typed fallback so Jini is usable even with no mic / blocked mic
    console_mode = "--text" in sys.argv or (
        mic is None and sys.stdin is not None and sys.stdin.isatty())
    typed = queue.Queue()
    pending = []                        # first typed line -> first command
    if console_mode:
        def console_reader():
            log("typed chat mode: type a command after each 'you> ' prompt")
            while not stop_event.is_set():
                try:
                    typed.put(input("you> ").strip())
                except (EOFError, RuntimeError, OSError):
                    time.sleep(5)       # stdin vanished (e.g. pythonw): idle out
        threading.Thread(target=console_reader, daemon=True).start()

    brain = Brain() if brain_available() else None
    if brain is None:
        log("brain disabled: set GEMINI_API_KEY (setx GEMINI_API_KEY \"key\")")

    voice_hit = threading.Event()          # local wake engine -> voice summon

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
                except Exception as e:      # engine died: fall back gracefully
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

        # Modern Endpointing: If user paused on an incomplete clause, listen for continuation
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
        """Voice wake, hotkey, tray or a typed line — whichever comes first."""
        while not stop_event.is_set():
            if console_mode:
                try:
                    line = typed.get(timeout=0.4)
                except queue.Empty:
                    pass
                else:
                    if line:
                        pending.append(line)    # replayed as the first command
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
        overlay.set_state("summon")              # instant visual before any speech
        perf.lap("wake->summon")
        speak(L["greeting"])                    # pre-generated at boot = instant
        perf.lap("greeting")
        misses = 0
        session_open = True
        while session_open and not stop_event.is_set():
            text = listen_once()
            if text is None:
                misses += 1
                if misses == 1:
                    # Brief silence: stay attentively listening
                    continue
                elif misses == 2:
                    # Gentle re-engagement prompt (like ChatGPT / Siri)
                    speak("আকা, আমি শুনছি, হুকুম করুন...")
                    continue
                elif misses >= 4:
                    # Settle into idle standby; keep Black Liquid Glass window open for user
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
            speak(reply or L["not_understood"])
            perf.lap("speak")
            perf.stop()


# ================================================================== window, hotkey, tray
def screen_size():
    """Screen size available BEFORE webview.start().

    webview.screens is only populated once the GUI is up, which is why the old
    code silently fell back to (60, 60) and parked the window top-left.
    """
    try:                                            # Windows: no GUI init needed
        import ctypes
        user32 = ctypes.windll.user32
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        pass
    try:
        s = webview.screens[0]
        return s.width, s.height
    except Exception:
        return 1920, 1080


def window_geometry(mode="compact"):
    if mode == "compact":
        w = CONFIG.get("compact_window", {}).get("w", 86)
        h = CONFIG.get("compact_window", {}).get("h", 86)
    else:
        w = CONFIG["window"]["w"]
        h = CONFIG["window"]["h"]
    margin = CONFIG["window"]["margin"]
    sw, sh = screen_size()
    return max(0, sw - w - margin), max(0, sh - h - margin - 40), w, h


class JiniBridge:
    """Python-JS bridge for resizing window between Siri Orb and full Genie."""
    def __init__(self, wake_event=None, session_active=None):
        self._window = None
        self._wake_event = wake_event
        self._session_active = session_active
        self._mode = "expanded"

    def set_window(self, win):
        self._window = win

    def bring_to_front(self):
        if not self._window:
            return False
        try:
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                user32 = ctypes.windll.user32
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                else:
                    user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                self._mode = "expanded"
                log("window brought to foreground")
                return True
        except Exception as e:
            log(f"bring_to_front error: {e}")
            return False

    def expand(self):
        return self.bring_to_front()

    def minimize(self):
        if not self._window:
            return False
        try:
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            self._mode = "minimized"
            if self._session_active:
                self._session_active.clear()
            log("window minimized to taskbar")
            return True
        except Exception as e:
            log(f"minimize error: {e}")
            return False

    def toggle_size(self):
        if not self._window:
            return False
        try:
            import clr
            clr.AddReference('System.Windows.Forms')
            import System.Windows.Forms as WinForms
            wa = WinForms.Screen.PrimaryScreen.WorkingArea
            if not getattr(self, "_is_large", False):
                new_w = min(640, wa.Width - 30)
                new_h = min(840, wa.Height - 30)
                self._is_large = True
            else:
                new_w = min(470, wa.Width - 30)
                new_h = min(620, wa.Height - 30)
                self._is_large = False

            new_x = max(10, wa.X + wa.Width - new_w - 24)
            new_y = max(10, wa.Y + wa.Height - new_h - 16)

            try:
                self._window.resize(new_w, new_h)
            except Exception:
                pass

            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                ctypes.windll.user32.SetWindowPos(hwnd, -1, new_x, new_y, new_w, new_h, 0x0040)

            try:
                self._window.evaluate_js("if(typeof fitLayers==='function') fitLayers();")
            except Exception:
                pass

            log(f"window toggled ({'large' if self._is_large else 'standard'}): {new_w}x{new_h} at ({new_x}, {new_y})")
            return True
        except Exception as e:
            log(f"toggle_size error: {e}")
            return False

    def on_orb_clicked(self):
        log("Siri orb clicked -> waking Jini")
        self.bring_to_front()
        if self._wake_event:
            self._wake_event.set()
        return True

    def on_mic_clicked(self):
        log("Mic clicked on GUI -> waking Jini & starting listening session")
        self.bring_to_front()
        if self._wake_event:
            self._wake_event.set()
        return True

    def on_minimize_clicked(self):
        log("Minimize clicked on genie -> minimizing to taskbar")
        self.minimize()
        return True


def configure_native_window(window):
    """Applies native Win32 window styles, taskbar click-restore, custom orb icon, and DPI-safe positioning."""
    if sys.platform != "win32" or window is None:
        return
    try:
        from webview.platforms.winforms import BrowserView
        form = BrowserView.instances.get(window.uid)
        if not form:
            return
        hwnd = int(form.Handle.ToInt64())

        # 1. WS_MINIMIZEBOX and WS_SYSMENU enable taskbar click-to-restore/minimize.
        #    WS_THICKFRAME enables border resize so the user can freely expand the window.
        GWL_STYLE = -16
        WS_MINIMIZEBOX = 0x00020000
        WS_SYSMENU = 0x00080000
        WS_THICKFRAME = 0x00040000
        current_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_STYLE, current_style | WS_MINIMIZEBOX | WS_SYSMENU | WS_THICKFRAME)

        # 2. Set the window icons via WM_SETICON and form.Icon
        ico_path = os.path.abspath(os.path.join(ASSETS, "jini.ico"))
        if os.path.exists(ico_path):
            try:
                from System.Drawing import Icon
                form.Icon = Icon(ico_path)
            except Exception:
                pass
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            WM_SETICON = 0x0080
            hicon_sm = ctypes.windll.user32.LoadImageW(None, ico_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            hicon_lg = ctypes.windll.user32.LoadImageW(None, ico_path, IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
            if hicon_sm:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_sm)
            if hicon_lg:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_lg)

        # 3. DPI-aware positioning: anchor directly in bottom-right corner of PRIMARY WORK AREA
        # This completely fixes the bug where pywebview multiplied initial_x by 1.5,
        # pushing the window off-screen to X=2121.
        import clr
        clr.AddReference('System.Windows.Forms')
        import System.Windows.Forms as WinForms
        wa = WinForms.Screen.PrimaryScreen.WorkingArea
        w = min(CONFIG["window"]["w"], wa.Width - 40)
        h = min(CONFIG["window"]["h"], wa.Height - 40)
        margin = CONFIG["window"].get("margin", 36)
        target_x = max(10, wa.X + wa.Width - w - margin)
        target_y = max(10, wa.Y + wa.Height - h - 16)

        ctypes.windll.user32.SetWindowPos(
            hwnd, -1, target_x, target_y, w, h,
            0x0040  # SWP_SHOWWINDOW
        )
        ctypes.windll.user32.BringWindowToTop(hwnd)
        ctypes.windll.user32.SetForegroundWindow(hwnd)

        # 4. Hook form.Activated so clicking the taskbar button always brings Jini to the front
        def on_activated(sender, args):
            try:
                ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                ctypes.windll.user32.BringWindowToTop(hwnd)
            except Exception:
                pass
        form.Activated += on_activated

        log(f"native window placed at ({target_x}, {target_y}, {w}, {h}) inside screen ({wa.Width}x{wa.Height})")
    except Exception as e:
        log(f"native window styling warning: {e}")


def make_window(bridge=None):
    if webview is None:
        return None
    w = CONFIG["window"]["w"]
    h = CONFIG["window"]["h"]
    # Do not pass x, y so pywebview does not do broken 1.5x scale factor coordinate multiplication.
    # configure_native_window positions the window safely and precisely on the primary monitor.
    return webview.create_window(
        "Jini", url=os.path.join(BASE_DIR, "overlay.html"),
        width=w, height=h,
        frameless=True, transparent=True, on_top=True, easy_drag=True,
        js_api=bridge)


def start_hotkey(wake_event, bridge=None):
    try:
        import keyboard
    except Exception:
        log("hotkey unavailable: pip install keyboard")
        return
    def toggle():
        if bridge:
            bridge.bring_to_front()
        if wake_event.is_set():
            wake_event.clear()
            log("hotkey: summon withdrawn")
        else:
            wake_event.set()
            log("hotkey: summon requested")
    try:
        keyboard.add_hotkey(CONFIG["hotkey"], toggle)
        log(f"hotkey {CONFIG['hotkey']} = summon")
    except Exception as e:
        log(f"hotkey failed: {e}")


def start_tray(wake_event, stop_event, window, bridge=None):
    try:
        import pystray
        from PIL import Image
        from pystray import Menu, MenuItem
    except Exception:
        log("tray unavailable: pip install pystray")
        return None

    def on_summon(item):
        if bridge:
            bridge.bring_to_front()
        wake_event.set()

    def on_quit(item):
        stop_event.set()
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass

    try:
        tray_file = os.path.join(ASSETS, "tray_orb.png")
        if not os.path.exists(tray_file):
            tray_file = os.path.join(ASSETS, "pose.png")
        image = Image.open(tray_file).convert("RGBA").resize((64, 64))
    except Exception:
        image = Image.new("RGBA", (64, 64), (0, 210, 255, 255))

    def on_open(item=None):
        log("Tray icon clicked -> waking Jini & restoring window")
        if bridge:
            bridge.bring_to_front()
        elif window is not None:
            try:
                window.show()
                window.restore()
            except Exception:
                pass
        wake_event.set()

    icon = pystray.Icon(
        "Jini", image, "Jini Assistant",
        Menu(MenuItem("Open Jini (Ctrl+Alt+J)", on_open, default=True),
             MenuItem("Quit Jini", on_quit)))
    threading.Thread(target=icon.run, daemon=True).start()
    log("tray icon active")
    return icon


# ================================================================== main
def quick_self_check():
    """The lines that answer 'why is nothing loading'. Read them first."""
    log(f"python {sys.version.split()[0]} on {sys.platform}")
    if webview is None:
        log("BLOCKER: pywebview missing ->  pip install pywebview   "
            "(or run:  python doctor.py --fix)")
    missing = [f for f in ("summon", "idle", "listening", "magic",
                           "talking", "dismiss")
               if not os.path.exists(os.path.join(ASSETS, f + ".webm"))]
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
        wake_event.set()                       # first run: full summon + greeting
    if CONFIG["boot_hint"]:
        overlay.set_state("summon",
                          "জিনি প্রস্তুত! বলুন 'Hey Jini' বা চাপুন Ctrl+Alt+J")


def main():
    log("boot")
    quick_self_check()
    try:
        import speech_recognition as sr
        sr.Microphone.get_pyaudio()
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
        wake_event.set()                       # headless run: no window to wait for

    threading.Thread(target=jini_worker,
                    args=(stop_event, wake_event, overlay, engine, session_active),
                    daemon=True).start()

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
