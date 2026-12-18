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
    re.compile(
        r"\b(?:curl|wget)(?:\.exe)?\b[^\r\n]*?(?:\||>\()\s*(?:[({]\s*)*(?:[^\s|;&()]*[/\\])?(?:(?:ba|z|da|k|a|c|tc|mk|ya)?sh|fish|powershell(?:\.exe)?|pwsh(?:\.exe)?|python[0-9.]*|perl[0-9.]*|ruby|node(?:js)?|php[0-9.]*|env\b|xargs\b)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:ba|z|da|k|a|c|tc|mk|ya)?sh\b[^;&|\r\n]*?(?:\$\(|<\(|`)\s*(?:curl|wget)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b[^\r\n]*?\|\s*(?:iex|Invoke-Expression)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:icacls|takeown)(?:\.exe)?\b[^\r\n]*?(?:\b[cC]:[\\/]|Windows\b|System32\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:Set|Add)-MpPreference\b[^;&|\r\n]*?\s[-/–—―](?:Disable\w*+|Exclusion\w*+)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:sc|net)(?:\.exe)?\s+(?:stop|config|delete)\s+windefend\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"&\s*\(\s*\[scriptblock\]::Create\s*\(",
        re.IGNORECASE,
    ),
]

_INVISIBLE_MARKS_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f"
    r"\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]"
)
_CMD_CARET_RE = re.compile(r"(?<![\"'/])\^")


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


def _deobfuscate_candidates(text: str) -> Tuple[str, ...]:
    raw = text.strip()
    no_marks = _INVISIBLE_MARKS_RE.sub("", raw)
    no_backtick = no_marks.replace("`", "")
    no_concat = re.sub(r"""(['"])\s*\+\s*\1""", "", no_backtick)
    collapsed = re.sub(r"\s+", " ", no_concat).strip()
    no_caret = _CMD_CARET_RE.sub("", collapsed)
    return tuple(dict.fromkeys((raw, no_marks, collapsed, no_caret)))


def is_dangerous_shell_text(text: str) -> Tuple[bool, str]:
    """Return (True, reason) when text matches a hard-deny destructive or remote-exec shell pattern."""
    if not text or not isinstance(text, str):
        return False, ""
    if "\x00" in text:
        return True, "Command rejected: embedded null byte detected (destructive obfuscation)."
    for candidate in _deobfuscate_candidates(text):
        for pattern in DISALLOWED_SHELL_PATTERNS:
            if pattern.search(candidate):
                return True, "Command matched high-risk destructive system wipe or remote-execution signature."
    return False, ""


def validate_shell_command(command: str) -> Tuple[bool, str]:
    """
    Validates PowerShell command string against dangerous catastrophic destruction patterns.
    Returns (is_safe, reason).
    """
    if not command or not isinstance(command, str):
        return False, "Command cannot be empty."
    dangerous, reason = is_dangerous_shell_text(command)
    if dangerous:
        return False, reason
    return True, ""
