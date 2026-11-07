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

    raw = text.replace("—", ", ").replace("–", ", ").strip()
    raw = re.sub(r"[*_#`~\[\]]", "", raw).strip()
    pattern = r"([^।?!.\n]+[।?!.\n]+)"
    parts = re.findall(pattern, raw)

    sentences = []
    for p in parts:
        cleaned = p.strip()
        if cleaned and any(c.isalnum() for c in cleaned):
            sentences.append(cleaned)

    remainder = re.sub(pattern, "", raw).strip()
    if remainder and any(c.isalnum() for c in remainder):
        sentences.append(remainder)

    if not sentences and raw and any(c.isalnum() for c in raw):
        sentences.append(raw)

    return sentences

BACKCHANNEL_WORDS = {
    "হুম", "হ্যাঁ", "আচ্ছা", "জি", "হুঁ", "ঠিক আছে", "বুঝেছি",
    "ok", "okay", "yeah", "yes", "right", "uh-huh", "mhm", "got it"
}

HESITATION_WORDS = {
    "এবং", "আর", "কিন্তু", "যদি", "মানে", "উম", "কারণ", "অথবা",
    "and", "or", "but", "because", "so", "um", "uh", "like"
}

def is_backchannel(text: str) -> bool:
    """Returns True if the utterance is a passive listening acknowledgement rather than a command."""
    if not text:
        return False
    cleaned = text.strip().lower()
    return cleaned in BACKCHANNEL_WORDS

def is_incomplete_thought(text: str) -> bool:
    """Returns True if utterance ends with a hesitation marker, trailing conjunction, or ellipsis."""
    if not text:
        return False
    words = text.strip().split()
    if not words:
        return False
    last = words[-1].lower().rstrip(",;:-")
    return last in HESITATION_WORDS or text.strip().endswith(("...", "…", ","))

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
        self._pyaudio = None

    def _run(self):
        pa_mod = None
        pa_int16 = 16
        try:
            import speech_recognition as sr
            pa_mod = sr.Microphone.get_pyaudio()
            self._pyaudio = pa_mod.PyAudio()
            pa_int16 = getattr(pa_mod, 'paInt16', 16)
        except Exception:
            try:
                import pyaudio
                self._pyaudio = pyaudio.PyAudio()
                pa_int16 = getattr(pyaudio, 'paInt16', 16)
            except Exception:
                return

        try:
            self._stream = self._pyaudio.open(
                format=pa_int16,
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
