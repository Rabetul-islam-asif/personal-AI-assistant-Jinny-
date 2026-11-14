"""Jini Mobile Bridge (Telegram Remote Companion).
Enables remote phone notifications, instant class schedule change alerts,
and bidirectional command & conversation handling via Telegram Bot API.
"""
from __future__ import annotations

import io
import os
import threading
import time

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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


class TelegramBridge:
    """Manages Telegram Bot HTTPS interaction for Jini's mobile companion features."""

    BASE_URL = "https://api.telegram.org/bot"

    def __init__(self, bot_token: str | None = None, chat_id: str | None = None):
        self._use_env_token = bot_token is None
        self._use_env_chat_id = chat_id is None
        self._poll_thread = None
        self._update_offset = None
        self.bot_token = (
            bot_token if bot_token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")
        ).strip()
        self.chat_id = (
            chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "")
        ).strip()

    def _refresh_from_env(self):
        if self._use_env_token:
            self.bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if self._use_env_chat_id:
            self.chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    def is_configured(self) -> bool:
        """Returns True if bot token and master chat ID are present."""
        self._refresh_from_env()
        return bool(self.bot_token and self.chat_id)

    def _url(self, method: str) -> str:
        self._refresh_from_env()
        return f"{self.BASE_URL}{self.bot_token}/{method}"

    def send_message(self, text: str, parse_mode: str = "Markdown", target_chat_id: str | None = None) -> dict:
        """Send a message to the master's phone."""
        if not self.is_configured():
            return {
                "done": False,
                "configured": False,
                "why": "Telegram Bot is not configured yet. Run tools/setup_telegram.py to connect.",
            }

        chat_to = target_chat_id or self.chat_id
        payload = {
            "chat_id": chat_to,
            "text": text,
            "parse_mode": parse_mode,
        }

        try:
            resp = requests.post(self._url("sendMessage"), json=payload, timeout=12)
            if resp.status_code == 200:
                data = resp.json()
                msg_id = data.get("result", {}).get("message_id")
                return {"done": True, "message_id": msg_id, "chat_id": chat_to}
            return {
                "done": False,
                "status_code": resp.status_code,
                "error": resp.text,
                "why": f"Telegram API returned HTTP {resp.status_code}",
            }
        except Exception as e:
            return {"done": False, "error": str(e), "why": f"Network error: {e}"}

    def send_photo(self, photo_bytes: bytes, caption: str = "", target_chat_id: str | None = None) -> dict:
        """Send an image/screenshot to the master's phone."""
        if not self.is_configured():
            return {"done": False, "configured": False, "why": "Telegram not configured in .env"}

        chat_to = target_chat_id or self.chat_id
        files = {"photo": ("screenshot.png", photo_bytes, "image/png")}
        data = {"chat_id": chat_to, "caption": caption}

        try:
            resp = requests.post(self._url("sendPhoto"), data=data, files=files, timeout=20)
            if resp.status_code == 200:
                result = resp.json().get("result", {})
                return {"done": True, "message_id": result.get("message_id")}
            return {"done": False, "status_code": resp.status_code, "error": resp.text}
        except Exception as e:
            return {"done": False, "error": str(e)}

    def send_class_alert(self, course: str, change_type: str, details: str) -> dict:
        """Send high-priority class cancellation or schedule change notification."""
        alert_msg = (
            f"🚨 *জরুরি ক্লাস নোটিশ Alert!*\n\n"
            f"📚 *কোর্স:* {course}\n"
            f"⚠️ *পরিবর্তন:* {change_type}\n"
            f"📝 *বিবরণ:* {details}\n\n"
            f"— জিনি (আপনার পার্সোনাল অ্যাসিস্ট্যান্ট)"
        )
        return self.send_message(alert_msg)

    def send_daily_briefing(self) -> dict:
        """Fetch today's full briefing and send it to the master's phone."""
        try:
            from tools.briefing_tool import tool_get_all_today_updates
            data = tool_get_all_today_updates()
            highlights = "\n".join([f"• {h}" for h in data.get("highlights", [])])
            msg = (
                f"☀️ *আজকের সকালের ডেইল ব্রিফিং (Daily Briefing)*\n"
                f"📅 _{data.get('timestamp')}_\n\n"
                f"{highlights}\n\n"
                f"আপনার দিনটি শুভ হোক, আকা!"
            )
            return self.send_message(msg)
        except Exception as e:
            return {"done": False, "error": str(e)}

    def handle_command(self, cmd_text: str, sender_chat_id: int | str) -> str:
        """Process remote commands sent from smartphone."""
        self._refresh_from_env()
        # Security Guard: Only the master can control Jini
        if str(sender_chat_id).strip() != str(self.chat_id).strip():
            return "⛔ Unauthorized access. You are not registered as the master of this Jini instance."

        text = cmd_text.strip()
        cmd = text.split()[0].lower() if text else ""

        if cmd in ("/start", "/help"):
            return (
                "🧞‍♂️ *জিনি মোবাইল কমান্ড সেন্টারে স্বাগতম, আকা!*\n\n"
                "কমান্ডসমূহ:\n"
                "• `/routine` বা `/classes` - আজকের রুটিন ও ক্লাস পরিবর্তন\n"
                "• `/briefing` - আজকের সকল আপডেট (ক্লাস, ইমেইল, নোটিশ)\n"
                "• `/status` - পিসির ব্যাটারি ও সিপিইউ স্ট্যাটাস\n"
                "• `/screenshot` - পিসির স্ক্রিনশট দেখুন\n"
                "• `/lock` - দূর থেকে পিসি লক করুন\n\n"
                "অথবা যেকোনো সাধারণ প্রশ্ন বাংলায় লিখুন!"
            )

        if cmd in ("/routine", "/classes", "routine", "classes"):
            try:
                from tools.routine_tool import tool_get_today_class_schedule
                res = tool_get_today_class_schedule(day="today")
                return f"📚 *আজকের ক্লাস রুটিন ({res.get('day')}):*\n\n{res.get('summary_bn')}"
            except Exception as e:
                return f"রুটিন লোড করতে ত্রুটি: {e}"

        if cmd in ("/briefing", "briefing"):
            self.send_daily_briefing()
            return "✅ আপনার ফোনে আজকের সম্পূর্ণ ব্রিফিং পাঠিয়ে দেওয়া হয়েছে, আকা!"

        if cmd in ("/status", "status"):
            try:
                import psutil
                b = psutil.sensors_battery()
                bat_str = f"{b.percent}%" + (" (Charging)" if b.power_plugged else "") if b else "N/A"
                cpu = psutil.cpu_percent(interval=0.2)
                mem = psutil.virtual_memory().percent
                return (
                    f"🖥️ *পিসি হার্ডওয়্যার স্ট্যাটাস:*\n"
                    f"• ব্যাটারি: {bat_str}\n"
                    f"• CPU ব্যবহার: {cpu}%\n"
                    f"• RAM ব্যবহার: {mem}%"
                )
            except Exception as e:
                return f"স্ট্যাটাস রিড করতে ত্রুটি: {e}"

        if cmd in ("/screenshot", "screenshot"):
            try:
                import pyautogui
                buf = io.BytesIO()
                im = pyautogui.screenshot()
                im.save(buf, format="PNG")
                self.send_photo(buf.getvalue(), caption="🖥️ ডেস্কটপের লাইভ স্ক্রিনশট")
                return "✅ স্ক্রিনশট পাঠানো হয়েছে!"
            except Exception as e:
                return f"স্ক্রিনশট নিতে ত্রুটি: {e}"

        if cmd in ("/lock", "lock"):
            os.system("rundll32.exe user32.dll,LockWorkStation")
            return "🔒 আপনার পিসি সফলভাবে লক করা হয়েছে, আকা!"

        # General inquiry routed to Brain
        try:
            import jini_assistant
            brain = jini_assistant.Brain(
                tools=getattr(jini_assistant, "TOOLS", None),
                tool_functions=getattr(jini_assistant, "TOOL_FUNCTIONS", None),
            )
            reply = brain.ask(text, lambda t: None, lambda **k: None)
            return reply or "আকা, আমি বিষয়টি বুঝতে পেরেছি।"
        except Exception:
            return f"আকা, আপনার বার্তা গৃহীত হয়েছে: '{text}'"

    def start_polling(self, stop_event: threading.Event | None = None) -> bool:
        """Start background daemon poller for incoming Telegram commands."""
        if not self.is_configured():
            return False
        if self._poll_thread is not None and self._poll_thread.is_alive():
            return True

        def _poll_loop():
            while not (stop_event and stop_event.is_set()):
                if not self.is_configured():
                    if stop_event:
                        stop_event.wait(10)
                    else:
                        time.sleep(10)
                    continue
                try:
                    params: dict[str, object] = {"timeout": 20}
                    if self._update_offset is not None:
                        params["offset"] = self._update_offset
                    resp = requests.get(self._url("getUpdates"), params=params, timeout=25)
                    if resp.status_code == 200:
                        data = resp.json()
                        for upd in data.get("result", []):
                            uid = upd.get("update_id")
                            if isinstance(uid, int):
                                self._update_offset = uid + 1
                            msg = upd.get("message") or upd.get("edited_message") or {}
                            text = (msg.get("text") or "").strip()
                            sender_id = (msg.get("chat") or {}).get("id")
                            if text and sender_id is not None:
                                reply = self.handle_command(text, sender_id)
                                if reply:
                                    self.send_message(reply, target_chat_id=str(sender_id))
                except Exception:
                    if stop_event:
                        stop_event.wait(5)
                    else:
                        time.sleep(5)

        self._poll_thread = threading.Thread(target=_poll_loop, daemon=True, name="TelegramPoller")
        self._poll_thread.start()
        return True


_telegram_bridge = TelegramBridge()


def tool_send_telegram_message(message: str) -> dict:
    """Send a notification message directly to the master's smartphone via Telegram."""
    if not message:
        return {"done": False, "why": "Message cannot be empty."}
    return _telegram_bridge.send_message(message)


def tool_get_telegram_status() -> dict:
    """Check Telegram Mobile Bridge connection status."""
    return {
        "connected": _telegram_bridge.is_configured(),
        "chat_id": _telegram_bridge.chat_id if _telegram_bridge.is_configured() else None,
        "note": "Telegram Mobile Bridge active" if _telegram_bridge.is_configured() else "Run tools/setup_telegram.py to connect",
    }
