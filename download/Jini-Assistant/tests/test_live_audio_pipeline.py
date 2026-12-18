"""Phase A tests: full-duplex 24 kHz LiveAudioOutput, 16 kHz LiveMicStreamer, reconnects & hot-reload."""

from __future__ import annotations

import asyncio
import io
import json
import struct
import threading
import time
from types import SimpleNamespace

import pytest

import jini_assistant
from jini.audio.echo_gate import EchoGate
from jini.audio.live_audio import (
    LIVE_INPUT_SAMPLE_RATE,
    LIVE_MIC_FRAME_SAMPLES,
    LIVE_OUTPUT_SAMPLE_RATE,
    LiveAudioOutput,
    LiveMicStreamer,
    scale_pcm16,
)
from jini.audio.live_session import LiveSession
from jini.computer_use.live_bridge import LiveDesktopBridge
from jini.safety.gate import ConfirmRegistry, SafetyGate
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.ui.bridge import JiniBridge
from jini.ui.shell_rpc import ShellRpcServer


def _make_pcm(samples: list[int]) -> bytes:
    return struct.pack(f"<{len(samples)}h", *samples)


def _unpack_pcm(data: bytes) -> list[int]:
    count = len(data) // 2
    return list(struct.unpack(f"<{count}h", data))


def test_scale_pcm16_scales_silences_and_clamps() -> None:
    raw = _make_pcm([1000, -2000, 20000, -20000])
    assert scale_pcm16(b"", 0.5) == b""
    assert scale_pcm16(raw, 1.0) == raw
    assert _unpack_pcm(scale_pcm16(raw, 0.0)) == [0, 0, 0, 0]
    assert _unpack_pcm(scale_pcm16(raw, 0.5)) == [500, -1000, 10000, -10000]
    assert _unpack_pcm(scale_pcm16(raw, 2.0)) == [2000, -4000, 32767, -32768]


def test_live_audio_output_scales_plays_and_flushes_barge_in() -> None:
    written: list[bytes] = []
    first_write = threading.Event()
    gate = threading.Event()
    closed = []

    class FakeOutStream:
        def write(self, data: bytes) -> None:
            written.append(data)
            first_write.set()
            gate.wait(timeout=1.0)

        def stop_stream(self) -> None:
            closed.append("stop")

        def close(self) -> None:
            closed.append("close")

    echo = EchoGate()
    out = LiveAudioOutput(
        sample_rate=LIVE_OUTPUT_SAMPLE_RATE,
        volume_getter=lambda: 0.5,
        echo_gate=echo,
        stream_factory=lambda rate, ch: FakeOutStream(),
    )
    assert out.start() is True
    chunk = _make_pcm([1200] * 1440)  # 3 slices at 20 ms (480 samples/slice @ 24 kHz)
    assert out.write_pcm(chunk) is True
    assert first_write.wait(timeout=1.0)
    out.write_pcm(_make_pcm([2400] * 480))
    flushed = out.flush_interrupt()
    assert flushed >= 480 * 2
    assert out.pending_bytes == 0
    gate.set()
    time.sleep(0.08)
    assert len(written) == 1
    assert _unpack_pcm(written[0])[:4] == [600, 600, 600, 600]
    out.stop()
    assert "stop" in closed and "close" in closed


def test_live_audio_output_evicts_stale_tail_and_handles_headless() -> None:
    written: list[bytes] = []

    class CollectStream:
        def write(self, data: bytes) -> None:
            written.append(data)

        def stop_stream(self) -> None:
            pass

        def close(self) -> None:
            pass

    gated = LiveAudioOutput(
        sample_rate=8000,
        max_buffer_seconds=0.25,
        volume_getter=lambda: 1.0,
        stream_factory=lambda r, c: CollectStream(),
    )
    # Feed while temporarily offline? Let's call stop -> start? No, measure tail eviction synchronously:
    # Fill > max_buffer_bytes before writer consumes by pausing writer start cleanly via custom subclass?
    # Better: check pending_bytes never exceeds max_buffer_bytes during rapid burst writes
    burst = _make_pcm([100] * 2000)
    for _ in range(5):
        gated.write_pcm(burst)
        assert gated.pending_bytes <= gated.max_buffer_bytes
    gated.stop()

    def _broken_factory(rate: int, ch: int):
        raise OSError("no audio hardware")

    headless = LiveAudioOutput(stream_factory=_broken_factory)
    assert headless.write_pcm(_make_pcm([400] * 480)) is True
    time.sleep(0.08)
    headless.stop()


def test_live_mic_streamer_captures_respects_mute_and_releases() -> None:
    captured: list[bytes] = []
    got_chunk = threading.Event()
    closed = []
    frame = _make_pcm([500] * LIVE_MIC_FRAME_SAMPLES)

    class FakeInStream:
        def read(self, nframes: int, exception_on_overflow: bool = False) -> bytes:
            time.sleep(0.005)
            return frame[: nframes * 2]

        def stop_stream(self) -> None:
            closed.append("stop")

        def close(self) -> None:
            closed.append("close")

    echo = EchoGate()
    sess = LiveSession(api_key="test-key", echo_gate=echo)
    sess.is_connected = True
    loop = asyncio.new_event_loop()
    sess._loop = loop
    loop_q = None

    async def _init_q():
        return asyncio.Queue(maxsize=32)

    loop_q = loop.run_until_complete(_init_q())
    sess._out_queue = loop_q

    orig_send_audio = sess.send_audio

    def _capture_send(pcm: bytes) -> bool:
        captured.append(pcm)
        got_chunk.set()
        return orig_send_audio(pcm)

    mic_lock = threading.Lock()
    streamer = LiveMicStreamer(
        _capture_send,
        sample_rate=LIVE_INPUT_SAMPLE_RATE,
        mic_lock=mic_lock,
        device_index_resolver=lambda: 2,
        stream_factory=lambda rate, ch, dev, frames: FakeInStream(),
    )
    assert streamer.set_active(True) is True
    assert got_chunk.wait(timeout=1.0)
    assert len(captured[0]) == LIVE_MIC_FRAME_SAMPLES * 2

    # Mute silences upstream forwarding without crashing stream
    streamer.set_muted(True)
    count_before = len(captured)
    time.sleep(0.03)
    assert len(captured) == count_before

    # Stop guarantees hardware handle release under lock
    streamer.stop()
    loop.close()
    assert streamer.is_active is False
    assert "stop" in closed and "close" in closed


def test_live_session_parses_transcriptions_and_updates_execution_mode() -> None:
    user_transcripts: list[str] = []
    model_texts: list[str] = []
    sess = LiveSession(
        api_key="test-key",
        on_text_received=model_texts.append,
        on_input_transcript=user_transcripts.append,
        execution_mode=ExecutionMode.GUIDE,
        safety_gate=SafetyGate(),
    )
    blocked = sess._evaluate_tool_gate("click", {"point": [0.5, 0.5]})
    assert blocked is not None and "Guide mode" in blocked
    sess.set_execution_mode(ExecutionMode.DRIVE)
    assert sess._evaluate_tool_gate("click", {"point": [0.5, 0.5]}) is None

    sess.set_video_fps(2.5)
    assert sess.max_video_fps == 2.5

    messages = [
        json.dumps({"serverContent": {"inputTranscription": {"text": "open calculator"}}}),
        json.dumps({"serverContent": {"outputTranscription": {"text": "Opening Calculator"}}}),
        json.dumps({"serverContent": {"input_transcription": {"text": "thanks"}}}),
        json.dumps({"serverContent": {"output_transcription": {"text": "You are welcome"}}}),
    ]

    class FakeWs:
        def __aiter__(self):
            self._it = iter(messages)
            return self

        async def __anext__(self):
            try:
                return next(self._it)
            except StopIteration:
                raise StopAsyncIteration

        async def send(self, _raw: str) -> None:
            pass

    asyncio.run(sess._downstream_receiver(FakeWs()))
    assert user_transcripts == ["open calculator", "thanks"]
    assert model_texts == ["Opening Calculator", "You are welcome"]


def test_live_session_reconnect_backoff_and_clean_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = {"count": 0}
    connected_evt = threading.Event()
    disconnect_reasons: list[str] = []

    class FakeCtx:
        def __init__(self, ws_obj):
            self.ws = ws_obj

        async def __aenter__(self):
            return self.ws

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class QuietWs:
        async def send(self, _msg: str) -> None:
            pass

        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(0.5)
            raise StopAsyncIteration

    def _flaky_connect(_uri, **_kw):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise OSError("transient handshake reset")
        connected_evt.set()
        return FakeCtx(QuietWs())

    monkeypatch.setattr("jini.audio.live_session.websockets", SimpleNamespace(connect=_flaky_connect))
    sess = LiveSession(
        api_key="test-key",
        on_disconnect=disconnect_reasons.append,
        reconnect_backoff_s=(0.01, 0.01),
    )
    assert sess.start() is True
    assert connected_evt.wait(timeout=1.5)
    assert sess.is_connected is True
    sess.stop()
    if sess._thread is not None:
        sess._thread.join(timeout=1.5)
    assert attempts["count"] == 3
    assert disconnect_reasons == []

    # Exhausting bounded retries invokes on_disconnect exactly once
    disconnect_reasons.clear()
    always_fail = LiveSession(
        api_key="test-key",
        on_disconnect=disconnect_reasons.append,
        reconnect_backoff_s=(0.01, 0.01),
    )
    monkeypatch.setattr(
        "jini.audio.live_session.websockets",
        SimpleNamespace(connect=lambda *_a, **_kw: (_ for _ in ()).throw(OSError("offline"))),
    )
    assert always_fail.start() is True
    if always_fail._thread is not None:
        always_fail._thread.join(timeout=1.5)
    assert len(disconnect_reasons) == 1
    assert always_fail.is_connected is False


def test_live_bridge_video_active_gate_and_audio_stop() -> None:
    calls: list[int] = []
    audio_stopped = []
    active_flag = [False]

    class DummyDriver:
        def release_all(self) -> None:
            pass

    class DummyAudio:
        def stop(self) -> None:
            audio_stopped.append(True)

    class DummyLiveSession:
        is_connected = True

        def capture_and_stream_tick(self, _drv, exclude_hwnds=()) -> bool:
            calls.append(1)
            return True

    bridge = LiveDesktopBridge(driver=DummyDriver(), audio_output=DummyAudio())
    sess = DummyLiveSession()
    bridge.start_video_streamer(sess, poll_interval_s=0.015, active_fn=lambda: active_flag[0])
    time.sleep(0.06)
    assert len(calls) == 0  # Standby privacy: 0 frames captured while inactive

    active_flag[0] = True
    time.sleep(0.06)
    assert len(calls) >= 1
    bridge.stop()
    if bridge._stream_thread is not None:
        bridge._stream_thread.join(timeout=1.0)
    assert audio_stopped == [True]


def test_create_live_desktop_session_wires_audio_output_and_barge_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jini_assistant.get_desktop_driver().__class__, "start", lambda self: True, raising=False)
    interrupted_calls: list[bool] = []
    written: list[bytes] = []

    class FakeAudioOut(LiveAudioOutput):
        def _writer_loop(self) -> None:
            while not self._stop_event.is_set():
                try:
                    item = self._queue.get(timeout=0.02)
                except Exception:
                    continue
                if item is None:
                    break
                if item[0] == self.generation:
                    written.append(item[1])

    custom_out = FakeAudioOut(volume_getter=lambda: 1.0)
    sess, bridge = jini_assistant.create_live_desktop_session(
        api_key="test-key",
        audio_output=custom_out,
        on_interrupted=lambda: interrupted_calls.append(True),
    )
    assert bridge.audio_output is custom_out
    assert sess.max_video_fps == float(jini_assistant.CONFIG.get("live_video_fps", 1.0))

    pcm = _make_pcm([300] * 160)
    assert sess.on_audio_received is not None
    sess.on_audio_received(pcm)
    assert sess.on_interrupted is not None
    sess.on_interrupted()
    assert interrupted_calls == [True]
    assert custom_out.pending_bytes == 0
    bridge.stop()

    # Default construction without explicit audio_output automatically creates LiveAudioOutput
    default_sess, default_bridge = jini_assistant.create_live_desktop_session(api_key="test-key")
    assert isinstance(default_bridge.audio_output, LiveAudioOutput)
    assert default_sess.on_audio_received == default_bridge.audio_output.write_pcm
    default_bridge.stop()


def test_hot_reload_hooks_and_kill_switch_release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jini.ui.bridge.save_config_file", lambda _upd: True)
    monkeypatch.setattr("jini.ui.bridge.save_env_secrets", lambda _env: True)
    monkeypatch.setattr("jini.ui.shell_rpc.save_config_file", lambda _upd: True)
    monkeypatch.setattr("jini.ui.shell_rpc.save_env_secrets", lambda _env: True)
    monkeypatch.setattr(jini_assistant, "save_config_file", lambda _upd: True)

    mock_sess = LiveSession(api_key="test-key", execution_mode=ExecutionMode.BACKGROUND)
    flushed = []
    mic_active = [True]
    mock_bridge = SimpleNamespace(audio_output=SimpleNamespace(flush_interrupt=lambda: flushed.append(True)))
    mock_mic = SimpleNamespace(set_active=lambda flag, wait=True: mic_active.__setitem__(0, bool(flag)))

    mm = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    ks = jini_assistant.get_kill_switch()
    ks.reset()

    try:
        with jini_assistant._live_runtime_lock:
            jini_assistant._active_live_session = mock_sess
            jini_assistant._active_live_bridge = mock_bridge
            jini_assistant._active_mic_streamer = mock_mic

        bridge = JiniBridge(mode_manager=mm, killswitch=KillSwitch(), confirm_registry=ConfirmRegistry())
        res_mode = bridge.set_execution_mode("drive", drive_consent=True)
        assert res_mode["ok"] is True
        assert mock_sess.execution_mode == ExecutionMode.DRIVE

        jini_assistant._voice_reload_event.clear()
        save_res = bridge.save_settings({"voice_pipeline": "live"})
        assert save_res["success"] is True
        assert jini_assistant._voice_reload_event.is_set() is True

        rpc = ShellRpcServer(mode_manager=ModeManager(ExecutionMode.BACKGROUND), killswitch=KillSwitch(), confirm_registry=ConfirmRegistry())
        rpc._out_stream = io.StringIO()
        rpc.set_execution_mode("background")
        assert mock_sess.execution_mode == ExecutionMode.BACKGROUND

        jini_assistant._voice_reload_event.clear()
        rpc_res = rpc.save_settings({"live_video_fps": 2.0})
        assert rpc_res["success"] is True
        assert jini_assistant._voice_reload_event.is_set() is True

        # KillSwitch double-Esc/trigger immediately flushes live audio and stops mic capture
        ks.trigger("double-Esc test")
        jini_assistant._release_live_audio_on_kill()
        assert flushed == [True]
        assert mic_active[0] is False
    finally:
        ks.reset()
        jini_assistant._voice_reload_event.clear()
        with jini_assistant._live_runtime_lock:
            jini_assistant._active_live_session = None
            jini_assistant._active_live_bridge = None
            jini_assistant._active_mic_streamer = None


def test_confirm_drive_escalation_syncs_live_session_and_echo_gate_gates_mic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mm = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    monkeypatch.setattr(jini_assistant, "get_mode_manager", lambda: mm)
    monkeypatch.setattr(jini_assistant, "save_config_file", lambda _upd: True)
    monkeypatch.setattr(jini_assistant, "_confirm_via_hud", lambda *a, **kw: True)

    sess = LiveSession(api_key="test-key", execution_mode=ExecutionMode.BACKGROUND, echo_gate=EchoGate())
    try:
        with jini_assistant._live_runtime_lock:
            jini_assistant._active_live_session = sess
        assert jini_assistant._confirm_drive_escalation("মাউস ক্লিক", "Need click") is True
        assert mm.mode == ExecutionMode.DRIVE
        assert mm.drive_consent is True
        assert sess.execution_mode == ExecutionMode.DRIVE
    finally:
        with jini_assistant._live_runtime_lock:
            jini_assistant._active_live_session = None

    # EchoGate suppresses live mic frames right after speaker PCM unless interrupted
    sess.is_connected = True
    loop = asyncio.new_event_loop()
    sess._loop = loop
    sess._out_queue = loop.run_until_complete(asyncio.coroutine(lambda: asyncio.Queue(maxsize=16))()) if hasattr(asyncio, "coroutine") else None
    if sess._out_queue is None:
        async def _mkq():
            return asyncio.Queue(maxsize=16)
        sess._out_queue = loop.run_until_complete(_mkq())
    try:
        spk_pcm = _make_pcm([8000] * 480)
        mic_pcm = _make_pcm([500] * LIVE_MIC_FRAME_SAMPLES)
        sess.echo_gate.speaker(spk_pcm, sample_rate=LIVE_OUTPUT_SAMPLE_RATE)
        assert sess.send_audio(mic_pcm) is False
        sess.echo_gate.interrupted()
        assert sess.send_audio(mic_pcm) is True
    finally:
        loop.close()
