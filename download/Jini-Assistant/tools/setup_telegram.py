"""Setup & Verification Wizard for Jini Mobile Bridge (Telegram Bot).
Validates bot credentials, auto-discovers master chat ID, and saves to .env.
"""
from __future__ import annotations

import os
import sys

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")


def verify_bot_token(token: str) -> dict:
    """Validate token with getMe endpoint."""
    url = f"https://api.telegram.org/bot{token.strip()}/getMe"
    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200 and resp.json().get("ok"):
            return {"valid": True, "data": resp.json().get("result", {})}
        return {"valid": False, "status_code": resp.status_code, "error": resp.text}
    except Exception as e:
        return {"valid": False, "error": str(e)}


def discover_chat_id(token: str) -> str | None:
    """Attempt to discover the master's chat ID from recent incoming updates."""
    url = f"https://api.telegram.org/bot{token.strip()}/getUpdates"
    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            updates = resp.json().get("result", [])
            for u in reversed(updates):
                msg = u.get("message", {}) or u.get("edited_message", {})
                chat = msg.get("chat", {})
                if chat.get("id"):
                    return str(chat["id"])
    except Exception:
        pass
    return None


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


def setup_telegram_credentials(
    bot_token: str,
    chat_id: str | None = None,
    env_path: str = ENV_PATH,
) -> bool:
    """Validate, auto-discover, and save Telegram bot credentials to .env."""
    token = bot_token.strip()
    if not token:
        print("[FAIL] Bot token cannot be empty.")
        return False

    print("Verifying token with Telegram API (getMe)...")
    ver = verify_bot_token(token)
    if not ver.get("valid"):
        print(f"[FAIL] Invalid Bot Token. Status: {ver.get('status_code')}, Details: {ver.get('error')}")
        return False

    bot_info = ver.get("data", {})
    bot_name = bot_info.get("first_name", "Bot")
    username = bot_info.get("username", "Unknown")
    print(f"[OK] Token valid! Connected to @{username} ({bot_name})")

    resolved_chat_id = (chat_id or "").strip()
    if not resolved_chat_id:
        print("Searching for your chat ID in recent messages...")
        detected = discover_chat_id(token)
        if detected:
            resolved_chat_id = detected
            print(f"[OK] Discovered your Chat ID: {resolved_chat_id}")
        else:
            print("Could not auto-detect Chat ID. (Please send /start to your bot on Telegram first).")
            return False

    update_env_file("TELEGRAM_BOT_TOKEN", token, path=env_path)
    update_env_file("TELEGRAM_CHAT_ID", resolved_chat_id, path=env_path)
    print(f"[OK] Saved TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to {env_path}")

    # Send a verification ping to user's phone
    try:
        send_url = f"https://api.telegram.org/bot{token}/sendMessage"
        greeting = (
            "🧞‍♂️ *জিনি আপনার ফোনের সাথে যুক্ত হয়েছে!*\n\n"
            "আকা, এখন থেকে যেকোনো ক্লাস বাতিল, ডেডলাইন নোটিশ বা ডেইল ব্রিফিং "
            "সরাসরি আপনার এই ফোনে চলে আসবে।"
        )
        requests.post(send_url, json={"chat_id": resolved_chat_id, "text": greeting, "parse_mode": "Markdown"}, timeout=10)
        print("[OK] Sent verification welcome message to your Telegram app!")
    except Exception as e:
        print(f"[NOTE] Could not send test greeting: {e}")

    return True


def main() -> int:
    print("=" * 64)
    print("PROJECT JINI - TELEGRAM MOBILE BRIDGE SETUP WIZARD")
    print("=" * 64)
    print("1. Open Telegram and search for @BotFather")
    print("2. Send /newbot and follow instructions to get your HTTP API Token")
    print("3. Start your newly created bot on Telegram by clicking 'Start' or sending '/start'")
    print("-" * 64)

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        token = input("Enter your Telegram Bot Token: ").strip()

    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not chat_id:
        chat_id_input = input("Enter your Telegram Chat ID (leave empty to auto-detect from /start message): ").strip()
        chat_id = chat_id_input if chat_id_input else None

    ok = setup_telegram_credentials(bot_token=token, chat_id=chat_id)
    if ok:
        print("\nTelegram Mobile Bridge successfully configured!")
        return 0
    else:
        print("\nSetup failed. Please check the steps above and try again.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
