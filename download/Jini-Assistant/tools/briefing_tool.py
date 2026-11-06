"""Daily Briefing & Multi-Channel Update Aggregator for Project Jini.
Simultaneously queries and synthesizes updates across Google Classroom,
Unread Emails, Class Messenger Group Notices, LinkedIn, System Status,
and Live Internet Sensory Data (Dhaka Weather & Top Headlines).
"""
from __future__ import annotations

import os
import time
from datetime import datetime

try:
    from tools.classroom_tool import (
        tool_check_classroom_deadlines,
        tool_get_classroom_announcements,
    )
except Exception:
    tool_check_classroom_deadlines = lambda: {"done": False, "configured": False}
    tool_get_classroom_announcements = lambda limit=3: {"done": False, "configured": False}

try:
    from tools.email_tool import tool_read_unread_emails
except Exception:
    tool_read_unread_emails = lambda limit=5: {"done": False, "configured": False}

try:
    from tools.messenger_tool import tool_get_class_messenger_updates
except Exception:
    tool_get_class_messenger_updates = lambda limit=5, filter_important=True: {"done": False, "configured": False}

try:
    from tools.linkedin_tool import tool_get_linkedin_status
except Exception:
    tool_get_linkedin_status = lambda: {"connected": False, "configured": False}

try:
    from tools.routine_tool import tool_get_today_class_schedule
except Exception:
    tool_get_today_class_schedule = lambda day="today": {"done": False}

try:
    from tools.internet_tool import get_weather, get_live_news
except Exception:
    get_weather = lambda city="Dhaka": {"status": "error"}
    get_live_news = lambda category="all", count=2: {"status": "error"}


class BriefingManager:
    """Aggregates multi-channel notifications and produces unified briefing data."""

    def collect_all_updates(self, include_sources: str = "all") -> dict:
        now_str = datetime.now().strftime("%A, %d %B %Y, %I:%M %p")
        highlights = []

        # 0. University Class Routine & Dynamic Changes
        schedule_data = {}
        try:
            sched_res = tool_get_today_class_schedule(day="today")
            schedule_data = {
                "day": sched_res.get("day"),
                "is_off_day": sched_res.get("is_off_day", False),
                "class_count": sched_res.get("class_count", 0),
                "classes": sched_res.get("classes", []),
                "changes_detected": sched_res.get("changes_detected", []),
                "summary": sched_res.get("summary_bn", ""),
            }
            if sched_res.get("is_off_day"):
                highlights.append(f"University: Today ({sched_res.get('day')}) is an off day / no classes scheduled.")
            else:
                c_count = sched_res.get("class_count", 0)
                changes_count = len(sched_res.get("changes_detected", []))
                ch_note = f" (Notice: {changes_count} change/cancellation detected!)" if changes_count > 0 else ""
                highlights.append(f"University: {c_count} classes scheduled today{ch_note}.")
        except Exception as e:
            schedule_data = {"error": str(e)}

        # 1. Google Classroom
        classroom_data = {}
        try:
            deadlines_res = tool_check_classroom_deadlines()
            announcements_res = tool_get_classroom_announcements(limit=3)
            classroom_data = {
                "deadlines": deadlines_res.get("deadlines", []),
                "deadline_count": deadlines_res.get("count", 0),
                "announcements": announcements_res.get("announcements", []),
                "configured": deadlines_res.get("configured", True),
            }
            d_count = deadlines_res.get("count", 0)
            if d_count > 0:
                highlights.append(f"Classroom: {d_count} impending assignment deadline(s).")
            else:
                highlights.append("Classroom: No overdue or impending deadlines.")
        except Exception as e:
            classroom_data = {"error": str(e)}

        # 2. Email Inbox
        email_data = {}
        try:
            email_res = tool_read_unread_emails(limit=5)
            email_data = {
                "unread_count": email_res.get("count", 0),
                "emails": email_res.get("emails", []),
                "configured": email_res.get("configured", True),
            }
            e_count = email_res.get("count", 0)
            if e_count > 0:
                highlights.append(f"Email: {e_count} unread message(s) in inbox.")
            else:
                highlights.append("Email: Inbox clean, no unread messages.")
        except Exception as e:
            email_data = {"error": str(e)}

        # 3. Class Messenger Group
        messenger_data = {}
        try:
            msg_res = tool_get_class_messenger_updates(limit=5, filter_important=True)
            messenger_data = {
                "group_name": msg_res.get("group_name", "Class Group"),
                "important_count": msg_res.get("count", 0),
                "updates": msg_res.get("updates", []),
                "configured": msg_res.get("configured", True),
            }
            m_count = msg_res.get("count", 0)
            if m_count > 0:
                highlights.append(f"Messenger: {m_count} important notice(s) or schedule update(s).")
            else:
                highlights.append("Messenger: No urgent class schedule changes or exam notices.")
        except Exception as e:
            messenger_data = {"error": str(e)}

        # 4. Live Weather (Dhaka)
        weather_data = {}
        try:
            w_res = get_weather("Dhaka")
            weather_data = w_res
            if w_res.get("status") == "success":
                highlights.append(f"Weather: {w_res.get('summary_bn')}")
        except Exception as e:
            weather_data = {"error": str(e)}

        # 5. Live Headlines (Top News)
        news_data = {}
        try:
            n_res = get_live_news("all", count=2)
            news_data = n_res
            articles = n_res.get("articles", [])
            if articles:
                highlights.append(f"Top Headline: {articles[0].get('title', '')}")
        except Exception as e:
            news_data = {"error": str(e)}

        # 6. LinkedIn Status
        linkedin_data = {}
        try:
            li_res = tool_get_linkedin_status()
            linkedin_data = {
                "connected": li_res.get("connected", False),
                "name": li_res.get("name", ""),
                "configured": li_res.get("configured", True),
            }
            if li_res.get("connected"):
                highlights.append(f"LinkedIn: Connected as {li_res.get('name')}.")
        except Exception as e:
            linkedin_data = {"error": str(e)}

        # 7. System Health
        system_data = {}
        try:
            import psutil
            battery = psutil.sensors_battery()
            system_data = {
                "cpu_percent": psutil.cpu_percent(interval=0.1),
                "battery": f"{battery.percent}%" if battery else "N/A",
                "plugged": battery.power_plugged if battery else None,
            }
            if battery:
                highlights.append(f"System: Battery at {battery.percent}%.")
        except Exception:
            pass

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
