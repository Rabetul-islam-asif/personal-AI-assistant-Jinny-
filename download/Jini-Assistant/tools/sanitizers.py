"""
Project Jini - Input Sanitization & Safety Guardians
Provides robust validation for applications, shell commands, and system control boundaries.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

APP_NAME_REGEX = re.compile(r"^[a-zA-Z0-9_\-\. ]+$")
DISALLOWED_SHELL_PATTERNS = [
    re.compile(r"\b(rmdir|rd)\s+/[sS]", re.IGNORECASE),
    re.compile(r"\bdel\s+/[fF]\s+/[sS]", re.IGNORECASE),
    re.compile(r"\bformat\s+[a-zA-Z]:", re.IGNORECASE),
    re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;", re.IGNORECASE),  # fork bomb
    re.compile(r"\b(rm|Remove-Item)\s+-[a-zA-Z]*r[a-zA-Z]*\b", re.IGNORECASE),
    re.compile(r"\b(Remove-Item|rm|del|erase|ri)\b.*(\b[cC]:|\bWindows\b|\bSystem32\b|/|\*)", re.IGNORECASE),
    re.compile(r"\b(Stop-Computer|Restart-Computer)\b", re.IGNORECASE),
    re.compile(r"\b(Invoke-Expression|iex)\b.*(DownloadString|irm|iwr|http)", re.IGNORECASE),
    re.compile(r"\b(bcdedit|diskpart)\b", re.IGNORECASE),
    re.compile(r"\bSet-ExecutionPolicy\s+(Unrestricted|Bypass)\b", re.IGNORECASE),
    re.compile(r"(?:^|\s)-(?:enc|encodedcommand)\b", re.IGNORECASE),
    re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b.*\s-(?:e|ec|en|enc[a-z]*)\b", re.IGNORECASE),
    re.compile(r"\b(?:Start-Process|saps|Stop-Process|spps|Invoke-Command|icm)\b", re.IGNORECASE),
    re.compile(r"\[\s*System\s*\.\s*(?:IO|Diagnostics\s*\.\s*Process)\b", re.IGNORECASE),
    re.compile(r"\breg(?:\.exe)?\s+delete\b", re.IGNORECASE),
    re.compile(
        r"\b(?:Clear-Content|Set-Content)\b.*(?:\b[a-zA-Z]:|\bWindows\b|\bSystem32\b|\bProgram\s+Files\b|\$env:|HK(?:LM|CU):)",
        re.IGNORECASE,
    ),
]


def sanitize_app_name(app_name: str) -> Optional[str]:
    """
    Validates application names to prevent shell injection and malicious binary names.
    Returns cleaned lowercase application name or None if invalid.
    """
    if not app_name or not isinstance(app_name, str):
        return None
    cleaned = app_name.strip().lower()
    if len(cleaned) > 64 or not APP_NAME_REGEX.fullmatch(cleaned):
        return None
    # Block path traversal and extension hijacking
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        return None
    # Strip any trailing .exe for clean passing
    if cleaned.endswith(".exe"):
        cleaned = cleaned[:-4].strip()
    return cleaned or None


def validate_shell_command(command: str) -> Tuple[bool, str]:
    """
    Validates PowerShell command string against dangerous catastrophic destruction patterns.
    Returns (is_safe, reason).
    """
    if not command or not isinstance(command, str):
        return False, "Command cannot be empty."
    if "\x00" in command:
        return False, "Command rejected: embedded null byte detected (destructive obfuscation)."
    cmd_clean = command.strip()
    # Normalize PowerShell backtick escapes, string concatenations, and whitespace
    cmd_deobf = cmd_clean.replace("`", "")
    cmd_deobf = re.sub(r"""(['"])\s*\+\s*\1""", "", cmd_deobf)
    cmd_deobf = re.sub(r"\s+", " ", cmd_deobf).strip()
    for candidate in (cmd_clean, cmd_deobf):
        for pattern in DISALLOWED_SHELL_PATTERNS:
            if pattern.search(candidate):
                return False, "Command matched high-risk destructive system wipe signature."
    return True, ""
