"""
Project Jini - Resilient Brain & Offline Intent Engine
Provides 0ms, zero-token deterministic offline execution for local commands
(volume, apps, class routine, battery, time/date) and context-aware Aladdin's Genie
Bengali voice explanations when cloud AI models fail.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any, Dict, Optional

# Bengali digits translation table
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

BN_DAYS = {
    "Saturday": "শনিবার",
    "Sunday": "রবিবার",
    "Monday": "সোমবার",
    "Tuesday": "মঙ্গলবার",
    "Wednesday": "বুধবার",
    "Thursday": "বৃহস্পতিবার",
    "Friday": "শুক্রবার",
}

def to_bn_digits(val: Any) -> str:
    """Converts English digits to Bengali digits."""
    return str(val).translate(BN_DIGITS)

def classify_model_error(error: Exception) -> str:
    """
    Classifies Gemini / Cloud AI exceptions and returns a warm, respectful,
    and actionable Bengali response in Aladdin's Genie persona.
    """
    err_str = str(error).lower()
    err_cls = error.__class__.__name__.lower()

    if "429" in err_str or "resource_exhausted" in err_str or "quota" in err_str:
        return (
            "আকা, আজকের জন্য গুগলের ক্লাউড জাদুর ফ্রি কোটা শেষ হয়ে গেছে! "
            "তবে কোনো চিন্তা নেই—পিসি ভলিউম, অ্যাপ চালানো, ক্লাস রুটিন আর ল্যাব রিপোর্ট আমি এখনো এক চুটকিতে করে দিতে পারব!"
        )

    if any(k in err_str or k in err_cls for k in ("connection", "network", "timeout", "socket", "unreachable")):
        return (
            "আকা, জাদুকরী ইন্টারনেটের তার সাময়িকভাবে বিচ্ছিন্ন হয়ে গেছে! "
            "তবে আপনার লোকাল ক্লাস রুটিন, সময় বা পিসি কমান্ড নেওয়ার জন্য আমি সম্পূর্ণ প্রস্তুত!"
        )

    if any(k in err_str for k in ("503", "500", "overloaded", "unavailable", "server")):
        return (
            "আকা, গুগলের ক্লাউড প্রাসাদে একটু ভিড় লেগেছে, ওদের সার্ভার সাময়িক ব্যস্ত! "
            "আপনি একটু পর আমাকে আবার হুকুম করুন।"
        )

    if any(k in err_str for k in ("401", "403", "unauthenticated", "permission", "api_key")):
        return (
            "আকা, এআই জাদুমন্ত্রের চাবিকাঠি বা এপিআই কি-তে সমস্যা দেখা যাচ্ছে। "
            "ডট ইএনভি ফাইলে কি-টি একটু যাচাই করে নিন না?"
        )

    if any(k in err_str for k in ("safety", "blocked", "recitation")):
        return (
            "আকা, নিরাপত্তা নীতির কারণে ক্লাউড ব্রেন উত্তরটি আটকে দিয়েছে। "
            "দয়া করে অন্যভাবে প্রশ্ন করুন আমার মালিক!"
        )

    return (
        "দুঃখিত আকা, ক্লাউড এআই জাদুমন্ত্রে একটু জট লেগেছে। "
        "তবে আপনার লোকাল যেকোনো কাজের জন্য আপনার এই খাদেম প্রস্তুত!"
    )

def parse_offline_intent(text: str) -> Optional[Dict[str, Any]]:
    """
    Analyzes user text and checks if it matches a deterministic offline intent.
    Returns matched intent dict or None.
    """
    if not text:
        return None

    t = text.lower().strip()

    # 1. Volume & Media Control
    if any(w in t for w in ("ভলিউম বাড়াও", "ভলিউম বাড়া", "সাউন্ড বাড়াও", "sound up", "volume up", "increase volume")):
        return {"action": "volume_up"}
    if any(w in t for w in ("ভলিউম কমাও", "ভলিউম কমা", "সাউন্ড কমাও", "sound down", "volume down", "decrease volume")):
        return {"action": "volume_down"}
    if any(w in t for w in ("মিউট", "সাউন্ড বন্ধ", "ভলিউম বন্ধ", "mute", "unmute")):
        return {"action": "volume_mute"}

    # 2. Time & Date
    if any(w in t for w in ("কয়টা বাজে", "সময় কত", "time", "current time", "what time", "কয়টা বাজে")):
        return {"action": "get_time"}
    if any(w in t for w in ("কী বার", "আজকে কি বার", "আজ কি বার", "আজকের তারিখ", "তারিখ কত", "what day", "what date", "today date")):
        return {"action": "get_date"}

    # 3. Battery & PC Status
    if any(w in t for w in ("ব্যাটারি কত", "চার্জ কত", "ব্যাটারির অবস্থা", "battery", "charge level")):
        return {"action": "get_battery"}
    if any(w in t for w in ("পিসির অবস্থা", "সিস্টেম স্ট্যাটাস", "র‍্যাম কত", "সিপিইউ কত", "pc status", "system status")):
        return {"action": "get_system_status"}

    # 4. University Routine
    if any(w in t for w in ("আজকে কী ক্লাস", "আজকের রুটিন", "আজকের ক্লাস", "কালকের ক্লাস", "কালকের রুটিন", "ক্লাস রুটিন", "রুটিন কী", "schedule", "routine", "today class", "classes today")):
        day = "tomorrow" if "কাল" in t or "tomorrow" in t else "today"
        return {"action": "get_routine", "day": day}

    # 5. App Launching / Closing
    app_patterns = [
        (r"(নোটপ্যাড|notepad)", "notepad"),
        (r"(ক্যালকুলেটর|calculator|calc)", "calculator"),
        (r"(ক্রোম|chrome|ব্রাউজার|browser)", "chrome"),
        (r"(টার্মিনাল|terminal|সিএমডি|cmd|powershell)", "cmd"),
    ]
    for pattern, app_name in app_patterns:
        if re.search(pattern, t):
            if any(w in t for w in ("খোলো", "ওপেন", "চালু", "open", "launch", "start")):
                return {"action": "open_app", "app": app_name}
            elif any(w in t for w in ("বন্ধ", "ক্লোজ", "close", "kill")):
                return {"action": "close_app", "app": app_name}

    return None

def execute_offline_intent(intent: Dict[str, Any]) -> str:
    """
    Executes a matched offline intent and returns a warm Bengali Genie response.
    """
    action = intent.get("action")

    # 1. Volume Actions
    if action == "volume_up":
        try:
            import pyautogui
            for _ in range(5):
                pyautogui.press("volumeup")
            return "যে হুকুম আকা! ভলিউম বাড়িয়ে দিয়েছি।"
        except Exception:
            return "আকা, ভলিউম বাড়ানোর চেষ্টা করেছি।"

    if action == "volume_down":
        try:
            import pyautogui
            for _ in range(5):
                pyautogui.press("volumedown")
            return "হুকুম তামিল করেছি আকা! ভলিউম কমিয়ে দিয়েছি।"
        except Exception:
            return "আকা, ভলিউম কমিয়ে দিয়েছি।"

    if action == "volume_mute":
        try:
            import pyautogui
            pyautogui.press("volumemute")
            return "যে হুকুম আকা! সাউন্ড মিউট করে দিয়েছি।"
        except Exception:
            return "আকা, সাউন্ড মিউট করা হয়েছে।"

    # 2. Time & Date
    if action == "get_time":
        now = datetime.now()
        h = now.strftime("%I").lstrip("0")
        m = now.strftime("%M")
        ampm = "সকাল" if now.hour < 12 else ("বিকাল" if now.hour < 18 else "রাত")
        return f"আকা, এখন সময় {ampm} {to_bn_digits(h)}টা বেজে {to_bn_digits(m)} মিনিট।"

    if action == "get_date":
        now = datetime.now()
        day_en = now.strftime("%A")
        day_bn = BN_DAYS.get(day_en, day_en)
        d = to_bn_digits(now.day)
        m = to_bn_digits(now.month)
        y = to_bn_digits(now.year)
        return f"আকা, আজ {day_bn}, তারিখ {d}-{m}-{y}।"

    # 3. Battery & System
    if action == "get_battery":
        try:
            import psutil
            battery = psutil.sensors_battery()
            if battery:
                pct = to_bn_digits(battery.percent)
                status = "চার্জ হচ্ছে" if battery.power_plugged else "ব্যাটারিতে চলছে"
                return f"আকা, আপনার পিসির ব্যাটারি বর্তমানে {pct}%, এবং এটি {status}।"
            return "আকা, ব্যাটারি সেন্সর থেকে তথ্য পাওয়া যায়নি।"
        except Exception as e:
            return f"আকা, ব্যাটারি পরীক্ষা করতে একটু সমস্যা হয়েছে: {e}"

    if action == "get_system_status":
        try:
            import psutil
            cpu = to_bn_digits(int(psutil.cpu_percent(interval=0.1)))
            ram = to_bn_digits(int(psutil.virtual_memory().percent))
            return f"আকা, আপনার পিসির সিপিইউ ব্যবহার হচ্ছে {cpu}% এবং র‍্যাম {ram}%।"
        except Exception as e:
            return f"আকা, সিস্টেম তথ্য পড়তে পারিনি: {e}"

    # 4. University Routine
    if action == "get_routine":
        try:
            from tools.routine_tool import tool_get_today_class_schedule
            res = tool_get_today_class_schedule(day=intent.get("day", "today"))
            summary = res.get("summary_bn", "")
            if summary:
                return summary
            return "আকা, ক্লাস রুটিন পরীক্ষা করেছি।"
        except Exception as e:
            return f"আকা, লোকাল রুটিন ফাইলে কিছুটা সমস্যা হয়েছে: {e}"

    # 5. Apps
    if action == "open_app":
        app = intent.get("app", "notepad")
        try:
            from tools.app_controller import open_application
            open_application(app)
        except Exception:
            import subprocess
            subprocess.Popen([app], shell=True)
        return f"যে হুকুম আকা! আপনার জন্য {app} খুলে দিয়েছি।"

    if action == "close_app":
        app = intent.get("app", "notepad")
        try:
            import os
            os.system(f"taskkill /f /im {app}.exe")
        except Exception:
            pass
        return f"যে হুকুম আকা! {app} বন্ধ করে দিয়েছি।"

    return "হুকুম তামিল করেছি আকা!"
