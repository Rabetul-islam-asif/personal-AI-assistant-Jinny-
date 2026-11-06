"""Setup & Configuration Wizard for Class Messenger Group Monitor in Project Jini.
Configures class cohort group details and seeds initial test notices.
"""
from __future__ import annotations

import os
import sys
import json

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DEFAULT_FEED_PATH = os.path.join(DATA_DIR, "messenger_feed.json")
ENV_PATH = os.path.join(BASE_DIR, ".env")


SAMPLE_NOTICES = [
    {
        "sender": "CR Farhan",
        "timestamp": "Today 09:30 AM",
        "text": "জরুরি নোটিশ: কালকের আর্কিটেকচার ক্লাস সকাল ১০টার পরিবর্তে দুপুর ২টায় রুম ৪০২-এ হবে।",
    },
    {
        "sender": "Tanvir",
        "timestamp": "Today 09:32 AM",
        "text": "Shobai lab report ki print kora lagbe?",
    },
    {
        "sender": "CR Nadia",
        "timestamp": "Today 10:15 AM",
        "text": "Assignment 2 submission deadline extended to Sunday 11:59 PM. Submit via Google Classroom.",
    },
    {
        "sender": "CR Farhan",
        "timestamp": "Yesterday 08:00 PM",
        "text": "Next Wednesday Midterm Quiz on Chapters 1 to 4. Online review session: https://meet.google.com/xyz-abcd-efg",
    },
    {
        "sender": "Shakil",
        "timestamp": "Yesterday 08:05 PM",
        "text": "bhai keu syllabus er slide share koro",
    },
]


def update_env_file(key: str, value: str, path: str = ENV_PATH) -> None:
    """Set or update key-value pair in .env file."""
    lines = []
    found = False
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()

    new_lines = []
    for line in lines:
        if line.strip().startswith(f"{key}="):
            new_lines.append(f"{key}={value}\n")
            found = True
        else:
            new_lines.append(line)

    if not found:
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines.append("\n")
        new_lines.append(f"{key}={value}\n")

    with open(path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)


def setup_messenger_feed(
    group_name: str = "Class Official Group",
    feed_path: str = DEFAULT_FEED_PATH,
    generate_sample: bool = True,
    env_path: str = ENV_PATH,
) -> bool:
    """Set up the Messenger group feed configuration and seed initial sample data if requested."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(feed_path)), exist_ok=True)
        update_env_file("MESSENGER_GROUP_NAME", group_name.strip(), path=env_path)
        update_env_file("MESSENGER_FEED_PATH", feed_path.strip(), path=env_path)

        if generate_sample and not os.path.exists(feed_path):
            with open(feed_path, "w", encoding="utf-8") as f:
                json.dump(SAMPLE_NOTICES, f, ensure_ascii=False, indent=2)
            print(f"[OK] Generated sample class notices in: {feed_path}")

        print(f"[OK] Configured MESSENGER_GROUP_NAME='{group_name}'")
        print(f"[OK] Configured MESSENGER_FEED_PATH='{feed_path}'")
        return True
    except Exception as e:
        print(f"[FAIL] Setup failed: {e}")
        return False


def main() -> int:
    print("=" * 64)
    print("PROJECT JINI - CLASS MESSENGER GROUP SETUP WIZARD")
    print("=" * 64)
    print("Configure your student cohort group name and notice sync path.")
    print("-" * 64)

    group_name = input("Enter your Class Group Name [default: CSE Class Official]: ").strip()
    if not group_name:
        group_name = "CSE Class Official"

    feed_path = input(f"Enter feed path [default: {DEFAULT_FEED_PATH}]: ").strip()
    if not feed_path:
        feed_path = DEFAULT_FEED_PATH

    ok = setup_messenger_feed(group_name=group_name, feed_path=feed_path, generate_sample=True)
    if ok:
        print("\nClass Messenger Monitor successfully configured! Jini can now brief you on class notices.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
