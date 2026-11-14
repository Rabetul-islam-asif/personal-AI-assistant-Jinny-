"""
Project Jini - Neural Voice Activity Detection (VAD) & Dynamic Ducking Engine.
Provides neural speech probability inference with acoustic echo resilience and
adaptive audio ducking during assistant speech.
"""
from __future__ import annotations

import math
import os
import struct
from typing import Optional, Tuple

from jini.core.config import BASE_DIR
from jini.core.logging_setup import log

try:
    import numpy as np
except Exception:
    np = None

try:
    import onnxruntime as ort
except Exception:
    ort = None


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


class SileroVAD:
    """
    ONNX-accelerated neural Voice Activity Detector (Silero VAD v5 architecture).
    Expects 16kHz 16-bit mono PCM chunks (standard: 512 samples = 32ms).
    """

    def __init__(self, model_path: Optional[str] = None):
        self.session = None
        self._state = None
        self._context = None
        self.model_path = model_path or os.path.join(BASE_DIR, "models", "silero_vad.onnx")

        if ort is not None and np is not None and os.path.exists(self.model_path):
            try:
                opts = ort.SessionOptions()
                opts.inter_op_num_threads = 1
                opts.intra_op_num_threads = 1
                opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                self.session = ort.InferenceSession(self.model_path, opts, providers=["CPUExecutionProvider"])
                self.reset()
                log(f"silero vad loaded: {self.model_path}")
            except Exception as e:
                log(f"silero vad initialization failed: {e}")
                self.session = None

    def reset(self):
        """Resets hidden states for the recurrent neural network."""
        if np is not None:
            self._state = np.zeros((2, 1, 128), dtype=np.float32)
            self._context = np.zeros((1, 64), dtype=np.float32)

    def is_available(self) -> bool:
        return self.session is not None

    def predict(self, pcm_data: bytes, sample_rate: int = 16000) -> float:
        """
        Returns speech probability between 0.0 (silence/noise) and 1.0 (human voice).
        If ONNX model is not present, falls back to calibrated RMS sigmoid.
        """
        if not self.is_available() or np is None:
            # Fallback calibrated heuristic
            rms = calculate_rms(pcm_data)
            # Sigmoid mapping: center around 800 RMS, steep slope
            val = 1.0 / (1.0 + math.exp(-0.005 * (rms - 800.0)))
            return float(val)

        try:
            # Convert raw 16-bit PCM bytes to float32 normalized in [-1.0, 1.0]
            shorts = struct.unpack(f"{len(pcm_data) // 2}h", pcm_data)
            audio_arr = np.array(shorts, dtype=np.float32) / 32768.0
            audio_arr = np.expand_dims(audio_arr, axis=0)  # (1, N)

            inputs = {
                "input": audio_arr,
                "state": self._state,
                "sr": np.array(sample_rate, dtype=np.int64),
            }
            out, new_state = self.session.run(None, inputs)
            self._state = new_state
            return float(out[0][0])
        except Exception:
            return 0.0


class DynamicAudioDucker:
    """
    Coordinates smooth volume attenuation and acoustic barge-in confirmation.
    Prevents assistant from screaming over user speech or cutting out from brief taps.
    """

    def __init__(self, duck_db: float = -14.0, trigger_ms: float = 160.0, min_speech_ms: float = 280.0):
        self.duck_db = duck_db
        self.trigger_ms = trigger_ms
        self.min_speech_ms = min_speech_ms
        self.accumulated_ms = 0.0
        self.is_ducked = False

    def update(self, speech_prob: float, frame_ms: float = 32.0) -> Tuple[bool, bool]:
        """
        Processes a single frame.
        Returns: (should_duck_volume, should_trigger_full_barge_in)
        """
        if speech_prob >= 0.85:
            self.accumulated_ms += frame_ms
        else:
            self.accumulated_ms = max(0.0, self.accumulated_ms - frame_ms * 0.75)

        should_duck = self.accumulated_ms >= self.trigger_ms
        should_barge_in = self.accumulated_ms >= self.min_speech_ms

        self.is_ducked = should_duck
        if should_barge_in:
            self.accumulated_ms = 0.0
            self.is_ducked = False

        return should_duck, should_barge_in

    def reset(self):
        self.accumulated_ms = 0.0
        self.is_ducked = False
