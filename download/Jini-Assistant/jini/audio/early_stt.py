"""Speculative EarlyTranscriber starting local STT during trailing silence pauses."""

from __future__ import annotations

import concurrent.futures
import math
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from jini.audio.echo_gate import pcm_power
from jini.core.config import CONFIG

MODES = ("auto", "on", "off")
WINDOW_MS = 30
SILENCE_DBFS = -55.0
LOCAL_STT_ENGINES = frozenset({"whisper-local", "onnx-asr", "local"})


def check_early_mode(value: object) -> str:
    mode = str(value or "auto").strip().lower()
    if mode not in MODES:
        raise ValueError(f"stt_early must be one of {', '.join(MODES)} (got {value!r})")
    return mode


def voice_stays_local(stt_engine: Optional[str] = None) -> bool:
    eng = str(stt_engine if stt_engine is not None else CONFIG.get("stt_engine", "auto")).strip().lower()
    return eng in LOCAL_STT_ENGINES


def early_enabled(*, stt_early: Optional[str] = None, stt_engine: Optional[str] = None) -> bool:
    mode = check_early_mode(stt_early if stt_early is not None else CONFIG.get("stt_early", "auto"))
    if mode == "off":
        return False
    if mode == "on":
        return True
    return voice_stays_local(stt_engine)


def rms_dbfs(pcm_bytes: bytes) -> float:
    """Return 16-bit full-scale dBFS level clamped at [-96.0, 0.0]."""
    power = pcm_power(pcm_bytes)
    if power <= 0.0:
        return -96.0
    rms = math.sqrt(power) / 32768.0
    return max(-96.0, min(0.0, 20.0 * math.log10(max(1e-6, rms))))


@dataclass
class EarlyStats:
    started: int = 0
    used: int = 0
    discarded: int = 0
    wait_ms: float = 0.0


@dataclass
class EarlyTranscriber:
    """Watches streaming 16kHz PCM chunks and speculatively transcribes trailing pauses."""

    transcribe_pcm_fn: Callable[[bytes, int], Optional[str]]
    rate: int = 16000
    pause_ms: int = 250
    margin_db: float = 12.0
    min_db: float = -45.0
    after_margin_db: float = 6.0
    after_min_db: float = SILENCE_DBFS + 3.0
    noise_db: float = -60.0
    stats: EarlyStats = field(default_factory=EarlyStats)
    _heard: bool = False
    _silent_samples: int = 0
    _snap_len: Optional[int] = None
    _valid: bool = False
    _future: Optional[concurrent.futures.Future] = None
    _executor: Optional[concurrent.futures.ThreadPoolExecutor] = None
    _rest: bytes = b""

    @property
    def _window_bytes(self) -> int:
        return max(2, int(self.rate * WINDOW_MS / 1000) * 2)

    def _classify_window(self, window: bytes) -> str:
        db = rms_dbfs(window)
        if db > max(self.min_db, self.noise_db + self.margin_db):
            return "voice"
        sound = db > max(self.after_min_db, self.noise_db + self.after_margin_db)
        if not self._heard or not sound:
            self.noise_db = 0.95 * self.noise_db + 0.05 * db
        return "sound" if sound else "quiet"

    def feed(self, chunk: bytes, audio_so_far: bytes | bytearray | Callable[[], bytes]) -> None:
        data = self._rest + chunk
        step = self._window_bytes
        whole = len(data) - (len(data) % step)
        self._rest = data[whole:]

        for offset in range(0, whole, step):
            level = self._classify_window(data[offset : offset + step])
            if level == "quiet" or (level == "sound" and not self._heard):
                self._silent_samples += step // 2
                continue
            if level == "voice":
                self._heard = True
            self._silent_samples = 0
            if self._snap_len is not None and self._valid:
                # User resumed speaking after the pause -> invalidate speculative run
                self._valid = False
                self.stats.discarded += 1

        if (
            self._heard
            and self._silent_samples * 1000 >= self.pause_ms * self.rate
            and not self._valid
            and (self._future is None or self._future.done())
        ):
            pcm = audio_so_far() if callable(audio_so_far) else bytes(audio_so_far)
            self._start_speculative(pcm)

    def _start_speculative(self, pcm: bytes) -> None:
        if not pcm:
            return
        if self._executor is None:
            self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="EarlySTT")
        self._snap_len = len(pcm)
        self._valid = True
        self.stats.started += 1
        self._future = self._executor.submit(self.transcribe_pcm_fn, pcm, self.rate)

    def take(self, timeout_s: float = 4.0) -> Optional[str]:
        """Collect early transcript only if no speech arrived after pause snapshot."""
        try:
            if not self._valid or self._future is None:
                return None
            t0 = time.monotonic()
            try:
                text = self._future.result(timeout=max(0.05, float(timeout_s)))
            except Exception:
                return None
            self.stats.wait_ms = round((time.monotonic() - t0) * 1000.0, 2)
            if not self._valid or not text or not str(text).strip():
                return None
            self.stats.used += 1
            return str(text).strip()
        finally:
            self.close()

    def close(self) -> None:
        if self._executor is not None:
            try:
                self._executor.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            self._executor = None
