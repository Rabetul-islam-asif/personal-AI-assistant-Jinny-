"""
Project Jini - Turn Controller & Conversational Dynamics Engine
Coordinates full-duplex turn-taking, smart endpointing, sentence chunking,
and sub-100ms instant barge-in interruption.
"""
from __future__ import annotations

import collections
import math
import queue
import re
import struct
import threading
import time
from enum import Enum
from typing import List, Optional

try:
    from jini.audio.vad import DynamicAudioDucker, SileroVAD
except Exception:
    SileroVAD = None
    DynamicAudioDucker = None

try:
    from jini.audio.echo_gate import EchoGate
except Exception:
    EchoGate = None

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
    return last in HESITATION_WORDS or text.strip().endswith(("...", "…"))

class TurnController:
    """
    Thread-safe conversational turn and barge-in state manager with continuous listening,
    echo-aware adaptive thresholding, and audio pre-roll buffer rewind.
    """
    def __init__(self, energy_threshold: float = 400.0, min_speech_ms: int = 90, talking_threshold: Optional[float] = None):
        self.state: TurnState = TurnState.IDLE
        self.idle_threshold: float = energy_threshold  # sensitive threshold during THINKING/IDLE
        self.talking_threshold: float = talking_threshold if talking_threshold is not None else max(1600.0, energy_threshold * 3.5) # raised during TALKING to suppress speaker echo
        self.energy_threshold: float = energy_threshold
        self.min_speech_ms: int = min_speech_ms
        self.interrupt_event = threading.Event()
        self.lock = threading.Lock()
        self.accumulated_speech_ms: float = 0.0
        self.barge_in_count: int = 0
        self.barge_in_audio_queue: queue.Queue = queue.Queue()
        self.vad = SileroVAD() if SileroVAD is not None else None
        self.ducker = DynamicAudioDucker() if DynamicAudioDucker is not None else None
        self.echo_gate = EchoGate() if EchoGate is not None else None
        self.should_duck: bool = False

    def set_state(self, state: TurnState | str):
        with self.lock:
            if isinstance(state, str):
                try:
                    state = TurnState(state.lower())
                except ValueError:
                    state = TurnState.IDLE
            self.state = state
            if self.state in (TurnState.TALKING, TurnState.THINKING):
                self.interrupt_event.clear()
                self.accumulated_speech_ms = 0.0

    def calibrate_ambient(self, ambient_energy: float) -> None:
        """Raise uncalibrated RMS barge-in thresholds safely above room noise floor."""
        try:
            noise = max(0.0, float(ambient_energy))
        except Exception:
            return
        with self.lock:
            self.idle_threshold = max(self.idle_threshold, max(750.0, noise * 1.45))
            self.talking_threshold = max(self.talking_threshold, max(1900.0, noise * 2.8))

    def _drain_barge_in_queue(self) -> None:
        while not self.barge_in_audio_queue.empty():
            try:
                self.barge_in_audio_queue.get_nowait()
            except Exception:
                break

    def feed_speaker_pcm(self, pcm: bytes, sample_rate: int = 24000) -> None:
        if self.echo_gate is not None:
            self.echo_gate.speaker(pcm, sample_rate=sample_rate)

    def feed_speaker_envelope(self, levels, *, fps: float = 25.0, volume: float = 1.0) -> None:
        if self.echo_gate is not None:
            self.echo_gate.speaker_envelope(levels, fps=fps, volume=volume)

    def start_talking(self):
        """Enters TALKING state and resets interrupt flag."""
        with self.lock:
            self.state = TurnState.TALKING
            self.interrupt_event.clear()
            self.accumulated_speech_ms = 0.0
            self._drain_barge_in_queue()

    def start_thinking(self):
        """Enters THINKING state and monitors for user speech to cancel thought."""
        with self.lock:
            self.state = TurnState.THINKING
            self.interrupt_event.clear()
            self.accumulated_speech_ms = 0.0
            self._drain_barge_in_queue()

    def stop_talking(self, next_state: TurnState = TurnState.IDLE):
        """Exits TALKING state."""
        with self.lock:
            self.state = next_state
            self.accumulated_speech_ms = 0.0
        if self.echo_gate is not None:
            self.echo_gate.interrupted()

    def trigger_barge_in(self) -> bool:
        """
        Signals immediate playback or thought abort when user interrupts.
        Transitions state to LISTENING.
        """
        with self.lock:
            if self.state in (TurnState.TALKING, TurnState.THINKING):
                self.interrupt_event.set()
                self.state = TurnState.LISTENING
                self.barge_in_count += 1
                self.accumulated_speech_ms = 0.0
                hit = True
            else:
                hit = False
        if hit and self.echo_gate is not None:
            self.echo_gate.interrupted()
        return hit

    def is_interrupted(self) -> bool:
        """Returns True if a barge-in event has been signaled."""
        return self.interrupt_event.is_set()

    def process_audio_chunk(self, chunk: bytes, duration_ms: float = 30.0) -> bool:
        """
        Evaluates raw PCM frame during playback or thinking.
        Uses adaptive threshold:
        - During TALKING: higher threshold to prevent speaker self-interruption.
        - During THINKING: sensitive threshold to allow instant thought abort.
        Returns True if a barge-in interruption is triggered.
        """
        with self.lock:
            if self.state not in (TurnState.TALKING, TurnState.THINKING):
                self.accumulated_speech_ms = 0.0
                self.should_duck = False
                if self.ducker:
                    self.ducker.reset()
                return False

            if self.state == TurnState.TALKING and self.echo_gate is not None and self.echo_gate.has_active_playback():
                if not self.echo_gate.microphone(chunk):
                    self.should_duck = False
                    self.accumulated_speech_ms = max(0.0, self.accumulated_speech_ms - duration_ms * 0.5)
                    return False

            if self.vad and self.vad.is_available() and self.ducker:
                prob = self.vad.predict(chunk)
                should_duck, should_barge_in = self.ducker.update(prob, duration_ms)
                self.should_duck = bool(should_duck and not should_barge_in)
                if should_barge_in:
                    self.interrupt_event.set()
                    self.state = TurnState.LISTENING
                    self.barge_in_count += 1
                    self.should_duck = False
                    return True
                return False

            threshold = self.talking_threshold if self.state == TurnState.TALKING else self.idle_threshold
            rms = calculate_rms(chunk)
            if rms >= threshold:
                self.should_duck = self.state == TurnState.TALKING
                self.accumulated_speech_ms += duration_ms
                if self.accumulated_speech_ms >= self.min_speech_ms:
                    self.interrupt_event.set()
                    self.state = TurnState.LISTENING
                    self.barge_in_count += 1
                    self.accumulated_speech_ms = 0.0
                    self.should_duck = False
                    return True
            else:
                self.should_duck = self.state == TurnState.TALKING and rms >= (threshold * 0.65)
                self.accumulated_speech_ms = max(0.0, self.accumulated_speech_ms - duration_ms * 0.5)

            return False

    def has_barge_in_audio(self) -> bool:
        """Returns True if interrupted speech audio is waiting in queue."""
        return not self.barge_in_audio_queue.empty()

    def get_barge_in_audio(self):
        """Pops and returns the AudioData object captured during barge-in."""
        try:
            return self.barge_in_audio_queue.get_nowait()
        except Exception:
            return None


class BargeInListener:
    """
    Continuous Auditory Perception Engine:
    - Listens on microphone continuously across TALKING, THINKING, and IDLE states.
    - Maintains a 3.0-second rolling ring buffer of 16kHz PCM audio.
    - When user interrupts, captures the full utterance with a 350ms pre-roll rewind,
      so the user's initial syllables are never lost.
    """
    def __init__(self, turn_controller: TurnController, sample_rate: int = 16000, chunk_size: int = 512, mic_lock: Optional[threading.Lock] = None):
        self.tc = turn_controller
        self.sample_rate = sample_rate
        self.chunk_size = chunk_size
        self.mic_lock = mic_lock
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pyaudio = None
        self._stream = None
        self._active_mic_name = None
        self.ring_buffer = collections.deque(maxlen=100) # ~3.2s rolling buffer @ 32ms/chunk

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
        pa_mod = None
        pa_int16 = 16
        chunk_duration_ms = (self.chunk_size / self.sample_rate) * 1000.0
        warmup_chunks = 0

        try:
            while not self._stop_event.is_set():
                # Only listen during TALKING or THINKING states to eliminate audio driver contention
                if self.tc.state not in (TurnState.TALKING, TurnState.THINKING):
                    if self._stream is not None:
                        try:
                            self._stream.stop_stream()
                            self._stream.close()
                        except Exception:
                            pass
                        self._stream = None
                    self.ring_buffer.clear()
                    warmup_chunks = 0
                    time.sleep(0.04)
                    continue

                try:
                    from jini.core.config import CONFIG as _cfg
                    desired_mic = _cfg.get("microphone", "default")
                except Exception:
                    desired_mic = "default"

                if self._stream is not None and desired_mic != self._active_mic_name:
                    try:
                        self._stream.stop_stream()
                        self._stream.close()
                    except Exception:
                        pass
                    self._stream = None

                # Ensure PyAudio and stream are initialized safely with mic_lock
                if self._stream is None:
                    try:
                        lock_ctx = self.mic_lock if self.mic_lock is not None else threading.Lock()
                        with lock_ctx:
                            if self._pyaudio is None:
                                try:
                                    import speech_recognition as sr
                                    pa_mod = sr.Microphone.get_pyaudio()
                                    self._pyaudio = pa_mod.PyAudio()
                                    pa_int16 = getattr(pa_mod, 'paInt16', 16)
                                except Exception:
                                    import pyaudio
                                    self._pyaudio = pyaudio.PyAudio()
                                    pa_int16 = getattr(pyaudio, 'paInt16', 16)

                            self._active_mic_name = desired_mic
                            open_kwargs = {
                                "format": pa_int16,
                                "channels": 1,
                                "rate": self.sample_rate,
                                "input": True,
                                "frames_per_buffer": self.chunk_size,
                            }
                            try:
                                from jini.audio.stt import resolve_microphone_index
                                mic_idx = resolve_microphone_index(desired_mic)
                            except Exception:
                                mic_idx = None
                            if mic_idx is not None:
                                try:
                                    self._stream = self._pyaudio.open(**open_kwargs, input_device_index=mic_idx)
                                except Exception:
                                    self._stream = self._pyaudio.open(**open_kwargs)
                            else:
                                self._stream = self._pyaudio.open(**open_kwargs)
                            self.ring_buffer.clear()
                            warmup_chunks = 3
                    except Exception:
                        self._stream = None
                        time.sleep(0.04)
                        continue

                try:
                    data = self._stream.read(self.chunk_size, exception_on_overflow=False)
                except Exception:
                    time.sleep(0.01)
                    continue

                if not data:
                    time.sleep(0.01)
                    continue

                if warmup_chunks > 0:
                    warmup_chunks -= 1
                    continue

                self.ring_buffer.append(data)

                # Monitor for human interruption during TALKING or THINKING
                if self.tc.state in (TurnState.TALKING, TurnState.THINKING):
                    interrupted = self.tc.process_audio_chunk(data, duration_ms=chunk_duration_ms)
                    if interrupted:
                        # User interrupted! Capture the full utterance with pre-roll rewind
                        pre_roll_count = max(1, int(350.0 / chunk_duration_ms))
                        history = list(self.ring_buffer)
                        captured_chunks = list(history[-pre_roll_count:])

                        # Continue capturing speech stream until silence (600ms) or max 10s
                        silence_ms = 0.0
                        total_ms = 0.0
                        max_ms = 10000.0
                        active_frames = 0
                        active_floor = max(450.0, self.tc.idle_threshold * 0.75)

                        while not self._stop_event.is_set() and total_ms < max_ms:
                            try:
                                chunk = self._stream.read(self.chunk_size, exception_on_overflow=False)
                            except Exception:
                                break
                            if not chunk:
                                break
                            captured_chunks.append(chunk)
                            self.ring_buffer.append(chunk)
                            total_ms += chunk_duration_ms

                            rms = calculate_rms(chunk)
                            if rms >= active_floor:
                                active_frames += 1
                            if rms < self.tc.idle_threshold:
                                silence_ms += chunk_duration_ms
                                if silence_ms >= 600.0:
                                    break
                            else:
                                silence_ms = 0.0

                        if active_frames >= 3 and len(captured_chunks) >= 8:
                            pcm_bytes = b"".join(captured_chunks)
                            try:
                                import speech_recognition as sr
                                audio_data = sr.AudioData(pcm_bytes, self.sample_rate, 2)
                                self.tc.barge_in_audio_queue.put(audio_data)
                            except Exception:
                                pass
                else:
                    time.sleep(0.005)
        except Exception:
            pass
        finally:
            self._cleanup()
