"""Dynamic University Class Schedule & Real-Time Change Tracker for Project Jini.
Maintains the student's base university timetable (Stamford University CSE Batch 83B)
and cross-references announcements from Class Messenger groups & Google Classroom
to detect cancellations, postponements, room changes, and online class links in real-time.
"""
from __future__ import annotations

import os
import re
import json
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTINE_PATH = os.path.join(BASE_DIR, "data", "class_routine.json")

# Course alias mapping for intelligent matching against notices
COURSE_ALIASES = {
    "0611CSE327": ["mmes", "cse327", "327", "microprocessor", "embedded"],
    "0611CSE328": ["mmes sess", "cse328", "328", "mmes lab", "dld 4"],
    "0413CSE339": ["iom", "cse339", "339", "instrumentation", "measurement"],
    "0611CSE313": ["os", "cse313", "313", "operating system"],
    "0611CSE314": ["os sess", "cse314", "314", "os lab", "mcl d"],
    "0611CSE231": ["ds & algo", "algo", "algorithm", "cse231", "231", "ds"],
    "0611CSE232": ["ds & algo sess", "algo lab", "cse232", "232", "algo sessional", "mcl b"],
    "0223HUM311": ["eepp", "hum311", "311", "ethics", "economics"],
    "0541MATH327": ["nm", "math327", "numerical", "math"],
}

DAY_TRANSLATIONS = {
    "শনিবার": "Saturday",
    "রবিবার": "Sunday",
    "সোমবার": "Monday",
    "মঙ্গলবার": "Tuesday",
    "বুধবার": "Wednesday",
    "বৃহস্পতিবার": "Thursday",
    "শুক্রবার": "Friday",
}


class RoutineManager:
    """Manages Stamford University CSE Batch 83B routine and real-time notice cross-referencing."""

    def __init__(self, routine_path: str = ROUTINE_PATH):
        self.routine_path = routine_path
        self.data = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.routine_path):
            try:
                with open(self.routine_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def is_configured(self) -> bool:
        return bool(self.data and "schedule" in self.data)

    def resolve_day_name(self, target: str = "today") -> str:
        """Resolve 'today', 'tomorrow', or a day name into standard English Day string."""
        clean = target.strip().lower()
        now = datetime.now()

        if clean in ("today", "আজ", "আজকে", ""):
            return now.strftime("%A")
        if clean in ("tomorrow", "কাল", "কালকে", "আগামীকাল"):
            return (now + timedelta(days=1)).strftime("%A")

        # Check Bengali translations
        for bn_name, en_name in DAY_TRANSLATIONS.items():
            if bn_name in clean:
                return en_name

        # Check English names
        for day in ["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]:
            if day.lower() in clean:
                return day

        return now.strftime("%A")

    def get_classes_for_day(self, day_name: str) -> list[dict]:
        """Fetch regular timetable classes for given day."""
        schedule = self.data.get("schedule", {})
        classes = schedule.get(day_name, [])
        # Return copies with default status
        return [dict(c, status="SCHEDULED", note="") for c in classes]

    def cross_reference_changes(self, day_name: str, classes: list[dict]) -> tuple[list[dict], list[dict]]:
        """Cross-reference with recent notices from Messenger and Classroom."""
        notices = []

        # 1. Fetch Messenger notices
        try:
            from tools.messenger_tool import tool_get_class_messenger_updates
            m_res = tool_get_class_messenger_updates(limit=10, filter_important=False)
            if m_res.get("done"):
                notices.extend([u.get("text", "") for u in m_res.get("updates", [])])
        except Exception:
            pass

        # 2. Fetch Classroom announcements
        try:
            from tools.classroom_tool import tool_get_classroom_announcements
            c_res = tool_get_classroom_announcements(limit=5)
            if c_res.get("done"):
                notices.extend([a.get("text", "") for a in c_res.get("announcements", [])])
        except Exception:
            pass

        changes = []
        annotated_classes = [dict(c) for c in classes]

        for notice_text in notices:
            if not notice_text:
                continue
            notice_lower = notice_text.lower()

            # Check if this notice affects any class in today's routine
            for cls in annotated_classes:
                code = cls.get("code", "")
                aliases = COURSE_ALIASES.get(code, [cls.get("name", "").lower()])

                # Match course code or alias
                matched = any(alias in notice_lower for alias in aliases)
                if not matched and cls.get("faculty", "").lower() in notice_lower and cls.get("name", "").lower() in notice_lower:
                    matched = True

                if matched:
                    # Detect cancellation
                    if re.search(r"(cancel|বাতিল|স্থগিত|হবে না|off|postponed)", notice_lower):
                        cls["status"] = "CANCELLED"
                        change_info = {
                            "course": cls["name"],
                            "code": cls["code"],
                            "time": f"{cls['start']} - {cls['end']}",
                            "change": "CANCELLED / POSTPONED",
                            "evidence": notice_text[:120],
                        }
                        changes.append(change_info)

                    # Detect room change
                    elif re.search(r"(room|রুম)", notice_lower):
                        cls["status"] = "ROOM_CHANGED"
                        change_info = {
                            "course": cls["name"],
                            "code": cls["code"],
                            "change": "ROOM CHANGED",
                            "evidence": notice_text[:120],
                        }
                        changes.append(change_info)

                    # Detect online shift
                    elif re.search(r"(online|zoom|meet\.google)", notice_lower):
                        cls["status"] = "ONLINE"
                        change_info = {
                            "course": cls["name"],
                            "code": cls["code"],
                            "change": "MOVED ONLINE",
                            "evidence": notice_text[:120],
                        }
                        changes.append(change_info)

        return annotated_classes, changes

    def get_today_schedule(self, target: str = "today") -> dict:
        """Get full dynamic schedule for the requested day with all real-time changes applied."""
        day_name = self.resolve_day_name(target)
        base_classes = self.get_classes_for_day(day_name)
        annotated_classes, changes = self.cross_reference_changes(day_name, base_classes)

        is_off_day = len(base_classes) == 0

        # Construct conversational summary
        lines = []
        if is_off_day:
            summary = f"আকা, {day_name}বারে আপনার কোনো নির্ধারিত ক্লাস নেই। এটি ছুটির দিন।"
        else:
            class_bullets = []
            for c in annotated_classes:
                st = c["status"]
                stat_tag = ""
                if st == "CANCELLED":
                    stat_tag = " (স্থগিত/বাতিল)"
                elif st == "ONLINE":
                    stat_tag = " (অনলাইনে)"
                elif st == "ROOM_CHANGED":
                    stat_tag = " (রুম পরিবর্তন)"

                class_bullets.append(
                    f"{c['name']} ({c['start']}-{c['end']}, রুম: {c['room']}{stat_tag})"
                )

            summary = f"আকা, {day_name}বারে আপনার মোট {len(annotated_classes)}টি ক্লাস রয়েছে: {', '.join(class_bullets)}।"
            if changes:
                summary += f" নোটিশ অনুযায়ী {len(changes)}টি ক্লাসের পরিবর্তন শনাক্ত করা হয়েছে!"

        return {
            "done": True,
            "target_query": target,
            "day": day_name,
            "university": self.data.get("university", "Stamford University Bangladesh"),
            "batch": self.data.get("batch", "83B"),
            "is_off_day": is_off_day,
            "class_count": len(annotated_classes),
            "classes": annotated_classes,
            "changes_detected": changes,
            "summary_bn": summary,
        }


_routine_manager = RoutineManager()


def tool_get_today_class_schedule(day: str = "today") -> dict:
    """Get the student's Stamford CSE Batch 83B class routine for today or tomorrow, with any Messenger/Classroom changes applied."""
    return _routine_manager.get_today_schedule(target=day)


def tool_check_class_changes(day: str = "today") -> dict:
    """Check if any scheduled class has been cancelled, postponed, or moved to Google Meet/another room."""
    res = _routine_manager.get_today_schedule(target=day)
    return {
        "done": True,
        "day": res["day"],
        "has_changes": len(res["changes_detected"]) > 0,
        "changes": res["changes_detected"],
        "summary": res["summary_bn"],
    }
