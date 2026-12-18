"""Time-indexed acoustic EchoGate suppressing speaker playback bleed without recording audio."""

from __future__ import annotations

import struct
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, Optional, Sequence

ECHO_TAIL_S = 0.150
VOICE_HOLD_S = 0.400
SILENCE_POWER = 64.0 * 64.0
BARGE_IN_POWER_MULT = 2.25  # 1.5x RMS amplitude squared
MAX_CHUNKS = 1024


def pcm_power(pcm: bytes | Sequence[int]) -> float:
    """Compute mean-square level of 16-bit PCM bytes or integer sample sequence."""
    if not pcm:
        return 0.0
    if isinstance(pcm, (bytes, bytearray, memoryview)):
        raw = bytes(pcm)
        count = len(raw) // 2
        if count <= 0:
            return 0.0
        samples = struct.unpack(f"<{count}h", raw[: count * 2])
    else:
        samples = pcm
        count = len(samples)
        if count <= 0:
            return 0.0
    total = sum(float(s) * float(s) for s in samples)
    return total / float(count)


@dataclass
class _PlaybackChunk:
    start: float
    end: float
    power: float


class EchoGate:
    """Thread-safe playback-level echo gate with configurable monotonic clock."""

    def __init__(self, *, clock: Optional[Callable[[], float]] = None) -> None:
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._playback: Deque[_PlaybackChunk] = deque()
        self._tail_end: Optional[float] = None
        self._voice_until: Optional[float] = None

    def _expire_locked(self, now: float) -> None:
        while self._playback and now >= (self._playback[0].end + ECHO_TAIL_S):
            self._playback.popleft()

    def _speaker_power_locked(self, now: float) -> float:
        self._expire_locked(now)
        best = 0.0
        for chunk in self._playback:
            if chunk.start > now:
                break
            if chunk.power > best:
                best = chunk.power
        return best

    def speaker(self, pcm: bytes | Sequence[int], sample_rate: int = 24000) -> None:
        """Record queued speaker PCM duration and mean-square energy."""
        n_samples = (len(pcm) // 2) if isinstance(pcm, (bytes, bytearray, memoryview)) else len(pcm)
        if n_samples <= 0 or sample_rate <= 0:
            return
        dur_s = float(n_samples) / float(sample_rate)
        power = pcm_power(pcm)
        self._record_window(dur_s, power)

    def speaker_envelope(self, levels: Sequence[float], *, fps: float = 25.0, volume: float = 1.0) -> None:
        """Feed normalized [0..1] amplitude envelope frames from cached MP3/WAV playback."""
        if not levels or fps <= 0:
            return
        frame_dur = 1.0 / float(fps)
        scale = 32767.0 * max(0.1, min(1.5, float(volume))) * 0.45
        for lvl in levels:
            amp = max(0.0, min(1.0, float(lvl))) * scale
            self._record_window(frame_dur, amp * amp)

    def _record_window(self, dur_s: float, chunk_power: float) -> None:
        now = self._clock()
        with self._lock:
            self._expire_locked(now)
            start = max(now, self._tail_end) if self._tail_end is not None else now
            end = start + max(0.001, dur_s)
            self._tail_end = end
            if chunk_power < SILENCE_POWER:
                return
            if len(self._playback) >= MAX_CHUNKS and self._playback:
                last = self._playback[-1]
                last.end = end
                last.power = max(last.power, chunk_power)
                return
            self._playback.append(_PlaybackChunk(start=start, end=end, power=chunk_power))

    def has_active_playback(self) -> bool:
        now = self._clock()
        with self._lock:
            return self._speaker_power_locked(now) >= SILENCE_POWER

    def microphone(self, pcm: bytes | Sequence[int]) -> bool:
        """Return True when mic chunk either occurs in silence or exceeds 2.25x active speaker power."""
        now = self._clock()
        mic_pow = pcm_power(pcm)
        with self._lock:
            sp_pow = self._speaker_power_locked(now)
            if sp_pow < SILENCE_POWER:
                return True
            if mic_pow > sp_pow * BARGE_IN_POWER_MULT:
                self._voice_until = now + VOICE_HOLD_S
                return True
            return False

    def allows_activity(self) -> bool:
        now = self._clock()
        with self._lock:
            return self._speaker_power_locked(now) < SILENCE_POWER or (
                self._voice_until is not None and now < self._voice_until
            )

    def interrupted(self) -> None:
        with self._lock:
            self._playback.clear()
            self._tail_end = None
            self._voice_until = None
