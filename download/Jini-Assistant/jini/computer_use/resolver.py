"""Hybrid target Resolver: UIA #N fuzzy/ordinal scoring first (~5ms/$0), Decider choice, then Vision Grounder."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from jini.computer_use.decider import LocalHeuristicDecider, question_target
from jini.desktop.driver_base import DesktopDriver
from jini.desktop.elements import INTERACTIVE_ROLES, TEXT_ROLES, AxElement, AxElementTable
from jini.desktop.frame_ring import Frame

BUTTON_LIKE_ROLES = frozenset(
    {"button", "checkbox", "radio", "link", "tab", "menuitem", "switch", "slider", "listitem"}
)
_GENERIC_LIST_ROLES = frozenset({"listitem", "row", "button", "link", "menuitem", "tab", "treeitem", "option"})
_GENERIC_ORDINAL_NOUNS = frozenset(
    {
        "profile", "notification", "request", "item", "row", "card", "post",
        "video", "result", "message", "chat", "option", "entry", "file",
        "folder", "contact", "email", "mail", "track", "song", "icon", "tile",
        "প্রোফাইল", "নোটিফিকেশন", "রিকোয়েস্ট", "আইটেম", "পোস্ট", "ভিডিও", "মেসেজ", "ফাইল",
    }
)
ROLE_WORDS: Dict[str, Set[str]] = {
    "field": set(TEXT_ROLES),
    "box": set(TEXT_ROLES),
    "input": set(TEXT_ROLES),
    "textbox": set(TEXT_ROLES),
    "searchbox": set(TEXT_ROLES),
    "bar": set(TEXT_ROLES),
    "button": set(BUTTON_LIKE_ROLES),
    "btn": {"button"},
    "link": {"link"},
    "checkbox": {"checkbox"},
    "tab": {"tab", "radio"},
    "menu": {"menuitem"},
    "বক্স": set(TEXT_ROLES),
    "বাটন": set(BUTTON_LIKE_ROLES),
    "ট্যাব": {"tab", "radio"},
    "লিংক": {"link"},
}
ORDINALS: Dict[str, int] = {
    "first": 1, "1st": 1, "প্রথম": 1, "১ম": 1,
    "second": 2, "2nd": 2, "দ্বিতীয়": 2, "দ্বিতীয়": 2, "২য়": 2, "২য়": 2,
    "third": 3, "3rd": 3, "তৃতীয়": 3, "তৃতীয়": 3, "৩য়": 3, "৩য়": 3,
    "fourth": 4, "4th": 4, "চতুর্থ": 4,
    "fifth": 5, "5th": 5, "পঞ্চম": 5,
    "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7,
    "eighth": 8, "8th": 8,
    "ninth": 9, "9th": 9,
    "tenth": 10, "10th": 10,
    "last": -1, "শেষ": -1,
}
STOP_WORDS = frozenset(
    {
        "the", "a", "an", "on", "in", "of", "to", "at", "for", "please",
        "that", "this", "it", "one", "item", "element", "named", "called",
        "labeled", "with", "list", "page", "screen", "window", "click",
        "open", "press", "tap", "এটা", "ওটা", "ক্লিক", "করো",
    }
)


_CALC_TOKEN_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "0": ("0", "zero", "num0button"),
    "1": ("1", "one", "num1button"),
    "2": ("2", "two", "num2button"),
    "3": ("3", "three", "num3button"),
    "4": ("4", "four", "num4button"),
    "5": ("5", "five", "num5button"),
    "6": ("6", "six", "num6button"),
    "7": ("7", "seven", "num7button"),
    "8": ("8", "eight", "num8button"),
    "9": ("9", "nine", "num9button"),
    "+": ("plus", "add", "plusbutton"),
    "-": ("minus", "subtract", "minusbutton"),
    "*": ("multiply", "times", "multiplybutton"),
    "/": ("divide", "dividebutton"),
    "=": ("equal", "equals", "equalbutton"),
    "plus": ("plus", "add", "plusbutton"),
    "minus": ("minus", "subtract", "minusbutton"),
    "multiply": ("multiply", "times", "multiplybutton"),
    "divide": ("divide", "dividebutton"),
    "equal": ("equal", "equals", "equalbutton"),
}


def tokenize_target(text: str) -> List[str]:
    out: List[str] = []
    for tok in re.findall(r"[a-z0-9\u0980-\u09ff]+", str(text or "").lower()):
        out.append(tok[:-1] if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss") else tok)
    return out


@dataclass(frozen=True)
class FoundTarget:
    x: int
    y: int
    label: str
    via: str  # "ax" | "ax_choice" | "grounder:<name>"
    ms: float
    score: float = 1.0
    role: str = ""
    element_index: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "x": self.x,
            "y": self.y,
            "label": self.label,
            "via": self.via,
            "ms": round(self.ms, 2),
            "role": self.role,
            "element_index": self.element_index,
        }


def _candidate_tokens(el: AxElement) -> Set[str]:
    if el.is_password:
        return set()
    raw = " ".join(p for p in (el.name, el.automation_id, el.value or "") if p)
    return set(tokenize_target(raw))


def score_ax_element(
    content_tokens: List[str],
    roles: Optional[Set[str]],
    el: AxElement,
    *,
    interactive_roles: Optional[Set[str] | frozenset[str]] = None,
) -> float:
    if not el.enabled or el.is_password:
        return 0.0
    x, y, w, h = el.rect
    if w <= 0 or h <= 0:
        return 0.0
    cw = _candidate_tokens(el)
    if not content_tokens:
        score = 0.65 if roles else 0.0
    else:
        def _token_hit(tok: str) -> bool:
            if tok in cw or any(c.startswith(tok) or tok.startswith(c) for c in cw if len(c) > 2):
                return True
            syns = _CALC_TOKEN_SYNONYMS.get(tok)
            return bool(syns and any(s in cw for s in syns))

        hits = sum(1 for tok in content_tokens if _token_hit(tok))
        score = hits / float(len(content_tokens))
    if roles:
        score = score + 0.3 if el.role in roles else score * 0.5
    allowed_roles = INTERACTIVE_ROLES if interactive_roles is None else interactive_roles
    if el.role not in allowed_roles:
        score *= 0.6
    return min(1.0, score)


def _score_ax_candidates(
    target: str,
    ax_table: AxElementTable,
    *,
    interactive_roles: Optional[Set[str] | frozenset[str]] = None,
) -> Tuple[List[str], Optional[int], List[Tuple[float, AxElement]]]:
    toks = tokenize_target(target)
    ordinal = next((ORDINALS[t] for t in toks if t in ORDINALS), None)
    roles: Optional[Set[str]] = None
    for t in toks:
        if t in ROLE_WORDS:
            roles = (roles or set()) | ROLE_WORDS[t]
    content = [t for t in toks if t not in STOP_WORDS and t not in ORDINALS and t not in ROLE_WORDS]

    scored: List[Tuple[float, AxElement]] = []
    for el in ax_table:
        s = score_ax_element(content, roles, el, interactive_roles=interactive_roles)
        if s > 0.0:
            scored.append((s, el))
    scored.sort(key=lambda pair: (pair[0], bool(pair[1].in_dialog), -pair[1].rect[1]), reverse=True)
    return content, ordinal, scored


def _select_ordinal_candidate(ordinal: int, scored: List[Tuple[float, AxElement]], best: float) -> Optional[Tuple[AxElement, float]]:
    group = [(s, el) for s, el in scored if s >= best - 0.15]
    # Popover / dialog layer priority: open menus/dialogs win over background page.
    dialog_items = [(s, el) for s, el in group if el.in_dialog]
    if dialog_items:
        group = dialog_items
    role_counts: Dict[str, int] = {}
    for _, el in group:
        role_counts[el.role] = role_counts.get(el.role, 0) + 1
    chosen_role = max(role_counts, key=lambda r: (role_counts[r], r in INTERACTIVE_ROLES))
    ordered = sorted(
        (el for _, el in group if el.role == chosen_role),
        key=lambda el: (round(el.rect[1] / 8), el.rect[0]),
    )
    if not ordered:
        return None
    idx = (len(ordered) - 1) if ordinal == -1 else (ordinal - 1)
    if idx < 0 or idx >= len(ordered):
        return None
    return ordered[idx], best


def match_ax(target: str, ax_table: AxElementTable, *, threshold: float = 0.5) -> Optional[Tuple[AxElement, float]]:
    """Score live AxElementTable deterministically with role filtering, layer priority, and ordinals."""
    content, ordinal, scored = _score_ax_candidates(target, ax_table)
    if scored and scored[0][0] >= threshold:
        best = scored[0][0]
        if ordinal is None:
            return scored[0][1], best
        return _select_ordinal_candidate(ordinal, scored, best)
    # Generic ordinal fallback (e.g. '2nd notification', '1st profile', '2nd file')
    # only when content tokens are generic list nouns whose text isn't inside each row.
    if ordinal is not None and content and all(t in _GENERIC_ORDINAL_NOUNS for t in content):
        fallback = [
            (0.65, el)
            for el in ax_table
            if el.enabled and not el.is_password and el.role in _GENERIC_LIST_ROLES and el.rect[2] > 0 and el.rect[3] > 0
        ]
        if fallback:
            return _select_ordinal_candidate(ordinal, fallback, 0.65)
    return None


def match_ax_unambiguous(
    target: str,
    ax_table: AxElementTable,
    *,
    threshold: float = 0.82,
    min_margin: float = 0.15,
    interactive_roles: Optional[Set[str] | frozenset[str]] = None,
) -> Optional[Tuple[AxElement, float]]:
    """Return a high-confidence UIA match only when unambiguous (for 0-VLM direct clicks)."""
    content, ordinal, scored = _score_ax_candidates(
        target, ax_table, interactive_roles=interactive_roles
    )
    if not content or not scored:
        return None
    best_score, best_el = scored[0]
    if best_score < threshold:
        return None
    if ordinal is not None:
        return _select_ordinal_candidate(ordinal, scored, best_score)
    if len(scored) > 1:
        second_score, second_el = scored[1]
        if second_el.index != best_el.index and (best_score - second_score) < min_margin:
            return None
    return best_el, best_score


def _rect_edge_distance(el: AxElement, px: int, py: int) -> float:
    x, y, w, h = el.rect
    dx = max(x - px, 0, px - (x + w))
    dy = max(y - py, 0, py - (y + h))
    return float((dx * dx + dy * dy) ** 0.5)


def _name_aim_score(el_name: str, target: str) -> int:
    a = " ".join(tokenize_target(el_name))
    b = " ".join(tokenize_target(target))
    if not a or not b:
        return 0
    if a == b:
        return 3
    if len(b) >= 2 and f" {b} " in f" {a} ":
        return 2
    if len(a) >= 2 and f" {a} " in f" {b} ":
        return 2
    return 0


def snap_click_to_ax(
    px: int,
    py: int,
    target: str,
    ax_table: AxElementTable,
    *,
    screen_w: int = 1920,
    screen_h: int = 1080,
) -> Optional[Tuple[int, int, AxElement]]:
    """Snap a slightly off-center grounded click onto the matching UIA control center (or field interior)."""
    usable = [
        el for el in ax_table if el.enabled and not el.is_password and el.rect[2] > 0 and el.rect[3] > 0
    ]
    if not usable:
        return None
    reach = 0.1 * float(max(1, screen_w, screen_h))

    def _point_for(el: AxElement) -> Tuple[int, int]:
        x, y, w, h = el.rect
        cx, cy = el.center
        if el.role in TEXT_ROLES and (x + 2) < px < (x + w - 2) and y <= py < (y + h):
            return int(px), int(cy)
        return int(cx), int(cy)

    clean_t = str(target or "").strip()
    if clean_t:
        best = 0
        near_hits: List[Tuple[float, int, AxElement]] = []
        for el in usable:
            score = _name_aim_score(el.name or el.automation_id, clean_t)
            if not score:
                continue
            gap = _rect_edge_distance(el, px, py)
            if gap > reach:
                continue
            if score > best:
                best = score
                near_hits = []
            if score == best:
                area = max(1, el.rect[2]) * max(1, el.rect[3])
                near_hits.append((gap, area, el))
        near_hits.sort(key=lambda t: (t[0], t[1]))
        if near_hits:
            if len(near_hits) >= 2 and (near_hits[1][0] - near_hits[0][0]) < 4.0 and near_hits[0][0] > 0.0:
                return None
            sx, sy = _point_for(near_hits[0][2])
            return sx, sy, near_hits[0][2]

        # Exact match allowed up to 2x reach when unambiguously closest
        far_hits = sorted(
            (
                (_rect_edge_distance(el, px, py), max(1, el.rect[2]) * max(1, el.rect[3]), el)
                for el in usable
                if _name_aim_score(el.name or el.automation_id, clean_t) == 3
                and _rect_edge_distance(el, px, py) <= 2.0 * reach
            ),
            key=lambda t: (t[0], t[1]),
        )
        if far_hits and not (len(far_hits) >= 2 and far_hits[1][0] < 2.0 * max(1.0, far_hits[0][0])):
            sx, sy = _point_for(far_hits[0][2])
            return sx, sy, far_hits[0][2]

    enclosing = [el for el in usable if el.contains(px, py)]
    if enclosing:
        smallest = min(enclosing, key=lambda el: (max(1, el.rect[2]) * max(1, el.rect[3]), -el.index))
        sx, sy = _point_for(smallest)
        return sx, sy, smallest
    return None


class HybridResolver:
    """Resolve UI descriptions: UIA #N -> optional Decider choice -> Vision grounder."""

    def __init__(
        self,
        driver: Optional[DesktopDriver] = None,
        *,
        grounder_fn: Optional[Callable[[str, Frame], Optional[Tuple[int, int]]]] = None,
        ocr_fn: Optional[Callable[[str, Frame], Optional[Tuple[int, int]]]] = None,
        chooser_decider: Optional[Any] = None,
        grounder_name: str = "vision",
        max_choices: int = 40,
    ) -> None:
        self.driver = driver
        self.grounder_fn = grounder_fn
        self.ocr_fn = ocr_fn
        self.chooser_decider = chooser_decider
        self.grounder_name = grounder_name
        self.max_choices = max(1, int(max_choices))
        self.stats = {"ax": 0, "ax_choice": 0, "ocr": 0, "grounder": 0, "miss": 0}

    def _from_element(self, el: AxElement, via: str, t0: float, score: float) -> FoundTarget:
        cx, cy = el.center
        label = f"{el.role} '{el.name or el.automation_id}'".strip()
        return FoundTarget(
            x=cx,
            y=cy,
            label=label,
            via=via,
            ms=(time.perf_counter() - t0) * 1000.0,
            score=score,
            role=el.role,
            element_index=el.index,
        )

    def _choose_via_decider(self, target: str, ax_table: AxElementTable) -> Optional[AxElement]:
        decider = self.chooser_decider or LocalHeuristicDecider()
        usable = [
            el for el in ax_table if el.enabled and not el.is_password and el.rect[2] > 0 and el.rect[3] > 0
        ][: self.max_choices]
        if not usable:
            return None
        usable.sort(key=lambda el: (round(el.rect[1] / 8), el.rect[0]))
        options = [f"{i + 1}. {el.role} '{el.name or el.automation_id}'" for i, el in enumerate(usable)]
        options.append("none of these")
        q = question_target(options)
        try:
            ans_list = decider.decide([q], text=target)
        except Exception:
            return None
        ans = ans_list[0] if ans_list else None
        if ans is None or not ans.choice or ans.choice == "none of these":
            return None
        conf = (ans.probabilities or {}).get(ans.choice, ans.confidence if ans.confidence is not None else 1.0)
        if conf is not None and conf < 0.4:
            return None
        return usable[options.index(ans.choice)] if ans.choice in options else None

    def resolve(
        self,
        target: str,
        *,
        ax_table: Optional[AxElementTable] = None,
        frame: Optional[Frame] = None,
        target_app: Optional[str] = None,
    ) -> Optional[FoundTarget]:
        t0 = time.perf_counter()
        if ax_table is None and self.driver is not None:
            ax_table = self.driver.read_ax_tree(target_app=target_app)

        if ax_table is not None and len(ax_table) > 0:
            hit = match_ax(target, ax_table)
            if hit is not None:
                self.stats["ax"] += 1
                el, score = hit
                return self._from_element(el, "ax", t0, score)
            if self.chooser_decider is not None:
                chosen = self._choose_via_decider(target, ax_table)
                if chosen is not None:
                    self.stats["ax_choice"] += 1
                    return self._from_element(chosen, "ax_choice", t0, 0.75)

        if self.ocr_fn is not None:
            cur_frame = frame or (self.driver.capture_snapshot(target_app=target_app) if self.driver else None)
            if cur_frame is not None:
                try:
                    ocr_pt = self.ocr_fn(target, cur_frame)
                except Exception:
                    ocr_pt = None
                if ocr_pt is not None:
                    ox, oy = int(ocr_pt[0]), int(ocr_pt[1])
                    el_idx_o: Optional[int] = None
                    via_o = "ocr:local"
                    role_o = ""
                    if ax_table is not None and len(ax_table) > 0:
                        snapped_o = snap_click_to_ax(
                            ox,
                            oy,
                            target,
                            ax_table,
                            screen_w=int(cur_frame.width or 1920),
                            screen_h=int(cur_frame.height or 1080),
                        )
                        if snapped_o is not None:
                            ox, oy, snap_el_o = snapped_o
                            el_idx_o = snap_el_o.index
                            role_o = snap_el_o.role
                            via_o = "ocr:local+snap"
                    self.stats["ocr"] += 1
                    return FoundTarget(
                        x=ox,
                        y=oy,
                        label=target,
                        via=via_o,
                        ms=(time.perf_counter() - t0) * 1000.0,
                        score=0.9,
                        role=role_o,
                        element_index=el_idx_o,
                    )

        if self.grounder_fn is not None:
            cur_frame = frame or (self.driver.capture_snapshot(target_app=target_app) if self.driver else None)
            if cur_frame is not None:
                pt = self.grounder_fn(target, cur_frame)
                if pt is not None:
                    gx, gy = int(pt[0]), int(pt[1])
                    el_idx: Optional[int] = None
                    via_label = f"grounder:{self.grounder_name}"
                    role_label = ""
                    if ax_table is not None and len(ax_table) > 0:
                        snapped = snap_click_to_ax(
                            gx,
                            gy,
                            target,
                            ax_table,
                            screen_w=int(cur_frame.width or 1920),
                            screen_h=int(cur_frame.height or 1080),
                        )
                        if snapped is not None:
                            gx, gy, snap_el = snapped
                            el_idx = snap_el.index
                            role_label = snap_el.role
                            via_label = f"grounder:{self.grounder_name}+snap"
                    self.stats["grounder"] += 1
                    return FoundTarget(
                        x=gx,
                        y=gy,
                        label=target,
                        via=via_label,
                        ms=(time.perf_counter() - t0) * 1000.0,
                        score=1.0,
                        role=role_label,
                        element_index=el_idx,
                    )

        self.stats["miss"] += 1
        return None
