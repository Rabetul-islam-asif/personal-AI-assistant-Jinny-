#!/usr/bin/env python3
"""Pre-commit secret detection script for Project Jini.
Checks staged files for .env, API key patterns, and accidental credential commits.
"""
import re
import subprocess
import sys

SUSPICIOUS_PATTERNS = [
    (r"AIzaSy[A-Za-z0-9_-]{33}", "Google API Key"),
    (r"gsk_[A-Za-z0-9]{48,}", "Groq API Key"),
    (r"sk-or-v1-[a-f0-9]{64}", "OpenRouter API Key"),
    (r"xai-[A-Za-z0-9]{60,}", "xAI API Key"),
    (r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b", "Telegram Bot Token"),
    (r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----", "Private Key"),
]

BLOCKED_FILES = [
    ".env",
    ".jini_doctor_ok",
    "credentials_classroom.json",
    "token_classroom.json",
    "config.json",
]

BLOCKED_SUFFIXES = (".db", ".sqlite", ".sqlite3")


def main():
    # 1. Check staged file paths
    res = subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )
    if res.returncode != 0:
        return 0

    staged_files = [f.strip() for f in res.stdout.splitlines() if f.strip()]
    errors = []

    for f in staged_files:
        for b in BLOCKED_FILES:
            if f == b or f.endswith("/" + b) or f.endswith("\\" + b):
                errors.append(f"Blocked file staged: '{f}' must never be committed to Git.")
        if f.lower().endswith(BLOCKED_SUFFIXES) or (f.lower().endswith(".env") and not f.lower().endswith(".env.example")):
            errors.append(f"Blocked sensitive/database file staged: '{f}' must never be committed to Git.")

    # 2. Check diff content of staged files for secret patterns
    diff_res = subprocess.run(
        ["git", "diff", "--cached", "-U0"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )
    diff_text = diff_res.stdout or ""

    for line in diff_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            for pattern, name in SUSPICIOUS_PATTERNS:
                if re.search(pattern, line):
                    errors.append(f"Potential secret detected ({name}) in staged changes: {line[:40]}...")

    if errors:
        print("\n[ERROR] Pre-commit security check FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        print("\nPlease remove the sensitive data or untrack the file before committing.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
