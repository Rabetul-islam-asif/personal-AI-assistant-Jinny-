"""Accessibility element schemas (#1..#N) with strict password masking and stale-target verification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

TEXT_ROLES = frozenset({"field", "textarea", "searchfield", "combobox", "edit"})
INTERACTIVE_ROLES = TEXT_ROLES | frozenset(
    {"button", "checkbox", "radio", "link", "tab", "menuitem", "switch", "slider", "listitem"}
)

_SENSITIVE_TOKEN_PREFIX_RE = re.compile(
    r"\b(?:sk-|gh[pousr]_|xox[baprs]-|bearer\b|otp\b)", re.IGNORECASE
)
_SENSITIVE_LABEL_CONTENT_RE = re.compile(
    r"(?:@|://|www\.|\b(?:password|passcode|secret|token|api[ _-]?key|verification code)\b|[\w-]{26,}|(?:\d[ -]?){6,})",
    re.IGNORECASE,
)


def scrub_control_label(name: str, *, max_len: int = 80) -> str:
    """Scrub secrets, OTP codes, emails, URLs, and long tokens before sending UIA labels to LLMs."""
    if not isinstance(name, str) or not name:
        return ""
    cleaned = "".join(ch if (ch >= " " and ch != "\x7f") else " " for ch in name)
    compact = " ".join(cleaned.split()).strip()
    if not compact:
        return ""
    if _SENSITIVE_TOKEN_PREFIX_RE.search(compact) or _SENSITIVE_LABEL_CONTENT_RE.search(compact):
        return "[redacted]"
    return compact[:max_len]


@dataclass(frozen=True)
class AxElement:
    """Single UI Automation control normalized across Python and Rust drivers."""

    index: int
    role: str
    name: str
    automation_id: str
    rect: Tuple[int, int, int, int]  # physical screen pixels: (x, y, w, h)
    enabled: bool = True
    is_password: bool = False
    in_dialog: bool = False
    hwnd: int = 0
    patterns: Tuple[str, ...] = ()
    value: Optional[str] = None
    has_focus: bool = False

    def sanitized(self) -> "AxElement":
        """Strip any sensitive fields whenever is_password is True."""
        if not self.is_password:
            return self
        return AxElement(
            index=self.index,
            role=self.role,
            name="",
            automation_id="",
            rect=self.rect,
            enabled=self.enabled,
            is_password=True,
            in_dialog=self.in_dialog,
            hwnd=self.hwnd,
            patterns=(),
            value=None,
            has_focus=self.has_focus,
        )

    @property
    def center(self) -> Tuple[int, int]:
        x, y, w, h = self.rect
        return x + max(0, w) // 2, y + max(0, h) // 2

    def contains(self, px: int, py: int) -> bool:
        x, y, w, h = self.rect
        return w > 0 and h > 0 and x <= px < x + w and y <= py < y + h

    def to_dict(self) -> Dict[str, Any]:
        safe = self.sanitized()
        out: Dict[str, Any] = {
            "index": safe.index,
            "role": safe.role,
            "name": safe.name,
            "automation_id": safe.automation_id,
            "rect": list(safe.rect),
            "enabled": safe.enabled,
            "is_password": safe.is_password,
            "in_dialog": safe.in_dialog,
            "hwnd": safe.hwnd,
            "patterns": list(safe.patterns),
        }
        if safe.value is not None and not safe.is_password:
            out["value"] = safe.value
        if safe.has_focus:
            out["has_focus"] = True
        return out


class AxElementTable:
    """Indexed accessibility table (#1..#N) for one capture frame."""

    def __init__(self, elements: Iterable[AxElement] = (), *, truncated: bool = False):
        self._by_index: Dict[int, AxElement] = {}
        for item in elements:
            safe = item.sanitized()
            self._by_index[safe.index] = safe
        self.truncated = bool(truncated)

    def __len__(self) -> int:
        return len(self._by_index)

    def __iter__(self):
        return (self._by_index[k] for k in sorted(self._by_index))

    def get(self, index: int) -> Optional[AxElement]:
        return self._by_index.get(int(index))

    def element_at(self, px: int, py: int) -> Optional[AxElement]:
        """Return the smallest-area enclosing element at physical pixel (px, py)."""
        hits = [el for el in self._by_index.values() if el.contains(px, py)]
        if not hits:
            return None
        return min(hits, key=lambda el: (max(1, el.rect[2]) * max(1, el.rect[3]), -el.index))

    def format_for_prompt(self, max_items: int = 120) -> str:
        """Format compact prompt listing; password controls omit name/value entirely."""
        lines: List[str] = []
        for idx, el in enumerate(self):
            if idx >= max_items:
                lines.append(f"... ({len(self._by_index) - max_items} more elements omitted)")
                break
            if el.is_password:
                lines.append(f"[#{el.index} password-field (protected) {list(el.rect)}]")
                continue
            raw_label = el.name or el.automation_id or ""
            label = scrub_control_label(raw_label, max_len=80)
            label_part = f' "{label}"' if label else ""
            flags = []
            if not el.enabled:
                flags.append("disabled")
            if el.in_dialog:
                flags.append("dialog")
            flag_str = f" ({','.join(flags)})" if flags else ""
            lines.append(f"[#{el.index} {el.role}{label_part} {list(el.rect)}{flag_str}]")
        return "\n".join(lines)

    def verify_still_valid(self, expected: AxElement, *, max_shift_px: int = 24) -> Tuple[bool, str]:
        """Check an expected element against this refreshed table before acting."""
        live = self.get(expected.index)
        if live is None:
            return False, "stale_target"
        if live.is_password != expected.is_password:
            return False, "stale_target"
        if live.role != expected.role or (expected.name and live.name and live.name != expected.name):
            return False, "stale_target"
        if not live.enabled:
            return False, "element_disabled"
        ex, ey, ew, eh = expected.rect
        lx, ly, lw, lh = live.rect
        if abs(ex - lx) > max_shift_px or abs(ey - ly) > max_shift_px or abs(ew - lw) > max_shift_px or abs(eh - lh) > max_shift_px:
            return False, "stale_target"
        return True, ""
