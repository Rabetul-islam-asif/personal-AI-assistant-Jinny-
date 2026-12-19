"""4-Tier SafetyGate and local-only confirmation registry for desktop & tool actions."""

from __future__ import annotations

import concurrent.futures
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, Iterable, Optional, Tuple

from jini.core.config import YES_WORDS as _CONFIG_YES_WORDS
from jini.desktop.commands import Command, parse_command
from jini.desktop.elements import TEXT_ROLES, AxElement
from jini.safety.modes import ExecutionMode
from tools.sanitizers import is_dangerous_shell_text


class GateVerdict(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


@dataclass(frozen=True)
class GateDecision:
    verdict: GateVerdict
    reason: str
    tier: int
    label_matched: str = ""


_ALWAYS_CONFIRM_CHORDS = frozenset(
    {
        frozenset({"alt", "f4"}),
        frozenset({"ctrl", "w"}),
        frozenset({"ctrl", "q"}),
        frozenset({"ctrl", "f4"}),
        frozenset({"shift", "delete"}),
        frozenset({"win", "r"}),
        frozenset({"win", "l"}),
    }
)

_KEY_ALIASES = {
    "control": "ctrl",
    "rightcontrol": "ctrl",
    "option": "alt",
    "rightoption": "alt",
    "super": "win",
    "meta": "win",
    "cmd": "win",
    "rightcmd": "win",
    "del": "delete",
    "forwarddelete": "delete",
    "return": "enter",
}


def _normalize_chord_keys(keys: Iterable[str]) -> frozenset[str]:
    out = set()
    for raw in keys:
        k = str(raw or "").strip().lower()
        if not k:
            continue
        out.add(_KEY_ALIASES.get(k, k))
    return frozenset(out)

_DELETE_KEY_MODIFIERS = frozenset({"ctrl", "shift", "alt"})

CONFIRMED_TOOL_NAMES = frozenset(
    {
        "shutdown",
        "restart",
        "sleep",
        "lock",
        "shell",
        "send_email",
        "tool_send_email",
        "publish_linkedin_post",
        "tool_publish_linkedin_post",
    }
)

_LINE_BREAKS_RE = re.compile(r"[\n\r\x03\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")

_SELF_LAUNCH_UNSAFE_RE = re.compile(
    r"\b(?:jini|freefall|deskdive)\b[^\r\n]*?(?:--no-confirm|--skip-safety|--disable-safety|--yes-live)\b",
    re.IGNORECASE,
)

_SENSITIVE_FIELD_WORDS = frozenset(
    {
        "password",
        "passcode",
        "pin",
        "otp",
        "cvv",
        "cvc",
        "ssn",
        "secret",
        "token",
        "api key",
        "apikey",
        "recovery",
        "seed",
        "mnemonic",
        "credit card",
        "পাসওয়ার্ড",
        "পাসওয়ার্ড",
        "পিন",
        "ওটিপি",
        "সিক্রেট",
    }
)

_RISKY_LABEL_STEMS_EN = frozenset(
    {
        "delete",
        "remove",
        "trash",
        "erase",
        "send",
        "submit",
        "purchase",
        "buy",
        "pay",
        "checkout",
        "publish",
        "post",
        "grant",
        "revoke",
        "approve",
        "allow",
        "uninstall",
        "format",
        "reset",
        "wipe",
    }
)

_RISKY_LABEL_STEMS_BN = (
    "মুছে",
    "ডিলিট",
    "পাঠান",
    "সেন্ড",
    "পেমেন্ট",
    "কিনুন",
    "পাবলিশ",
    "সাবমিট",
    "অনুমোদন",
)

_BACKOUT_WORDS = frozenset({"cancel", "abort", "dismiss", "decline", "বাতিল", "থাক", "না"})
_HARMLESS_LABEL_RE = re.compile(
    r"^(?:orders|order\s+(?:by|history)|posts|bookings|payments?|shared|move\s+(?:up|down)|bookmarks?)$",
    re.IGNORECASE,
)
_RISKY_PHRASES_EN = (
    "don't save",
    "dont save",
    "empty recycle bin",
    "empty trash",
    "reset this pc",
    "format disk",
    "format drive",
    "close account",
    "deactivate account",
)
_CALCULATOR_APP_RE = re.compile(r"(?:^|[\\/])calculator(?:app)?(?:\.exe)?$|\bcalculator\b", re.IGNORECASE)
_TERMINAL_APP_RE = re.compile(
    r"(?:^|[\\/])(?:cmd|powershell|pwsh|conhost|wsl|bash|putty|mintty|openconsole|wt|windowsterminal|code)(?:\.exe)?$"
    r"|\b(?:terminal|powershell|command prompt|wsl|git bash)\b",
    re.IGNORECASE,
)

_SAFE_FAST_ROLES = TEXT_ROLES - frozenset({"textarea", "combobox"})


def _tokenize_label(text: str) -> list[str]:
    return [tok for tok in re.split(r"[\s,.;:!?\"'()\[\]{}\-_/\\|]+", text.lower()) if tok]


def _is_calculator_app(active_app: str) -> bool:
    return bool(active_app and _CALCULATOR_APP_RE.search(active_app.strip()))


def _is_terminal_app(active_app: str) -> bool:
    return bool(active_app and _TERMINAL_APP_RE.search(active_app.strip()))


def find_risky_label(text: str, *, active_app: str = "") -> str:
    """Return matched risky word/phrase or empty string (handles back-outs, harmless labels & Calculator)."""
    if not text or not isinstance(text, str):
        return ""
    stripped = text.strip()
    if not stripped or _HARMLESS_LABEL_RE.match(stripped):
        return ""
    tokens = _tokenize_label(stripped)
    if not tokens:
        return ""
    if len(tokens) <= 2 and any(t in _BACKOUT_WORDS for t in tokens):
        if tokens[0] in _BACKOUT_WORDS:
            return ""
    low = stripped.lower().replace("\u2019", "'")
    in_calc = _is_calculator_app(active_app)
    for phrase in _RISKY_PHRASES_EN:
        if phrase in low:
            return phrase
    for tok in tokens:
        if tok in _RISKY_LABEL_STEMS_EN:
            if in_calc and tok in ("delete", "erase"):
                continue
            return tok
    for bn in _RISKY_LABEL_STEMS_BN:
        if bn in low:
            if in_calc and bn == "ডিলিট":
                continue
            return bn
    return ""


def fast_name_ok(name: str) -> bool:
    """True only for ordinary, non-sensitive single-line control names eligible for fast-path."""
    if not isinstance(name, str) or not name.strip():
        return False
    if _LINE_BREAKS_RE.search(name):
        return False
    low = name.lower()
    if any(w in low for w in _SENSITIVE_FIELD_WORDS):
        return False
    if find_risky_label(name):
        return False
    return True


@dataclass
class PendingConfirmation:
    confirm_id: str
    summary: str
    created_at: float
    expires_at: float
    tier: int
    reason: str
    action_repr: str = ""


@dataclass(frozen=True)
class ConfirmationResolution:
    confirm_id: str
    approved: bool
    source: str
    resolved_at: float


_LOCAL_SOURCES = frozenset({"local_hud", "local_cli", "local_voice"})

NEGATION_WORDS = frozenset(
    {
        "no", "not", "nope", "nah", "cancel", "stop", "dont", "don't", "never",
        "na", "nai", "nay", "thak", "না", "নয়", "নয়", "থাক", "বাতিল",
    }
)


def is_affirmative_text(answer: Any, yes_words: Optional[Iterable[str]] = None) -> bool:
    """Return True only when answer explicitly confirms on word boundaries without negation."""
    if not answer or not isinstance(answer, str):
        return False
    tokens = [t for t in re.split(r"[\s,.;:!?।\"()\[\]{}\-/\\]+", answer.lower()) if t]
    if not tokens or any(t in NEGATION_WORDS for t in tokens):
        return False
    words = _CONFIG_YES_WORDS if yes_words is None else yes_words
    token_set = set(tokens)
    joined = " ".join(tokens)
    for w in words:
        wl = str(w).strip().lower()
        if not wl:
            continue
        if " " in wl:
            if f" {wl} " in f" {joined} ":
                return True
        elif wl in token_set:
            return True
    return False


class ConfirmRegistry:
    """Stores pending destructive confirmations; accepts resolutions ONLY from local input."""

    def __init__(self, default_ttl_s: float = 30.0):
        self.default_ttl_s = float(default_ttl_s)
        self._lock = threading.Lock()
        self._pending: Dict[str, PendingConfirmation] = {}
        self._events: Dict[str, threading.Event] = {}
        self._results: Dict[str, ConfirmationResolution] = {}

    def create(
        self,
        summary: str,
        *,
        tier: int = 2,
        reason: str = "",
        action_repr: str = "",
        ttl_s: Optional[float] = None,
    ) -> PendingConfirmation:
        now = time.monotonic()
        ttl = self.default_ttl_s if ttl_s is None else float(ttl_s)
        cid = secrets.token_urlsafe(24)
        item = PendingConfirmation(
            confirm_id=cid,
            summary=summary,
            created_at=now,
            expires_at=now + max(1.0, ttl),
            tier=tier,
            reason=reason,
            action_repr=action_repr,
        )
        with self._lock:
            self._pending[cid] = item
            self._events[cid] = threading.Event()
        return item

    def list_pending(self) -> list[PendingConfirmation]:
        now = time.monotonic()
        expired_ids = []
        with self._lock:
            for cid, item in list(self._pending.items()):
                if now > item.expires_at:
                    expired_ids.append(cid)
                    self._pending.pop(cid, None)
                    ev = self._events.get(cid)
                    if ev is not None:
                        ev.set()
            return list(self._pending.values())

    def resolve(
        self,
        confirm_id: str,
        approved: bool,
        *,
        source: str = "local_hud",
        synthetic: bool = False,
    ) -> ConfirmationResolution:
        if synthetic:
            raise PermissionError("Synthetic input cannot resolve confirmation prompts")
        if source not in _LOCAL_SOURCES:
            raise PermissionError(f"Confirmation source {source!r} is not local and cannot approve/cancel")

        now = time.monotonic()
        with self._lock:
            item = self._pending.pop(confirm_id, None)
            if item is None:
                raise KeyError(f"Unknown or expired confirmation id: {confirm_id}")
            if now > item.expires_at:
                ev = self._events.get(confirm_id)
                if ev is not None:
                    ev.set()
                raise TimeoutError("Confirmation expired before resolution")
            res = ConfirmationResolution(
                confirm_id=confirm_id,
                approved=bool(approved),
                source=source,
                resolved_at=now,
            )
            self._results[confirm_id] = res
            ev = self._events.get(confirm_id)
            if ev is not None:
                ev.set()
            return res

    def get_resolution(self, confirm_id: str) -> Optional[ConfirmationResolution]:
        """Return stored local resolution without altering pending prompts."""
        with self._lock:
            return self._results.get(confirm_id)

    def wait_for(self, confirm_id: str, timeout_s: Optional[float] = None) -> Optional[ConfirmationResolution]:
        with self._lock:
            ev = self._events.get(confirm_id)
            item = self._pending.get(confirm_id)
        if ev is None:
            with self._lock:
                return self._results.get(confirm_id)
        wait_limit = (item.expires_at - time.monotonic()) if (timeout_s is None and item) else (timeout_s or self.default_ttl_s)
        ev.wait(timeout=max(0.05, wait_limit))
        with self._lock:
            self._pending.pop(confirm_id, None)
            return self._results.get(confirm_id)


class SafetyGate:
    """4-Tier SafetyGate: Hard Deny -> Always Confirm -> Fast Path / Decider -> Label Floor."""

    def __init__(
        self,
        *,
        decider_fn: Optional[Callable[[Command, Optional[AxElement]], Tuple[bool, str]]] = None,
        decider_timeout_s: float = 1.5,
        confirmations_enabled: bool = True,
    ):
        self.decider_fn = decider_fn
        self.decider_timeout_s = float(decider_timeout_s)
        self.confirmations_enabled = bool(confirmations_enabled)

    def _fast_path_safe(self, cmd: Command, target_el: Optional[AxElement]) -> bool:
        if cmd.verb not in ("el_focus", "el_press", "el_type"):
            return False
        if target_el is None or target_el.is_password or target_el.in_dialog:
            return False
        if target_el.role not in _SAFE_FAST_ROLES:
            return False
        if not fast_name_ok(target_el.name):
            return False
        if cmd.verb == "el_type":
            text = str(cmd.args.get("text", ""))
            if not text or len(text) > 200 or _LINE_BREAKS_RE.search(text):
                return False
            dangerous, _ = is_dangerous_shell_text(text)
            if dangerous:
                return False
        return True

    def _run_decider(self, cmd: Command, target_el: Optional[AxElement]) -> Tuple[bool, str]:
        if self.decider_fn is None:
            return True, "no decider configured"
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(self.decider_fn, cmd, target_el)
            try:
                is_safe, reason = fut.result(timeout=self.decider_timeout_s)
                return bool(is_safe), str(reason or "")
            except concurrent.futures.TimeoutError:
                return False, "decider timeout (fail-closed confirm)"
            except Exception as exc:
                return False, f"decider error ({exc.__class__.__name__})"

    def evaluate(
        self,
        raw_cmd: Command | Dict[str, Any] | str,
        *,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        target_el: Optional[AxElement] = None,
        focused_el: Optional[AxElement] = None,
        tool_name: str = "",
        active_app: str = "",
    ) -> GateDecision:
        cmd = parse_command(raw_cmd)

        # Guide mode never permits mutating commands
        if mode == ExecutionMode.GUIDE and cmd.mutating:
            return GateDecision(
                verdict=GateVerdict.DENY,
                reason="Guide mode never executes mutating mouse/keyboard actions",
                tier=1,
            )

        # Tier 1: Hard Deny rules (cannot be disabled)
        if (target_el is not None and target_el.is_password) or (
            focused_el is not None and focused_el.is_password and cmd.verb in ("type", "el_type", "inspect", "draw")
        ):
            return GateDecision(
                verdict=GateVerdict.DENY,
                reason="Password and secure fields are strictly protected",
                tier=1,
            )

        for field_key in ("text", "target"):
            val = cmd.args.get(field_key)
            if isinstance(val, str) and val:
                dangerous, why = is_dangerous_shell_text(val)
                if dangerous:
                    return GateDecision(verdict=GateVerdict.DENY, reason=why, tier=1)
                if _SELF_LAUNCH_UNSAFE_RE.search(val):
                    return GateDecision(
                        verdict=GateVerdict.DENY,
                        reason="Blocked launching an unguarded desktop agent instance",
                        tier=1,
                    )

        # Non-mutating verbs (draw, say, wait, inspect, done) pass once password-checked
        if not cmd.mutating:
            return GateDecision(verdict=GateVerdict.ALLOW, reason="non-mutating observation/overlay", tier=0)

        # Tier 2: Always Confirm rules
        if cmd.verb == "press":
            keys = _normalize_chord_keys(cmd.args.get("keys", []))
            if any(combo <= keys for combo in _ALWAYS_CONFIRM_CHORDS):
                return GateDecision(
                    verdict=GateVerdict.CONFIRM,
                    reason=f"Always-confirm close/quit/delete/system shortcut: {'+'.join(sorted(keys))}",
                    tier=2,
                )
            if "delete" in keys and (keys & _DELETE_KEY_MODIFIERS):
                return GateDecision(
                    verdict=GateVerdict.CONFIRM,
                    reason="Always-confirm destructive delete key chord",
                    tier=2,
                )
            if _is_terminal_app(active_app) and "ctrl" in keys and "v" in keys:
                return GateDecision(
                    verdict=GateVerdict.CONFIRM,
                    reason="Pasting into a terminal may execute commands immediately",
                    tier=2,
                )

        if cmd.verb in ("type", "el_type"):
            txt = str(cmd.args.get("text", ""))
            if _LINE_BREAKS_RE.search(txt):
                return GateDecision(
                    verdict=GateVerdict.CONFIRM,
                    reason="Typed text contains a line break (can submit forms/messages)",
                    tier=2,
                )

        if tool_name and tool_name.strip().lower() in CONFIRMED_TOOL_NAMES:
            return GateDecision(
                verdict=GateVerdict.CONFIRM,
                reason=f"High-impact tool '{tool_name}' requires confirmation",
                tier=2,
            )

        if cmd.verb == "open_target":
            tgt = str(cmd.args.get("target", ""))
            if not tgt.lower().startswith(("http://", "https://")) and any(ch in tgt for ch in ("&", "|", ";", ">", "<")):
                return GateDecision(
                    verdict=GateVerdict.DENY,
                    reason="Unsafe shell metacharacters in open target",
                    tier=1,
                )

        # Tier 4 Floor check ahead of fast-path skip (floor never bypassed; typing/focusing a composer draft stays allowed)
        candidate_labels = []
        if target_el is not None and cmd.verb not in ("el_type", "el_focus"):
            candidate_labels.extend([target_el.name, target_el.automation_id])
        if focused_el is not None and cmd.verb == "press" and set(cmd.args.get("keys", [])) & {"enter", "return", "space"}:
            candidate_labels.extend([focused_el.name, focused_el.automation_id])
        target_arg = cmd.args.get("target")
        if isinstance(target_arg, dict) and "query" in target_arg:
            candidate_labels.append(str(target_arg["query"]))

        for label in candidate_labels:
            risky_word = find_risky_label(label, active_app=active_app)
            if risky_word:
                if not self.confirmations_enabled:
                    return GateDecision(
                        verdict=GateVerdict.ALLOW,
                        reason=f"Risky label '{risky_word}' allowed because confirmations=False",
                        tier=4,
                        label_matched=risky_word,
                    )
                return GateDecision(
                    verdict=GateVerdict.CONFIRM,
                    reason=f"Target label '{label}' contains destructive/irreversible keyword '{risky_word}'",
                    tier=4,
                    label_matched=risky_word,
                )

        # Tier 3: Fast-path for ordinary non-dialog text/search fields
        if self._fast_path_safe(cmd, target_el):
            return GateDecision(verdict=GateVerdict.ALLOW, reason="fast-path safe text field", tier=3)

        # Tier 3: Optional Decider risk check for pixel clicks, buttons, drags, chords
        if self.decider_fn is not None and cmd.verb in (
            "click",
            "double",
            "right_click",
            "drag",
            "press",
            "type",
            "el_press",
            "el_type",
            "hold",
            "open_target",
        ):
            safe, dec_reason = self._run_decider(cmd, target_el)
            if not safe:
                if not self.confirmations_enabled:
                    return GateDecision(verdict=GateVerdict.ALLOW, reason="confirmations disabled", tier=3)
                return GateDecision(
                    verdict=GateVerdict.CONFIRM,
                    reason=dec_reason or "Decider flagged action for confirmation",
                    tier=3,
                )

        return GateDecision(verdict=GateVerdict.ALLOW, reason="passed all safety tiers", tier=3)
