"""TTS engine, audio playback, and sentence-chunked voice output."""

import asyncio
import hashlib
import inspect
import math
import os
import struct
import threading
import time
import wave

try:
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame
except Exception:
    pygame = None

try:
    import edge_tts
except Exception:
    edge_tts = None

from jini.core.config import CONFIG, PREWARM, TTS_CACHE
from jini.core.logging_setup import log

try:
    from tools.turn_controller import TurnState, split_sentences
except Exception:
    split_sentences = None
    TurnState = None


_VOICE_FALLBACKS = {
    "bn-BD-PradeepNeural": ("bn-IN-BashkarNeural", "bn-BD-NabanitaNeural"),
    "bn-BD-NabanitaNeural": ("bn-IN-TanishaaNeural", "bn-IN-BashkarNeural"),
    "bn-IN-BashkarNeural": ("bn-BD-NabanitaNeural", "bn-BD-PradeepNeural"),
    "bn-IN-TanishaaNeural": ("bn-BD-NabanitaNeural", "bn-IN-BashkarNeural"),
    "en-US-JennyNeural": ("en-US-GuyNeural", "bn-BD-NabanitaNeural"),
    "en-US-GuyNeural": ("en-US-JennyNeural", "bn-IN-BashkarNeural"),
}


def _candidate_voices(primary: str) -> list[str]:
    """Return primary voice followed by reliable fallback voices in priority order."""
    p = str(primary or "bn-BD-PradeepNeural").strip() or "bn-BD-PradeepNeural"
    extras = _VOICE_FALLBACKS.get(p, ("bn-IN-BashkarNeural", "bn-BD-NabanitaNeural", "en-US-JennyNeural"))
    out = [p]
    for v in extras:
        if v and v not in out:
            out.append(v)
    return out


class TTSEngine:
    """edge-tts on one persistent asyncio loop + disk cache."""

    def __init__(self, voice, rate):
        self.voice, self.rate = voice, rate
        self.ok = edge_tts is not None
        self._fallback_notice_logged = set()
        self._voice_cooldown_until = {}
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        if self.ok:
            threading.Thread(target=self.prewarm, daemon=True).start()

    def _active_voice_rate(self):
        return (
            CONFIG.get("voice", self.voice) or self.voice,
            CONFIG.get("rate", self.rate) or self.rate,
        )

    def _path(self, text, voice=None, rate=None):
        v, r = voice or self.voice, rate or self.rate
        h = hashlib.sha1(f"{v}|{r}|{text}".encode()).hexdigest()[:16]
        return os.path.join(TTS_CACHE, f"{h}.mp3")

    def _synthesize(self, text, path, voice=None, rate=None):
        v, r = voice or self.voice, rate or self.rate
        tmp_path = f"{path}.{threading.get_ident()}.tmp"

        async def run():
            communicate = edge_tts.Communicate(text, v, rate=r)
            with open(tmp_path, "wb") as f:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])

        try:
            asyncio.run_coroutine_threadsafe(run(), self._loop).result(timeout=12)
            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) <= 400:
                raise RuntimeError("Empty audio stream")
            os.replace(tmp_path, path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    def synth(self, text):
        """Cached-or-fresh mp3 path using automatic fallback voices, or None when unreachable."""
        if not self.ok or not text:
            return None
        text = text.replace("—", ", ").replace("–", ", ").replace("…", "...").strip()
        if not any(c.isalnum() for c in text):
            return None
        voice, rate = self._active_voice_rate()
        path = self._path(text, voice=voice, rate=rate)
        if os.path.exists(path) and os.path.getsize(path) > 400:
            return path

        cooldowns = getattr(self, "_voice_cooldown_until", None)
        if cooldowns is None:
            cooldowns = {}
            self._voice_cooldown_until = cooldowns

        now = time.monotonic()
        candidates = _candidate_voices(voice)
        if len(candidates) > 1 and cooldowns.get(voice, 0.0) > now:
            ordered = candidates[1:] + [candidates[0]]
        else:
            ordered = candidates

        last_err = None
        for idx, cand_voice in enumerate(ordered):
            cand_path = self._path(text, voice=cand_voice, rate=rate)
            if cand_voice != voice and os.path.exists(cand_path) and os.path.getsize(cand_path) > 400:
                return cand_path
            try:
                self._synthesize(text, cand_path, voice=cand_voice, rate=rate)
                if cand_voice != voice:
                    cooldowns[voice] = time.monotonic() + 180.0
                    if (voice, cand_voice) not in self._fallback_notice_logged:
                        self._fallback_notice_logged.add((voice, cand_voice))
                        log(f"tts fallback voice active: {voice} -> {cand_voice}")
                elif idx == 0:
                    cooldowns.pop(voice, None)
                return cand_path
            except Exception as e:
                last_err = e
                try:
                    if os.path.exists(cand_path):
                        os.remove(cand_path)
                except OSError:
                    pass

        if last_err is not None:
            log(f"tts failed: {last_err.__class__.__name__}: {last_err}")
        return None

    def prewarm(self):
        done = 0
        for text in PREWARM:
            if self.synth(text) is None:
                log("tts prewarm stopped: engine unreachable")
                return
            if split_sentences:
                for sub in split_sentences(text):
                    if any(c.isalnum() for c in sub):
                        self.synth(sub)
            done += 1
        log(f"tts prewarm: {done}/{len(PREWARM)} lines cached — summon speech is instant")


def _ensure_chime_wav(kind: str = "summon") -> str | None:
    """Synthesize and cache a subtle UI feedback chime WAV using stdlib wave/math."""
    tones = (523.25, 783.99) if kind == "summon" else (783.99, 1046.50)
    filename = f"_chime_{'summon' if kind == 'summon' else 'done'}.wav"
    try:
        os.makedirs(TTS_CACHE, exist_ok=True)
        wav_path = os.path.join(TTS_CACHE, filename)
        if os.path.exists(wav_path) and os.path.getsize(wav_path) > 100:
            return wav_path
        sr_hz = 22050
        note_dur = 0.085
        n_per = int(sr_hz * note_dur)
        frames = bytearray()
        for freq in tones:
            for i in range(n_per):
                t = i / sr_hz
                env = min(1.0, i / 160.0) * math.exp(-t * 14.0)
                sample = (math.sin(2.0 * math.pi * freq * t) + 0.25 * math.sin(4.0 * math.pi * freq * t)) * env
                val = max(-32767, min(32767, int(sample * 14000)))
                frames.extend(struct.pack("<h", val))
        tmp_path = f"{wav_path}.{threading.get_ident()}.tmp"
        with wave.open(tmp_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr_hz)
            wf.writeframes(bytes(frames))
        os.replace(tmp_path, wav_path)
        return wav_path
    except Exception:
        return None


class VoiceOut:
    """pygame mixer opened ONCE at boot with interruptible playback."""

    def __init__(self):
        self.mixer_ready = False
        self._normal_volume = float(CONFIG.get("volume", 1.0) or 1.0)
        self._ducked_volume = 0.25
        self._is_ducked = False
        self._chime_sounds = {}
        if pygame is not None:
            try:
                pygame.mixer.init()
                self.mixer_ready = True
            except Exception as e:
                log(f"mixer init failed: {e}")

    def play_chime(self, kind: str = "summon") -> bool:
        """Play subtle summon/done chime on a separate Sound channel when sound_effects is enabled."""
        if not CONFIG.get("sound_effects", True):
            return False
        if not self.mixer_ready or pygame is None:
            return False
        try:
            key = "summon" if kind == "summon" else "done"
            snd = self._chime_sounds.get(key)
            if snd is None:
                wav_path = _ensure_chime_wav(key)
                if not wav_path:
                    return False
                snd = pygame.mixer.Sound(wav_path)
                self._chime_sounds[key] = snd
            vol = float(CONFIG.get("volume", self._normal_volume) or 1.0)
            snd.set_volume(max(0.05, min(0.45, 0.30 * vol)))
            snd.play()
            return True
        except Exception:
            return False

    def set_volume(self, vol: float):
        """Adjust pygame mixer output volume cleanly (0.0 to 1.0)."""
        if self.mixer_ready:
            try:
                pygame.mixer.music.set_volume(max(0.0, min(1.0, float(vol))))
            except Exception:
                pass

    def stop(self):
        """Instantly stops audio playback for barge-in."""
        if self.mixer_ready:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

    def play_file(self, path, interrupt_event=None, turn_controller=None):
        """Plays audio file while checking interrupt & audio-ducking flags every 20ms."""
        normal_vol = float(CONFIG.get("volume", self._normal_volume) or 1.0)
        self._is_ducked = False
        try:
            pygame.mixer.music.load(path)
            self.set_volume(normal_vol)
            pygame.mixer.music.play()
            t_start = time.time()
            max_play_s = 45.0  # safety ceiling against hung audio mixer driver
            while pygame.mixer.music.get_busy():
                if time.time() - t_start > max_play_s:
                    log("playback watchdog ceiling reached (mixer stall protection)")
                    self.stop()
                    return False
                if interrupt_event is not None and interrupt_event.is_set():
                    self.stop()
                    return False  # Interrupted!
                if turn_controller is not None:
                    want_duck = bool(getattr(turn_controller, "should_duck", False))
                    if want_duck != self._is_ducked:
                        self._is_ducked = want_duck
                        self.set_volume(self._ducked_volume if want_duck else normal_vol)
                time.sleep(0.02)
            return True
        except Exception as e:
            log(f"playback failed: {e}")
            return False
        finally:
            if self._is_ducked:
                self._is_ducked = False
                self.set_volume(normal_vol)


def speak_line(text, overlay, voice_out, engine, end_state="idle", turn_controller=None):
    """Sentence-chunked synthesis -> talking -> interruptible playback -> idle/listening."""
    if not text:
        overlay.set_state(end_state, "")
        return True

    if turn_controller is not None:
        turn_controller.start_talking()

    # Fast-path: if the entire line is already cached on disk (e.g. PREWARM greeting), play it directly
    clean_full = text.replace("—", ", ").replace("–", ", ").strip()
    if hasattr(engine, "_active_voice_rate") and hasattr(engine, "_path"):
        v_full, r_full = engine._active_voice_rate()
        p_full = engine._path(clean_full, voice=v_full, rate=r_full)
        if os.path.exists(p_full) and os.path.getsize(p_full) > 400:
            sentences = [text]
        else:
            sentences = split_sentences(text) if split_sentences else [text]
    else:
        sentences = split_sentences(text) if split_sentences else [text]
    from concurrent.futures import ThreadPoolExecutor

    valid_sentences = [s for s in sentences if any(c.isalnum() for c in s)]
    if not valid_sentences:
        overlay.set_state(end_state, "")
        return True

    interrupted = False

    # Clause-Pipelined synthesis: Concurrently synthesize upcoming clauses while current clause plays
    unique_sentences = list(dict.fromkeys(valid_sentences))
    with ThreadPoolExecutor(max_workers=2) as executor:
        future_map = {s: executor.submit(engine.synth, s) for s in unique_sentences}

        for i, sentence in enumerate(valid_sentences):
            if turn_controller is not None and turn_controller.is_interrupted():
                interrupted = True
                break

            fut = future_map.get(sentence)
            try:
                path = fut.result(timeout=20) if fut else engine.synth(sentence)
            except Exception:
                path = None

            if turn_controller is not None and turn_controller.is_interrupted():
                interrupted = True
                break

            overlay.set_state("talking", sentence)

            if path and voice_out.mixer_ready:
                if hasattr(overlay, "play_envelope"):
                    try:
                        from jini.audio.envelope import compute_audio_envelope
                        levels = compute_audio_envelope(path, fps=25)
                        if levels:
                            overlay.play_envelope(levels, fps=25)
                            if turn_controller is not None and hasattr(turn_controller, "feed_speaker_envelope"):
                                turn_controller.feed_speaker_envelope(
                                    levels,
                                    fps=25.0,
                                    volume=float(CONFIG.get("volume", 1.0) or 1.0),
                                )
                    except Exception:
                        pass
                flag = turn_controller.interrupt_event if turn_controller else None
                try:
                    sig_params = inspect.signature(voice_out.play_file).parameters
                    supports_tc = "turn_controller" in sig_params
                except Exception:
                    supports_tc = False
                if supports_tc:
                    ok = voice_out.play_file(path, interrupt_event=flag, turn_controller=turn_controller)
                else:
                    ok = voice_out.play_file(path, interrupt_event=flag)
                if not ok:
                    interrupted = True
                    break
                if i < len(valid_sentences) - 1:
                    overlay.set_state("idle", "")
            else:
                dur = min(1.6, 0.3 + len(sentence) * 0.02)
                steps = max(1, int(dur / 0.05))
                for _ in range(steps):
                    if turn_controller and turn_controller.is_interrupted():
                        interrupted = True
                        break
                    time.sleep(0.05)
                if interrupted:
                    break

    if interrupted:
        voice_out.stop()
        overlay.set_state("listening", "শুনছি আকা...")
        return False

    if turn_controller is not None:
        turn_controller.stop_talking(TurnState.IDLE if TurnState else "idle")
    overlay.set_state(end_state, "")
    return True
