# Technical Design: Jini Mobile Bridge (Telegram Remote Companion)

**Date:** 2026-11-06  
**Status:** Approved for Implementation  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Remote Mobile Access, Instant Phone Alerts, and Bi-directional Assistant Control via Telegram Bot  

---

## 1. Overview & Objective

When the user is away from their desktop PC (e.g., commuting on the bus to Stamford University, attending classes, or studying in the library), Jini should still be accessible.

The **Jini Mobile Bridge** enables:
1. **Remote Phone Alerts**: Instant push notifications when class cancellations, room changes, or urgent Google Classroom announcements occur.
2. **Morning Briefing Push**: Automatically sending the student's daily routine, unread emails, and class schedule to their phone.
3. **Bi-directional Remote Commands**:
   - `/routine` or `/briefing`: Today's classes, rooms, and detected changes.
   - `/status`: PC hardware status (Battery, CPU, Memory).
   - `/screenshot`: Live desktop screenshot sent to phone.
   - `/lock`: Remote PC lock.
   - Any natural conversation: Routed directly through Jini's Gemini brain, returning answers in warm Bengali.

---

## 2. Architecture & Data Flow

```
+-------------------------------------------------------------+
|                      User's Smartphone                      |
|                  (Telegram App on iOS/Android)              |
+------------------------------+------------------------------+
                               |
                   (Telegram Bot HTTPS API)
                               |
                               v
+-------------------------------------------------------------+
|                  tools/telegram_bridge.py                   |
|                                                             |
|  1. Configuration: Reads TELEGRAM_BOT_TOKEN &               |
|     TELEGRAM_CHAT_ID from .env                              |
|  2. Security Filter: Rejects any message where              |
|     update.chat.id != TELEGRAM_CHAT_ID                      |
|  3. Long-Polling Engine: Uses https://api.telegram.org      |
|     without open ports or firewall configuration            |
|  4. Action Handlers:                                        |
|     - /routine -> tools.routine_tool.get_today_schedule()    |
|     - /status  -> tools.briefing_tool / psutil              |
|     - /screenshot -> pyautogui capture & sendPhoto          |
|     - Text query -> jini_assistant.Brain.ask()             |
+-------------------------------------------------------------+
```

---

## 3. Tool & Bridge Specifications

### 3.1 `TelegramBridge` Class
- `is_configured() -> bool`: Verifies `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID`.
- `send_message(text: str) -> dict`: Sends text message to master's phone.
- `send_photo(image_bytes: bytes, caption: str) -> dict`: Sends screenshot to master's phone.
- `send_daily_briefing() -> dict`: Pulls full daily briefing and pushes to phone.
- `send_class_alert(course: str, change_type: str, details: str) -> dict`: Pushes instant class cancellation / room change warning.
- `process_update(update: dict) -> str`: Executes incoming commands from master's phone.

### 3.2 Tools for Jini Brain
- `tool_send_telegram_message(message: str) -> dict`: Allows Jini to send messages to the user's phone via voice ("আমার ফোনে মেসেজ পাঠিয়ে দাও...").
- `tool_get_telegram_status() -> dict`: Checks Telegram connection status.

---

## 4. Setup & Onboarding (`tools/setup_telegram.py`)

A guided onboarding wizard:
1. Explains how to create a bot via `@BotFather` and retrieve the API token.
2. Prompts user to send `/start` to the bot to automatically detect their `TELEGRAM_CHAT_ID`.
3. Stores `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`.
4. Sends a verification test ping to the user's phone.
