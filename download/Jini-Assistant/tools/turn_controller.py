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

    # Clean redundant whitespaces
    raw = text.strip()
    # Regex split while retaining delimiter or grouping
    pattern = r"([^।?!.\n]+[।?!.\n]+)"
    parts = re.findall(pattern, raw)

    sentences = []
    for p in parts:
        cleaned = p.strip()
        if cleaned:
            sentences.append(cleaned)

    # If no delimiter matched or remainder exists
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
                # Decay speech accumulation on silence
                self.accumulated_speech_ms = max(0.0, self.accumulated_speech_ms - duration_ms * 0.5)

            return False
