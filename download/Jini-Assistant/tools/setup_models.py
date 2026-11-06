"""
Project Jini - Model Setup Wizard
Allows easy configuration and verification of free Groq and OpenRouter API keys in .env.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional
import requests

DEFAULT_ENV_PATH = Path(__file__).parent.parent / ".env"

def verify_groq_key(key: str) -> bool:
    """Verifies a Groq API key with a fast test ping."""
    if not key or not key.strip():
        return False
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {key.strip()}",
        "Content-Type": "application/json",
    }
    data = {
        "model": "llama-3.1-8b-instant",
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 5,
    }
    try:
        resp = requests.post(url, headers=headers, json=data, timeout=5)
        return resp.status_code == 200
    except Exception:
        return False

def verify_openrouter_key(key: str) -> bool:
    """Verifies an OpenRouter API key with a test ping."""
    if not key or not key.strip():
        return False
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/google/jini-assistant",
        "X-Title": "Jini Assistant",
    }
    data = {
        "model": "openrouter/free",
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 5,
    }
    try:
        resp = requests.post(url, headers=headers, json=data, timeout=8)
        return resp.status_code == 200
    except Exception:
        return False

def save_keys_to_env(
    env_path: Optional[str] = None,
    groq_key: Optional[str] = None,
    openrouter_key: Optional[str] = None,
) -> None:
    """Appends or updates GROQ_API_KEY and OPENROUTER_API_KEY in the specified .env file."""
    path = Path(env_path) if env_path else DEFAULT_ENV_PATH
    existing_lines = []
    if path.exists():
        existing_lines = path.read_text(encoding="utf-8").splitlines()

    new_lines = []
    groq_written = False
    openrouter_written = False

    for line in existing_lines:
        clean = line.strip()
        if clean.startswith("GROQ_API_KEY="):
            if groq_key:
                new_lines.append(f"GROQ_API_KEY={groq_key.strip()}")
                groq_written = True
            else:
                new_lines.append(line)
        elif clean.startswith("OPENROUTER_API_KEY="):
            if openrouter_key:
                new_lines.append(f"OPENROUTER_API_KEY={openrouter_key.strip()}")
                openrouter_written = True
            else:
                new_lines.append(line)
        else:
            new_lines.append(line)

    if groq_key and not groq_written:
        new_lines.append(f"GROQ_API_KEY={groq_key.strip()}")
    if openrouter_key and not openrouter_written:
        new_lines.append(f"OPENROUTER_API_KEY={openrouter_key.strip()}")

    path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

def main():
    print("=" * 60)
    print("PROJECT JINI - MULTI-MODEL SETUP WIZARD")
    print("Unlock 1,000+ Free Daily Queries with Groq & OpenRouter")
    print("=" * 60)

    # 1. Groq Setup
    print("\n1. Groq Cloud (Ultra-Fast 500+ tok/s Chat - 1,000 free req/day):")
    print("Get your free API key at: https://console.groq.com/keys")
    current_groq = os.environ.get("GROQ_API_KEY", "")
    if current_groq:
        print(f"Current GROQ_API_KEY: {current_groq[:8]}... (Configured)")
    groq_input = input("Enter GROQ_API_KEY (press Enter to skip): ").strip()
    if groq_input:
        print("Testing Groq key...")
        if verify_groq_key(groq_input):
            print("[PASS] Groq key verified successfully!")
            save_keys_to_env(groq_key=groq_input)
        else:
            print("[WARN] Groq key verification failed. Saved anyway.")
            save_keys_to_env(groq_key=groq_input)

    # 2. OpenRouter Setup
    print("\n2. OpenRouter (Free DeepSeek-R1 & Llama 70B - 200 free req/day):")
    print("Get your free API key at: https://openrouter.ai/settings/keys")
    current_or = os.environ.get("OPENROUTER_API_KEY", "")
    if current_or:
        print(f"Current OPENROUTER_API_KEY: {current_or[:8]}... (Configured)")
    or_input = input("Enter OPENROUTER_API_KEY (press Enter to skip): ").strip()
    if or_input:
        print("Testing OpenRouter key...")
        if verify_openrouter_key(or_input):
            print("[PASS] OpenRouter key verified successfully!")
            save_keys_to_env(openrouter_key=or_input)
        else:
            print("[WARN] OpenRouter key verification failed. Saved anyway.")
            save_keys_to_env(openrouter_key=or_input)

    print("\n[DONE] Model configuration complete! Jini is now multi-model enabled.")

if __name__ == "__main__":
    main()
