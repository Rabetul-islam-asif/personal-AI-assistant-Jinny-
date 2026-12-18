"""Secret redaction for logs, HTTP errors, UI banners, and ModelManager diagnostics."""

from __future__ import annotations

import os
import re
import urllib.request
from typing import Iterable, Sequence
from urllib.parse import unquote, urlsplit

MARK = "[redacted]"
MAX_SCAN = 64 * 1024
_MIN_SECRET_LEN = 8
_SECRET_SUFFIXES = ("_API_KEY", "_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_AUTH_SCHEMES = (
    r"(?:Token|ApiKey|API-Key|OAuth|Digest|Negotiate|Hawk|Mutual|HOBA"
    r"|MAC|HMAC|AWS4-HMAC-SHA256|SCRAM-SHA-[0-9]+)"
)


def _scrub_url_credentials(match: re.Match[str]) -> str:
    tok = match.group(0)
    start = tok.find("://")
    if start < 0:
        return tok
    at = tok.rfind("@")
    if at < start + 3:
        return tok
    return tok[: start + 3] + MARK + tok[at:]


_TOKEN_RE = re.compile(r"\S+")

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=\-]{6,}", re.I), r"\1 " + MARK),
    (re.compile(r"(authorization\"?\s*[:=]\s*\"?" + _AUTH_SCHEMES + r"\s+)[^\s\"',;&}]{6,}", re.I), r"\1" + MARK),
    (
        re.compile(
            r"(authorization\"?\s*[:=]\s*\"?)(?!\s*(?:(?:Bearer|Basic)|" + _AUTH_SCHEMES + r")\b)[^\r\n\"']+",
            re.I,
        ),
        r"\1" + MARK,
    ),
    (
        re.compile(
            r"([?&;](?:key|api[_-]?key|apikey|access[_-]?token|token|secret|sig|signature"
            r"|x-amz-signature|x-amz-security-token|x-goog-signature)=)[^&\s\"'<>]+",
            re.I,
        ),
        r"\1" + MARK,
    ),
    (
        re.compile(
            r"((?:x-goog-api-key|x-api-key|api[_-]?key|access[_-]?token|authorization)\"?\s*[:=]\s*\"?)"
            r"(?!Bearer\b|Basic\b|" + _AUTH_SCHEMES + r"\b)[^\s\"',;&}]{6,}",
            re.I,
        ),
        r"\1" + MARK,
    ),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), MARK),
    (re.compile(r"\bgsk_[A-Za-z0-9_\-]{8,}"), MARK),
    (re.compile(r"\bxai-[A-Za-z0-9_\-]{8,}"), MARK),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{8,}"), MARK),
    (re.compile(r"\bgh[posur]_[A-Za-z0-9]{12,}"), MARK),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), MARK),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"), MARK),
]


def _configured_secret_values() -> list[str]:
    vals: set[str] = set()
    for name, raw in os.environ.items():
        if name.upper().endswith(_SECRET_SUFFIXES) and isinstance(raw, str) and len(raw.strip()) >= _MIN_SECRET_LEN:
            vals.add(raw.strip())
    return sorted(vals, key=len, reverse=True)


def _proxy_passwords() -> list[str]:
    try:
        proxies = urllib.request.getproxies()
    except Exception:
        return []
    out: set[str] = set()
    for url in proxies.values():
        try:
            pwd = urlsplit(url if "://" in url else f"//{url}").password
        except ValueError:
            continue
        if pwd and len(pwd) >= 4:
            out.add(pwd)
            out.add(unquote(pwd))
    return sorted(out, key=len, reverse=True)


def redact(text: str, extra: Sequence[str] | Iterable[str] = ()) -> str:
    """Scrub configured API keys, proxy passwords, URL credentials, and token shapes from text."""
    if not text or not isinstance(text, str):
        return "" if text is None else str(text)
    out = text[:MAX_SCAN]

    secrets = set(_configured_secret_values()) | set(_proxy_passwords())
    for item in extra:
        if isinstance(item, str) and len(item) >= 4:
            secrets.add(item)
    for secret in sorted(secrets, key=len, reverse=True):
        if secret in out:
            out = out.replace(secret, MARK)

    out = _TOKEN_RE.sub(_scrub_url_credentials, out)
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out)
    return out
