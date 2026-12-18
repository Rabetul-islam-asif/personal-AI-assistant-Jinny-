"""Thread-safe frame ring buffer, fast digesting, and ROI change detection."""

from __future__ import annotations

import hashlib
import threading
from collections import deque
from dataclasses import dataclass
from typing import Optional, Tuple

try:
    import xxhash
except Exception:
    xxhash = None

try:
    from PIL import Image, ImageChops
except Exception:
    Image = None
    ImageChops = None


def frame_digest(data: bytes) -> str:
    """Compute fast 64-bit hex digest (xxh3_64 when available, else blake2b)."""
    if xxhash is not None:
        return xxhash.xxh3_64_hexdigest(data)
    return hashlib.blake2b(data, digest_size=8).hexdigest()


def diff_box(
    prev_img: "Image.Image | None",
    cur_img: "Image.Image | None",
    threshold: int = 24,
) -> Optional[Tuple[int, int, int, int]]:
    """Return bounding box (x0, y0, x1, y1) of pixels changed beyond threshold, or None if identical."""
    if cur_img is None:
        return None
    if prev_img is None or ImageChops is None:
        return (0, 0, cur_img.width, cur_img.height)
    if prev_img.size != cur_img.size or prev_img.mode != cur_img.mode:
        return (0, 0, cur_img.width, cur_img.height)
    diff = ImageChops.difference(prev_img.convert("RGB"), cur_img.convert("RGB"))
    if threshold > 0:
        # Suppress minor compression/subpixel noise
        diff = diff.point(lambda p: 255 if p >= threshold else 0)
    return diff.getbbox()


@dataclass(frozen=True)
class Frame:
    seq: int
    ts: float
    width: int
    height: int
    scale: float
    jpeg_bytes: bytes
    digest: str
    dirty_box: Optional[Tuple[int, int, int, int]] = None
    active_window_title: str = ""
    active_window_pid: int = 0
    image: Optional["Image.Image"] = None


class FrameRing:
    """Bounded thread-safe ring of recent captured frames."""

    def __init__(self, maxlen: int = 8):
        self._frames: deque[Frame] = deque(maxlen=max(1, int(maxlen)))
        self._lock = threading.Lock()
        self._seq = 0

    def push(
        self,
        *,
        ts: float,
        width: int,
        height: int,
        scale: float,
        jpeg_bytes: bytes,
        image: Optional["Image.Image"] = None,
        active_window_title: str = "",
        active_window_pid: int = 0,
        diff_threshold: int = 24,
        digest: Optional[str] = None,
        dirty_box: Optional[Tuple[int, int, int, int]] = None,
    ) -> Frame:
        with self._lock:
            self._seq += 1
            if dirty_box is not None:
                box: Optional[Tuple[int, int, int, int]] = dirty_box
            else:
                prev_img = self._frames[-1].image if self._frames else None
                box = diff_box(prev_img, image, threshold=diff_threshold) if image is not None else None
            frame = Frame(
                seq=self._seq,
                ts=float(ts),
                width=int(width),
                height=int(height),
                scale=float(scale),
                jpeg_bytes=bytes(jpeg_bytes),
                digest=digest if digest else frame_digest(jpeg_bytes),
                dirty_box=box,
                active_window_title=active_window_title,
                active_window_pid=int(active_window_pid),
                image=image,
            )
            self._frames.append(frame)
            return frame

    def latest(self) -> Optional[Frame]:
        with self._lock:
            return self._frames[-1] if self._frames else None

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()
