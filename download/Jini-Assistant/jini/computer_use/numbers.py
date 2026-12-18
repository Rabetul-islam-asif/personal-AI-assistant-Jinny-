"""Numbered UIA overlay badges ('show numbers' / 'click N' / EN & BN) with stale & gate guards."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple, Union

from jini.desktop.driver_base import DesktopDriver, OverlayShape, pixel_to_norm
from jini.desktop.elements import INTERACTIVE_ROLES, AxElement, AxElementTable
from jini.safety.gate import GateVerdict, SafetyGate
from jini.safety.modes import ExecutionMode

MAX_BADGES = 48
BADGE_LIFETIME_S = 20.0
_HALF = 14

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

_EN_WORDS: List[str] = (
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
for _tens in ("twenty", "thirty", "forty"):
    _EN_WORDS.append(_tens)
    _EN_WORDS.extend(f"{_tens} {_EN_WORDS[i]}" for i in range(1, 10))

_BN_WORDS: dict[str, int] = {
    "এক": 1, "দুই": 2, "তিন": 3, "চার": 4, "পাঁচ": 5,
    "ছয়": 6, "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9, "নয়": 9,
    "দশ": 10, "এগারো": 11, "বারো": 12, "তেরো": 13, "চৌদ্দ": 14,
    "পনেরো": 15, "ষোলো": 16, "সতেরো": 17, "আঠারো": 18, "উনিশ": 19, "বিশ": 20,
}

_EN_SHOW_RE = re.compile(r"^show\s+(?:the\s+)?numbers?$")
_EN_HIDE_RE = re.compile(r"^(?:hide|clear|close)\s+(?:the\s+)?numbers?$")
_EN_CLICK_RE = re.compile(r"^(?:click|tap|press)\s+(?:number\s+)?(.+)$")

_BN_SHOW_RE = re.compile(r"^(?:নম্বর|নাম্বার|নম্বরগুলো|সংখ্যা)\s*(?:দেখাও|দেখান|দেখা|অন\s*করো|চালু\s*করো)$")
_BN_HIDE_RE = re.compile(r"^(?:নম্বর|নাম্বার|নম্বরগুলো|সংখ্যা)\s*(?:লুকাও|সরাও|বন্ধ\s*করো|মুছে\s*ফেলো|হাইড\s*করো)$")
_BN_CLICK_1_RE = re.compile(r"^(.+?)\s*(?:নম্বরে|নাম্বারে|নম্বর|নাম্বার|তে)\s*(?:ক্লিক|ট্যাপ|চাপো)(?:\s*(?:করো|করুন|দাও|দিন))?$")
_BN_CLICK_2_RE = re.compile(
    r"^(?:নম্বর|নাম্বার|ক্লিক)\s+(.+?)(?:\s+(?:ক্লিক|ট্যাপ)(?:\s*(?:করো|করুন|দাও|দিন))?|\s+(?:করো|করুন|দাও|দিন))?$"
)


@dataclass(frozen=True)
class BadgeResult:
    ok: bool
    message: str
    error_code: str = ""
    count: int = 0
    element: Optional[AxElement] = None


def _selection_value(raw: str) -> int:
    cleaned = raw.translate(_BN_DIGITS).strip().replace("-", " ")
    cleaned = " ".join(cleaned.split()).lower()
    if re.fullmatch(r"[1-9]\d?", cleaned):
        val = int(cleaned)
        return val if 1 <= val <= MAX_BADGES else 0
    if cleaned in _EN_WORDS:
        val = _EN_WORDS.index(cleaned)
        return val if 1 <= val <= MAX_BADGES else 0
    if cleaned in _BN_WORDS:
        return _BN_WORDS[cleaned]
    return 0


def parse_number_command(text: str, *, active: bool = False) -> Optional[Union[str, int]]:
    """Parse EN/BN numbered-badge commands.

    Returns:
      - `"show"` to display numbered badges
      - `"hide"` to clear badges
      - `1..48` for a valid numbered click
      - `0` for an explicitly malformed/out-of-range selection (never forward to LLM)
      - `None` when the text is unrelated to numbered badges
    """
    raw = " ".join(str(text or "").strip().rstrip(".!?।\u0964").split())
    if not raw:
        return None
    low = raw.lower()

    if _EN_SHOW_RE.fullmatch(low) or _BN_SHOW_RE.fullmatch(raw):
        return "show"
    if _EN_HIDE_RE.fullmatch(low) or _BN_HIDE_RE.fullmatch(raw):
        return "hide"

    m_en = _EN_CLICK_RE.fullmatch(low)
    if m_en:
        val_txt = m_en.group(1).strip()
        idx = _selection_value(val_txt)
        if idx:
            return idx
        first_tok = val_txt.replace("-", " ").split(" ", 1)[0]
        if (
            active
            or low.startswith("click number")
            or re.match(r"^[+\-#]?\d", val_txt)
            or first_tok in ("fifty", "sixty", "seventy", "eighty", "ninety")
            or first_tok in _EN_WORDS
        ):
            return 0
        return None

    m_bn1 = _BN_CLICK_1_RE.fullmatch(raw)
    if m_bn1:
        idx = _selection_value(m_bn1.group(1))
        return idx if idx else (0 if active or re.search(r"[\d০-৯]", m_bn1.group(1)) else None)

    m_bn2 = _BN_CLICK_2_RE.fullmatch(raw)
    if m_bn2:
        token = m_bn2.group(1).strip()
        if raw.startswith("ক্লিক") and not (active or re.search(r"[\d০-৯]", token) or token in _BN_WORDS):
            return None
        idx = _selection_value(token)
        return idx if idx else 0

    if active and low == "click":
        return 0
    return None


def _display_bounds(driver: DesktopDriver) -> Tuple[int, int, int, int]:
    try:
        displays = driver.displays()
    except Exception:
        displays = []
    if displays:
        vx, vy, vw, vh = displays[0].bounds
        for d in displays[1:]:
            dx, dy, dw, dh = d.bounds
            x0, y0 = min(vx, dx), min(vy, dy)
            x1, y1 = max(vx + vw, dx + dw), max(vy + vh, dy + dh)
            vx, vy, vw, vh = x0, y0, max(1, x1 - x0), max(1, y1 - y0)
        return vx, vy, vw, vh
    return 0, 0, 1920, 1080


def layout_badges(
    ax_table: AxElementTable,
    screen_bounds: Tuple[int, int, int, int],
    *,
    max_badges: int = MAX_BADGES,
    half: int = _HALF,
) -> Tuple[List[Tuple[int, int]], List[AxElement]]:
    """Compute non-overlapping badge centers beside interactive UIA elements."""
    vx, vy, vw, vh = screen_bounds
    candidates: List[AxElement] = []
    for el in ax_table:
        x, y, w, h = el.rect
        if not el.enabled or el.is_password:
            continue
        if w <= 0 or h <= 0:
            continue
        if el.role.lower() not in INTERACTIVE_ROLES:
            continue
        cx, cy = el.center
        if not (vx <= cx < vx + vw and vy <= cy < vy + vh):
            continue
        candidates.append(el)

    candidates.sort(key=lambda e: (e.rect[1], e.rect[0], e.index))
    rects = [(e.rect[0], e.rect[1], e.rect[0] + e.rect[2], e.rect[1] + e.rect[3]) for e in candidates]

    points: List[Tuple[int, int]] = []
    targets: List[AxElement] = []

    def _crowded(px: int, py: int) -> bool:
        return any(abs(ex - px) < 33 and abs(ey - py) < 32 for ex, ey in points)

    def _free(px: int, py: int) -> bool:
        if px < vx + half + 2 or py < vy + half + 2:
            return False
        if px > vx + vw - half - 2 or py > vy + vh - half - 2:
            return False
        if _crowded(px, py):
            return False
        return not any(
            (px + half) > left and (px - half) < right and (py + half) > top and (py - half) < bottom
            for left, top, right, bottom in rects
        )

    for el, (left, top, right, bottom) in zip(candidates, rects):
        hit = ax_table.element_at(*el.center)
        if hit is not None and hit.index != el.index and hit.role.lower() in INTERACTIVE_ROLES:
            continue
        mid_y = (top + bottom) // 2
        mid_x = (left + right) // 2
        options = (
            (left - half - 5, mid_y),
            (right + half + 5, mid_y),
            (mid_x, bottom + half + 3),
            (mid_x, top - half - 3),
        )
        chosen_pt = next((pt for pt in options if _free(pt[0], pt[1])), None)
        if chosen_pt is None:
            fx = max(vx + half + 2, min(vx + vw - half - 2, left))
            fy = max(vy + half + 2, min(vy + vh - half - 2, top))
            if _crowded(fx, fy):
                continue
            chosen_pt = (int(fx), int(fy))
        else:
            chosen_pt = (int(chosen_pt[0]), int(chosen_pt[1]))
        points.append(chosen_pt)
        targets.append(el)
        if len(targets) >= max_badges:
            break

    return points, targets


class NumberedBadgesController:
    """Manages active numbered overlay badges with auto-expiry and clear-before-click safety."""

    def __init__(self, *, lifetime_s: float = BADGE_LIFETIME_S, max_badges: int = MAX_BADGES) -> None:
        self.lifetime_s = float(lifetime_s)
        self.max_badges = int(max_badges)
        self._lock = threading.Lock()
        self._targets: Optional[List[AxElement]] = None
        self._expires_at = 0.0
        self._timer: Optional[threading.Timer] = None
        self._driver: Optional[DesktopDriver] = None

    @property
    def active(self) -> bool:
        with self._lock:
            return bool(self._targets)

    def clear(self, driver: Optional[DesktopDriver] = None) -> None:
        with self._lock:
            timer = self._timer
            self._timer = None
            had_targets = self._targets is not None
            self._targets = None
            self._expires_at = 0.0
            drv = driver if driver is not None else self._driver
            self._driver = None
        if timer is not None:
            timer.cancel()
        if had_targets and drv is not None:
            try:
                drv.clear_overlay()
            except Exception:
                pass

    def show(
        self,
        driver: DesktopDriver,
        *,
        target_app: Optional[str] = None,
        clock_fn: Callable[[], float] = time.monotonic,
        schedule_timer: bool = True,
    ) -> BadgeResult:
        self.clear(driver)
        table = driver.read_ax_tree(target_app=target_app)
        bounds = _display_bounds(driver)
        points, targets = layout_badges(table, bounds, max_badges=self.max_badges)
        if not targets:
            return BadgeResult(
                ok=False,
                error_code="no_controls",
                message="No interactive controls found in the active window.",
            )

        shapes = [
            OverlayShape(
                kind="step",
                point=pt,
                radius=_HALF,
                step_num=idx,
                text=str(idx),
                color="#00f0ff",
            )
            for idx, pt in enumerate(points, start=1)
        ]
        driver.draw_overlay(shapes)

        timer: Optional[threading.Timer] = None
        if schedule_timer and self.lifetime_s > 0:
            timer = threading.Timer(self.lifetime_s, self.clear)
            timer.daemon = True
            timer.start()

        with self._lock:
            self._targets = targets
            self._expires_at = clock_fn() + self.lifetime_s
            self._timer = timer
            self._driver = driver

        return BadgeResult(
            ok=True,
            count=len(targets),
            message=f"Showing {len(targets)} numbered badges. Say 'click 1' or 'hide numbers'.",
        )

    def click_number(
        self,
        number: int,
        *,
        driver: DesktopDriver,
        safety_gate: SafetyGate,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        confirm_fn: Optional[Callable[[AxElement, str, int], bool]] = None,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> BadgeResult:
        with self._lock:
            targets = self._targets
            expires_at = self._expires_at
            timer = self._timer
            self._targets = None
            self._expires_at = 0.0
            self._timer = None
            self._driver = None
        if timer is not None:
            timer.cancel()
        # Clear overlay BEFORE awaiting confirmation or executing click.
        try:
            driver.clear_overlay()
        except Exception:
            pass

        if not targets or clock_fn() >= expires_at or number < 1 or number > len(targets):
            return BadgeResult(
                ok=False,
                error_code="no_matching_number",
                message="No matching active badge number. Say 'show numbers' first.",
            )

        chosen = targets[number - 1]
        fresh = driver.read_ax_tree()
        valid, stale_reason = fresh.verify_still_valid(chosen)
        if not valid:
            return BadgeResult(
                ok=False,
                error_code=stale_reason or "stale_target",
                message="That control moved or disappeared. Say 'show numbers' again.",
                element=chosen,
            )

        active_win = driver.active_window()
        active_app = active_win.title if active_win is not None else ""
        cmd = {"verb": "el_press", "args": {"index": chosen.index}}
        decision = safety_gate.evaluate(
            cmd,
            mode=mode,
            target_el=chosen,
            active_app=active_app,
        )
        if decision.verdict == GateVerdict.DENY:
            return BadgeResult(
                ok=False,
                error_code="gate_denied",
                message=decision.reason,
                element=chosen,
            )
        if decision.verdict == GateVerdict.CONFIRM:
            approved = bool(confirm_fn(chosen, decision.reason, decision.tier)) if confirm_fn else False
            if not approved:
                return BadgeResult(
                    ok=False,
                    error_code="requires_confirm",
                    message=decision.reason,
                    element=chosen,
                )

        res = driver.execute(cmd, mode=mode, target_el=chosen, ax_table=fresh)
        if not res.ok and mode == ExecutionMode.DRIVE and res.error_code in ("uia_failed", "unsupported"):
            nx, ny = pixel_to_norm(driver, *chosen.center)
            res = driver.execute(
                {"verb": "click", "args": {"target": {"norm": [nx, ny]}}},
                mode=mode,
                target_el=chosen,
                ax_table=fresh,
            )
        if not res.ok:
            return BadgeResult(
                ok=False,
                error_code=res.error_code or "click_failed",
                message=res.message or "Failed to click selected badge.",
                element=chosen,
            )
        return BadgeResult(
            ok=True,
            count=1,
            message=f"Clicked badge #{number}.",
            element=chosen,
        )

    def handle_command(
        self,
        command: Union[str, int],
        *,
        driver: DesktopDriver,
        safety_gate: SafetyGate,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        confirm_fn: Optional[Callable[[AxElement, str, int], bool]] = None,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> BadgeResult:
        if command == "show":
            return self.show(driver, clock_fn=clock_fn)
        if command == "hide":
            self.clear(driver)
            return BadgeResult(ok=True, message="Numbers hidden.")
        if isinstance(command, int) and command > 0:
            return self.click_number(
                command,
                driver=driver,
                safety_gate=safety_gate,
                mode=mode,
                confirm_fn=confirm_fn,
                clock_fn=clock_fn,
            )
        self.clear(driver)
        return BadgeResult(
            ok=False,
            error_code="no_matching_number",
            message="No matching badge number. Say 'show numbers' first.",
        )
