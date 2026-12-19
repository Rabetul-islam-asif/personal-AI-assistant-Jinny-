"""Zero-LLM instant desktop/browser/mouse command parser & gated executor."""

from __future__ import annotations

import copy
import re
import threading
import time
import webbrowser
from typing import Any, Callable, Dict, Optional, Sequence, Tuple
from urllib.parse import urlparse

from jini.computer_use.resolver import match_ax_unambiguous
from jini.desktop.commands import Command, parse_command
from jini.desktop.driver_base import CommandResult, DesktopDriver, pixel_to_norm
from jini.desktop.elements import INTERACTIVE_ROLES, AxElement
from jini.desktop.window_control import APP_ALIASES, APP_EXES, canonical_app_name
from jini.safety.gate import GateVerdict, SafetyGate
from jini.safety.modes import ExecutionMode

REPEAT_WINDOW_S = 15.0
DEFAULT_NUDGE_PX = 60
MAX_NUDGE_PX = 2000

_BROWSER_TOKENS = (
    "chrome",
    "msedge",
    "edge",
    "firefox",
    "brave",
    "opera",
    "vivaldi",
    "arc",
    "chromium",
)
_CONNECTORS = (" and ", " then ", ";", "&&", "এবং", "তারপর")
_CHAIN_JOINER_RE = re.compile(
    r",?\s+(?:and\s+then|aur\s+phir|aur\s+fir|then|and|তারপর|এরপর|এবং|phir|fir)\s+",
    re.IGNORECASE,
)
_FOLLOW_UP_RE = re.compile(
    r"^(?:and\s+then|then|tarpor|তারপর|এরপর|phir|fir)\s+(.+)$",
    re.IGNORECASE,
)
_TYPE_PREFIX_RE = re.compile(r"^(?:type|লিখো|লিখুন|লেখো|টাইপ\s*করো|টাইপ\s*করুন)\s+([\s\S]+)$", re.IGNORECASE)
_PRESS_PREFIX_RE = re.compile(r"^(?:press|hit|চাপো|চাপুন|প্রেস\s*করো)\s+(.+)$", re.IGNORECASE)
_SHOW_DESKTOP_PHRASES = frozenset(
    {
        "show desktop",
        "show the desktop",
        "go to desktop",
        "minimize all",
        "minimize all windows",
        "minimize everything",
        "ডেস্কটপ দেখাও",
        "ডেস্কটপ দেখা",
        "সব উইন্ডো মিনিমাইজ করো",
        "সব মিনিমাইজ করো",
    }
)
_KEY_CHORD_ALIASES: Dict[str, str] = {
    "control": "ctrl",
    "ctl": "ctrl",
    "command": "win",
    "cmd": "win",
    "meta": "win",
    "super": "win",
    "windows": "win",
    "window": "win",
    "option": "alt",
    "opt": "alt",
    "return": "enter",
    "cr": "enter",
    "esc": "escape",
    "del": "delete",
    "bs": "backspace",
    "spacebar": "space",
    "arrowup": "up",
    "arrow_up": "up",
    "arrowdown": "down",
    "arrow_down": "down",
    "arrowleft": "left",
    "arrow_left": "left",
    "arrowright": "right",
    "arrow_right": "right",
    "pgup": "pageup",
    "pgdn": "pagedown",
}
_MATH_BUTTON_WORDS: Dict[str, str] = {
    "plus": "plus",
    "add": "plus",
    "minus": "minus",
    "subtract": "minus",
    "equals": "equals",
    "equal": "equals",
    "multiply": "multiply",
    "times": "multiply",
    "divide": "divide",
}
_VALID_SINGLE_KEY_RE = re.compile(
    r"^(?:[a-z0-9,./=\[\]-]|f(?:[1-9]|1[0-2])|space|enter|tab|escape|backspace|delete|home|end|left|right|up|down|pageup|pagedown|ctrl|alt|shift|win)$"
)
_WIN_KNOWN_NAMES = frozenset(APP_EXES.keys()) | frozenset(APP_ALIASES.keys())
_WIN_OP_EN_RE = re.compile(r"^(close|minimi[sz]e|maximi[sz]e|restore)\s+(?:the\s+)?(.{1,32}?)(?:\s+window)?$")
_WIN_SNAP_EN_RE = re.compile(
    r"^(?:snap|move|put)\s+(?:the\s+)?(.{1,32}?)(?:\s+window)?\s+(?:to|on)?\s*(?:the\s+)?(left|right)(?:\s+side|\s+half)?$"
)
_WIN_SNAP_BN_RE = re.compile(
    r"^(.{1,32}?)\s*(?:কে|উইন্ডো)?\s*(বামে|বাম\s*পাশে|বাম\s*দিকে|ডানে|ডান\s*পাশে|ডান\s*দিকে)\s*(?:রাখো|রাখুন|লাগাও|পাঠাও|সরাও)$"
)
_WIN_OP_BN_RE = re.compile(
    r"^(.{1,32}?)\s*(?:কে|উইন্ডো)?\s*(বন্ধ|ক্লোজ|মিনিমাইজ|ম্যাক্সিমাইজ|রিস্টোর)\s*(?:করো|করুন)?$"
)
_TRAILING_PUNCT_RE = re.compile(r"[.!?\u0964]+$")
_DRAG_NORM_RE = re.compile(
    r"^drag\s+(?:from\s+)?([01](?:\.\d+)?)\s*[, ]\s*([01](?:\.\d+)?)\s+(?:to\s+)?([01](?:\.\d+)?)\s*[, ]\s*([01](?:\.\d+)?)$"
)
_SCROLL_N_RE = re.compile(r"^scroll\s+(up|down|left|right)(?:\s+(\d{1,3}))?$")
_NAMED_CLICK_EN_RE = re.compile(
    r"^(double[- ]click|right[- ]click|middle[- ]click|left[- ]click|click|tap)\s+(?:on\s+)?(.{1,64})$"
)
_NAMED_CLICK_BN_SUFFIX_RE = re.compile(
    r"^(.{1,64}?)\s*(?:এ|তে)?\s*(ডাবল ক্লিক|রাইট ক্লিক|লেফট ক্লিক|মিডল ক্লিক|ক্লিক)\s*(?:করো|করুন)?$"
)
_NAMED_CLICK_BN_PREFIX_RE = re.compile(
    r"^(ডাবল ক্লিক|রাইট ক্লিক|লেফট ক্লিক|মিডল ক্লিক|ক্লিক)\s*(?:করো|করুন)?\s+(.{1,64})$"
)
_SHELL_TASKBAR_EN_RE = re.compile(
    r"^(?:(?:click|tap)\s+(?:on\s+)?taskbar\s+(.{1,64})|(?:click|tap|open|launch)\s+(.{1,64}?)\s+(?:on|from|in)\s+(?:the\s+)?taskbar)$"
)
_SHELL_DESKTOP_EN_RE = re.compile(
    r"^(?:(?:double[- ]click|click|tap)\s+(?:on\s+)?desktop\s+(.{1,64})|(?:double[- ]click|click|tap|open|launch)\s+(.{1,64}?)\s+(?:on|from)\s+(?:the\s+)?desktop)$"
)
_SHELL_MOUSE_OPEN_EN_RE = re.compile(
    r"^(?:open|launch)\s+(.{1,64}?)\s+(?:with|using|via)\s+(?:the\s+)?(?:mouse|cursor|pointer)$"
)
_SHELL_TASKBAR_BN_RE = re.compile(
    r"^(?:টাস্কবারে\s+(.{1,64}?)\s*(?:এ|তে)?\s*ক্লিক(?:\s*(?:করো|করুন))?|টাস্কবার\s+থেকে\s+(.{1,64}?)\s*(?:খোলো|খুলুন|চালু\s*করো|ওপেন\s*করো))$"
)
_SHELL_DESKTOP_BN_RE = re.compile(
    r"^(?:ডেস্কটপে\s+(.{1,64}?)\s*(?:এ|তে)?\s*(?:ডাবল\s*ক্লিক|ক্লিক)(?:\s*(?:করো|করুন))?|ডেস্কটপ\s+থেকে\s+(.{1,64}?)\s*(?:খোলো|খুলুন|চালু\s*করো|ওপেন\s*করো))$"
)
_SHELL_MOUSE_OPEN_BN_RE = re.compile(
    r"^(?:মাউস|কার্সর|mouse|cursor)\s+দি(?:য়ে|য়ে)\s+(.{1,64}?)\s*(?:খোলো|খুলুন|চালু\s*করো|ওপেন\s*করো|ক্লিক\s*করো)$"
)
_NON_TARGET_WORDS = frozenset({"here", "there", "it", "this", "that", "pointer", "left", "right", "up", "down", "এখানে", "ওখানে"})
_NUDGE_EN_RE = re.compile(
    r"^(?:nudge\s+|move\s+)?(?:(?:the\s+)?(?:mouse|cursor|pointer)\s+)?(left|right|up|down)"
    r"(?:\s+(\d{1,4})\s*(?:px|pixel|pixels)?)?$"
)
_NUDGE_BN_RE = re.compile(
    r"^(?:মাউস|কার্সর|mouse|cursor)\s*(?:টা|কে|টাকে)?\s*"
    r"(বামে|বাম\s*দিকে|ডানে|ডান\s*দিকে|উপরে|উপর\s*দিকে|নিচে|নীচে|নিচ\s*দিকে|bame|dane|upore|niche)"
    r"(?:\s+(\d{1,4})\s*(?:px|pixel|pixels|পিক্সেল)?)?"
    r"(?:\s*(?:সরাও|নাও|যাও|sorao|nao|jao))?$"
)
_BN_DIGIT_TRANS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

_DIR_UNITS: Dict[str, Tuple[int, int]] = {
    "left": (-1, 0),
    "bame": (-1, 0),
    "বামে": (-1, 0),
    "বাম দিকে": (-1, 0),
    "right": (1, 0),
    "dane": (1, 0),
    "ডানে": (1, 0),
    "ডান দিকে": (1, 0),
    "up": (0, -1),
    "upore": (0, -1),
    "উপরে": (0, -1),
    "উপর দিকে": (0, -1),
    "down": (0, 1),
    "niche": (0, 1),
    "নিচে": (0, 1),
    "নীচে": (0, 1),
    "নিচ দিকে": (0, 1),
}

_CLEAR_PHRASES = frozenset(
    {
        "clear",
        "clear screen",
        "clear annotations",
        "clear overlay",
        "অ্যানোটেশন মুছো",
    }
)

_AT_POINTER_CLICKS: Dict[str, Tuple[str, str, int]] = {
    "click": ("click", "left", 1),
    "click here": ("click", "left", 1),
    "left click": ("click", "left", 1),
    "left-click": ("click", "left", 1),
    "tap": ("click", "left", 1),
    "ক্লিক": ("click", "left", 1),
    "ক্লিক করো": ("click", "left", 1),
    "এখানে ক্লিক": ("click", "left", 1),
    "এখানে ক্লিক করো": ("click", "left", 1),
    "লেফট ক্লিক": ("click", "left", 1),
    "double click": ("double", "left", 2),
    "double-click": ("double", "left", 2),
    "double click here": ("double", "left", 2),
    "ডাবল ক্লিক": ("double", "left", 2),
    "ডাবল ক্লিক করো": ("double", "left", 2),
    "right click": ("right_click", "right", 1),
    "right-click": ("right_click", "right", 1),
    "right click here": ("right_click", "right", 1),
    "রাইট ক্লিক": ("right_click", "right", 1),
    "রাইট ক্লিক করো": ("right_click", "right", 1),
    "ডান ক্লিক": ("right_click", "right", 1),
    "middle click": ("click", "middle", 1),
    "middle-click": ("click", "middle", 1),
    "মিডল ক্লিক": ("click", "middle", 1),
}

_SCROLL_PHRASES: Dict[str, Tuple[int, int]] = {
    "scroll up": (0, 3),
    "উপরে স্ক্রল": (0, 3),
    "উপরে যাও": (0, 3),
    "একটু উপরে যাও": (0, 3),
    "স্ক্রল আপ": (0, 3),
    "scroll down": (0, -3),
    "নিচে স্ক্রল": (0, -3),
    "নিচে যাও": (0, -3),
    "একটু নিচে যাও": (0, -3),
    "স্ক্রল ডাউন": (0, -3),
    "page up": (0, 8),
    "page down": (0, -8),
}

_BROWSER_SHORTCUT_KEYS: Dict[str, list[str]] = {
    "next tab": ["ctrl", "tab"],
    "পরের ট্যাব": ["ctrl", "tab"],
    "previous tab": ["ctrl", "shift", "tab"],
    "prev tab": ["ctrl", "shift", "tab"],
    "আগের ট্যাব": ["ctrl", "shift", "tab"],
    "refresh": ["ctrl", "r"],
    "reload": ["ctrl", "r"],
    "রিফ্রেশ": ["ctrl", "r"],
    "back": ["alt", "left"],
    "go back": ["alt", "left"],
    "forward": ["alt", "right"],
    "go forward": ["alt", "right"],
    "select all": ["ctrl", "a"],
    "find": ["ctrl", "f"],
    "zoom in": ["ctrl", "equal"],
    "zoom out": ["ctrl", "minus"],
}

_REPEAT_PHRASES = frozenset(
    {
        "again",
        "one more",
        "one more time",
        "a little more",
        "আবার",
        "আবার করো",
        "আরেকবার",
        "আরো একটু",
    }
)

_REPEAT_LOCK = threading.Lock()
_LAST_SAFE_REPEAT: Optional[Tuple[float, str, Dict[str, Any]]] = None
_REPEATABLE_VERBS = frozenset({"scroll", "move", "click", "double", "right_click"})
_DRIVE_ONLY_VERBS = frozenset({"move", "drag", "type", "press"})
_SHELL_TITLE_SKIP = frozenset({"program manager", "windows input experience", "task switching"})
_SHELL_PROC_SKIP = frozenset({"shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe"})


def command_requires_drive(cmd: Command, target_el: Optional[AxElement] = None) -> bool:
    """True when command strictly needs physical OS cursor/HID input rather than HWND background posting."""
    if cmd.verb in ("el_press", "el_type", "el_focus", "draw", "open_target", "wait", "say", "done", "inspect"):
        return False
    if cmd.verb in _DRIVE_ONLY_VERBS:
        return True
    return target_el is None and cmd.verb in ("hold", "release")


def safe_background_target_app(driver: DesktopDriver, exclude_hwnds: Sequence[int] = ()) -> Optional[str]:
    """Return active non-shell, non-excluded window title for safe HWND-bound background actions."""
    try:
        win = driver.active_window()
    except Exception:
        return None
    if win is None:
        return None
    title = (win.title or "").strip()
    if not title:
        return None
    if win.hwnd and win.hwnd in exclude_hwnds:
        return None
    if title.lower() in _SHELL_TITLE_SKIP or (win.process_name or "").strip().lower() in _SHELL_PROC_SKIP:
        return None
    return title


def reset_instant_repeat() -> None:
    """Clear remembered instant pointer action (mainly for deterministic test isolation)."""
    global _LAST_SAFE_REPEAT
    with _REPEAT_LOCK:
        _LAST_SAFE_REPEAT = None


def _record_safe_repeat(cmd: Command, *, now: Optional[float] = None) -> None:
    global _LAST_SAFE_REPEAT
    if cmd.verb not in _REPEATABLE_VERBS:
        return
    ts = time.monotonic() if now is None else float(now)
    with _REPEAT_LOCK:
        _LAST_SAFE_REPEAT = (ts, cmd.verb, copy.deepcopy(dict(cmd.args)))


def _peek_safe_repeat(*, now: Optional[float] = None) -> Optional[Command]:
    ts = time.monotonic() if now is None else float(now)
    with _REPEAT_LOCK:
        rec = _LAST_SAFE_REPEAT
    if rec is None or (ts - rec[0]) > REPEAT_WINDOW_S:
        return None
    return parse_command({"verb": rec[1], "args": copy.deepcopy(rec[2])})


def _normalize_phrase(text: str) -> Optional[str]:
    raw = str(text or "").strip()
    if not raw or len(raw) > 100:
        return None
    lower = " ".join(raw.translate(_BN_DIGIT_TRANS).lower().split())
    if any(conn in lower for conn in _CONNECTORS):
        return None
    return _TRAILING_PUNCT_RE.sub("", lower).strip()


def is_browser_window(title: str = "", process_name: str = "") -> bool:
    """True when active window metadata refers to a known desktop web browser."""
    hay = f"{title} {process_name}".strip().lower()
    if not hay:
        return False
    return any(tok in hay for tok in _BROWSER_TOKENS)


def is_browser_chord_candidate(text: str) -> bool:
    """True when text matches a browser shortcut candidate (avoids unnecessary active_window IPC)."""
    phrase = _normalize_phrase(text)
    return bool(phrase and phrase in _BROWSER_SHORTCUT_KEYS)


def _valid_http_url(raw: str) -> Optional[str]:
    tgt = (raw or "").strip()
    if not tgt or tgt.startswith("-") or any(ch.isspace() or ord(ch) < 32 for ch in tgt):
        return None
    parsed = urlparse(tgt)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return tgt
    return None


def normalize_key_chord(raw_chord: str) -> Optional[list[str]]:
    """Normalize key-chord aliases (`win+d`, `control+l`, `return`) and reject invalid tokens."""
    parts = [p.strip().lower() for p in re.sub(r"\s*\+\s*", "+", str(raw_chord or "").strip()).split("+")]
    if not parts or len(parts) > 5 or any(not p for p in parts):
        return None
    normalized = [_KEY_CHORD_ALIASES.get(p, p) for p in parts]
    if any(not _VALID_SINGLE_KEY_RE.fullmatch(k) for k in normalized):
        return None
    return normalized


def split_chained_command(text: str) -> Tuple[str, Optional[str]]:
    """Split ONLY the first chain connector (never splits `type ...` literal payloads)."""
    raw = str(text or "").strip()
    if not raw or _TYPE_PREFIX_RE.match(raw):
        return raw, None
    m = _CHAIN_JOINER_RE.search(raw)
    if not m or m.start() <= 0:
        return raw, None
    head = raw[: m.start()].strip()
    rest = raw[m.end() :].strip()
    if not head or not rest:
        return raw, None
    return head, rest


def extract_follow_up(text: str) -> Optional[str]:
    """Extract follow-up clause from `'then ...'`, `'তারপর ...'`, `'phir ...'`."""
    m = _FOLLOW_UP_RE.match(str(text or "").strip())
    if not m:
        return None
    clause = m.group(1).strip()
    return clause or None


def parse_window_command(text: str) -> Optional[Tuple[str, str]]:
    """Return `(op, canonical_app)` for EN/BN close/min/max/restore/snap window commands."""
    phrase = _normalize_phrase(text)
    if not phrase:
        return None
    bn_ops = {
        "বন্ধ": "close_window",
        "ক্লোজ": "close_window",
        "মিনিমাইজ": "minimize_window",
        "ম্যাক্সিমাইজ": "maximize_window",
        "রিস্টোর": "restore_window",
    }
    m_en = _WIN_OP_EN_RE.match(phrase)
    if m_en:
        verb = m_en.group(1).replace("ise", "ize")
        app_raw = m_en.group(2).strip()
        if app_raw in _WIN_KNOWN_NAMES:
            return f"{verb}_window", canonical_app_name(app_raw)
    m_snap = _WIN_SNAP_EN_RE.match(phrase)
    if m_snap:
        app_raw = m_snap.group(1).strip()
        if app_raw in _WIN_KNOWN_NAMES:
            return f"snap_{m_snap.group(2)}", canonical_app_name(app_raw)
    m_bn_snap = _WIN_SNAP_BN_RE.match(phrase)
    if m_bn_snap:
        app_raw = m_bn_snap.group(1).strip()
        if app_raw in _WIN_KNOWN_NAMES:
            side = "left" if m_bn_snap.group(2).startswith("বাম") else "right"
            return f"snap_{side}", canonical_app_name(app_raw)
    m_bn = _WIN_OP_BN_RE.match(phrase)
    if m_bn:
        app_raw = m_bn.group(1).strip()
        if app_raw in _WIN_KNOWN_NAMES:
            return bn_ops[m_bn.group(2)], canonical_app_name(app_raw)
    return None


def parse_shell_app_intent(text: str) -> Optional[Tuple[str, str]]:
    """Return `(sentinel_scope, app_query)` for explicit taskbar/desktop/mouse-launch phrases."""
    phrase = _normalize_phrase(text)
    if not phrase:
        return None
    specs = (
        (_SHELL_TASKBAR_EN_RE, "@taskbar"),
        (_SHELL_TASKBAR_BN_RE, "@taskbar"),
        (_SHELL_DESKTOP_EN_RE, "@desktop"),
        (_SHELL_DESKTOP_BN_RE, "@desktop"),
        (_SHELL_MOUSE_OPEN_EN_RE, "@shell"),
        (_SHELL_MOUSE_OPEN_BN_RE, "@shell"),
    )
    for pat, scope in specs:
        m = pat.match(phrase)
        if not m:
            continue
        raw = next((g for g in m.groups() if g), "")
        cleaned = raw.strip().strip("\"'").strip()
        if cleaned and cleaned.lower() not in _NON_TARGET_WORDS and not _valid_http_url(cleaned):
            return scope, cleaned
    return None


def parse_instant_command(
    text: str,
    *,
    active_window_title: str = "",
    active_process_name: str = "",
) -> Optional[Command]:
    """Parse unambiguous single-intent screen/mouse/keyboard/browser commands in 0 LLM tokens."""
    raw = str(text or "").strip()
    if not raw:
        return None

    # Preserve exact case & whitespace for explicit literal `type ...` / `লিখো ...` commands
    m_type = _TYPE_PREFIX_RE.match(raw)
    if m_type:
        payload = m_type.group(1)
        if payload.strip():
            return parse_command({"verb": "type", "args": {"text": payload}})
        return None

    phrase = _normalize_phrase(raw)
    if not phrase:
        return None

    if phrase in _SHOW_DESKTOP_PHRASES:
        return parse_command({"verb": "press", "args": {"keys": ["win", "d"]}})

    m_press = _PRESS_PREFIX_RE.match(raw)
    if m_press:
        raw_key = m_press.group(1).rstrip(".!?।\u0964 ").strip()
        chord = normalize_key_chord(raw_key)
        if chord:
            return parse_command({"verb": "press", "args": {"keys": chord}})
        math_btn = _MATH_BUTTON_WORDS.get(raw_key.lower())
        if math_btn:
            return parse_command(
                {"verb": "click", "args": {"target": {"query": math_btn}, "button": "left", "count": 1}}
            )

    if parse_shell_app_intent(text) is not None or parse_window_command(text) is not None:
        return None

    if phrase in _CLEAR_PHRASES:
        return parse_command({"verb": "draw", "args": {"action": "clear"}})

    if phrase.startswith("open "):
        url = _valid_http_url(str(text or "").strip()[5:].strip())
        if url:
            return parse_command({"verb": "open_target", "args": {"target": url}})
        return None

    if phrase in _REPEAT_PHRASES:
        return _peek_safe_repeat()

    m_drag = _DRAG_NORM_RE.match(phrase)
    if m_drag:
        return parse_command(
            {
                "verb": "drag",
                "args": {
                    "from_target": {"norm": (float(m_drag.group(1)), float(m_drag.group(2)))},
                    "to_target": {"norm": (float(m_drag.group(3)), float(m_drag.group(4)))},
                },
            }
        )

    if phrase in _AT_POINTER_CLICKS:
        verb, button, count = _AT_POINTER_CLICKS[phrase]
        return parse_command(
            {"verb": verb, "args": {"target": {"at_pointer": True}, "button": button, "count": count}}
        )

    for pat in (_NUDGE_BN_RE, _NUDGE_EN_RE):
        mn = pat.match(phrase)
        if mn:
            if pat is _NUDGE_EN_RE and not any(w in phrase for w in ("move", "mouse", "cursor", "pointer", "nudge")):
                break
            dkey = " ".join(mn.group(1).split())
            vec = _DIR_UNITS.get(dkey)
            if vec is not None:
                step = DEFAULT_NUDGE_PX
                if mn.group(2):
                    step = max(1, min(MAX_NUDGE_PX, int(mn.group(2))))
                return parse_command({"verb": "move", "args": {"target": {"rel": (vec[0] * step, vec[1] * step)}}})

    if phrase in _SCROLL_PHRASES:
        dx, dy = _SCROLL_PHRASES[phrase]
        return parse_command({"verb": "scroll", "args": {"target": {"at_pointer": True}, "dx": dx, "dy": dy}})

    m = _SCROLL_N_RE.match(phrase)
    if m:
        direction = m.group(1)
        ticks = max(1, min(20, int(m.group(2) or 3)))
        if direction == "up":
            dx, dy = 0, ticks
        elif direction == "down":
            dx, dy = 0, -ticks
        elif direction == "left":
            dx, dy = ticks, 0
        else:
            dx, dy = -ticks, 0
        return parse_command({"verb": "scroll", "args": {"target": {"at_pointer": True}, "dx": dx, "dy": dy}})

    if is_browser_window(active_window_title, active_process_name):
        keys = _BROWSER_SHORTCUT_KEYS.get(phrase)
        if keys:
            return parse_command({"verb": "press", "args": {"keys": keys}})

    # Named UI target click intent (executed in execute_instant_command via 0-screenshot UIA match)
    named_specs = (
        ("double-click", ("double", "left", 2)),
        ("double click", ("double", "left", 2)),
        ("ডাবল ক্লিক", ("double", "left", 2)),
        ("right-click", ("right_click", "right", 1)),
        ("right click", ("right_click", "right", 1)),
        ("রাইট ক্লিক", ("right_click", "right", 1)),
        ("middle-click", ("click", "middle", 1)),
        ("middle click", ("click", "middle", 1)),
        ("মিডল ক্লিক", ("click", "middle", 1)),
        ("left-click", ("click", "left", 1)),
        ("left click", ("click", "left", 1)),
        ("লেফট ক্লিক", ("click", "left", 1)),
        ("click", ("click", "left", 1)),
        ("tap", ("click", "left", 1)),
        ("ক্লিক", ("click", "left", 1)),
    )
    action_map = dict(named_specs)
    matched_action: Optional[str] = None
    raw_target = ""

    m_en = _NAMED_CLICK_EN_RE.match(phrase)
    if m_en:
        matched_action = m_en.group(1)
        raw_target = m_en.group(2)
    else:
        m_bn_pre = _NAMED_CLICK_BN_PREFIX_RE.match(phrase)
        if m_bn_pre:
            matched_action = m_bn_pre.group(1)
            raw_target = m_bn_pre.group(2)
        else:
            m_bn_suf = _NAMED_CLICK_BN_SUFFIX_RE.match(phrase)
            if m_bn_suf:
                raw_target = m_bn_suf.group(1)
                matched_action = m_bn_suf.group(2)

    if matched_action and raw_target:
        cleaned_q = raw_target.strip().strip("\"'").strip()
        if (
            cleaned_q
            and cleaned_q.lower() not in _NON_TARGET_WORDS
            and not cleaned_q.startswith("#")
            and not re.fullmatch(r"\d+\.\d+|\d+(?:\.\d+)?\s+\d+(?:\.\d+)?", cleaned_q)
        ):
            spec = action_map.get(matched_action)
            if spec is not None:
                verb, button, count = spec
                return parse_command(
                    {"verb": verb, "args": {"target": {"query": cleaned_q}, "button": button, "count": count}}
                )

    return None


def _resolve_instant_named_target(
    cmd: Command,
    *,
    driver: DesktopDriver,
    mode: ExecutionMode,
    target_app: Optional[str],
):
    """Resolve `target={'query': ...}` via fast UIA lookup only (no screenshot); returns (cmd, el, ax_table, eff_app) or None."""
    target = cmd.args.get("target")
    if not (isinstance(target, dict) and "query" in target):
        return cmd, None, None, target_app
    ax_table = driver.read_ax_tree(target_app=target_app)
    if len(ax_table) == 0:
        return None
    hit = match_ax_unambiguous(target["query"], ax_table)
    if hit is None:
        return None
    el, _score = hit
    eff_app = target_app
    if mode == ExecutionMode.BACKGROUND and el.hwnd:
        if cmd.verb == "click" and cmd.args.get("button", "left") == "left" and cmd.args.get("count", 1) == 1:
            return parse_command({"verb": "el_press", "args": {"index": el.index}}), el, ax_table, eff_app
        if not eff_app:
            win = driver.active_window()
            eff_app = win.title if win else None
    norm = pixel_to_norm(driver, *el.center)
    new_args = dict(cmd.args)
    new_args["target"] = {"norm": norm}
    if mode == ExecutionMode.DRIVE and getattr(driver.capabilities(), "backend", "") == "rust":
        new_args.setdefault("ease_ms", 80)
    return parse_command({"verb": cmd.verb, "args": new_args}), el, ax_table, eff_app


def _resolve_shell_app_command(
    scope: str,
    app_query: str,
    *,
    driver: DesktopDriver,
    mode: ExecutionMode,
) -> Optional[Tuple[Command, AxElement, Any, Optional[str], bool]]:
    """Resolve app button/icon in `@taskbar` (single click) or `@desktop` (double click) with 0 screenshots."""
    if scope in ("@taskbar", "@shell"):
        tb_table = driver.read_ax_tree(target_app="@taskbar")
        if len(tb_table) > 0:
            hit = match_ax_unambiguous(app_query, tb_table)
            if hit is not None:
                el, _score = hit
                if mode == ExecutionMode.BACKGROUND and el.hwnd:
                    cmd = parse_command({"verb": "el_press", "args": {"index": el.index}})
                    return cmd, el, tb_table, "@taskbar", False
                args: Dict[str, Any] = {
                    "target": {"norm": pixel_to_norm(driver, *el.center)},
                    "button": "left",
                    "count": 1,
                }
                if mode == ExecutionMode.DRIVE and getattr(driver.capabilities(), "backend", "") == "rust":
                    args["ease_ms"] = 80
                return parse_command({"verb": "click", "args": args}), el, tb_table, "@taskbar", False

    if scope in ("@desktop", "@shell"):
        dt_table = driver.read_ax_tree(target_app="@desktop")
        if len(dt_table) > 0:
            hit = match_ax_unambiguous(
                app_query,
                dt_table,
                interactive_roles=INTERACTIVE_ROLES | {"row"},
            )
            if hit is not None:
                el, _score = hit
                args = {
                    "target": {"norm": pixel_to_norm(driver, *el.center)},
                    "button": "left",
                    "count": 2,
                }
                if mode == ExecutionMode.DRIVE and getattr(driver.capabilities(), "backend", "") == "rust":
                    args["ease_ms"] = 80
                return parse_command({"verb": "double", "args": args}), el, dt_table, "@desktop", True
    return None


def execute_instant_command(
    text: str,
    *,
    driver: DesktopDriver,
    safety_gate: Optional[SafetyGate] = None,
    mode: ExecutionMode = ExecutionMode.BACKGROUND,
    target_app: Optional[str] = None,
    confirm_fn: Optional[Callable[[Command, str, int], bool]] = None,
    exclude_hwnds: Sequence[int] = (),
    skip_drive_verbs_in_background: bool = False,
) -> Optional[CommandResult]:
    """Recognize, gate, and execute a zero-LLM instant command if matched; returns None otherwise."""
    gate = safety_gate or SafetyGate()
    force_drive = False
    shell_intent = parse_shell_app_intent(text) if not target_app else None
    if shell_intent is not None:
        scope, app_query = shell_intent
        shell_hit = _resolve_shell_app_command(scope, app_query, driver=driver, mode=mode)
        if shell_hit is None:
            return None
        exec_cmd, target_el, ax_table, eff_app, force_drive = shell_hit
    else:
        cmd = parse_instant_command(text)
        if cmd is None and is_browser_chord_candidate(text):
            active = driver.active_window()
            cmd = parse_instant_command(
                text,
                active_window_title=active.title if active else "",
                active_process_name=active.process_name if active else "",
            )
        if cmd is None:
            return None

        resolved = _resolve_instant_named_target(cmd, driver=driver, mode=mode, target_app=target_app)
        if resolved is None:
            return None
        exec_cmd, target_el, ax_table, eff_app = resolved

    if (
        mode == ExecutionMode.BACKGROUND
        and target_el is None
        and not eff_app
        and exec_cmd.verb in ("click", "double", "right_click", "scroll")
    ):
        eff_app = safe_background_target_app(driver, exclude_hwnds)

    active_label = eff_app or ""
    if not active_label and exec_cmd.verb == "press":
        try:
            act_win = driver.active_window()
            active_label = (act_win.process_name or act_win.title) if act_win else ""
        except Exception:
            active_label = ""

    decision = gate.evaluate(exec_cmd, mode=mode, target_el=target_el, active_app=active_label)
    if decision.verdict == GateVerdict.DENY:
        return CommandResult(ok=False, via="gate-deny", error_code="bad_command", message=decision.reason)
    if decision.verdict == GateVerdict.CONFIRM:
        if confirm_fn is None or not confirm_fn(exec_cmd, decision.reason, decision.tier):
            return CommandResult(ok=False, via="gate-confirm", error_code="requires_confirm", message=decision.reason)

    if (
        skip_drive_verbs_in_background
        and mode == ExecutionMode.BACKGROUND
        and (force_drive or command_requires_drive(exec_cmd, target_el))
    ):
        return CommandResult(
            ok=False,
            via="needs-drive",
            error_code="requires_drive",
            message=f"'{exec_cmd.verb}' requires Drive mode for physical pointer/key input",
        )

    if exec_cmd.verb == "draw" and exec_cmd.args.get("action") == "clear":
        ok = driver.clear_overlay()
        return CommandResult(ok=bool(ok), via="overlay", message="cleared overlay")

    if exec_cmd.verb == "open_target":
        url = exec_cmd.args.get("target", "")
        if mode in (ExecutionMode.DRY_RUN, ExecutionMode.GUIDE):
            return CommandResult(ok=True, via=mode.value, message=f"would open {url}")
        opened = bool(webbrowser.open(url))
        return CommandResult(ok=opened, via="browser-open", message=url if opened else "open failed")

    res = driver.execute(exec_cmd, mode=mode, target_el=target_el, ax_table=ax_table, target_app=eff_app)
    if (
        res.ok
        and target_el is None
        and decision.verdict == GateVerdict.ALLOW
        and mode not in (ExecutionMode.DRY_RUN, ExecutionMode.GUIDE)
    ):
        _record_safe_repeat(exec_cmd)
    return res
