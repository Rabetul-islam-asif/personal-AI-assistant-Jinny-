"""TTS engine, audio playback, and sentence-chunked voice output."""

import asyncio
import hashlib
import os
import threading
import time

try:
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
    from tools.turn_controller import split_sentences, TurnState
except Exception:
    split_sentences = None
    TurnState = None


class TTSEngine:
    """edge-tts on one persistent asyncio loop + disk cache."""

    def __init__(self, voice, rate):
        self.voice, self.rate = voice, rate
        self.ok = edge_tts is not None
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        if self.ok:
            threading.Thread(target=self.prewarm, daemon=True).start()

    def _path(self, text):
        h = hashlib.sha1(f"{self.voice}|{self.rate}|{text}".encode()).hexdigest()[:16]
        return os.path.join(TTS_CACHE, f"{h}.mp3")

    def _synthesize(self, text, path):
        async def run():
            communicate = edge_tts.Communicate(text, self.voice, rate=self.rate)
            with open(path, "wb") as f:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
        asyncio.run_coroutine_threadsafe(run(), self._loop).result(timeout=25)

    def synth(self, text):
        """Cached-or-fresh mp3 path, or None when unreachable (offline)."""
        if not self.ok or not text:
            return None
        text = text.replace("—", ", ").replace("–", ", ").strip()
        if not any(c.isalnum() for c in text):
            return None
        path = self._path(text)
        if os.path.exists(path) and os.path.getsize(path) > 400:
            return path
        try:
            self._synthesize(text, path)
            return path
        except Exception as e:
            log(f"tts failed: {e.__class__.__name__}: {e}")
            try:
                os.remove(path)
            except OSError:
                pass
            return None

    def prewarm(self):
        done = 0
        for text in PREWARM:
            if self.synth(text) is None:
                log("tts prewarm stopped: engine unreachable")
                return
            done += 1
        log(f"tts prewarm: {done}/{len(PREWARM)} lines cached — summon speech is instant")


class VoiceOut:
    """pygame mixer opened ONCE at boot with interruptible playback."""

    def __init__(self):
        self.mixer_ready = False
        if pygame is not None:
            try:
                pygame.mixer.init()
                self.mixer_ready = True
            except Exception as e:
                log(f"mixer init failed: {e}")

    def stop(self):
        """Instantly stops audio playback for barge-in."""
        if self.mixer_ready:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

    def play_file(self, path, interrupt_event=None):
        """Plays audio file while checking interrupt flag every 20ms with watchdog ceiling."""
        try:
            pygame.mixer.music.load(path)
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
                time.sleep(0.02)
            return True
        except Exception as e:
            log(f"playback failed: {e}")
            return False


def speak_line(text, overlay, voice_out, engine, end_state="idle", turn_controller=None):
    """Sentence-chunked synthesis -> talking -> interruptible playback -> idle/listening."""
    if not text:
        overlay.set_state(end_state, "")
        return True

    if turn_controller is not None:
        turn_controller.start_talking()

    sentences = split_sentences(text) if split_sentences else [text]
    interrupted = False

    for sentence in sentences:
        if not any(c.isalnum() for c in sentence):
            continue
        if turn_controller is not None and turn_controller.is_interrupted():
            interrupted = True
            break

        # Synthesize audio before triggering talking state so mouth doesn't move during silence
        path = engine.synth(sentence)

        if turn_controller is not None and turn_controller.is_interrupted():
            interrupted = True
            break

        overlay.set_state("talking", sentence)

        if path and voice_out.mixer_ready:
            flag = turn_controller.interrupt_event if turn_controller else None
            ok = voice_out.play_file(path, interrupt_event=flag)
            if not ok:
                interrupted = True
                break
            # Natural conversational pause between sentences
            if len(sentences) > 1 and sentence != sentences[-1]:
                overlay.set_state("idle", "")
        else:
            # Fallback subtitle pause loop with interrupt checking
            dur = min(4, 0.4 + len(sentence) * 0.04)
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
