"""Lightweight RMS amplitude envelope extractor for 3D robot lip-sync."""

import os
import wave

try:
    import numpy as np
except Exception:  # pragma: no cover - optional fallback
    np = None

try:
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame
except Exception:  # pragma: no cover
    pygame = None


def _samples_to_envelope(samples_f32, duration_s: float, fps: int = 25):
    """Downsample mono/interleaved float PCM samples [-1..1] to normalized [0..1] RMS frames."""
    if np is None or samples_f32 is None or len(samples_f32) == 0 or duration_s <= 0:
        return []
    n_frames = max(1, int(round(duration_s * max(5, int(fps)))))
    total = len(samples_f32)
    step = total / float(n_frames)
    raw_rms = []
    for i in range(n_frames):
        s = int(i * step)
        e = int((i + 1) * step)
        if e <= s:
            e = min(total, s + 1)
        seg = samples_f32[s:e]
        val = float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0
        raw_rms.append(val)

    peak = max(raw_rms) if raw_rms else 0.0
    # Normalize against adaptive floor + peak so quiet whispers still move lightly without magnifying silence
    norm_ref = max(0.06, peak * 0.92)
    out = []
    for val in raw_rms:
        if val < 0.008:
            out.append(0.0)
        else:
            scaled = min(1.0, (val / norm_ref) ** 0.72)
            out.append(round(scaled, 3))
    return out


def compute_audio_envelope(path: str, fps: int = 25):
    """Return a normalized [0..1] RMS envelope sampled at `fps` Hz for WAV or MP3 files.

    Returns [] safely on unsupported environments without raising so TTS playback never stalls.
    """
    if not path or np is None:
        return []

    # 1. Fast WAV path (doesn't require pygame mixer)
    if str(path).lower().endswith(".wav"):
        try:
            with wave.open(path, "rb") as wf:
                rate = wf.getframerate() or 24000
                frames = wf.getnframes()
                sw = wf.getsampwidth()
                raw = wf.readframes(frames)
            duration_s = frames / float(rate)
            if sw == 2:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                return _samples_to_envelope(arr, duration_s, fps=fps)
            if sw == 1:
                arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
                return _samples_to_envelope(arr, duration_s, fps=fps)
        except Exception:
            return []

    # 2. Native SDL2_mixer MP3/OGG/WAV decode via pygame
    if pygame is not None:
        try:
            init_info = pygame.mixer.get_init()
            if init_info:
                snd = pygame.mixer.Sound(path)
                duration_s = float(snd.get_length() or 0.0)
                raw = snd.get_raw()
                _, fmt_bits, _ = init_info
                if abs(fmt_bits) == 16:
                    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                elif abs(fmt_bits) == 8:
                    arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
                else:
                    return []
                return _samples_to_envelope(arr, duration_s, fps=fps)
        except Exception:
            pass

    return []
