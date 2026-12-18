"""Optional double-tap Space live toggle & single-tap mute watcher (all Space keys pass through)."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from typing import Callable, Dict, Optional, Set

SPACE_VK = 0x20


def _span(start: int, end: int) -> list[int]:
    return list(range(start, end + 1))


# Keys that type, edit, or move the caret (plus Space). Excludes modifiers, function keys, mouse.
TYPING_VKS: tuple[int, ...] = tuple(
    [8, 9, 13]
    + _span(SPACE_VK, 0x2E)
    + _span(0x30, 0x39)
    + _span(0x41, 0x5A)
    + _span(0x60, 0x6F)
    + _span(0xBA, 0xC0)
    + _span(0xDB, 0xDF)
    + [0xE2]
)
MODIFIER_VKS: tuple[int, ...] = (0x10, 0x11, 0x12, 0x5B, 0x5C)


class DoubleTap:
    """State machine detecting quick double-tap vs standalone single-tap on Space."""

    def __init__(self, *, gap_s: float = 0.42, tap_s: float = 0.30, quiet_s: float = 0.25) -> None:
        self.gap_s = float(gap_s)
        self.tap_s = float(tap_s)
        self.quiet_s = float(quiet_s)
        self._key_at = float("-inf")
        self._pair_at = float("-inf")
        self._count: Optional[int] = None
        self._pressed_at: Optional[float] = None
        self._first: Optional[tuple[float, int, bool]] = None  # (up_s, count, lone)
        self._second = False
        self._settled = False

    def reset(self) -> None:
        self._pressed_at = None
        self._first = None
        self._second = False

    def sample(self, *, pressed: bool, count: int, modifiers: bool, now_s: float) -> Optional[str]:
        """Feed one state sample and return `'double'`, `'single'`, or `None`."""
        if self._count is not None and count != self._count and not pressed:
            if self._pressed_at is None:
                self._key_at = now_s
        self._count = count

        if modifiers:
            self.reset()
            return None

        if self._first is not None and not pressed and (now_s - self._first[0]) > self.gap_s:
            up_s, first_count, lone = self._first
            _ = up_s
            self._first = None
            if lone and count == first_count:
                return "single"

        if pressed and self._pressed_at is None:
            self._pressed_at = now_s
            self._settled = (now_s - self._key_at) >= self.quiet_s
            first = self._first
            self._first = None
            between = (count - first[1]) if first is not None else -1
            if (
                first is not None
                and (now_s - first[0]) <= self.gap_s
                and 0 <= between <= 1
            ):
                self._second = True
                return "double"
            return None

        if not pressed and self._pressed_at is not None:
            brief = (now_s - self._pressed_at) <= self.tap_s
            if self._second:
                self._pair_at = now_s
            if brief and not self._second and self._settled:
                self._first = (now_s, count, (now_s - self._pair_at) > self.gap_s)
            else:
                self._first = None
            self._pressed_at = None
            self._second = False

        return None


def _win32_get_async_key_state() -> Optional[Callable[[int], int]]:
    if sys.platform != "win32":
        return None
    try:
        fn = ctypes.windll.user32.GetAsyncKeyState
        fn.argtypes = [ctypes.c_int]
        fn.restype = ctypes.c_short
        return lambda vk: int(fn(int(vk)))
    except Exception:
        return None


class SpaceKeyReader:
    """Counts key-down transitions across TYPING_VKS using GetAsyncKeyState-compatible held_fn."""

    def __init__(self, held_fn: Optional[Callable[[int], int]] = None) -> None:
        self._held_fn = held_fn or _win32_get_async_key_state()
        self._down: Set[int] = set()
        self._count = 0

    @property
    def available(self) -> bool:
        return self._held_fn is not None

    def read(self) -> Dict[str, object]:
        if self._held_fn is None:
            return {"pressed": False, "count": self._count, "modifiers": False}
        for vk in TYPING_VKS:
            state = self._held_fn(vk)
            if state >= 0:
                self._down.discard(vk)
            elif vk not in self._down:
                self._down.add(vk)
                self._count += 1
        mods = any(self._held_fn(vk) < 0 for vk in MODIFIER_VKS)
        return {
            "pressed": SPACE_VK in self._down,
            "count": self._count,
            "modifiers": mods,
        }


class DoubleSpaceWatcher:
    """Opt-in daemon thread watching Space taps without swallowing any keystrokes."""

    def __init__(
        self,
        on_double: Callable[[], None],
        on_single: Optional[Callable[[], None]] = None,
        *,
        read_fn: Optional[Callable[[], Dict[str, object]]] = None,
        interval_s: float = 0.015,
        clock_fn: Callable[[], float] = time.monotonic,
        double_tap: Optional[DoubleTap] = None,
    ) -> None:
        self._on_double = on_double
        self._on_single = on_single
        if read_fn is not None:
            self._read_fn = read_fn
            self._available = True
        else:
            reader = SpaceKeyReader()
            self._read_fn = reader.read
            self._available = reader.available
        self._interval_s = max(0.005, float(interval_s))
        self._clock_fn = clock_fn
        self._taps = double_tap or DoubleTap()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if not self._available:
            return False
        if self.is_running:
            return True
        self._stop.clear()
        self._taps.reset()
        self._thread = threading.Thread(target=self._run, daemon=True, name="DoubleSpaceWatcher")
        self._thread.start()
        return True

    def stop(self, timeout_s: float = 1.0) -> None:
        self._stop.set()
        thr = self._thread
        if thr is not None and thr.is_alive():
            thr.join(timeout=timeout_s)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                state = self._read_fn()
                event = self._taps.sample(
                    pressed=bool(state.get("pressed", False)),
                    count=int(state.get("count", 0)),
                    modifiers=bool(state.get("modifiers", False)),
                    now_s=self._clock_fn(),
                )
                if event == "double":
                    self._on_double()
                elif event == "single" and self._on_single is not None:
                    self._on_single()
            except Exception:
                pass
            self._stop.wait(self._interval_s)
