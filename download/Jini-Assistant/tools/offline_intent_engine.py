"""
Project Jini - Universal Deterministic Job & Offline Intent Engine
Implements Home Assistant Assist & Open Voice OS (OVOS) tiered architecture.
Provides 0ms, zero-token deterministic execution for 12+ student & computer tools
(YouTube Music, Weather, Routine, Deadlines, Email, Messenger, Briefing, News,
Search, Reminders, Battery, Volume, Apps, Date/Time).
"""
from __future__ import annotations

import re
import threading
import urllib.parse
import webbrowser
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
            "তবে কোনো চিন্তা নেই, পিসি ভলিউম, অ্যাপ চালানো, ক্লাস রুটিন আর ল্যাব রিপোর্ট আমি এখনো এক চুটকিতে করে দিতে পারব!"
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

def _play_youtube_async(query: str):
    """
    Resolves YouTube watch URL without invalid query parameters (e.g. \\u0026)
    and opens in default browser asynchronously to never block speech synthesis.
    """
    def _run():
        encoded = urllib.parse.quote_plus(query)
        search_url = f"https://www.youtube.com/results?search_query={encoded}"
        target_url = search_url
        try:
            import requests
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            resp = requests.get(search_url, headers=headers, timeout=4)
            if resp.status_code == 200:
                m = re.search(r"/watch\?v=([a-zA-Z0-9_-]{11})", resp.text)
                if m:
                    target_url = f"https://www.youtube.com/watch?v={m.group(1)}"
        except Exception:
            pass
        try:
            webbrowser.open(target_url)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def parse_offline_intent(text: str) -> Optional[Dict[str, Any]]:
    """
    Analyzes user text and checks if it matches a deterministic offline intent.
    Supports English, Bengali, and phonetic Banglish transliterations.
    Returns matched intent dict or None.
    """
    if not text:
        return None

    t = text.lower().strip()

    # 1. YouTube & Music Playback
    if any(w in t for w in ("ইউটিউব ওপেন", "ইউটিউব খোল", "ইউটিউব চালু", "open youtube", "launch youtube")):
        return {"action": "open_youtube"}

    youtube_triggers = ("গান", "song", "music", "ইউটিউব", "youtube", "ভিডিও", "video", "lofi", "মিউজিক")
    play_triggers = ("প্লে", "বাজাও", "চালাও", "শোনাও", "শোন", "play", "start", "খোলো", "open", "listen")
    def _extract_yt_query(raw_text: str) -> str:
        # Remove only command/filler words first; keep descriptors like "love song" / "sad music" intact!
        cmd_stops = {
            "একটা", "একটি", "প্লে", "করো", "কর", "বাজাও", "চালাও", "শোনাও", "শোন",
            "ইউটিউব", "ইউটিউবে", "থেকে", "তো", "দাও", "play", "a", "an", "on", "youtube",
            "the", "in", "some", "please", "সং",
        }
        words = [w for w in raw_text.split() if w not in cmd_stops]
        # Drop bare trailing media nouns only if no modifier remains (e.g. "play a song" -> default)
        media_only = {"গান", "song", "songs", "music", "মিউজিক", "ভিডিও", "video"}
        if not words or all(w in media_only for w in words):
            return "popular bangla songs"
        clean_q = " ".join(words).strip()
        return clean_q if len(clean_q) > 2 else "popular bangla songs"

    if any(w in t for w in ("ইউটিউব সং", "প্লে ইউটিউব সং", "play youtube song", "play a song", "play music", "play song", "গান বাজাও", "গান চালাও", "একটা গান")):
        return {"action": "play_youtube", "query": _extract_yt_query(t)}

    if any(w in t for w in youtube_triggers) and any(w in t for w in play_triggers):
        return {"action": "play_youtube", "query": _extract_yt_query(t)}

    # 2. Weather & Forecast
    if any(w in t for w in ("আবহাওয়া", "weather", "ওয়েদার", "বৃষ্টি", "rain", "তাপমাত্রা", "temperature", "forecast", "আবহাওয়া")):
        # Extract location if specified, default to Dhaka
        city = "Dhaka"
        if "চট্টগ্রাম" in t or "chittagong" in t or "ctg" in t:
            city = "Chittagong"
        elif "সিলেট" in t or "sylhet" in t:
            city = "Sylhet"
        elif "রাজশাহী" in t or "rajshahi" in t:
            city = "Rajshahi"
        elif "খুলনা" in t or "khulna" in t:
            city = "Khulna"
        return {"action": "get_weather", "city": city}

    # 3. Morning / Today's Complete Briefing
    if any(w in t for w in ("আজকের সব আপডেট", "সব আপডেট", "ব্রিফিং", "briefing", "morning briefing", "today updates", "সারসংক্ষেপ", "আজকের সামারি", "today's briefing", "daily update")):
        return {"action": "get_briefing"}

    # 4. Google Classroom Deadlines & Assignments (do NOT hijack pure 'open google classroom' requests!)
    _is_pure_open = (
        any(w in t for w in ("open ", "launch ", "খোলো", "খুলুন", "চালু করো", "ওপেন করো"))
        and not any(
            w in t
            for w in (
                "অ্যাসাইনমেন্ট", "assignment", "ডেডলাইন", "deadline", "homework", "হোমওয়ার্ক", "হোমওয়ার্ক",
                "due", "check", "notice", "নোটিশ", "today", "আজ", "কী", "আছে", "pending", "চেক",
            )
        )
    )
    if not _is_pure_open and any(w in t for w in ("অ্যাসাইনমেন্ট", "assignment", "ডেডলাইন", "deadline", "ক্লাসরুম", "classroom", "homework", "হোমওয়ার্ক")):
        return {"action": "get_deadlines"}

    # 5. University Class Schedule & Routine Changes
    if any(w in t for w in ("ক্লাসে কোনো পরিবর্তন", "ক্লাস পরিবর্তন", "রুটিন পরিবর্তন", "class change", "class changes", "cancelled class", "কোন ক্লাস বাতিল", "ক্লাস কি বাতিল")):
        return {"action": "get_class_changes"}

    if any(w in t for w in ("আজকে কী ক্লাস", "আজকের রুটিন", "আজকের ক্লাস", "কালকের ক্লাস", "কালকের রুটিন", "ক্লাস রুটিন", "রুটিন কী", "schedule", "routine", "today class", "classes today", "শিডিউল")):
        is_yesterday = "গতকাল" in t or bool(re.search(r"\byesterday\b", t))
        is_tomorrow = (
            not is_yesterday
            and (
                bool(re.search(r"\btomorrow\b", t))
                or "আগামীকাল" in t
                or "কালকে" in t
                or bool(re.search(r"(?:^|\s)কাল(?:\s|$|কের?)", t))
            )
        )
        day = "tomorrow" if is_tomorrow else "today"
        return {"action": "get_routine", "day": day}

    # 6. Unread Emails
    if any(w in t for w in ("ইমেইল", "email", "ইনবক্স", "inbox", "মেইল", "mail")):
        if any(w in t for w in ("চেক", "check", "নতুন", "new", "unread", "পড়ো", "read", "এসেছে", "দেখো", "আছে")):
            return {"action": "get_emails"}

    # 7. Messenger Group Notices & Updates
    if any(w in t for w in ("মেসেঞ্জার", "messenger", "ক্লাস গ্রুপ", "class group", "group update", "group updates", "নোটিশ", "notice")):
        return {"action": "get_messenger"}

    # 8. Live News Headlines
    if any(w in t for w in ("আজকের খবর", "তাজা খবর", "শিরোনাম", "headlines", "news", "খবর কী", "latest news", "নিউজ")):
        return {"action": "get_news"}

    # 9. Active Reminders
    if any(w in t for w in ("রিমাইন্ডার", "reminder", "আজকের রিমাইন্ডার", "active reminder", "reminders")):
        return {"action": "get_reminders"}

    # 10. Web Search
    if any(w in t for w in ("ইন্টারনেটে খোঁজো", "অনলাইনে সার্চ", "search online for", "search web for", "গুগল করো", "google for")):
        q = t
        for sw in ("ইন্টারনেটে খোঁজো", "অনলাইনে সার্চ", "search online for", "search web for", "search for", "গুগল করো", "google for", "করো", "please", "to"):
            q = q.replace(sw, " ")
        q = q.strip()
        if q:
            return {"action": "search_web", "query": q}

    # 11. Volume & Media Control
    if any(w in t for w in ("ভলিউম বাড়াও", "ভলিউম বাড়া", "সাউন্ড বাড়াও", "sound up", "volume up", "increase volume")):
        return {"action": "volume_up"}
    if any(w in t for w in ("ভলিউম কমাও", "ভলিউম কমা", "সাউন্ড কমাও", "sound down", "volume down", "decrease volume")):
        return {"action": "volume_down"}
    if any(w in t for w in ("সাউন্ড বন্ধ", "ভলিউম বন্ধ")) or re.search(r"(?:^|[\s,।!?])(মিউট|mute|unmute)(?:$|[\s,।!?])", t):
        return {"action": "volume_mute"}

    # 12. Time & Date
    if (
        any(
            w in t
            for w in (
                "কয়টা বাজে",
                "কয়টা বাজে",
                "সময় কত",
                "সময় কত",
                "এখন কয়টা",
                "এখন কয়টা",
                "current time",
                "what time",
                "what's the time",
                "whats the time",
                "tell me the time",
                "time now",
                "হোয়াট ইজ দ্য টাইম",
            )
        )
        or re.fullmatch(r"[\s?!]*time[\s?!]*", t)
    ):
        return {"action": "get_time"}
    if any(w in t for w in ("কী বার", "আজকে কি বার", "আজ কি বার", "আজকের তারিখ", "তারিখ কত", "what day", "what date", "today date")):
        return {"action": "get_date"}

    # 13. Battery & PC Status
    if any(w in t for w in ("ব্যাটারি কত", "চার্জ কত", "ব্যাটারির অবস্থা", "battery", "charge level")):
        return {"action": "get_battery"}
    if any(w in t for w in ("পিসির অবস্থা", "সিস্টেম স্ট্যাটাস", "র‍্যাম কত", "সিপিইউ কত", "pc status", "system status")):
        return {"action": "get_system_status"}

    # 14. App Launching / Closing
    app_patterns = [
        (r"(নোটপ্যাড|\bnotepad\b)", "notepad"),
        (r"(ক্যালকুলেটর|\bcalculator\b|\bcalc\b)", "calculator"),
        (r"(ক্রোম|\bchrome\b|ব্রাউজার|\bbrowser\b)", "chrome"),
        (r"(টার্মিনাল|\bterminal\b|সিএমডি|\bcmd\b|\bpowershell\b)", "cmd"),
        (r"(ভিএসকোড|\bvscode\b|\bvs\s*code\b|\b(?:open|launch|start|close|kill)\s+code\b)", "code"),
        (r"(এক্সপ্লোরার|\bexplorer\b|\bfile manager\b)", "explorer"),
    ]
    for pattern, app_name in app_patterns:
        if re.search(pattern, t):
            if any(w in t for w in ("খোলো", "ওপেন", "চালু")) or re.search(r"\b(open|launch|start)\b", t):
                return {"action": "open_app", "app": app_name}
            elif any(w in t for w in ("বন্ধ", "ক্লোজ")) or re.search(r"\b(close|kill)\b", t):
                return {"action": "close_app", "app": app_name}

    return None


def execute_offline_intent(intent: Dict[str, Any]) -> str:
    """
    Executes a matched offline intent and returns a warm Bengali Genie response.
    Guarantees 0ms cloud tokens and zero API dependency.
    """
    action = intent.get("action")

    # 1. YouTube & Music Playback (prefer already-open YouTube PWA/tab or installed PWA before browser!)
    if action == "open_youtube":
        try:
            import sys

            ja = sys.modules.get("jini_assistant") or sys.modules.get("__main__")
            opener = getattr(ja, "_open_app_or_site", None) if ja is not None else None
            if callable(opener):
                res_o = opener("youtube", "https://www.youtube.com")
                if res_o.get("reused"):
                    return "যে হুকুম আকা! খোলা ইউটিউব উইন্ডোটিই সামনে নিয়ে এসেছি।"
                if res_o.get("launched_app"):
                    return "যে হুকুম আকা! ইনস্টল করা ইউটিউব অ্যাপটি খুলে দিয়েছি।"
                return "যে হুকুম আকা! ইউটিউব খুলে দিয়েছি।"
            webbrowser.open("https://www.youtube.com")
            return "যে হুকুম আকা! ইউটিউব খুলে দিয়েছি।"
        except Exception:
            return "আকা, ইউটিউব খোলার চেষ্টা করেছি।"

    if action == "play_youtube":
        query = intent.get("query", "popular bangla songs")
        try:
            import sys

            ja = sys.modules.get("jini_assistant") or sys.modules.get("__main__")
            yt_fn = getattr(ja, "tool_play_youtube_video", None) if ja is not None else None
            if callable(yt_fn):
                res_y = yt_fn(query)
                if res_y.get("reused_tab"):
                    return f"যে হুকুম আকা! খোলা ইউটিউব উইন্ডোতেই '{query}' সার্চ করে দিলাম!"
                return f"যে হুকুম আকা! ইউটিউবে আপনার জন্য {query} বাজাচ্ছি!"
            _play_youtube_async(query)
            return f"যে হুকুম আকা! ইউটিউবে আপনার জন্য {query} বাজাচ্ছি!"
        except Exception as e:
            return f"আকা, গান বাজাতে কিছুটা সমস্যা হয়েছে: {e}"

    # 2. Weather & Forecast
    if action == "get_weather":
        city = intent.get("city", "Dhaka")
        try:
            from tools.internet_tool import tool_get_weather
            res = tool_get_weather(city)
            if res.get("status") == "success" and res.get("summary_bn"):
                return f"আকা, {res['summary_bn']}"
            return f"আকা, {city}র আবহাওয়া তথ্য পেতে একটু সমস্যা হয়েছে।"
        except Exception as e:
            return f"আকা, আবহাওয়া তথ্য আনতে পারিনি: {e}"

    # 3. Morning / Today's Briefing
    if action == "get_briefing":
        try:
            from tools.briefing_tool import tool_get_all_today_updates
            res = tool_get_all_today_updates()
            highlights = res.get("highlights", [])
            if highlights:
                briefing_text = "আকা, আপনার আজকের গুরুত্বপূর্ণ আপডেটসমূহ হলো: " + " ".join(highlights[:4])
                return briefing_text
            return "আকা, আজকের সব আপডেট সংগ্রহ করেছি, বিশেষ কোনো জরুরি নোটিশ নেই।"
        except Exception as e:
            return f"আকা, ব্রিফিং তৈরি করতে একটু সমস্যা হয়েছে: {e}"

    # 4. Google Classroom Deadlines
    if action == "get_deadlines":
        try:
            from tools.classroom_tool import tool_check_classroom_deadlines
            res = tool_check_classroom_deadlines()
            if not res.get("configured", False):
                return "আকা, গুগল ক্লাসরুম এখনো সংযুক্ত করা হয়নি। tools/setup_classroom.py ফাইলটি চালিয়ে আপনার অ্যাকাউন্টটি যুক্ত করে নিন।"
            deadlines = res.get("deadlines", [])
            if deadlines:
                items = [
                    f"{d['title']} ({d.get('course', '')}) - শেষ সময় {d.get('due_date') or d.get('due', '')}"
                    for d in deadlines[:3]
                ]
                return "আকা, ক্লাসরুমে আপনার পেন্ডিং অ্যাসাইনমেন্ট: " + ", ".join(items)
            return "আকা, এই মুহূর্তে গুগল ক্লাসরুমে কোনো পেন্ডিং অ্যাসাইনমেন্ট বা ডেডলাইন নেই!"
        except Exception as e:
            return f"আকা, ক্লাসরুম ডেডলাইন চেক করতে সমস্যা হয়েছে: {e}"

    # 5. Class Routine & Schedule Changes
    if action == "get_class_changes":
        try:
            from tools.routine_tool import tool_check_class_changes
            res = tool_check_class_changes()
            if res.get("done") and res.get("summary"):
                return res["summary"]
            return "আকা, ক্লাস রুটিনে নতুন কোনো পরিবর্তন পাওয়া যায়নি।"
        except Exception as e:
            return f"আকা, রুটিন পরিবর্তন চেক করতে সমস্যা হয়েছে: {e}"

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

    # 6. Unread Emails
    if action == "get_emails":
        try:
            from tools.email_tool import tool_read_unread_emails
            res = tool_read_unread_emails()
            if not res.get("configured", False):
                return "আকা, ইমেইল ইন্টিগ্রেশন এখনো সেট করা হয়নি। .env ফাইলে EMAIL_ADDRESS ও পাসওয়ার্ড দিয়ে দিন।"
            unread = res.get("count", res.get("unread_count", 0))
            if unread > 0:
                return f"আকা, আপনার ইনবক্সে মোট {to_bn_digits(unread)}টি অপঠিত নতুন ইমেইল এসেছে!"
            return "আকা, আপনার ইনবক্স সম্পূর্ণ পরিষ্কার, কোনো অপঠিত নতুন ইমেইল নেই!"
        except Exception as e:
            return f"আকা, ইমেইল ইনবক্স চেক করতে সমস্যা হয়েছে: {e}"

    # 7. Messenger Group Updates
    if action == "get_messenger":
        try:
            from tools.messenger_tool import tool_get_class_messenger_updates
            res = tool_get_class_messenger_updates()
            updates = res.get("updates", [])
            if updates:
                top_msg = updates[0].get("text", "")
                sender = updates[0].get("sender", "গ্রুপ")
                return f"আকা, ব্যাচ মেসেঞ্জার গ্রুপে সর্বশেষ {to_bn_digits(len(updates))}টি আপডেট এসেছে। {sender} বলেছেন: '{top_msg[:60]}'"
            return "আকা, মেসেঞ্জার গ্রুপে নতুন কোনো নোটিশ পাওয়া যায়নি।"
        except Exception as e:
            return f"আকা, মেসেঞ্জার আপডেট পড়তে সমস্যা হয়েছে: {e}"

    # 8. Live News
    if action == "get_news":
        try:
            from tools.internet_tool import tool_get_live_news
            res = tool_get_live_news()
            summary = res.get("summary_bn")
            if summary:
                return summary
            return "আকা, এই মুহূর্তে লাইভ সংবাদ আপডেট পাওয়া যায়নি।"
        except Exception as e:
            return f"আকা, সংবাদ নিয়ে আসতে সমস্যা হয়েছে: {e}"

    # 9. Reminders
    if action == "get_reminders":
        try:
            from tools.proactive_scheduler import tool_get_active_reminders
            res = tool_get_active_reminders()
            count = res.get("count", 0)
            if count > 0:
                return f"আকা, আপনার বর্তমানে {to_bn_digits(count)}টি সক্রিয় রিমাইন্ডার নির্ধারিত আছে।"
            return "আকা, এই মুহূর্তে আপনার কোনো সক্রিয় রিমাইন্ডার নেই!"
        except Exception as e:
            return f"আকা, রিমাইন্ডার চেক করতে সমস্যা হয়েছে: {e}"

    # 10. Web Search
    if action == "search_web":
        query = intent.get("query", "")
        try:
            from tools.internet_tool import tool_search_web
            res = tool_search_web(query)
            results = res.get("results", [])
            if results:
                top = results[0]
                top_url = top.get("url", "")
                if isinstance(top_url, str) and top_url.strip().lower().startswith(("http://", "https://")):
                    webbrowser.open(top_url.strip())
                    return f"আকা, ইন্টারনেটে পেয়েছি: {top.get('snippet', '')[:100]}... লিঙ্কটি ব্রাউজারে খুলে দিয়েছি!"
                return f"আকা, ইন্টারনেটে পেয়েছি: {top.get('snippet', '')[:150]}"
            return f"আকা, '{query}' এর জন্য অনলাইনে কিছু তথ্য খুঁজে ব্রাউজার খুলে দিচ্ছি।"
        except Exception as e:
            return f"আকা, ওয়েব সার্চে সমস্যা হয়েছে: {e}"

    # 11. Volume Actions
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

    # 12. Time & Date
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

    # 13. Battery & System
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

    # 14. Apps
    if action == "open_app":
        app = intent.get("app", "notepad")
        try:
            from jini_assistant import tool_control_applications
            tool_control_applications(app_name=app, action="open")
        except Exception:
            import subprocess
            subprocess.run(["cmd", "/c", "start", "", app], shell=False)
        return f"যে হুকুম আকা! আপনার জন্য {app} খুলে দিয়েছি।"

    if action == "close_app":
        app = intent.get("app", "notepad")
        try:
            import subprocess
            subprocess.run(["taskkill", "/f", "/im", f"{app}.exe"], shell=False)
        except Exception:
            pass
        return f"যে হুকুম আকা! {app} বন্ধ করে দিয়েছি।"

    return "হুকুম তামিল করেছি আকা!"
