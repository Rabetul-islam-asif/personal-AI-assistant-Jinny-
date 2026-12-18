"""Wake word engines: Local (openWakeWord) and Cloud fallback."""

import os
import re
import time

try:
    import speech_recognition as sr
except Exception:
    sr = None

from jini.audio.stt import resolve_microphone_index
from jini.core.config import CONFIG
from jini.core.logging_setup import log


class CloudWake:
    """Fallback only: short chunks + strict phrase-initial match."""

    def __init__(self, rec, mic, mic_lock=None, session_active=None):
        self.rec, self.mic = rec, mic
        self.mic_lock = mic_lock
        self.session_active = session_active
        self.pattern = re.compile(
            r"(hey|hei|hi|hello|ei|oi|ok|এই|হেই|আরে|ওহে)?\s*(jini|jinni|genie|gini|jeanie|jeni|jenny|জিনি|জিন্নি|জিন)\b|\b(জিনি|জিন্নি|genie|jini)\b",
            re.IGNORECASE)

    def wait(self, stop_event=None):
        log("wake: cloud fallback active — say 'Hey Jini' clearly")
        while not (stop_event and stop_event.is_set()):
            if self.session_active and self.session_active.is_set():
                time.sleep(0.3)
                continue
            try:
                if self.mic_lock:
                    with self.mic_lock:
                        if (self.session_active and self.session_active.is_set()) or (stop_event and stop_event.is_set()):
                            continue
                        with self.mic as source:
                            audio = self.rec.listen(source, timeout=2, phrase_time_limit=3)
                else:
                    with self.mic as source:
                        audio = self.rec.listen(source, timeout=2, phrase_time_limit=3)
                text = self.rec.recognize_google(audio, language="en-IN").lower()
                if self.pattern.match(text):
                    log(f"wake matched: {text!r}")
                    return
            except Exception:
                time.sleep(0.3)


class LocalWake:
    """openWakeWord: local, offline, tens of milliseconds, nothing uploaded."""

    def __init__(self):
        from openwakeword.model import Model
        custom = CONFIG["custom_wake_model"]
        if os.path.exists(custom):
            self.model = Model(wakeword_models=[custom], inference_framework="onnx")
            self.label = "hey_jini"
            log("wake: local custom model models/hey_jini.onnx")
        else:
            self.model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
            self.label = "hey_jarvis"
            log("wake: local built-in 'hey_jarvis' until a custom hey_jini.onnx "
                "is dropped into models/")

    def wait(self, stop_event=None):
        while not (stop_event and stop_event.is_set()):
            active_mic_name = CONFIG.get("microphone", "default")
            mic_idx = resolve_microphone_index(active_mic_name)
            try:
                import speech_recognition as sr_mod
                pa_mod = sr_mod.Microphone.get_pyaudio()
                audio = pa_mod.PyAudio()
            except Exception:
                import pyaudio
                audio = pyaudio.PyAudio()
            try:
                import numpy as np
            except Exception:
                np = None

            open_kwargs = dict(format=1, channels=1, rate=16000, input=True, frames_per_buffer=1280)
            if mic_idx is not None:
                try:
                    stream = audio.open(**open_kwargs, input_device_index=mic_idx)
                except Exception:
                    stream = audio.open(**open_kwargs)
            else:
                stream = audio.open(**open_kwargs)
            try:
                while not (stop_event and stop_event.is_set()):
                    if CONFIG.get("microphone", "default") != active_mic_name:
                        break
                    chunk = stream.read(1280, exception_on_overflow=False)
                    pcm = np.frombuffer(chunk, dtype=np.int16) if np is not None else chunk
                    if self.model.predict(pcm).get(self.label, 0) >= CONFIG["wake_threshold"]:
                        self.model.reset()
                        log(f"wake detected locally: {self.label}")
                        return
            finally:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
                try:
                    audio.terminate()
                except Exception:
                    pass


def build_wake(rec, mic, mic_lock=None, session_active=None):
    mode = CONFIG["wake_mode"]
    if mode == "cloud":
        return CloudWake(rec, mic, mic_lock, session_active)
    if mode == "local":
        if os.path.exists(CONFIG["custom_wake_model"]):
            try:
                return LocalWake()
            except Exception as e:
                log(f"local wake unavailable ({e.__class__.__name__}: {e}) — cloud fallback")
                return CloudWake(rec, mic, mic_lock, session_active)
        log("local wake model missing — using cloud wake (say 'Hey Jini')")
        return CloudWake(rec, mic, mic_lock, session_active)
    # auto
    if os.path.exists(CONFIG["custom_wake_model"]):
        try:
            return LocalWake()
        except Exception as e:
            log(f"local wake unavailable ({e.__class__.__name__}: {e}) — cloud fallback")
            return CloudWake(rec, mic, mic_lock, session_active)
    log("local wake model missing — using cloud wake (say 'Hey Jini')")
    return CloudWake(rec, mic, mic_lock, session_active)
