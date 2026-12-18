"""Full-duplex 24 kHz PCM output sink and 16 kHz PCM mic pump for Gemini Live."""

from __future__ import annotations

import array
import queue
import sys
import threading
import time
from typing import Any, Callable, Optional

try:
    import numpy as _np
except Exception:
    _np = None

try:
    import pyaudio as _pyaudio
except Exception:
    _pyaudio = None

from jini.core.config import CONFIG
from jini.core.logging_setup import log

LIVE_INPUT_SAMPLE_RATE = 16000
LIVE_OUTPUT_SAMPLE_RATE = 24000
LIVE_CHANNELS = 1
LIVE_MIC_FRAME_SAMPLES = 320  # 20 ms at 16 kHz -> 640 bytes mono 16-bit PCM
LIVE_OUTPUT_SLICE_MS = 20
LIVE_OUTPUT_MAX_BUFFER_S = 4.0


def scale_pcm16(pcm_bytes: bytes, volume: float) -> bytes:
    """Scale little-endian signed 16-bit PCM samples by `volume` cleanly."""
    if not pcm_bytes:
        return b""
    usable = len(pcm_bytes) & ~1
    if usable == 0:
        return b""
    if usable != len(pcm_bytes):
        pcm_bytes = pcm_bytes[:usable]

    gain = max(0.0, min(float(volume), 2.0))
    if gain <= 0.0:
        return b"\x00" * usable
    if abs(gain - 1.0) < 1e-4:
        return bytes(pcm_bytes)

    if _np is not None:
        samples = _np.frombuffer(pcm_bytes, dtype="<i2").astype(_np.float32)
        scaled = _np.clip(samples * gain, -32768.0, 32767.0).astype("<i2")
        return scaled.tobytes()

    arr = array.array("h")
    arr.frombytes(pcm_bytes)
    if sys.byteorder != "little":
        arr.byteswap()
    scaled_arr = array.array(
        "h",
        (max(-32768, min(32767, int(round(s * gain)))) for s in arr),
    )
    if sys.byteorder != "little":
        scaled_arr.byteswap()
    return scaled_arr.tobytes()


def _safe_close_stream(stream: Any, pa_instance: Any = None) -> None:
    if stream is not None:
        for method_name in ("stop_stream", "close"):
            fn = getattr(stream, method_name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
    if pa_instance is not None:
        term = getattr(pa_instance, "terminate", None)
        if callable(term):
            try:
                term()
            except Exception:
                pass


class LiveAudioOutput:
    """Non-blocking 24 kHz mono PCM output sink with < 20 ms barge-in queue flush."""

    def __init__(
        self,
        *,
        sample_rate: int = LIVE_OUTPUT_SAMPLE_RATE,
        channels: int = LIVE_CHANNELS,
        max_buffer_seconds: float = LIVE_OUTPUT_MAX_BUFFER_S,
        slice_ms: int = LIVE_OUTPUT_SLICE_MS,
        volume_getter: Optional[Callable[[], float]] = None,
        echo_gate: Optional[Any] = None,
        stream_factory: Optional[Callable[[int, int], Any]] = None,
    ) -> None:
        self.sample_rate = max(8000, int(sample_rate))
        self.channels = max(1, int(channels))
        self.slice_bytes = max(
            2,
            ((self.sample_rate * max(5, int(slice_ms)) // 1000) * 2 * self.channels) & ~1,
        )
        self.max_buffer_bytes = max(
            self.slice_bytes * 4,
            int(self.sample_rate * 2 * self.channels * max(0.25, float(max_buffer_seconds))),
        )
        self._volume_getter = volume_getter
        self._echo_gate = echo_gate
        self._stream_factory = stream_factory

        self._lock = threading.Lock()
        self._generation = 0
        self._buffered_bytes = 0
        self._queue: queue.Queue[Optional[tuple[int, bytes]]] = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._stream: Any = None
        self._pa: Any = None
        self._disabled = False
        self._logged_unavailable = False

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    @property
    def pending_bytes(self) -> int:
        with self._lock:
            return self._buffered_bytes

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    def _current_volume(self) -> float:
        if self._volume_getter is not None:
            try:
                return float(self._volume_getter())
            except Exception:
                return 1.0
        try:
            return float(CONFIG.get("volume", 1.0))
        except Exception:
            return 1.0

    def start(self) -> bool:
        """Start the dedicated background PCM writer thread if not already stopped."""
        if self._stop_event.is_set():
            self._stop_event.clear()
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._disabled = False
            self._thread = threading.Thread(
                target=self._writer_loop,
                daemon=True,
                name="LiveAudioOutput",
            )
            self._thread.start()
        return True

    def write_pcm(self, pcm_bytes: bytes) -> bool:
        """Queue PCM audio for playback, dropping oldest stale tail if buffer exceeds cap."""
        if not pcm_bytes or self._stop_event.is_set() or self._disabled:
            return False
        usable = len(pcm_bytes) & ~1
        if usable <= 0:
            return False
        payload = bytes(pcm_bytes[:usable])
        if not self.is_running:
            self.start()

        with self._lock:
            gen = self._generation
            while self._buffered_bytes + len(payload) > self.max_buffer_bytes:
                try:
                    dropped = self._queue.get_nowait()
                except queue.Empty:
                    self._buffered_bytes = 0
                    break
                if dropped is None:
                    self._queue.put(None)
                    return False
                self._buffered_bytes = max(0, self._buffered_bytes - len(dropped[1]))
            self._queue.put((gen, payload))
            self._buffered_bytes += len(payload)
        return True

    def flush_interrupt(self) -> int:
        """Immediately invalidate and discard all pending output PCM (< 20 ms barge-in stop)."""
        with self._lock:
            self._generation += 1
            cleared = self._buffered_bytes
            self._buffered_bytes = 0
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    self._queue.put(None)
                    break
            return cleared

    def _ensure_stream(self) -> Any:
        if self._stream is not None:
            return self._stream
        if self._disabled:
            return None
        try:
            if self._stream_factory is not None:
                self._stream = self._stream_factory(self.sample_rate, self.channels)
                return self._stream
            if _pyaudio is None:
                raise RuntimeError("pyaudio is unavailable")
            pa = _pyaudio.PyAudio()
            try:
                stream = pa.open(
                    format=_pyaudio.paInt16,
                    channels=self.channels,
                    rate=self.sample_rate,
                    output=True,
                    frames_per_buffer=max(256, self.slice_bytes // (2 * self.channels)),
                )
            except Exception:
                _safe_close_stream(None, pa)
                raise
            self._pa = pa
            self._stream = stream
            return self._stream
        except Exception as exc:
            self._disabled = True
            if not self._logged_unavailable:
                self._logged_unavailable = True
                log(f"live audio output unavailable (headless/no device fallback): {exc}")
            return None

    def _close_stream(self) -> None:
        stream = self._stream
        pa = self._pa
        self._stream = None
        self._pa = None
        _safe_close_stream(stream, pa)

    def _writer_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    item = self._queue.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item is None:
                    break
                gen, chunk = item
                with self._lock:
                    self._buffered_bytes = max(0, self._buffered_bytes - len(chunk))
                    current_gen = self._generation
                if gen != current_gen or self._stop_event.is_set():
                    continue
                stream = self._ensure_stream()
                if stream is None:
                    continue
                scaled = scale_pcm16(chunk, self._current_volume())
                for offset in range(0, len(scaled), self.slice_bytes):
                    if self._stop_event.is_set() or self.generation != gen:
                        break
                    sub = scaled[offset : offset + self.slice_bytes]
                    if not sub:
                        continue
                    if self._echo_gate is not None:
                        try:
                            self._echo_gate.speaker(sub, sample_rate=self.sample_rate)
                        except Exception:
                            pass
                    try:
                        stream.write(sub)
                    except Exception as exc:
                        log(f"live audio output write error: {exc}")
                        self._close_stream()
                        break
        finally:
            self._close_stream()

    def stop(self, timeout_s: float = 1.5) -> None:
        """Stop playback immediately, drain pending audio, and release hardware stream."""
        self.flush_interrupt()
        self._stop_event.set()
        self._queue.put(None)
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout_s)
        self._thread = None
        self._close_stream()


class LiveMicStreamer:
    """Continuous 16 kHz mono PCM mic pump gated cleanly to active Live sessions."""

    def __init__(
        self,
        on_pcm_chunk: Callable[[bytes], Any],
        *,
        sample_rate: int = LIVE_INPUT_SAMPLE_RATE,
        channels: int = LIVE_CHANNELS,
        frame_samples: int = LIVE_MIC_FRAME_SAMPLES,
        mic_lock: Optional[threading.Lock] = None,
        device_index_resolver: Optional[Callable[[], Optional[int]]] = None,
        stream_factory: Optional[Callable[[int, int, Optional[int], int], Any]] = None,
        is_muted_fn: Optional[Callable[[], bool]] = None,
        on_error: Optional[Callable[[Exception], None]] = None,
    ) -> None:
        self._on_pcm_chunk = on_pcm_chunk
        self.sample_rate = max(8000, int(sample_rate))
        self.channels = max(1, int(channels))
        self.frame_samples = max(160, int(frame_samples))
        self._mic_lock = mic_lock
        self._device_index_resolver = device_index_resolver
        self._stream_factory = stream_factory
        self._is_muted_fn = is_muted_fn
        self._on_error = on_error

        self._active = threading.Event()
        self._stop_event = threading.Event()
        self._muted = False
        self._state_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._logged_error = False

    @property
    def is_active(self) -> bool:
        return self._active.is_set() and not self._stop_event.is_set()

    @property
    def is_muted(self) -> bool:
        with self._state_lock:
            muted = self._muted
        if muted:
            return True
        if self._is_muted_fn is not None:
            try:
                return bool(self._is_muted_fn())
            except Exception:
                return False
        return False

    def set_muted(self, muted: bool) -> None:
        with self._state_lock:
            self._muted = bool(muted)

    def _resolve_device_index(self) -> Optional[int]:
        if self._device_index_resolver is not None:
            return self._device_index_resolver()
        try:
            from jini.audio.stt import resolve_microphone_index

            return resolve_microphone_index()
        except Exception:
            return None

    def _open_input_stream(self) -> tuple[Any, Any]:
        dev_idx = self._resolve_device_index()
        if self._stream_factory is not None:
            return self._stream_factory(self.sample_rate, self.channels, dev_idx, self.frame_samples), None
        if _pyaudio is None:
            raise RuntimeError("pyaudio is unavailable")
        pa = _pyaudio.PyAudio()
        kwargs: dict[str, Any] = {
            "format": _pyaudio.paInt16,
            "channels": self.channels,
            "rate": self.sample_rate,
            "input": True,
            "frames_per_buffer": self.frame_samples,
        }
        if dev_idx is not None:
            kwargs["input_device_index"] = dev_idx
        try:
            stream = pa.open(**kwargs)
            return stream, pa
        except Exception:
            _safe_close_stream(None, pa)
            raise

    def _with_mic_lock(self, fn: Callable[[], Any]) -> Any:
        if self._mic_lock is None:
            return fn()
        with self._mic_lock:
            return fn()

    def set_active(self, active: bool, *, wait: bool = True, timeout_s: float = 1.0) -> bool:
        """Enable or disable live microphone capture cleanly."""
        if not active:
            self._active.clear()
            thread = self._thread
            if wait and thread is not None and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=timeout_s)
            if thread is not None and not thread.is_alive():
                self._thread = None
            return False

        self._stop_event.clear()
        with self._state_lock:
            self._active.set()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._capture_loop,
                    daemon=True,
                    name="LiveMicStreamer",
                )
                self._thread.start()
        return True

    def _read_frame(self, stream: Any) -> bytes:
        try:
            return bytes(stream.read(self.frame_samples, exception_on_overflow=False))
        except TypeError:
            return bytes(stream.read(self.frame_samples))

    def _capture_loop(self) -> None:
        stream = None
        pa = None
        try:
            stream, pa = self._with_mic_lock(self._open_input_stream)
            self._logged_error = False
            while self._active.is_set() and not self._stop_event.is_set():
                chunk = self._read_frame(stream)
                if not chunk:
                    time.sleep(0.005)
                    continue
                if self.is_muted:
                    continue
                try:
                    self._on_pcm_chunk(chunk)
                except Exception as cb_exc:
                    log(f"live mic callback error: {cb_exc}")
        except Exception as exc:
            self._active.clear()
            if not self._logged_error:
                self._logged_error = True
                log(f"live mic streamer error: {exc}")
            if self._on_error is not None:
                try:
                    self._on_error(exc)
                except Exception:
                    pass
        finally:
            try:
                self._with_mic_lock(lambda: _safe_close_stream(stream, pa))
            except Exception:
                _safe_close_stream(stream, pa)

    def stop(self, timeout_s: float = 1.5) -> None:
        """Stop capturing and wait cleanly for the hardware input stream to close."""
        self._stop_event.set()
        self.set_active(False, wait=True, timeout_s=timeout_s)


LIVE_PIPELINE_RELOAD_KEYS = frozenset(
    {
        "voice_pipeline",
        "live_model",
        "live_video_fps",
        "microphone",
        "echo_gate_enabled",
        "GEMINI_API_KEY",
    }
)

_HOOK_LOCK = threading.Lock()
_ON_VOICE_RELOAD: Optional[Callable[[], Any]] = None
_ON_MODE_CHANGE: Optional[Callable[[Any], Any]] = None


def should_reload_voice_pipeline(
    updates: Optional[dict[str, Any]] = None,
    env_updates: Optional[dict[str, Any]] = None,
) -> bool:
    """Return True when saved settings affect the active Live/Modular voice pipeline."""
    if updates and any(k in LIVE_PIPELINE_RELOAD_KEYS for k in updates):
        return True
    if env_updates and "GEMINI_API_KEY" in env_updates:
        return True
    return False


def register_live_runtime_hooks(
    *,
    on_reload: Optional[Callable[[], Any]] = None,
    on_mode_change: Optional[Callable[[Any], Any]] = None,
) -> None:
    """Register fallback runtime hooks invoked by UI settings/mode RPCs."""
    global _ON_VOICE_RELOAD, _ON_MODE_CHANGE
    with _HOOK_LOCK:
        if on_reload is not None:
            _ON_VOICE_RELOAD = on_reload
        if on_mode_change is not None:
            _ON_MODE_CHANGE = on_mode_change


def _resolve_runtime_hook(attr_name: str, fallback: Optional[Callable[..., Any]]) -> Optional[Callable[..., Any]]:
    for mod_name in ("jini_assistant", "__main__"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            fn = getattr(mod, attr_name, None)
            if callable(fn):
                return fn
    return fallback


def notify_voice_pipeline_reload() -> bool:
    """Notify the active worker runtime to hot-reload Live/Modular voice pipelines."""
    with _HOOK_LOCK:
        fallback = _ON_VOICE_RELOAD
    fn = _resolve_runtime_hook("request_voice_pipeline_reload", fallback)
    if fn is None:
        return False
    fn()
    return True


def notify_execution_mode_changed(mode: Any) -> bool:
    """Notify any active LiveSession that the local execution mode changed."""
    with _HOOK_LOCK:
        fallback = _ON_MODE_CHANGE
    fn = _resolve_runtime_hook("sync_live_execution_mode", fallback)
    if fn is None:
        return False
    fn(mode)
    return True
