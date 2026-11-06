# Technical Design: Class Messenger Group Monitor Tool for Project Jini

**Date:** 2026-11-06  
**Status:** Approved for Implementation  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Class Messenger Group Notice Extraction, Academic Priority Filtering, and Voice Briefing  

---

## 1. Overview & Objective

In university and college cohorts, class Messenger groups receive hundreds of casual messages, jokes, and discussions daily. Mixed within this noise are critical academic announcements:
- Routine and schedule changes ("কালকের ১০টার ক্লাস ১২টায় হবে")
- Exam & Quiz schedules ("Next Monday Midterm syllabus Chapter 1-3")
- Assignment & Lab report submission deadlines ("Lab report deadline extended to Sunday 11:59 PM")
- Meeting & Online class links (Google Meet, Zoom)
- Official notices from the Class Representative (CR) or Faculty

The **Class Messenger Group Monitor Tool** enables Jini to filter out the noise and provide the user with a concise, high-priority briefing of important updates in natural Bengali when asked:
- *"আমার ক্লাস মেসেঞ্জার গ্রুপে নতুন কোনো আপডেট আছে কি?"* (Is there any new update in my class Messenger group?)
- *"আজকের ক্লাসের কোনো নোটিশ বা রুটিন পরিবর্তন হয়েছে?"* (Any class notice or schedule change today?)
- *"মেসেঞ্জারে কোনো অ্যাসাইনমেন্ট বা পরীক্ষার খবর আছে?"* (Any assignment or exam news on Messenger?)

---

## 2. Architecture & Data Flow

```
                      +-----------------------------------+
                      |         User Voice / Hotkey       |
                      +-----------------+-----------------+
                                        |
                                        v
                      +-----------------+-----------------+
                      |     Jini Brain (Gemini 3.5 Flash) |
                      +-----------------+-----------------+
                                        |
       (Function Call: tool_get_class_messenger_updates / tool_summarize_announcements)
                                        |
                                        v
+---------------------------------------+---------------------------------------+
|                       tools/messenger_tool.py                                 |
|                                                                               |
|  1. Ingestion Engine:                                                         |
|     - Primary: Synced message feed (`data/messenger_feed.json` or .env)        |
|     - Secondary: Active Messenger window extraction / OCR fallback            |
|  2. Notice Classification & Scoring:                                          |
|     - Academic keywords (Bilingual: Bengali + English):                       |
|       [exam, test, quiz, midterm, routine, class, cancel, postpone,           |
|        assignment, lab, submission, deadline, notice, cr, meet.google, zoom]  |
|       [পরীক্ষা, ক্লাস, বাতিল, পেছানো, রুটিন, অ্যাসাইনমেন্ট, ল্যাব, নোটিশ]        |
|     - Priority threshold scoring (High, Medium, Normal)                       |
|  3. Summarizer:                                                               |
|     - Groups notices by date/urgency                                          |
|     - Extracts meeting URLs, deadlines, and subject names                     |
+---------------------------------------+---------------------------------------+
                                        |
                             (Structured JSON Result)
```

---

## 3. Tool Specifications

### 3.1 `tool_get_class_messenger_updates(limit: int = 5, filter_important: bool = True) -> dict`
- **Parameters:**
  - `limit`: Maximum number of messages/notices to return (default 5).
  - `filter_important`: If `True`, returns only messages scored as academic notices.
- **Returns:**
  ```json
  {
    "done": true,
    "group_name": "CSE 21 Batch Official",
    "total_checked": 25,
    "important_count": 2,
    "updates": [
      {
        "sender": "CR Tanvir",
        "timestamp": "Today 10:15 AM",
        "text": "Tomorrow's AI Lab will start at 2:00 PM instead of 10:00 AM in Room 402.",
        "category": "schedule_change",
        "priority": "HIGH",
        "links": []
      },
      {
        "sender": "CR Farhana",
        "timestamp": "Yesterday 8:30 PM",
        "text": "Assignment 2 deadline is Sunday night. Google Meet discussion: https://meet.google.com/abc-defg-hij",
        "category": "deadline",
        "priority": "HIGH",
        "links": ["https://meet.google.com/abc-defg-hij"]
      }
    ]
  }
  ```

### 3.2 `tool_summarize_messenger_announcements(group_name: str = "") -> dict`
- **Purpose:** Produces a high-level briefing digest suitable for Jini's speech output in conversational Bengali.

---

## 4. Setup & Onboarding (`tools/setup_messenger.py`)

A guided wizard for the user:
1. Configures `MESSENGER_GROUP_NAME` (e.g. "CSE 21 Batch Official").
2. Configures `MESSENGER_FEED_PATH` (defaults to `data/messenger_feed.json`).
3. Generates an initial sample dataset if no feed exists, allowing immediate out-of-the-box testing.
4. Performs a dry run test of the filter engine.
