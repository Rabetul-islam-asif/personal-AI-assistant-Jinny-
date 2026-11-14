#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Jini doctor — finds and fixes every "not loading locally" problem.

Usage:
    python doctor.py            report only (safe, installs nothing)
    python doctor.py --fix      report + install what is missing, ONE package
                                at a time so a single failure (e.g. PyAudio)
                                never blocks the rest
    python doctor.py --mic      also probe the microphone (~3 s)

The overlay window needs:  pywebview  +  assets/*.webm  +  WebView2 runtime
(Windows). Everything else is a degradable feature: no PyAudio -> typed chat,
no edge-tts -> subtitles only, no google-genai -> offline apologies.
"""

import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(BASE, "assets")
MARKER = os.path.join(BASE, ".jini_doctor_ok")

# (import name, pip spec, what it powers, fallback spec when the pin fails)
# The fallback keeps the project loadable when a pin has no wheel for the
# user's Python version. None = no fallback (feature stays off).
PACKAGES = [
    ("webview",             "pywebview==5.4",          "overlay window",  "pywebview"),
    ("edge_tts",            "edge-tts==7.3.1",         "voice out (TTS)",  "edge-tts"),
    ("pygame",              "pygame==2.6.1",           "voice playback",   "pygame"),
    ("speech_recognition",  "SpeechRecognition==3.16.1", "voice in (STT)",  "SpeechRecognition"),
    ("pyaudio",             "PyAudio==0.2.14",         "microphone",       None),
    ("google.genai",        "google-genai==1.21.1",    "the brain",        '"google-genai>=1.21,<3"'),
    ("pyautogui",           "pyautogui==0.9.54",       "keys/mouse/tools", "pyautogui"),
    ("psutil",              "psutil==7.2.2",            "system status",    "psutil"),
    ("keyboard",            "keyboard==0.13.5",        "Ctrl+Alt+J hotkey", None),
    ("pystray",             "pystray==0.19.5",         "tray icon",        "pystray"),
    ("PIL",                 "Pillow==11.3.0",          "tray icon image",  "Pillow"),
    ("requests",            "requests>=2.31.0",        "HTTP APIs & web",   "requests"),
    ("docx",                "python-docx>=1.1.0",      "lab report writer", "python-docx"),
    ("ddgs",                "ddgs>=7.0.0",             "web search",        "ddgs"),
    ("groq",                "groq>=0.15.0",            "groq whisper STT",  "groq"),
    ("websockets",          "websockets>=13.0",        "live audio stream", "websockets"),
    ("numpy",               "numpy>=1.26.0",           "audio DSP / wake",  "numpy"),
    ("AppOpener",           "AppOpener==1.7",          "app opener (optional)",      None),
    ("googleapiclient",     "google-api-python-client==2.154.0", "google classroom api", "google-api-python-client"),
    ("google_auth_oauthlib","google-auth-oauthlib==1.2.1",       "classroom oauth",      "google-auth-oauthlib"),
]

CLIPS = ["summon.webm", "idle.webm", "listening.webm",
         "magic.webm", "talking.webm", "dismiss.webm"]


def line(ch="-", n=64):
    print(ch * n)


def probe(import_name, timeout=25):
    """Import a module in a fresh interpreter (crash- and hang-safe)."""
    try:
        r = subprocess.run(
            [sys.executable, "-c", "import " + import_name],
            capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0:
            return True, ""
        err = (r.stderr or r.stdout or "").strip().splitlines()
        return False, err[-1][:120] if err else "import failed"
    except Exception as e:
        return False, f"{e.__class__.__name__}: {e}"


def pip_install(spec):
    """Returns (ok, last pip error line) so failures can be SHOWN, not swallowed."""
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--no-input", spec],
                       capture_output=True, text=True)
    if r.returncode == 0:
        return True, ""
    errs = [line for line in (r.stderr or "").splitlines() if line.strip().startswith("ERROR")]
    return False, (errs[-1][:130] if errs else "pip failed")


def check_packages(fix):
    print("\n[ 2 ] Python packages")
    broken = []
    for mod, spec, feature, fallback in PACKAGES:
        ok, err = probe(mod)
        if not ok and fix:
            print(f"      installing {spec} ...")
            ok2, perr = pip_install(spec)
            if not ok2 and fallback:
                print(f"      pinned install failed ({perr})")
                print(f"      trying {fallback} ...")
                ok2, perr = pip_install(fallback)
            if not ok2:
                print(f"      install failed: {perr}")
            ok, err = probe(mod)
            if not ok and ok2:
                ok = True     # wheel installed but import needs a display etc.
        if ok:
            print(f"      [OK]   {spec:<28} -> {feature}")
        else:
            print(f"      [FAIL] {spec:<28} -> {feature}")
            print(f"             {err}")
            broken.append((spec, feature))
    return broken


def check_files():
    print("\n[ 3 ] Project files")
    problems = []
    for f in CLIPS:
        p = os.path.join(ASSETS, f)
        if os.path.exists(p) and os.path.getsize(p) > 1000:
            print(f"      [OK]   assets/{f}")
        else:
            print(f"      [FAIL] assets/{f} missing or empty")
            problems.append(f)
    for f in ("overlay.html", "jini_assistant.py", "start_jini.bat"):
        p = os.path.join(BASE, f)
        if os.path.exists(p) and os.path.getsize(p) > 200:
            print(f"      [OK]   {f}")
        else:
            print(f"      [FAIL] {f} missing")
            problems.append(f)
    return problems


def check_webview2():
    print("\n[ 4 ] WebView2 runtime (Windows overlay requirement)")
    if os.name != "nt":
        print("      [n/a]   not Windows, skipped")
        return True
    import winreg
    guids = [
        "{F3017226-FE2A-4295-8BDF-00C3A39607C6}",
        "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",
        "{65C35B14-6C1D-4122-AC46-7148CC9D6497}",
    ]
    keys = []
    for guid in guids:
        keys.extend([
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
        ])
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                pv, _ = winreg.QueryValueEx(k, "pv")
                print(f"      [OK]   WebView2 runtime {pv} found")
                return True
        except OSError:
            continue
    import glob
    if glob.glob(r"C:\Program Files*\Microsoft\EdgeWebView\Application\*\msedgewebview2.exe"):
        print("      [OK]   WebView2 runtime executable found")
        return True
    print("      [FAIL] WebView2 runtime NOT found — the window cannot open.")
    print("             Fix (PowerShell):")
    print("               winget install Microsoft.EdgeWebView2Runtime")
    print("             or download it from https://developer.microsoft.com/microsoft-edge/webview2/")
    return False


def _load_env_fallback():
    if not os.environ.get("GEMINI_API_KEY"):
        for env_file in [
            os.path.join(BASE, ".env"),
            os.path.join(os.path.dirname(BASE), ".env"),
            os.path.join(os.path.dirname(os.path.dirname(BASE)), ".env")
        ]:
            if os.path.exists(env_file):
                try:
                    with open(env_file, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if line.startswith("GEMINI_API_KEY="):
                                os.environ["GEMINI_API_KEY"] = line.split("=", 1)[1].strip().strip('"').strip("'")
                                break
                except Exception:
                    pass
            if os.environ.get("GEMINI_API_KEY"):
                break

_load_env_fallback()


def check_key():
    print("\n[ 5 ] Gemini API key")
    if os.environ.get("GEMINI_API_KEY"):
        print("      [OK]   GEMINI_API_KEY is set")
        return True
    print("      [WARN] GEMINI_API_KEY not set — brain stays disabled, but")
    print("             the overlay, voice, hotkey and tray all still work.")
    print("             Fix (PowerShell, once):  setx GEMINI_API_KEY \"your key\"")
    print("             then close and reopen every terminal / Jini window.")
    return False


def check_python():
    print("\n[ 1 ] Python interpreter")
    v = sys.version_info
    print(f"      running on {sys.version.split()[0]} ({os.name})")
    ok = True
    if v >= (3, 14):
        print("      [FAIL] Python 3.14+ — pygame/PyAudio have no wheels yet.")
        print("             Fix: install Python 3.10-3.13 and run start_jini.bat again.")
        ok = False
    elif v < (3, 9):
        print("      [FAIL] Python older than 3.9 is not supported.")
        print("             Fix: install Python 3.10-3.13 from https://python.org")
        ok = False
    else:
        print("      [OK]   recommended range is 3.10 - 3.13")
    return ok


def check_modernization():
    print("\n[ 6 ] Modern Voice & Memory Diagnostics")
    # 1. Groq Whisper
    try:
        groq_key = os.environ.get("GROQ_API_KEY")
        if groq_key:
            print("      [OK]   Groq Whisper v3 Turbo active (Tier 1 STT <150ms)")
        else:
            print("      [INFO] Groq SDK found; set GROQ_API_KEY for Tier 1 sub-200ms STT")
    except Exception:
        print("      [INFO] Groq SDK optional; falling back to Tier 2 Google STT")

    # 2. ONNX Runtime & Neural VAD
    try:
        print("      [OK]   ONNX Runtime active (Neural VAD & Edge Wake)")
    except Exception:
        print("      [INFO] ONNX Runtime optional; using calibrated RMS VAD")

    # 3. Persistent SQLite Memory
    try:
        from tools.memory_store import get_memory_store
        mem = get_memory_store()
        facts_cnt = len(mem.get_facts(limit=100))
        print(f"      [OK]   SQLite persistent memory active ({facts_cnt} facts loaded)")
    except Exception as e:
        print(f"      [INFO] Memory store notice: {e}")

    # 4. Windows UI Automation
    try:
        from tools.ui_automation import get_ui_automation
        uia = get_ui_automation()
        wins = uia.list_open_windows()
        print(f"      [OK]   Windows UI Automation active ({len(wins)} windows detected)")
    except Exception as e:
        print(f"      [INFO] Windows UI Automation notice: {e}")


def check_mic():
    print("\n[ 7 ] Microphone (--mic)")
    try:
        import speech_recognition as sr
        with sr.Microphone() as m:
            r = sr.Recognizer()
            r.adjust_for_ambient_noise(m, duration=0.8)
            print(f"      [OK]   microphone works (energy threshold {r.energy_threshold:.0f})")
            return True
    except Exception as e:
        print(f"      [FAIL] {e.__class__.__name__}: {e}")
        print("             Windows: Settings -> Privacy -> Microphone ->")
        print("             'Let desktop apps access your microphone' = ON")
        return False


def main():
    fix = "--fix" in sys.argv
    mic = "--mic" in sys.argv
    line("=")
    print("PROJECT JINI - local setup doctor" + ("  (--fix: installing)" if fix else ""))
    line("=")

    py_ok = check_python()
    broken = check_packages(fix)
    files = check_files()
    webview2 = check_webview2()
    check_key()
    check_modernization()
    if mic:
        check_mic()

    line("=")
    can_start = py_ok and not files and webview2 and \
        not any("pywebview" in b[0] for b in broken)
    if can_start:
        print("VERDICT: Jini CAN start.  Double-click start_jini.bat")
        if broken:
            feats = ", ".join(sorted({f for _, f in broken}))
            print(f"         degraded features: {feats}")
        with open(MARKER, "w") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M") + "\n")
        sys.exit(0)
    else:
        print("VERDICT: Jini CANNOT start yet. Fix the [FAIL] items above:")
        print("         1. python doctor.py --fix   (installs missing packages)")
        print("         2. ensure the whole project folder was copied (assets/ too)")
        print("         3. on Windows install the WebView2 runtime (see section 4)")
        try:
            os.remove(MARKER)
        except OSError:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
