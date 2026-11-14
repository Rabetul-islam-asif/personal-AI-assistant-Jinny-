"""Tests for Gemini Multimodal Live API WebSocket client."""
import asyncio
import base64
import json
from unittest.mock import AsyncMock

from jini.audio.live_session import LiveSession


def test_live_session_availability():
    session = LiveSession(api_key="mock_key")
    assert session.is_available()

    no_key = LiveSession(api_key="")
    assert not no_key.is_available()


def test_live_session_setup_payload():
    async def run():
        session = LiveSession(api_key="mock_key", system_instruction="You are Jini")
        mock_ws = AsyncMock()

        await session._send_setup(mock_ws)
        mock_ws.send.assert_called_once()
        raw = mock_ws.send.call_args[0][0]
        data = json.loads(raw)

        assert "setup" in data
        assert data["setup"]["generation_config"]["response_modalities"] == ["AUDIO"]
        assert "You are Jini" in data["setup"]["system_instruction"]["parts"][0]["text"]

    asyncio.run(run())


def test_live_session_downstream_interrupted():
    async def run():
        interrupted_called = False

        def on_interrupt():
            nonlocal interrupted_called
            interrupted_called = True

        session = LiveSession(api_key="mock_key", on_interrupted=on_interrupt)
        mock_ws = AsyncMock()

        msg = json.dumps({"serverContent": {"interrupted": True}})

        async def msg_gen():
            yield msg

        mock_ws.__aiter__.side_effect = lambda: msg_gen()

        await session._downstream_receiver(mock_ws)
        assert interrupted_called is True

    asyncio.run(run())


def test_live_session_downstream_audio_and_text():
    async def run():
        received_audio = []
        received_text = []

        def on_audio(b):
            received_audio.append(b)

        def on_text(t):
            received_text.append(t)

        session = LiveSession(
            api_key="mock_key",
            on_audio_received=on_audio,
            on_text_received=on_text
        )
        mock_ws = AsyncMock()

        dummy_pcm = b"\x01\x02\x03\x04"
        b64_pcm = base64.b64encode(dummy_pcm).decode("utf-8")

        msg = json.dumps({
            "serverContent": {
                "modelTurn": {
                    "parts": [
                        {"text": "হুকুম করুন আকা!"},
                        {"inlineData": {"data": b64_pcm, "mime_type": "audio/pcm"}}
                    ]
                }
            }
        })

        async def msg_gen():
            yield msg

        mock_ws.__aiter__.side_effect = lambda: msg_gen()

        await session._downstream_receiver(mock_ws)
        assert received_text == ["হুকুম করুন আকা!"]
        assert received_audio == [dummy_pcm]

    asyncio.run(run())
