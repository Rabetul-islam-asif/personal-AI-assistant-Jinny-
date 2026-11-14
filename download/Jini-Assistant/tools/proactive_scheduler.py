"""Proactive Background Scheduler & Class Departure Sentinel for Project Jini.
Monitors the student's timetable and sounds timely departure alarms before classes,
delivers evening assignment deadline checks, and fires custom voice reminders.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ProactiveScheduler:
    """Manages proactive class departure warnings, morning alarms, and custom voice reminders."""

    def __init__(self):
        self.reminders: list[dict] = []
        self.alerted_classes_today: set[str] = set()
        self.last_check_date = datetime.now().strftime("%Y-%m-%d")

    def _reset_daily_state(self):
        current_date = datetime.now().strftime("%Y-%m-%d")
        if current_date != self.last_check_date:
            self.alerted_classes_today.clear()
            self.last_check_date = current_date

    def add_reminder(self, time_str: str, message: str) -> dict:
        """Add a custom reminder for today. Format: HH:MM (24-hour)."""
        clean_time = time_str.strip()
        # Strict validation of 24-hour HH:MM
        try:
            parts = clean_time.split(":")
            if len(parts) != 2:
                raise ValueError("Expected HH:MM")
            h, m = int(parts[0]), int(parts[1])
            if not (0 <= h <= 23 and 0 <= m <= 59):
                raise ValueError("Hour or minute out of range")
            clean_time = f"{h:02d}:{m:02d}"
        except Exception:
            return {"done": False, "why": "Invalid time format. Please provide HH:MM (00:00-23:59)."}

        reminder_obj = {
            "id": f"rem_{int(time.time())}",
            "time": clean_time,
            "message": message.strip(),
            "fired": False,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        self.reminders.append(reminder_obj)
        return {
            "done": True,
            "time": clean_time,
            "message": message.strip(),
            "summary": f"আকা, আমি ঘড়িতে {clean_time} মিনিটে রিমাইন্ডার সেট করে রেখেছি: '{message.strip()}'!",
        }

    def get_reminders(self) -> list[dict]:
        """Return all active reminders."""
        return [r for r in self.reminders if not r.get("fired")]

    def check_departure_alerts(self, window_minutes: int = 50) -> list[dict]:
        """Check if any scheduled class is starting within ~40 to 50 minutes."""
        self._reset_daily_state()
        now = datetime.now()
        alerts = []

        try:
            from tools.routine_tool import tool_get_today_class_schedule
            res = tool_get_today_class_schedule(day="today")
            if res.get("is_off_day") or not res.get("classes"):
                return []

            for cls in res.get("classes", []):
                # Ignore cancelled classes
                if cls.get("status") == "CANCELLED":
                    continue

                cls_key = f"{cls.get('code')}_{cls.get('start')}"
                if cls_key in self.alerted_classes_today:
                    continue

                start_str = cls.get("start", "")
                if ":" not in start_str:
                    continue

                try:
                    h, m = map(int, start_str.split(":"))
                    class_time = now.replace(hour=h, minute=m, second=0, microsecond=0)
                    if class_time < now - timedelta(hours=6):
                        class_time += timedelta(days=1)
                    diff_minutes = (class_time - now).total_seconds() / 60.0

                    # If between 35 and 55 minutes remaining (approx 45 minutes before class)
                    if 35 <= diff_minutes <= 55:
                        self.alerted_classes_today.add(cls_key)
                        alert_msg = (
                            f"আকা, {cls.get('start')} এ আপনার {cls.get('name')} ক্লাস রয়েছে "
                            f"(রুম: {cls.get('room')})। এখন রওনা হওয়ার মোক্ষম সময়!"
                        )
                        alerts.append({
                            "type": "class_departure",
                            "course": cls.get("name"),
                            "room": cls.get("room"),
                            "start_time": cls.get("start"),
                            "minutes_left": int(diff_minutes),
                            "message": alert_msg,
                        })

                        # Trigger Telegram alert if bridge is configured
                        try:
                            from tools.telegram_bridge import _telegram_bridge
                            if _telegram_bridge.is_configured():
                                _telegram_bridge.send_class_alert(
                                    course=cls.get("name"),
                                    change_type="রওনা হওয়ার সময় হয়েছে (Class Departure)",
                                    details=f"শুরু: {cls.get('start')} | রুম: {cls.get('room')}",
                                )
                        except Exception:
                            pass
                except Exception:
                    continue
        except Exception:
            pass

        return alerts

    def check_due_reminders(self) -> list[dict]:
        """Check if any custom reminders are due right now."""
        now_hm = datetime.now().strftime("%H:%M")
        due = []
        for r in self.reminders:
            if not r.get("fired") and r.get("time") == now_hm:
                r["fired"] = True
                due.append(r)
                # Send to Telegram
                try:
                    from tools.telegram_bridge import _telegram_bridge
                    if _telegram_bridge.is_configured():
                        _telegram_bridge.send_message(f"⏰ *রিমাইন্ডার Alert (আকা):*\n\n{r.get('message')}")
                except Exception:
                    pass
        return due


_scheduler = ProactiveScheduler()


def tool_set_voice_reminder(time_hh_mm: str, reminder_message: str) -> dict:
    """Set a voice and mobile alarm/reminder for a specific time today (HH:MM)."""
    return _scheduler.add_reminder(time_str=time_hh_mm, message=reminder_message)


def tool_get_active_reminders() -> dict:
    """Retrieve all pending reminders set for today."""
    reminders = _scheduler.get_reminders()
    return {
        "done": True,
        "count": len(reminders),
        "reminders": reminders,
        "note": f"Currently {len(reminders)} active reminders.",
    }


def tool_check_upcoming_departure_alerts() -> dict:
    """Check if any university classes require immediate departure."""
    alerts = _scheduler.check_departure_alerts()
    return {
        "done": True,
        "has_alert": len(alerts) > 0,
        "alerts": alerts,
    }
