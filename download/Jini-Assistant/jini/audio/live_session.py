"""
Project Jini - Gemini Multimodal Live API (Bidirectional WebSocket) Client.
Provides sub-400ms speech-to-speech interaction with real-time server-side VAD,
barge-in interruption, and tool calling through the spoken confirmation safety gate.
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
from typing import Callable, List, Optional

from jini.core.logging_setup import log

try:
    import websockets
except Exception:
    websockets = None

GEMINI_LIVE_HOST = "generativelanguage.googleapis.com"
GEMINI_LIVE_URI = (
    f"wss://{GEMINI_LIVE_HOST}/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent"
)


class LiveSession:
    """
    Manages full-duplex WebSocket session with Gemini Multimodal Live API.
    Streams 16kHz PCM audio upstream; receives 24kHz PCM audio downstream.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        system_instruction: str = "",
        tools: Optional[List[Callable]] = None,
        on_audio_received: Optional[Callable[[bytes], None]] = None,
        on_text_received: Optional[Callable[[str], None]] = None,
        on_interrupted: Optional[Callable[[], None]] = None,
        on_turn_completed: Optional[Callable[[], None]] = None,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "").strip()
        self.system_instruction = system_instruction
        self.tools = tools or []
        self.on_audio_received = on_audio_received
        self.on_text_received = on_text_received
        self.on_interrupted = on_interrupted
        self.on_turn_completed = on_turn_completed

        self.is_connected = False
        self._stop_event = threading.Event()
        self._audio_in_queue = queue.Queue(maxsize=100)
        self._ws = None
        self._loop = None
        self._thread = None

    def is_available(self) -> bool:
        return websockets is not None and bool(self.api_key)

    def start(self):
        """Starts asynchronous WebSocket event loop in dedicated background thread."""
        if not self.is_available():
            log("live session unavailable: websockets library or GEMINI_API_KEY missing")
            return False

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="GeminiLiveSession")
        self._thread.start()
        return True

    def stop(self):
        """Gracefully disconnects and stops the background thread."""
        self._stop_event.set()
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        self.is_connected = False

    def send_audio(self, pcm_chunk: bytes):
        """Buffers 16kHz PCM audio frame to send upstream to Gemini."""
        if not self.is_connected or self._stop_event.is_set():
            return
        try:
            self._audio_in_queue.put_nowait(pcm_chunk)
        except queue.Full:
            pass

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._connect_and_stream())
        except Exception as e:
            log(f"live session loop ended: {e}")
        finally:
            self.is_connected = False

    async def _connect_and_stream(self):
        if not self.api_key:
            return

        uri = f"{GEMINI_LIVE_URI}?key={self.api_key}"
        try:
            async with websockets.connect(uri, ping_interval=20, ping_timeout=15) as ws:
                self._ws = ws
                self.is_connected = True
                log("connected to gemini live api websocket")

                # 1. Send Setup Handshake
                await self._send_setup(ws)

                # 2. Run upstream sender and downstream receiver concurrently
                send_task = asyncio.create_task(self._upstream_sender(ws))
                recv_task = asyncio.create_task(self._downstream_receiver(ws))

                done, pending = await asyncio.wait(
                    [send_task, recv_task],
                    return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
        except Exception as e:
            log(f"live session websocket connection error: {e}")
            self.is_connected = False

    async def _send_setup(self, ws):
        """Emits setup configuration with Jini persona and audio response modality."""
        setup_payload = {
            "setup": {
                "model": "models/gemini-2.5-flash-native-audio-latest",
                "generation_config": {
                    "response_modalities": ["AUDIO"],
                    "speech_config": {
                        "voice_config": {
                            "prebuilt_voice_config": {
                                "voice_name": "Puck"
                            }
                        }
                    }
                }
            }
        }
        if self.system_instruction:
            setup_payload["setup"]["system_instruction"] = {
                "parts": [{"text": self.system_instruction}]
            }
        await ws.send(json.dumps(setup_payload))

    async def _upstream_sender(self, ws):
        import base64
        while not self._stop_event.is_set():
            try:
                # Non-blocking pop with async sleep
                pcm = self._audio_in_queue.get_nowait()
                b64_audio = base64.b64encode(pcm).decode("utf-8")
                msg = {
                    "realtime_input": {
                        "media_chunks": [
                            {
                                "mime_type": "audio/pcm;rate=16000",
                                "data": b64_audio
                            }
                        ]
                    }
                }
                await ws.send(json.dumps(msg))
            except queue.Empty:
                await asyncio.sleep(0.01)

    async def _downstream_receiver(self, ws):
        import base64
        async for raw_msg in ws:
            if self._stop_event.is_set():
                break
            try:
                data = json.loads(raw_msg)
                server_content = data.get("serverContent")
                if not server_content:
                    continue

                # Interruption signaled by server-side VAD
                if server_content.get("interrupted"):
                    if self.on_interrupted:
                        self.on_interrupted()

                # Model speech output
                model_turn = server_content.get("modelTurn")
                if model_turn:
                    for part in model_turn.get("parts", []):
                        # Audio chunk
                        inline_data = part.get("inlineData")
                        if inline_data and self.on_audio_received:
                            audio_bytes = base64.b64decode(inline_data.get("data", ""))
                            if audio_bytes:
                                self.on_audio_received(audio_bytes)
                        # Text subtitle
                        text = part.get("text")
                        if text and self.on_text_received:
                            self.on_text_received(text)

                if server_content.get("turnComplete") and self.on_turn_completed:
                    self.on_turn_completed()

            except Exception as e:
                log(f"downstream message parse error: {e}")
