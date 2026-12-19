"""Zero-LLM URL & bare-domain rules (no DNS or network calls)."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import unquote, urlsplit

_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_DOMAIN_RE = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", re.IGNORECASE | re.ASCII)

_COMMON_TLDS = frozenset(
    {
        "com", "org", "net", "edu", "gov", "io", "dev", "ai", "app", "co", "me", "tv",
        "gg", "info", "biz", "xyz", "tech", "online", "site", "store", "shop", "cloud",
        "bd", "uk", "us", "ca", "au", "de", "fr", "jp", "in", "sg", "pk", "nl", "se",
        "no", "ch", "it", "es", "br", "ru", "kr", "cn", "hk", "tw", "nz", "za", "ae",
        "ly", "to", "cc", "fm", "sh", "so", "gg", "page", "link", "news", "blog", "live",
    }
)
_LOCAL_EXTS = (".app", ".exe", ".txt", ".md", ".pdf", ".docx", ".xlsx", ".csv", ".png", ".jpg", ".py", ".json")

KNOWN_SITE_ALIASES = {
    "google classroom": "https://classroom.google.com",
    "classroom": "https://classroom.google.com",
    "ক্লাসরুম": "https://classroom.google.com",
    "গুগল ক্লাসরুম": "https://classroom.google.com",
    "gmail": "https://mail.google.com",
    "জিমেইল": "https://mail.google.com",
    "youtube": "https://www.youtube.com",
    "ইউটিউব": "https://www.youtube.com",
    "daraz": "https://www.daraz.com.bd",
    "দারাজ": "https://www.daraz.com.bd",
    "startech": "https://www.startech.com.bd",
    "star tech": "https://www.startech.com.bd",
    "স্টারটেক": "https://www.startech.com.bd",
    "ryans": "https://www.ryans.com",
    "রায়ান্স": "https://www.ryans.com",
    "রায়ান্স": "https://www.ryans.com",
    "pickaboo": "https://www.pickaboo.com",
    "পিকাবু": "https://www.pickaboo.com",
    "amazon": "https://www.amazon.com",
    "আমাজন": "https://www.amazon.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "facebook": "https://www.facebook.com",
    "ফেসবুক": "https://www.facebook.com",
    "fb": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "ইনস্টাগ্রাম": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "লিঙ্কডইন": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "messenger": "https://www.messenger.com",
    "মেসেঞ্জার": "https://www.messenger.com",
    "whatsapp": "https://web.whatsapp.com",
    "হোয়াটসঅ্যাপ": "https://web.whatsapp.com",
    "হোয়াটসঅ্যাপ": "https://web.whatsapp.com",
}

REFUSED_SCHEME_MSG = "open_scheme_refused: use an HTTP or HTTPS link or a mailto draft"
INVALID_URL_MSG = "open_invalid_url: check the address and encode spaces as %20"


def instant_link(name: str) -> Optional[str]:
    """Recognize known site aliases, explicit schemes, or bare domains with real TLDs.

    Preserves local filenames (`notes.txt`, `budget.csv`, `App.exe`) as non-URLs.
    """
    cleaned = str(name or "").strip().rstrip(".")
    if not cleaned:
        return None
    alias_url = KNOWN_SITE_ALIASES.get(" ".join(cleaned.lower().split()))
    if alias_url:
        return alias_url

    host = re.split(r"[/#?]", cleaned, maxsplit=1)[0]
    domain, _, port = host.partition(":")
    low_dom = domain.lower()
    is_local = (
        low_dom.startswith(("com.", "org.", "net.", "io.")) and low_dom.count(".") >= 2
    ) or low_dom.endswith(_LOCAL_EXTS)
    tld = low_dom.rpartition(".")[2]
    if not is_local and tld in _COMMON_TLDS and _DOMAIN_RE.fullmatch(domain) and (not port or port.isdecimal()):
        return "https://" + cleaned
    if _SCHEME_RE.match(cleaned):
        return cleaned
    return None


def link_error(url: str) -> Optional[str]:
    """Validate an explicit URL scheme strictly (`http`, `https`, or clean `mailto`)."""
    raw = str(url or "").strip()
    if not _SCHEME_RE.match(raw):
        return None
    scheme = raw.partition(":")[0].lower()
    if scheme not in ("http", "https", "mailto"):
        return REFUSED_SCHEME_MSG
    if re.search(r'[\s\\"<>]|%(?![0-9a-fA-F]{2})', raw) or not unquote(raw).isprintable():
        return INVALID_URL_MSG
    try:
        parsed = urlsplit(raw)
        if scheme == "mailto":
            if raw[7:].startswith("//") or "#" in raw or not re.fullmatch(r"[^@/:,;?&%]+@[\w.-]+", parsed.path):
                return INVALID_URL_MSG
            if parsed.query and any(
                part.partition("=")[0].lower() not in ("subject", "body") or "=" not in part
                for part in parsed.query.split("&")
            ):
                return INVALID_URL_MSG
        elif (
            not parsed.hostname
            or "@" in parsed.netloc
            or "%" in parsed.netloc
            or parsed.port == 0
            or parsed.netloc.endswith(":")
        ):
            return INVALID_URL_MSG
    except ValueError:
        return INVALID_URL_MSG
    return None
