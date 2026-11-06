"""
Project Jini - Turn Controller & Conversational Dynamics Engine
Coordinates full-duplex turn-taking, smart endpointing, sentence chunking,
and sub-100ms instant barge-in interruption.
"""
from __future__ import annotations
import math
import re
import struct
import threading
import time
from enum import Enum
from typing import List, Optional

class TurnState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    TALKING = "talking"

def calculate_rms(pcm_data: bytes) -> float:
    """Calculates RMS (Root-Mean-Square) energy of 16-bit signed PCM audio samples."""
    count = len(pcm_data) // 2
    if count == 0:
        return 0.0
    try:
        shorts = struct.unpack(f"{count}h", pcm_data[: count * 2])
        sum_sq = sum(s * s for s in shorts)
        return math.sqrt(sum_sq / count)
    except Exception:
        return 0.0

def split_sentences(text: str) -> List[str]:
    """
    Splits Bengali and English text into natural spoken sentences
    using punctuation marks (।, ?, !, ., \\n).
    """
    if not text:
        return []

    raw = text.strip()
    pattern = r"([^।?!.\n]+[।?!.\n]+)"
    parts = re.findall(pattern, raw)

    sentences = []
    for p in parts:
        cleaned = p.strip()
        if cleaned:
            sentences.append(cleaned)

    remainder = re.sub(pattern, "", raw).strip()
    if remainder:
        sentences.append(remainder)

    if not sentences and raw:
        sentences.append(raw)

    return sentences

class TurnController:
    """
    Thread-safe conversational turn and barge-in state manager.
    """
    def __init__(self, energy_threshold: float = 400.0, min_speech_ms: int = 150):
        self.state: TurnState = TurnState.IDLE
        self.energy_threshold: float = energy_threshold
        self.min_speech_ms: int = min_speech_ms
        self.interrupt_event = threading.Event()
        self.lock = threading.Lock()
        self.accumulated_speech_ms: float = 0.0
        self.barge_in_count: int = 0

    def set_state(self, state: TurnState | str):
        with self.lock:
            if isinstance(state, str):
                try:
                    state = TurnState(state.lower())
                except ValueError:
                    state = TurnState.IDLE
            self.state = state
            if self.state == TurnState.TALKING:
                self.interrupt_event.clear()
                self.accumulated_speech_ms = 0.0

    def start_talking(self):
        """Enters TALKING state and resets interrupt flag."""
        with self.lock:
            self.state = TurnState.TALKING
            self.interrupt_event.clear()
            self.accumulated_speech_ms = 0.0

    def stop_talking(self, next_state: TurnState = TurnState.IDLE):
        """Exits TALKING state."""
        with self.lock:
            self.state = next_state
            self.accumulated_speech_ms = 0.0

    def trigger_barge_in(self) -> bool:
        """
        Signals immediate playback abort when user interrupts.
        Transitions state from TALKING to LISTENING.
        """
        with self.lock:
            if self.state == TurnState.TALKING:
                self.interrupt_event.set()
                self.state = TurnState.LISTENING
                self.barge_in_count += 1
                self.accumulated_speech_ms = 0.0
                return True
            return False

    def is_interrupted(self) -> bool:
        """Returns True if a barge-in event has been signaled."""
        return self.interrupt_event.is_set()

    def process_audio_chunk(self, chunk: bytes, duration_ms: float = 30.0) -> bool:
        """
        Evaluates raw PCM frame during playback.
        Returns True if a barge-in interruption is triggered.
        """
        with self.lock:
            if self.state != TurnState.TALKING:
                self.accumulated_speech_ms = 0.0
                return False

            rms = calculate_rms(chunk)
            if rms >= self.energy_threshold:
                self.accumulated_speech_ms += duration_ms
                if self.accumulated_speech_ms >= self.min_speech_ms:
                    self.interrupt_event.set()
                    self.state = TurnState.LISTENING
                    self.barge_in_count += 1
                    self.accumulated_speech_ms = 0.0
                    return True
            else:
                self.accumulated_speech_ms = max(0.0, self.accumulated_speech_ms - duration_ms * 0.5)

            return False


class BargeInListener:
    """
    Listens on the microphone during TALKING state in a lightweight daemon thread.
    If sustained speech energy is detected, it triggers TurnController.trigger_barge_in().
    """
    def __init__(self, turn_controller: TurnController, sample_rate: int = 16000, chunk_size: int = 512):
        self.tc = turn_controller
        self.sample_rate = sample_rate
        self.chunk_size = chunk_size
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pyaudio = None
        self._stream = None

    def start(self):
        """Starts background monitor thread."""
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="BargeInMonitor")
        self._thread.start()

    def stop(self):
        """Stops background monitor thread."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._cleanup()

    def _cleanup(self):
        if self._stream:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._pyaudio:
            try:
                self._pyaudio.terminate()
            except Exception:
                pass
            self._pyaudio = None

    def _run(self):
        try:
            import pyaudio
        except ImportError:
            return

        try:
            self._pyaudio = pyaudio.PyAudio()
            self._stream = self._pyaudio.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=self.sample_rate,
                input=True,
                frames_per_buffer=self.chunk_size,
            )
            chunk_duration_ms = (self.chunk_size / self.sample_rate) * 1000.0

            while not self._stop_event.is_set():
                if self.tc.state == TurnState.TALKING:
                    try:
                        data = self._stream.read(self.chunk_size, exception_on_overflow=False)
                        if data:
                            self.tc.process_audio_chunk(data, duration_ms=chunk_duration_ms)
                    except Exception:
                        time.sleep(0.02)
                else:
                    time.sleep(0.02)
        except Exception:
            pass
        finally:
            self._cleanup()
