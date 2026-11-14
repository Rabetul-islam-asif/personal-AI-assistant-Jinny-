"""Daily Briefing & Multi-Channel Update Aggregator for Project Jini.
Simultaneously queries and synthesizes updates across Google Classroom,
Unread Emails, Class Messenger Group Notices, LinkedIn, System Status,
and Live Internet Sensory Data (Dhaka Weather & Top Headlines).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

try:
    from tools.classroom_tool import (
        tool_check_classroom_deadlines,
        tool_get_classroom_announcements,
    )
except Exception:

    def tool_check_classroom_deadlines():
        return {"done": False, "configured": False}

    def tool_get_classroom_announcements(limit=3):
        return {"done": False, "configured": False}


try:
    from tools.email_tool import tool_read_unread_emails
except Exception:

    def tool_read_unread_emails(limit=5):
        return {"done": False, "configured": False}


try:
    from tools.messenger_tool import tool_get_class_messenger_updates
except Exception:

    def tool_get_class_messenger_updates(limit=5, filter_important=True):
        return {"done": False, "configured": False}


try:
    from tools.linkedin_tool import tool_get_linkedin_status
except Exception:

    def tool_get_linkedin_status():
        return {"connected": False, "configured": False}


try:
    from tools.routine_tool import tool_get_today_class_schedule
except Exception:

    def tool_get_today_class_schedule(day="today"):
        return {"done": False}


try:
    from tools.internet_tool import get_live_news, get_weather
except Exception:

    def get_weather(city="Dhaka"):
        return {"status": "error"}

    def get_live_news(category="all", count=2):
        return {"status": "error"}


class BriefingManager:
    """Aggregates multi-channel notifications and produces unified briefing data."""

    def collect_all_updates(self, include_sources: str = "all") -> dict:
        now_str = datetime.now().strftime("%A, %d %B %Y, %I:%M %p")

        def _fetch_schedule():
            try:
                sched_res = tool_get_today_class_schedule(day="today")
                data = {
                    "day": sched_res.get("day"),
                    "is_off_day": sched_res.get("is_off_day", False),
                    "class_count": sched_res.get("class_count", 0),
                    "classes": sched_res.get("classes", []),
                    "changes_detected": sched_res.get("changes_detected", []),
                    "summary": sched_res.get("summary_bn", ""),
                }
                if sched_res.get("is_off_day"):
                    hl = f"University: Today ({sched_res.get('day')}) is an off day / no classes scheduled."
                else:
                    c_count = sched_res.get("class_count", 0)
                    changes_count = len(sched_res.get("changes_detected", []))
                    ch_note = f" (Notice: {changes_count} change/cancellation detected!)" if changes_count > 0 else ""
                    hl = f"University: {c_count} classes scheduled today{ch_note}."
                return data, hl
            except Exception as e:
                return {"error": str(e)}, None

        def _fetch_classroom():
            try:
                deadlines_res = tool_check_classroom_deadlines()
                announcements_res = tool_get_classroom_announcements(limit=3)
                data = {
                    "deadlines": deadlines_res.get("deadlines", []),
                    "deadline_count": deadlines_res.get("count", 0),
                    "announcements": announcements_res.get("announcements", []),
                    "configured": deadlines_res.get("configured", True),
                }
                d_count = deadlines_res.get("count", 0)
                if d_count > 0:
                    hl = f"Classroom: {d_count} impending assignment deadline(s)."
                else:
                    hl = "Classroom: No overdue or impending deadlines."
                return data, hl
            except Exception as e:
                return {"error": str(e)}, None

        def _fetch_email():
            try:
                email_res = tool_read_unread_emails(limit=5)
                data = {
                    "unread_count": email_res.get("count", 0),
                    "emails": email_res.get("emails", []),
                    "configured": email_res.get("configured", True),
                }
                e_count = email_res.get("count", 0)
                if e_count > 0:
                    hl = f"Email: {e_count} unread message(s) in inbox."
                else:
                    hl = "Email: Inbox clean, no unread messages."
                return data, hl
            except Exception as e:
                return {"error": str(e)}, None

        def _fetch_messenger():
            try:
                msg_res = tool_get_class_messenger_updates(limit=5, filter_important=True)
                data = {
                    "group_name": msg_res.get("group_name", "Class Group"),
                    "important_count": msg_res.get("count", 0),
                    "updates": msg_res.get("updates", []),
                    "configured": msg_res.get("configured", True),
                }
                m_count = msg_res.get("count", 0)
                if m_count > 0:
                    hl = f"Messenger: {m_count} important notice(s) or schedule update(s)."
                else:
                    hl = "Messenger: No urgent class schedule changes or exam notices."
                return data, hl
            except Exception as e:
                return {"error": str(e)}, None

        def _fetch_weather():
            try:
                w_res = get_weather("Dhaka")
                hl = f"Weather: {w_res.get('summary_bn')}" if w_res.get("status") == "success" else None
                return w_res, hl
            except Exception as e:
                return {"error": str(e)}, None

        def _fetch_news():
            try:
                n_res = get_live_news("all", count=2)
                articles = n_res.get("articles", [])
                hl = f"Top Headline: {articles[0].get('title', '')}" if articles else None
                return n_res, hl
            except Exception as e:
                return {"error": str(e)}, None

        def _fetch_linkedin():
            try:
                li_res = tool_get_linkedin_status()
                data = {
                    "connected": li_res.get("connected", False),
                    "name": li_res.get("name", ""),
                    "configured": li_res.get("configured", True),
                }
                hl = f"LinkedIn: Connected as {li_res.get('name')}." if li_res.get("connected") else None
                return data, hl
            except Exception as e:
                return {"error": str(e)}, None

        def _fetch_system():
            try:
                import psutil
                battery = psutil.sensors_battery()
                data = {
                    "cpu_percent": psutil.cpu_percent(interval=0.1),
                    "battery": f"{battery.percent}%" if battery else "N/A",
                    "plugged": battery.power_plugged if battery else None,
                }
                hl = f"System: Battery at {battery.percent}%." if battery else None
                return data, hl
            except Exception:
                return {}, None

        tasks = [
            ("schedule", _fetch_schedule),
            ("classroom", _fetch_classroom),
            ("email", _fetch_email),
            ("messenger", _fetch_messenger),
            ("weather", _fetch_weather),
            ("news", _fetch_news),
            ("linkedin", _fetch_linkedin),
            ("system", _fetch_system),
        ]

        results = {}
        highlights = []
        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            futures = [(name, pool.submit(fn)) for name, fn in tasks]
            for name, fut in futures:
                data, hl = fut.result()
                results[name] = data
                if hl:
                    highlights.append(hl)

        schedule_data = results["schedule"]
        classroom_data = results["classroom"]
        email_data = results["email"]
        messenger_data = results["messenger"]
        weather_data = results["weather"]
        news_data = results["news"]
        linkedin_data = results["linkedin"]
        system_data = results["system"]

        return {
            "done": True,
            "timestamp": now_str,
            "highlights": highlights,
            "schedule": schedule_data,
            "classroom": classroom_data,
            "email": email_data,
            "messenger": messenger_data,
            "weather": weather_data,
            "news": news_data,
            "linkedin": linkedin_data,
            "system": system_data,
            "briefing_hint": (
                "Summarize these updates in warm, respectful Bengali addressing the user as 'আকা'. "
                "Highlight urgent items first (schedule changes, deadlines), then weather, email, and top news."
            ),
        }


_briefing_manager = BriefingManager()


def tool_get_all_today_updates(include_sources: str = "all") -> dict:
    """Analyze and aggregate all today's updates across Google Classroom, Email, Class Messenger, Routine, Weather, News, and PC status."""
    return _briefing_manager.collect_all_updates(include_sources=include_sources)
