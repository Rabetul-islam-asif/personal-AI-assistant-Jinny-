"""Zero-LLM fast intent router & scoped tool selector (cuts 41 tools -> 4-8 relevant tools/turn)."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ACTION_SYSTEM_PROMPT = (
    "You are Jini (জিনি), a fast, loyal Bengali-English Windows AI companion addressing the user as 'আকা'. "
    "Use the provided tool(s) immediately instead of explaining how. "
    "After a tool returns, reply in 1-2 short natural Bengali (bn-BD) sentences with zero markdown."
)

# Domain tool groups kept compact so every LLM turn carries only 4-8 relevant schemas.
TOOL_DOMAINS: Dict[str, Tuple[str, ...]] = {
    "core_pc": (
        "tool_control_applications",
        "tool_keyboard_mouse_media",
        "tool_system_power_and_shell",
        "tool_play_youtube_video",
        "tool_focus_window",
        "tool_list_open_windows",
    ),
    "academic": (
        "tool_get_today_class_schedule",
        "tool_check_class_changes",
        "tool_check_today_classroom",
        "tool_check_classroom_deadlines",
        "tool_get_classroom_announcements",
        "tool_get_all_today_updates",
        "tool_generate_lab_report",
    ),
    "comms": (
        "tool_read_unread_emails",
        "tool_search_emails",
        "tool_send_email",
        "tool_draft_linkedin_post",
        "tool_publish_linkedin_post",
        "tool_get_linkedin_status",
        "tool_get_class_messenger_updates",
        "tool_summarize_messenger_announcements",
        "tool_send_telegram_message",
        "tool_get_telegram_status",
    ),
    "web_search": (
        "tool_search_products",
        "tool_search_web",
        "tool_lookup_wikipedia",
        "tool_get_weather",
        "tool_get_live_news",
    ),
    "desktop_gui": (
        "tool_computer_use",
        "tool_look_at_screen",
        "tool_annotate_screen",
        "tool_run_ui_routine",
        "tool_manage_app_note",
        "tool_save_screenshot",
        "tool_attach_browser_file",
    ),
    "system": (
        "tool_set_voice_reminder",
        "tool_get_active_reminders",
        "tool_check_upcoming_departure_alerts",
        "tool_get_model_status",
        "tool_run_system_self_diagnostic",
        "tool_heal_model_registry",
        "tool_remember_user_fact",
        "tool_recall_past_conversations",
    ),
}

_DOMAIN_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "academic",
        (
            "class", "classroom", "routine", "schedule", "assignment", "homework",
            "deadline", "notice", "announcement", "stamford", "lab report", "briefing",
            "today's updates", "all updates", "ক্লাস", "ক্লাসরুম", "রুটিন", "অ্যাসাইনমেন্ট",
            "হোমওয়ার্ক", "হোমওয়ার্ক", "নোটিশ", "ল্যাব রিপোর্ট", "আপডেট", "সিডিউল",
        ),
    ),
    (
        "web_search",
        (
            "product", "price", "buy", "daraz", "startech", "star tech", "ryans", "pickaboo",
            "amazon", "weather", "forecast", "rain", "news", "wikipedia", "wiki", "search online",
            "google search", "look up", "দাম", "প্রোডাক্ট", "পণ্য", "দারাজ", "স্টারটেক", "আমাজন",
            "আবহাওয়া", "আবহাওয়া", "বৃষ্টি", "খবর", "নিউজ", "উইকিপিডিয়া", "ইন্টারনেটে খোঁজ",
        ),
    ),
    (
        "comms",
        (
            "email", "gmail", "mail", "inbox", "linkedin", "messenger", "telegram", "message",
            "ইমেইল", "মেইল", "ইনবক্স", "লিঙ্কডইন", "মেসেঞ্জার", "টেলিগ্রাম", "মেসেজ",
        ),
    ),
    (
        "desktop_gui",
        (
            "click", "double click", "right click", "scroll", "drag", "screen", "screenshot",
            "attach", "upload", "annotate", "highlight", "ui routine", "app note", "browser",
            "button", "menu", "dialog", "cursor", "mouse", "select", "choose", "pick", "tap",
            "profile", "notification", "friend request", "comment", "reply", "like", "follow",
            "make a post", "create post", "new post", "write a post", "post that", "post this",
            "স্ক্রিন", "স্ক্রিনশট", "ক্লিক", "মাউস", "স্ক্রল", "অ্যানোটেট", "বাটন", "ব্রাউজার",
            "অ্যাটাচ", "আপলোড", "সিলেক্ট", "প্রোফাইল", "নোটিফিকেশন", "পোস্ট", "কমেন্ট", "রিপ্লাই",
        ),
    ),
    (
        "core_pc",
        (
            "open ", "launch ", "close ", "switch to", "focus ", "window", "volume", "mute",
            "brightness", "shutdown", "restart", "sleep", "lock", "youtube", "song", "music",
            "powershell", "terminal", "cmd", "খোলো", "খুলুন", "চালু করো", "বন্ধ করো", "উইন্ডো",
            "ভলিউম", "ইউটিউব", "গান", "ভিডিও", "শাটডাউন", "রিস্টার্ট",
        ),
    ),
    (
        "system",
        (
            "remind", "reminder", "alarm", "diagnostic", "self test", "health check", "model",
            "heal", "remember that", "recall", "রিমাইন্ডার", "মনে করিয়ে", "মনে করিয়ে", "অ্যালার্ম",
            "ডায়াগনস্টিক", "ডায়াগনস্টিক", "মডেল", "মনে রাখো",
        ),
    ),
)

_CHAT_ONLY_RE = re.compile(
    r"^(?:(?:hi|hello|hey|good (?:morning|afternoon|evening|night)|how are you|who are you|"
    r"what(?:'s| is) up|thanks?|thank you|হাই|হ্যালো|কেমন আছো|কেমন আছেন|তুমি কে|ধন্যবাদ|কী করছো)"
    r"(?:\s+(?:jini|jinni|জিনি|জিমি))?)[!?.। ]*$",
    re.IGNORECASE,
)

# App-agnostic interactive command & ordinal triggers (never return scoped=[] for these!)
_IMPERATIVE_ACTION_RE = re.compile(
    r"^(?:please\s+|now\s+|then\s+|next\s+|can you\s+|could you\s+)?"
    r"(?:select|choose|pick|tap|click|check|open|close|make|create|post|publish|reply|comment|"
    r"like|follow|share|upload|attach|download|save|delete|remove|edit|add|filter|sort|"
    r"go|switch|navigate|show|view|read|play|pause|stop|mute|unmute|write|type|fill|enter|"
    r"press|hit|drag|swipe|scroll|minimize|maximize|restore|snap|focus|back|forward|reload|refresh)\b",
    re.IGNORECASE,
)
_ORDINAL_RE = re.compile(
    r"\b(?:1st|2nd|3rd|[4-9]th|1\dth|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last)\b"
    r"|(?:প্রথম|দ্বিতীয়|দ্বিতীয়|তৃতীয়|তৃতীয়|চতুর্থ|পঞ্চম|শেষ|১ম|২য়|২য়|৩য়|৩য়)",
    re.IGNORECASE,
)
_PURE_QUESTION_RE = re.compile(
    r"^(?:what|why|how|who|where|when|explain|define|tell me about|describe|compare|"
    r"কীভাবে|কিভাবে|কেন|কে|কোথায়|কোথায়|কখন|কী|কি|ব্যাখ্যা)\b",
    re.IGNORECASE,
)

# Direct Tier-0 fast routes (bypass 41-tool Brain LLM completely)
_PRODUCT_BUDGET_RE = re.compile(
    r"(?:under|below|within|max|<=?)\s*(?:bdt|tk|taka|৳|\$)?\s*([\d,]+)|([\d,]+)\s*(?:টাকার মধ্যে|টাকার নিচে|bdt|tk|taka)",
    re.IGNORECASE,
)
_PRODUCT_STORE_PATTERNS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("daraz", ("daraz", "দারাজ")),
    ("startech", ("startech", "star tech", "স্টারটেক", "স্টার টেক")),
    ("ryans", ("ryans", "রায়ান্স", "রায়ান্স")),
    ("pickaboo", ("pickaboo", "পিকাবু")),
    ("amazon", ("amazon", "আমাজন")),
)
_PRODUCT_TRIGGERS = (
    "price of ", "price in bd", "product ", "search product", "find product",
    "buy ", "best ", "compare price", "check price",
    "দাম কত", "এর দাম", "দাম খোঁজ", "প্রোডাক্ট খোঁজ", "পণ্য খোঁজ", "দারাজে", "স্টারটেকে", "আমাজনে",
)
_CLASSROOM_TODAY_RE = re.compile(
    r"(?:(?:check|open|show|find|what(?:'s| is)).{0,25}(?:google\s+)?classroom|"
    r"classroom.{0,25}(?:today|assignment|notice|class|homework|deadline)|"
    r"(?:আজ|আজকের).{0,25}(?:ক্লাসরুম|অ্যাসাইনমেন্ট|নোটিশ)|"
    r"ক্লাসরুম.{0,20}(?:চেক|দেখো|খোলো|নোটিশ|অ্যাসাইনমেন্ট))",
    re.IGNORECASE,
)
_DIRECT_GUI_RE = re.compile(
    r"^(?:click on |click the |go to |navigate to |fill in |select the |press the |scroll down to |scroll up to )",
    re.IGNORECASE,
)


def classify_domains(text: str) -> List[str]:
    """Return ordered matching tool domains for `text` (empty list for casual chat)."""
    raw = " ".join(str(text or "").strip().split())
    if not raw or _CHAT_ONLY_RE.fullmatch(raw):
        return []
    low = raw.lower()
    matched: List[str] = []
    for domain, kws in _DOMAIN_KEYWORDS:
        if any(kw in low for kw in kws):
            matched.append(domain)
    return matched


def select_tools_for_query(
    text: str,
    all_tools: Sequence[Callable[..., Any]],
    *,
    max_tools: int = 8,
) -> Tuple[List[Callable[..., Any]], bool]:
    """Return `(scoped_tools, is_action_turn)` cutting 41 tools down to 4-8 relevant schemas.

    Returns `([], False)` for casual greetings/chat so the LLM runs zero-tool fast generation.
    Falls back to a balanced core subset only when intent is ambiguous.
    """
    if not all_tools:
        return [], False
    raw = " ".join(str(text or "").strip().split())
    domains = classify_domains(raw)
    is_interactive = bool(
        raw
        and not _CHAT_ONLY_RE.fullmatch(raw)
        and (_ORDINAL_RE.search(raw) or (_IMPERATIVE_ACTION_RE.match(raw) and not _PURE_QUESTION_RE.match(raw)))
    )
    if is_interactive and "desktop_gui" not in domains:
        domains.append("desktop_gui")
    if not domains:
        return [], False

    by_name = {fn.__name__: fn for fn in all_tools if getattr(fn, "__name__", None)}
    selected: List[Callable[..., Any]] = []
    seen = set()
    # On interactive turns, always guarantee core GUI observation + action tools are present.
    if is_interactive:
        for req_gui in ("tool_computer_use", "tool_look_at_screen"):
            fn = by_name.get(req_gui)
            if fn is not None and req_gui not in seen:
                selected.append(fn)
                seen.add(req_gui)
    for dom in domains:
        for tname in TOOL_DOMAINS.get(dom, ()):
            fn = by_name.get(tname)
            if fn is not None and tname not in seen:
                selected.append(fn)
                seen.add(tname)
                if len(selected) >= max_tools:
                    return selected, True
    return selected, bool(selected)


def parse_direct_product_intent(text: str) -> Optional[Dict[str, Any]]:
    """Detect product/price searches for 0-LLM Tier-0 routing to `tool_search_products`."""
    raw = " ".join(str(text or "").strip().split())
    if not raw or len(raw) > 220:
        return None
    low = raw.lower()
    if not any(tr in low for tr in _PRODUCT_TRIGGERS):
        return None

    store = ""
    for store_key, aliases in _PRODUCT_STORE_PATTERNS:
        if any(a in low for a in aliases):
            store = store_key
            break

    budget_bdt = 0
    mb = _PRODUCT_BUDGET_RE.search(raw)
    if mb:
        num_str = (mb.group(1) or mb.group(2) or "").replace(",", "").strip()
        if num_str.isdigit():
            budget_bdt = int(num_str)

    open_top = any(k in low for k in ("open top", "open first", "open it", "খুলে দেখাও", "পেজ খোলো"))
    cleaned = re.sub(
        r"^(?:please\s+)?(?:search(?:\s+online)?\s+(?:for\s+)?(?:product\s+)?|find(?:\s+me)?\s+|check\s+price\s+(?:of|for)\s+|compare\s+price\s+(?:of|for)\s+|what(?:'s| is)\s+the\s+price\s+of\s+|buy\s+)",
        "",
        raw,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = re.sub(r"\b(?:on|in|from)\s+(?:daraz|startech|star tech|ryans|pickaboo|amazon)\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*(?:এর\s+দাম\s*(?:কত|খোঁজো|বলো)?|দাম\s*(?:কত|খোঁজো)|দারাজে\s*খোঁজো|স্টারটেকে\s*খোঁজো|আমাজনে\s*খোঁজো)\s*$", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .?!।")
    if len(cleaned) < 2:
        cleaned = raw
    return {
        "kind": "product_search",
        "query": cleaned,
        "budget_bdt": budget_bdt,
        "store": store,
        "open_top": open_top,
    }


def parse_direct_fast_route(text: str) -> Optional[Dict[str, Any]]:
    """Classify requests that can bypass the 41-tool Brain LLM completely."""
    raw = " ".join(str(text or "").strip().split())
    if not raw:
        return None
    if _CLASSROOM_TODAY_RE.search(raw):
        return {"kind": "classroom_today", "query": raw}
    prod = parse_direct_product_intent(raw)
    if prod is not None:
        return prod
    if _DIRECT_GUI_RE.match(raw):
        return {"kind": "gui_goal", "goal": raw}
    return None


def direct_tool_reply(result: Any) -> Optional[str]:
    """Return ready-to-speak Bengali summary from deterministic tool output to skip Brain turn #2."""
    if not isinstance(result, dict):
        return None
    for key in ("summary_bn", "direct_reply"):
        val = result.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None
