"""Class Messenger Group Monitor Tool for Project Jini.
Provides intelligent academic notice filtering, schedule change detection,
and concise announcement digests from student cohort Messenger groups.
"""
from __future__ import annotations

import os
import re
import json

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DEFAULT_FEED_PATH = os.path.join(DATA_DIR, "messenger_feed.json")


def _load_env_fallback():
    for env_file in [
        os.path.join(BASE_DIR, ".env"),
        os.path.join(os.path.dirname(BASE_DIR), ".env"),
    ]:
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            k, v = line.split("=", 1)
                            k = k.strip()
                            v = v.strip().strip('"').strip("'")
                            if k not in os.environ:
                                os.environ[k] = v
            except Exception:
                pass

_load_env_fallback()


# Regular expression patterns for academic notice detection (Bilingual: Bengali + English)
EXAM_PATTERNS = re.compile(
    r"(exam|quiz|midterm|final|test|syllabus|marks|assessment|"
    r"পরীক্ষা|কুইজ|মিড|মিডটার্ম|ফাইনাল|সিলেবাস|মার্কস)",
    re.IGNORECASE,
)

SCHEDULE_PATTERNS = re.compile(
    r"(class|routine|schedule|room|postponed?|cancelled?|rescheduled?|delayed|online class|meet|zoom|"
    r"ক্লাস|রুটিন|রুম|সময়|টাইম|আজকে|কালকে|বাতিল|পেছানো|স্থগিত|হবে না|অনলাইন ক্লাস|মিট লিংক)",
    re.IGNORECASE,
)

ASSIGNMENT_PATTERNS = re.compile(
    r"(assignment|lab report|submission|deadline|due date|submit|project report|"
    r"অ্যাসাইনমেন্ট|ল্যাব|রিপোর্ট|জমা|ডেডলাইন|সাবমিট)",
    re.IGNORECASE,
)

OFFICIAL_PATTERNS = re.compile(
    r"(notice|announcement|attention|urgent|important|cr notice|faculty|"
    r"নোটিশ|ঘোষণা|জরুরি|মনোযোগ|সবাই শুনুন|সিআর)",
    re.IGNORECASE,
)

URL_REGEX = re.compile(
    r"https?://(?:[-\w.]|(?:%[\da-fA-F]{2}))+[^\s]*|meet\.google\.com/[a-zA-Z0-9-]+|zoom\.us/j/[0-9]+",
    re.IGNORECASE,
)


class MessengerManager:
    """Monitors class group chat feeds and classifies messages for academic significance."""

    def __init__(self, group_name: str | None = None, feed_path: str | None = None):
        self.group_name = (
            group_name
            if group_name is not None
            else os.environ.get("MESSENGER_GROUP_NAME", "Class Official Group")
        ).strip()
        self.feed_path = (
            feed_path
            if feed_path is not None
            else os.environ.get("MESSENGER_FEED_PATH", DEFAULT_FEED_PATH)
        ).strip()

    def is_configured(self) -> bool:
        """Returns True if a feed file exists or is designated."""
        return os.path.exists(self.feed_path)

    def extract_links(self, text: str) -> list[str]:
        """Extract URLs, Google Meet, or Zoom links from message text."""
        return URL_REGEX.findall(text)

    def classify_notice(self, text: str) -> tuple[bool, str, str]:
        """Classify a message into (is_important, category, priority).
        Categories: 'exam', 'schedule', 'assignment', 'notice', 'casual'.
        Priorities: 'HIGH', 'MEDIUM', 'NORMAL'.
        """
        if not text or len(text.strip()) < 3:
            return False, "casual", "NORMAL"

        t = text.strip()

        # Check for High-priority signals
        is_urgent = bool(re.search(r"(urgent|জরুরি|emergency|deadline|postponed|বাতিল|stipulated)", t, re.IGNORECASE))

        if EXAM_PATTERNS.search(t):
            return True, "exam", "HIGH"

        if ASSIGNMENT_PATTERNS.search(t):
            prio = "HIGH" if (is_urgent or "deadline" in t.lower() or "ডেডলাইন" in t) else "MEDIUM"
            return True, "assignment", prio

        if SCHEDULE_PATTERNS.search(t):
            prio = "HIGH" if (is_urgent or "cancel" in t.lower() or "বাতিল" in t or "postpone" in t.lower()) else "MEDIUM"
            return True, "schedule", prio

        if OFFICIAL_PATTERNS.search(t):
            return True, "notice", "HIGH" if is_urgent else "MEDIUM"

        return False, "casual", "NORMAL"

    def load_messages(self) -> list[dict]:
        """Load messages from the configured JSON feed."""
        if not os.path.exists(self.feed_path):
            return []
        try:
            with open(self.feed_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
                if isinstance(data, dict):
                    return data.get("messages", [])
        except Exception:
            pass
        return []

    def get_important_updates(self, limit: int = 5, filter_important: bool = True) -> list[dict]:
        """Retrieve classified important updates from the message feed."""
        messages = self.load_messages()
        results = []

        # Process messages in reverse chronological order
        for msg in reversed(messages):
            text = msg.get("text", "") or msg.get("content", "")
            is_imp, category, priority = self.classify_notice(text)

            if filter_important and not is_imp:
                continue

            links = self.extract_links(text)
            results.append({
                "sender": msg.get("sender", msg.get("sender_name", "Member")),
                "timestamp": msg.get("timestamp", msg.get("date", "Recent")),
                "text": text,
                "category": category,
                "priority": priority,
                "links": links,
            })
            if len(results) >= limit:
                break

        return results


_messenger_manager = MessengerManager()


def tool_get_class_messenger_updates(limit: int = 5, filter_important: bool = True) -> dict:
    """Retrieve important academic updates, class cancellations, deadlines, and links from class Messenger group."""
    if not _messenger_manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "group_name": _messenger_manager.group_name,
            "why": (
                "Class Messenger feed is not configured yet. "
                "Run 'tools/setup_messenger.py' to generate initial sample feed or set MESSENGER_FEED_PATH in .env."
            ),
        }

    updates = _messenger_manager.get_important_updates(limit=limit, filter_important=filter_important)
    return {
        "done": True,
        "group_name": _messenger_manager.group_name,
        "count": len(updates),
        "updates": updates,
        "note": f"Found {len(updates)} important updates from {_messenger_manager.group_name}.",
    }


def tool_summarize_messenger_announcements(group_name: str = "") -> dict:
    """Get a high-level briefing digest of the most recent critical class notices."""
    updates = _messenger_manager.get_important_updates(limit=4, filter_important=True)
    if not updates:
        if not _messenger_manager.is_configured():
            return {
                "done": False,
                "configured": False,
                "why": "Class Messenger feed is not set up. Run tools/setup_messenger.py to configure.",
            }
        return {
            "done": True,
            "group_name": _messenger_manager.group_name,
            "summary": "আপাতত আপনার ক্লাস মেসেঞ্জার গ্রুপে নতুন কোনো জরুরি নোটিশ বা রুটিন পরিবর্তন নেই।",
        }

    digest_lines = []
    for u in updates:
        digest_lines.append(f"- [{u['category'].upper()}] {u['sender']} ({u['timestamp']}): {u['text']}")

    return {
        "done": True,
        "group_name": _messenger_manager.group_name,
        "count": len(updates),
        "summary": "\n".join(digest_lines),
        "updates": updates,
    }
