"""Microsecond local OS verification predicates before cloud vision checks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional, Tuple

from jini.desktop.elements import AxElementTable
from jini.desktop.frame_ring import Frame, diff_box


class VerifyVerdict(str, Enum):
    CONFIRMED = "confirmed"
    CONTRADICTED = "contradicted"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class VerifyResult:
    verdict: VerifyVerdict
    reason: str
    method: str = "os"
    dirty_box: Optional[Tuple[int, int, int, int]] = None


@dataclass(frozen=True)
class WindowTitleContains:
    needle: str


@dataclass(frozen=True)
class FocusChanged:
    pass


@dataclass(frozen=True)
class RoiChanged:
    bounds: Optional[Tuple[int, int, int, int]] = None  # (x, y, w, h) in frame pixel coordinates
    threshold: int = 24


@dataclass(frozen=True)
class ElementStateChanged:
    index: int


OsPredicate = WindowTitleContains | FocusChanged | RoiChanged | ElementStateChanged


def _crop_box(frame: Frame, bounds: Tuple[int, int, int, int]):
    if frame.image is None:
        return None
    x, y, w, h = bounds
    x0 = max(0, min(frame.image.width, int(x)))
    y0 = max(0, min(frame.image.height, int(y)))
    x1 = max(x0, min(frame.image.width, int(x + w)))
    y1 = max(y0, min(frame.image.height, int(y + h)))
    if x1 <= x0 or y1 <= y0:
        return None
    return frame.image.crop((x0, y0, x1, y1))


def verify_os(
    before_frame: Optional[Frame],
    after_frame: Optional[Frame],
    *,
    predicate: Optional[OsPredicate] = None,
    before_ax: Optional[AxElementTable] = None,
    after_ax: Optional[AxElementTable] = None,
) -> VerifyResult:
    """Evaluate local OS/frame evidence deterministically without network or model cost."""
    if isinstance(predicate, WindowTitleContains):
        needle = predicate.needle.strip().lower()
        if after_frame is None or not after_frame.active_window_title or not needle:
            return VerifyResult(VerifyVerdict.UNCERTAIN, "missing active window title")
        if needle in after_frame.active_window_title.lower():
            return VerifyResult(VerifyVerdict.CONFIRMED, f"window title matched {predicate.needle!r}")
        return VerifyResult(
            VerifyVerdict.CONTRADICTED,
            f"active window {after_frame.active_window_title!r} lacks {predicate.needle!r}",
        )

    if isinstance(predicate, FocusChanged):
        if before_frame is None or after_frame is None:
            return VerifyResult(VerifyVerdict.UNCERTAIN, "missing before/after frame")
        b_pid, a_pid = before_frame.active_window_pid, after_frame.active_window_pid
        b_title, a_title = before_frame.active_window_title, after_frame.active_window_title
        if not (b_pid or b_title) or not (a_pid or a_title):
            return VerifyResult(VerifyVerdict.UNCERTAIN, "insufficient focus metadata")
        changed = (b_pid != a_pid) or (b_title != a_title)
        if changed:
            return VerifyResult(VerifyVerdict.CONFIRMED, f"focus changed to {a_title!r} (pid={a_pid})")
        return VerifyResult(VerifyVerdict.CONTRADICTED, "focus did not change")

    if isinstance(predicate, ElementStateChanged):
        if before_ax is None or after_ax is None:
            return VerifyResult(VerifyVerdict.UNCERTAIN, "missing UIA snapshots")
        b_el = before_ax.get(predicate.index)
        a_el = after_ax.get(predicate.index)
        if b_el is None and a_el is None:
            return VerifyResult(VerifyVerdict.UNCERTAIN, f"element #{predicate.index} absent in both snapshots")
        if b_el != a_el:
            return VerifyResult(VerifyVerdict.CONFIRMED, f"element #{predicate.index} state changed")
        return VerifyResult(VerifyVerdict.CONTRADICTED, f"element #{predicate.index} unchanged")

    # RoiChanged or default visual pixel diff check
    if before_frame is None or after_frame is None:
        return VerifyResult(VerifyVerdict.UNCERTAIN, "missing frame for diff check")

    if isinstance(predicate, RoiChanged) and predicate.bounds is not None:
        prev_crop = _crop_box(before_frame, predicate.bounds)
        cur_crop = _crop_box(after_frame, predicate.bounds)
        if prev_crop is None or cur_crop is None:
            return VerifyResult(VerifyVerdict.UNCERTAIN, "frame image unavailable for ROI check")
        box = diff_box(prev_crop, cur_crop, threshold=predicate.threshold)
        if box is not None:
            return VerifyResult(VerifyVerdict.CONFIRMED, "ROI pixels changed", dirty_box=box)
        return VerifyResult(VerifyVerdict.CONTRADICTED, "ROI pixels unchanged")

    if before_frame.digest == after_frame.digest:
        return VerifyResult(VerifyVerdict.UNCERTAIN, "screen frame digest identical")
    if before_frame.image is not None and after_frame.image is not None:
        box = diff_box(before_frame.image, after_frame.image, threshold=24)
        if box is not None:
            return VerifyResult(VerifyVerdict.CONFIRMED, "screen content changed", dirty_box=box)
        return VerifyResult(VerifyVerdict.UNCERTAIN, "no pixel change above diff threshold")
    return VerifyResult(VerifyVerdict.CONFIRMED, "screen digest changed")


class HybridVerifier:
    """Runs fast OS predicates first and invokes optional vision verifier only when UNCERTAIN."""

    def __init__(
        self,
        vision_fn: Optional[Callable[[str, Optional[Frame], Optional[Frame]], VerifyResult]] = None,
    ) -> None:
        self.vision_fn = vision_fn
        self.stats = {"os_hits": 0, "vision_calls": 0}

    def verify(
        self,
        expected: str,
        before_frame: Optional[Frame],
        after_frame: Optional[Frame],
        *,
        predicate: Optional[OsPredicate] = None,
        before_ax: Optional[AxElementTable] = None,
        after_ax: Optional[AxElementTable] = None,
    ) -> VerifyResult:
        res = verify_os(
            before_frame,
            after_frame,
            predicate=predicate,
            before_ax=before_ax,
            after_ax=after_ax,
        )
        if res.verdict != VerifyVerdict.UNCERTAIN or self.vision_fn is None:
            self.stats["os_hits"] += 1
            return res
        self.stats["vision_calls"] += 1
        try:
            v_res = self.vision_fn(expected, before_frame, after_frame)
            return VerifyResult(verdict=v_res.verdict, reason=v_res.reason, method="vision")
        except Exception as exc:
            return VerifyResult(VerifyVerdict.UNCERTAIN, f"vision verifier error: {exc.__class__.__name__}")
