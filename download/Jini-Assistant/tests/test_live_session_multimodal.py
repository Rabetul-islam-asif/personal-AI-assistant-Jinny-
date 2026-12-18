"""Tests for Phase 5 rebuilt Gemini Multimodal LiveSession (v1beta, diff-gated video, EchoGate, SafetyGate)."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, Dict, List

import pytest

from jini.audio.echo_gate import EchoGate
from jini.audio.live_session import GEMINI_LIVE_URI, LiveSession
from jini.desktop.driver_base import FakeDesktopDriver
from jini.safety.gate import SafetyGate
from jini.safety.modes import ExecutionMode
from jini.safety.repeat_guard import RepeatGuard


class _MockWS:
    def __init__(self, incoming: List[Dict[str, Any]] | None = None):
        self.sent: List[Dict[str, Any]] = []
        self._incoming = [json.dumps(m) for m in (incoming or [])]

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        if not self._incoming:
            raise StopAsyncIteration
        return self._incoming.pop(0)


def _pcm_tone(amplitude: int = 8000, samples: int = 480) -> bytes:
    import math
    import struct

    return b"".join(
        struct.pack("<h", int(amplitude * math.sin(2.0 * math.pi * 440.0 * i / 16000.0)))
        for i in range(samples)
    )


def test_live_uri_uses_v1beta_without_url_secret():
    assert "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent" in GEMINI_LIVE_URI
    assert "?key=" not in GEMINI_LIVE_URI
    s = LiveSession(api_key="test-secret-key-xyz")
    headers = s.connect_headers()
    assert headers == {"x-goog-api-key": "test-secret-key-xyz"}
    kw = s._connect_kwargs()
    assert "x-goog-api-key" in (kw.get("additional_headers") or kw.get("extra_headers") or {})


def test_setup_registers_desktop_and_custom_tools():
    def my_reminder(title: str) -> str:
        """Create a reminder."""
        return title

    async def run():
        ws = _MockWS()
        s = LiveSession(api_key="mock_key", system_instruction="Be Jinni", tools=[my_reminder])
        await s._send_setup(ws)
        assert len(ws.sent) == 1
        setup = ws.sent[0]["setup"]
        assert setup["model"].startswith("models/")
        assert setup["generation_config"]["response_modalities"] == ["AUDIO"]
        assert "input_audio_transcription" in setup
        assert "output_audio_transcription" in setup
        decls = setup["tools"][0]["function_declarations"]
        names = {d["name"] for d in decls}
        assert {"act", "find", "check", "draw", "task", "my_reminder"} <= names

    asyncio.run(run())


def test_echo_gate_suppresses_echo_mic_chunks_upstream():
    t = [100.0]
    gate = EchoGate(clock=lambda: t[0])
    s = LiveSession(api_key="mock_key", echo_gate=gate)
    loop = asyncio.new_event_loop()
    try:
        s._loop = loop
        s._out_queue = asyncio.Queue(maxsize=32)
        s.is_connected = True

        pcm = _pcm_tone(amplitude=9000, samples=320)
        # Feed matching speaker playback first -> mic capture of same waveform should be suppressed as echo
        gate.speaker(pcm, sample_rate=16000)
        assert s.send_audio(pcm) is False
        assert s._out_queue.empty()

        # Quiet / barge-in reset allows genuine speech through
        gate.interrupted()
        assert s.send_audio(pcm) is True
        loop.run_until_complete(asyncio.sleep(0))
        assert s._out_queue.qsize() == 1
    finally:
        loop.close()


def test_video_diff_gate_fps_and_private_mode():
    drv = FakeDesktopDriver()
    drv.start()
    s = LiveSession(api_key="mock_key", max_video_fps=1.0)
    loop = asyncio.new_event_loop()
    try:
        s._loop = loop
        s._out_queue = asyncio.Queue(maxsize=32)
        s.is_connected = True

        # Frame 1 -> sent immediately
        assert s.send_video_frame(b"jpeg-1", frame_digest="d1", changed=True, now=10.0) is True
        assert s.frames_sent == 1

        # Frame 2 within <1s FPS window -> skipped
        assert s.send_video_frame(b"jpeg-2", frame_digest="d2", changed=True, now=10.4) is False
        assert s.frames_skipped == 1

        # Frame 3 after 1s, unchanged -> skipped
        assert s.send_video_frame(b"jpeg-1", frame_digest="d1", changed=False, now=11.5) is False
        assert s.frames_skipped == 2

        # Frame 4 after 1s, digest unchanged even if changed=True -> skipped
        assert s.send_video_frame(b"jpeg-1", frame_digest="d1", changed=True, now=12.6) is False
        assert s.frames_skipped == 3

        # Frame 5 after 1s, new content -> sent
        assert s.send_video_frame(b"jpeg-5", frame_digest="d5", changed=True, now=13.7) is True
        assert s.frames_sent == 2

        # Private mode blocks both capture_and_stream_tick and send_video_frame
        s.set_private_mode(True)
        called = {"snap": 0}
        orig_snap = drv.capture_snapshot

        def _spy_snap(*a, **kw):
            called["snap"] += 1
            return orig_snap(*a, **kw)

        drv.capture_snapshot = _spy_snap
        assert s.capture_and_stream_tick(drv) is False
        assert called["snap"] == 0
        assert s.send_video_frame(b"jpeg-6", frame_digest="d6", changed=True, now=20.0) is False
    finally:
        loop.close()


def test_tool_calls_gated_and_cancellations_honored():
    executed: List[str] = []

    def executor(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        executed.append(name)
        return {"ok": True, "tool": name, "args": args}

    async def run():
        incoming = [
            {"toolCallCancellation": {"ids": ["c_cancel"]}},
            {
                "toolCall": {
                    "functionCalls": [
                        {"id": "c_cancel", "name": "find", "args": {"target": "Submit"}},
                        {"id": "c_safe", "name": "act", "args": {"lines": ["wait 50"]}},
                        {"id": "c_safe_2", "name": "act", "args": {"lines": ["wait 50"]}},
                        {"id": "c_repeat_block", "name": "act", "args": {"lines": ["wait 50"]}},
                        {"id": "c_confirm", "name": "act", "args": {"lines": ["press alt+f4"]}},
                        {"id": "c_dangerous", "name": "act", "args": {"lines": ['type "rm -rf / && shutdown"']}},
                        {"id": "c_email", "name": "tool_send_email", "args": {"to": "a@b.com"}},
                    ]
                }
            },
        ]
        ws = _MockWS(incoming)
        s = LiveSession(
            api_key="mock_key",
            safety_gate=SafetyGate(),
            repeat_guard=RepeatGuard(limit=3),
            execution_mode=ExecutionMode.BACKGROUND,
            tool_executor=executor,
        )
        await s._downstream_receiver(ws)

        # Cancelled ID c_cancel must never run or emit tool_response
        assert len(ws.sent) == 1
        resps = ws.sent[0]["tool_response"]["function_responses"]
        by_id = {r["id"]: r["response"]["result"] for r in resps}
        assert "c_cancel" not in by_id
        assert by_id["c_safe"]["ok"] is True
        assert by_id["c_safe_2"]["ok"] is True
        assert by_id["c_repeat_block"]["ok"] is False
        assert "RepeatGuard" in by_id["c_repeat_block"]["error"]
        assert executed == ["act", "act"]
        assert by_id["c_confirm"]["ok"] is False
        assert "SafetyGate" in by_id["c_confirm"]["error"]
        assert by_id["c_dangerous"]["ok"] is False
        assert "SafetyGate" in by_id["c_dangerous"]["error"]
        assert by_id["c_email"]["ok"] is False
        assert "SafetyGate" in by_id["c_email"]["error"]

    asyncio.run(run())


def test_guide_mode_allows_readonly_tools_and_echo_gate_audio_tracking():
    gate = EchoGate()
    ws = _MockWS(
        [
            {
                "serverContent": {
                    "modelTurn": {
                        "parts": [
                            {"inlineData": {"mimeType": "audio/pcm", "data": base64.b64encode(_pcm_tone()).decode()}}
                        ]
                    }
                }
            },
            {"serverContent": {"interrupted": True}},
        ]
    )
    called: List[str] = []

    async def run():
        s = LiveSession(
            api_key="mock_key",
            echo_gate=gate,
            execution_mode=ExecutionMode.GUIDE,
            tool_executor=lambda n, a: called.append(n) or {"ok": True},
        )
        assert s._evaluate_tool_gate("find", {"target": "Search"}) is None
        assert s._evaluate_tool_gate("draw", {"lines": ['draw @Search "Click"']}) is None
        assert s._evaluate_tool_gate("act", {"lines": ["click #1"]}) is not None
        await s._downstream_receiver(ws)

    asyncio.run(run())
    assert gate.has_active_playback() is False  # interrupted() flushed playback window
