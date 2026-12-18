"""
Project Jini - Gemini Multimodal Live API (`v1beta` Bidirectional WebSocket) Client.
Streams 16kHz PCM audio + diff-gated 1 fps HUD-excluded JPEG frames upstream with
`x-goog-api-key` header auth, EchoGate integration, SafetyGate tool routing, and
`toolCallCancellation` support.
"""
from __future__ import annotations

import asyncio
import base64
import inspect
import json
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

from jini.core.config import CONFIG
from jini.core.logging_setup import log
from jini.core.redact import redact
from jini.providers.base import callable_to_tool_spec

try:
    import websockets
except Exception:
    websockets = None

GEMINI_LIVE_HOST = "generativelanguage.googleapis.com"
GEMINI_LIVE_URI = (
    f"wss://{GEMINI_LIVE_HOST}/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)

_BUILTIN_LIVE_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "click",
        "description": "Click or double/right-click a UI target or normalized [0,1] point (defaults to current pointer).",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string"},
                "point": {"type": "array", "items": {"type": "number"}},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "count": {"type": "integer"},
                "finish_on_success": {"type": "boolean"},
            },
        },
    },
    {
        "name": "move",
        "description": "Move the pointer smoothly to a UI target, normalized [0,1] point, or relative [dx,dy] px offset.",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string"},
                "point": {"type": "array", "items": {"type": "number"}},
                "rel": {"type": "array", "items": {"type": "integer"}},
                "finish_on_success": {"type": "boolean"},
            },
        },
    },
    {
        "name": "drag",
        "description": "Drag from a start UI target or [0,1] point to an end UI target or [0,1] point.",
        "parameters": {
            "type": "object",
            "properties": {
                "from_target": {"type": "string"},
                "to_target": {"type": "string"},
                "from_point": {"type": "array", "items": {"type": "number"}},
                "to_point": {"type": "array", "items": {"type": "number"}},
            },
        },
    },
    {
        "name": "scroll",
        "description": "Scroll wheel ticks (dy positive=up, negative=down) at current pointer or UI target.",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string"},
                "point": {"type": "array", "items": {"type": "number"}},
                "dy": {"type": "integer"},
                "dx": {"type": "integer"},
            },
            "required": ["dy"],
        },
    },
    {
        "name": "act",
        "description": "Execute desktop UI commands in the active SafetyGate execution mode.",
        "parameters": {
            "type": "object",
            "properties": {
                "lines": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["lines"],
        },
    },
    {
        "name": "find",
        "description": "Locate a visible UI element on screen by description.",
        "parameters": {
            "type": "object",
            "properties": {"target": {"type": "string"}},
            "required": ["target"],
        },
    },
    {
        "name": "check",
        "description": "Verify a screen condition locally via OS predicates or verifier.",
        "parameters": {
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
    },
    {
        "name": "draw",
        "description": "Render or clear click-through Guide overlay annotations without clicking.",
        "parameters": {
            "type": "object",
            "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
            "required": ["lines"],
        },
    },
    {
        "name": "task",
        "description": "Delegate or inspect background computer-use tasks (op: delegate|status|stop).",
        "parameters": {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["delegate", "status", "stop"]},
                "text": {"type": "string"},
            },
            "required": ["op"],
        },
    },
]


class LiveSession:
    """
    Full-duplex `v1beta` WebSocket client for Gemini Multimodal Live API.
    - Auth via `x-goog-api-key` header (never leaks `?key=` in URLs)
    - Event-driven asyncio.Queue upstream sender (no polling sleeps)
    - 1 fps diff-gated JPEG video (`realtime_input.video`)
    - Gated `toolCall` + `toolCallCancellation` + `EchoGate` playback tracking
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        system_instruction: str = "",
        tools: Optional[List[Callable]] = None,
        on_audio_received: Optional[Callable[[bytes], None]] = None,
        on_text_received: Optional[Callable[[str], None]] = None,
        on_input_transcript: Optional[Callable[[str], None]] = None,
        on_interrupted: Optional[Callable[[], None]] = None,
        on_turn_completed: Optional[Callable[[], None]] = None,
        on_tool_cancelled: Optional[Callable[[List[str]], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
        *,
        model: Optional[str] = None,
        echo_gate: Optional[Any] = None,
        safety_gate: Optional[Any] = None,
        repeat_guard: Optional[Any] = None,
        execution_mode: Optional[Any] = None,
        tool_executor: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
        max_video_fps: Optional[float] = None,
        enable_builtin_desktop_tools: bool = True,
        private_mode: Optional[bool] = None,
        reconnect_backoff_s: Optional[Sequence[float]] = None,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "").strip()
        self.system_instruction = system_instruction
        self.tools = list(tools or [])
        self.on_audio_received = on_audio_received
        self.on_text_received = on_text_received
        self.on_input_transcript = on_input_transcript
        self.on_interrupted = on_interrupted
        self.on_turn_completed = on_turn_completed
        self.on_tool_cancelled = on_tool_cancelled
        self.on_disconnect = on_disconnect
        self.reconnect_backoff_s: tuple[float, ...] = (
            tuple(max(0.0, float(x)) for x in reconnect_backoff_s)
            if reconnect_backoff_s is not None
            else (1.0, 2.0, 5.0)
        )
        self.model = str(
            model or CONFIG.get("live_model") or "gemini-2.5-flash-native-audio-preview-09-2025"
        ).strip()
        self.echo_gate = echo_gate
        self.safety_gate = safety_gate
        self.repeat_guard = repeat_guard
        self.execution_mode = execution_mode
        self.tool_executor = tool_executor
        self.max_video_fps = float(
            max_video_fps if max_video_fps is not None else CONFIG.get("live_video_fps", 1.0)
        )
        self.enable_builtin_desktop_tools = bool(enable_builtin_desktop_tools)
        self.private_mode = bool(private_mode if private_mode is not None else CONFIG.get("private_mode", False))

        self.is_connected = False
        self._stop_event = threading.Event()
        self._ws = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._out_queue: Optional[asyncio.Queue] = None
        self._thread: Optional[threading.Thread] = None
        self._cancelled_tool_ids: Set[str] = set()
        self._last_video_ts: float = 0.0
        self._last_video_digest: str = ""
        self.frames_sent: int = 0
        self.frames_skipped: int = 0
        self._tool_map: Dict[str, Callable[..., Any]] = {
            fn.__name__: fn for fn in self.tools if callable(fn)
        }

    def is_available(self) -> bool:
        return websockets is not None and bool(self.api_key)

    def set_execution_mode(self, mode: Optional[Any]) -> None:
        """Dynamically update execution mode evaluated on incoming Live tool calls."""
        self.execution_mode = mode

    def set_video_fps(self, fps: float) -> None:
        """Dynamically update live video frame pacing cap."""
        self.max_video_fps = max(0.1, float(fps))

    def connect_headers(self) -> Dict[str, str]:
        return {"x-goog-api-key": self.api_key} if self.api_key else {}

    def _connect_kwargs(self) -> Dict[str, Any]:
        kw: Dict[str, Any] = {"ping_interval": 20, "ping_timeout": 15}
        headers = self.connect_headers()
        if headers and websockets is not None:
            sig = inspect.signature(websockets.connect).parameters
            if "additional_headers" in sig:
                kw["additional_headers"] = headers
            elif "extra_headers" in sig:
                kw["extra_headers"] = headers
        return kw

    def start(self) -> bool:
        if not self.is_available():
            log("live session unavailable: websockets library or GEMINI_API_KEY missing")
            return False
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="GeminiLiveSession")
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._loop and self._loop.is_running():
            if self._out_queue is not None:
                self._loop.call_soon_threadsafe(self._enqueue_nowait, None)
        self.is_connected = False

    def _enqueue_nowait(self, item: Optional[Dict[str, Any]]) -> None:
        if self._out_queue is None:
            return
        if self._out_queue.full():
            try:
                self._out_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self._out_queue.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def _submit_payload(self, payload: Dict[str, Any]) -> bool:
        if not self.is_connected or self._stop_event.is_set() or self._loop is None:
            return False
        self._loop.call_soon_threadsafe(self._enqueue_nowait, payload)
        return True

    def send_audio(self, pcm_chunk: bytes) -> bool:
        """Queue 16kHz PCM chunk upstream unless suppressed as speaker echo."""
        if not pcm_chunk:
            return False
        if self.echo_gate is not None and not self.echo_gate.microphone(pcm_chunk):
            return False
        b64_audio = base64.b64encode(pcm_chunk).decode("ascii")
        return self._submit_payload(
            {
                "realtime_input": {
                    "media_chunks": [{"mime_type": "audio/pcm;rate=16000", "data": b64_audio}]
                }
            }
        )

    def set_private_mode(self, enabled: bool) -> None:
        self.private_mode = bool(enabled)

    def send_video_frame(
        self,
        jpeg_bytes: bytes,
        *,
        frame_digest: str = "",
        changed: bool = True,
        now: Optional[float] = None,
    ) -> bool:
        """Stream JPEG frame at <= max_video_fps, skipping unchanged frames or private mode."""
        if self.private_mode:
            self.frames_skipped += 1
            return False
        if not jpeg_bytes:
            return False
        ts = time.monotonic() if now is None else float(now)
        min_interval = 1.0 / max(0.1, self.max_video_fps)
        if self.frames_sent > 0 and (ts - self._last_video_ts) < min_interval:
            self.frames_skipped += 1
            return False
        if self.frames_sent > 0 and not changed:
            self.frames_skipped += 1
            return False
        if self.frames_sent > 0 and frame_digest and frame_digest == self._last_video_digest:
            self.frames_skipped += 1
            return False

        self._last_video_ts = ts
        if frame_digest:
            self._last_video_digest = frame_digest
        b64_img = base64.b64encode(jpeg_bytes).decode("ascii")
        sent = self._submit_payload(
            {"realtime_input": {"video": {"mime_type": "image/jpeg", "data": b64_img}}}
        )
        if sent:
            self.frames_sent += 1
        return sent

    def capture_and_stream_tick(
        self,
        driver: Any,
        *,
        exclude_hwnds: Sequence[int] = (),
        private_mode: Optional[bool] = None,
    ) -> bool:
        """Capture one HUD-excluded snapshot and stream only if diff_box changed, non-private, & fps budget allows."""
        is_private = self.private_mode if private_mode is None else bool(private_mode)
        if is_private:
            self.frames_skipped += 1
            return False
        frame = driver.capture_snapshot(exclude_hwnds=exclude_hwnds)
        changed = (frame.dirty_box is not None) or (self.frames_sent == 0)
        return self.send_video_frame(frame.jpeg_bytes, frame_digest=frame.digest, changed=changed)

    def send_text(self, text: str) -> bool:
        clean = str(text or "").strip()
        if not clean:
            return False
        return self._submit_payload(
            {
                "client_content": {
                    "turns": [{"role": "user", "parts": [{"text": clean}]}],
                    "turn_complete": True,
                }
            }
        )

    def _run_loop(self) -> None:
        if not self.is_available():
            self.is_connected = False
            return
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        attempt = 0
        try:
            while not self._stop_event.is_set():
                started_at = time.monotonic()
                try:
                    self._loop.run_until_complete(self._connect_and_stream())
                except Exception as e:
                    log(f"live session loop ended: {redact(str(e))}")
                if self._stop_event.is_set():
                    break
                if (time.monotonic() - started_at) >= 15.0:
                    attempt = 0
                if attempt >= len(self.reconnect_backoff_s):
                    msg = "live session disconnected after bounded retries"
                    log(msg)
                    if self.on_disconnect:
                        try:
                            self.on_disconnect(msg)
                        except Exception:
                            pass
                    break
                delay = self.reconnect_backoff_s[attempt]
                attempt += 1
                log(f"reconnecting gemini live websocket in {delay:.2f}s (attempt {attempt}/{len(self.reconnect_backoff_s)})")
                if self._stop_event.wait(delay):
                    break
        finally:
            self.is_connected = False
            try:
                self._loop.close()
            except Exception:
                pass
            self._loop = None

    async def _connect_and_stream(self) -> None:
        if not self.api_key or websockets is None:
            return
        self._out_queue = asyncio.Queue(maxsize=128)
        try:
            async with websockets.connect(GEMINI_LIVE_URI, **self._connect_kwargs()) as ws:
                self._ws = ws
                self.is_connected = True
                log("connected to gemini live v1beta websocket")
                await self._send_setup(ws)
                send_task = asyncio.create_task(self._upstream_sender(ws))
                recv_task = asyncio.create_task(self._downstream_receiver(ws))
                _done, pending = await asyncio.wait(
                    [send_task, recv_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
        except Exception as e:
            log(f"live session websocket connection error: {redact(str(e))}")
        finally:
            self.is_connected = False
            self._ws = None
            self._out_queue = None

    def _tool_declarations(self) -> List[Dict[str, Any]]:
        decls: List[Dict[str, Any]] = []
        seen = set()
        if self.enable_builtin_desktop_tools:
            for item in _BUILTIN_LIVE_TOOLS:
                decls.append(item)
                seen.add(item["name"])
        for fn in self.tools:
            if callable(fn) and fn.__name__ not in seen:
                spec = callable_to_tool_spec(fn)
                decls.append({"name": spec.name, "description": spec.description, "parameters": spec.parameters})
                seen.add(spec.name)
        return decls

    async def _send_setup(self, ws) -> None:
        """Emit v1beta setup frame preserving backwards-compatible schema plus tools & transcriptions."""
        model_ref = self.model if self.model.startswith("models/") else f"models/{self.model}"
        setup_block: Dict[str, Any] = {
            "model": model_ref,
            "generation_config": {
                "response_modalities": ["AUDIO"],
                "speech_config": {
                    "voice_config": {"prebuilt_voice_config": {"voice_name": "Puck"}}
                },
            },
            "input_audio_transcription": {},
            "output_audio_transcription": {},
        }
        if self.system_instruction:
            setup_block["system_instruction"] = {"parts": [{"text": self.system_instruction}]}
        decls = self._tool_declarations()
        if decls:
            setup_block["tools"] = [{"function_declarations": decls}]
        await ws.send(json.dumps({"setup": setup_block}))

    async def _upstream_sender(self, ws) -> None:
        if self._out_queue is None:
            self._out_queue = asyncio.Queue(maxsize=128)
        while not self._stop_event.is_set():
            item = await self._out_queue.get()
            if item is None:
                break
            await ws.send(json.dumps(item))

    def _evaluate_tool_gate(self, name: str, args: Dict[str, Any]) -> Optional[str]:
        """Run SafetyGate / RepeatGuard over Live tool calls; return error string if blocked."""
        from jini.desktop.commands import parse_command
        from jini.safety.gate import GateVerdict, SafetyGate
        from jini.safety.modes import ExecutionMode

        gate = self.safety_gate or SafetyGate()
        mode = self.execution_mode if self.execution_mode is not None else ExecutionMode.BACKGROUND
        if name == "act":
            lines = args.get("lines")
            if not isinstance(lines, list) or not lines:
                return "act requires non-empty lines list"
            for line in lines:
                try:
                    cmd = parse_command(str(line))
                except Exception as exc:
                    return f"invalid act command: {redact(str(exc))}"
                if self.repeat_guard is not None and self.repeat_guard.blocks(cmd):
                    return "blocked by RepeatGuard"
                dec = gate.evaluate(cmd, mode=mode)
                if dec.verdict != GateVerdict.ALLOW:
                    return f"blocked by SafetyGate ({dec.verdict.value}): {dec.reason}"
            return None

        if name in ("click", "move", "drag", "scroll"):
            try:
                if name == "drag":
                    f_pt = args.get("from_point")
                    t_pt = args.get("to_point")
                    f_tgt = {"norm": tuple(f_pt)} if f_pt else {"query": str(args.get("from_target") or "")}
                    t_tgt = {"norm": tuple(t_pt)} if t_pt else {"query": str(args.get("to_target") or "")}
                    cmd = parse_command({"verb": "drag", "args": {"from_target": f_tgt, "to_target": t_tgt}})
                else:
                    pt = args.get("point")
                    rel = args.get("rel")
                    q = str(args.get("target") or "").strip()
                    tgt: Dict[str, Any]
                    if pt is not None:
                        tgt = {"norm": tuple(pt)}
                    elif rel is not None:
                        tgt = {"rel": tuple(rel)}
                    elif q:
                        tgt = {"query": q}
                    elif name == "move":
                        return "move requires target, point, or rel"
                    else:
                        tgt = {"at_pointer": True}
                    cmd_args: Dict[str, Any] = {"target": tgt}
                    if name == "click":
                        cmd_args["button"] = str(args.get("button") or "left").lower()
                        cmd_args["count"] = int(args.get("count") or 1)
                    elif name == "scroll":
                        cmd_args["dy"] = int(args.get("dy") if args.get("dy") is not None else -3)
                        cmd_args["dx"] = int(args.get("dx") or 0)
                    cmd = parse_command({"verb": name, "args": cmd_args})
            except Exception as exc:
                return f"invalid {name} command: {redact(str(exc))}"
            if self.repeat_guard is not None and self.repeat_guard.blocks(cmd):
                return "blocked by RepeatGuard"
            dec = gate.evaluate(cmd, mode=mode)
            if dec.verdict != GateVerdict.ALLOW:
                return f"blocked by SafetyGate ({dec.verdict.value}): {dec.reason}"
            return None

        if name in ("find", "check", "draw", "inspect", "task"):
            verb = "draw" if name == "draw" else "inspect"
            text_blob = " ".join(str(v) for v in args.values() if isinstance(v, (str, int, float)))
            dec = gate.evaluate({"verb": verb, "args": {"text": text_blob[:500]}}, mode=mode)
            if dec.verdict != GateVerdict.ALLOW:
                return f"blocked by SafetyGate ({dec.verdict.value}): {dec.reason}"
            return None

        target_val = str(args.get("target") or name)
        text_val = " ".join(str(v) for v in args.values() if isinstance(v, str))[:1000]
        check_cmd = {"verb": "open_target", "args": {"target": target_val, "text": text_val}}
        dec = gate.evaluate(check_cmd, tool_name=name, mode=mode)
        if dec.verdict != GateVerdict.ALLOW:
            return f"blocked by SafetyGate ({dec.verdict.value}): {dec.reason}"
        return None

    async def _dispatch_tool_calls(self, ws, calls: List[Dict[str, Any]]) -> None:
        responses: List[Dict[str, Any]] = []
        for fc in calls:
            call_id = str(fc.get("id") or "")
            name = str(fc.get("name") or "")
            args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
            if call_id and call_id in self._cancelled_tool_ids:
                self._cancelled_tool_ids.discard(call_id)
                continue

            gate_err = self._evaluate_tool_gate(name, args)
            if gate_err is not None:
                res_obj = {"ok": False, "error": gate_err}
            elif self.tool_executor is not None:
                try:
                    res_obj = self.tool_executor(name, args)
                except Exception as exc:
                    res_obj = {"ok": False, "error": redact(str(exc))}
            elif name in self._tool_map:
                try:
                    res_obj = self._tool_map[name](**args)
                except Exception as exc:
                    res_obj = {"ok": False, "error": redact(str(exc))}
            else:
                res_obj = {"ok": False, "error": f"Unknown tool: {name}"}

            if call_id and call_id in self._cancelled_tool_ids:
                self._cancelled_tool_ids.discard(call_id)
                continue
            responses.append({"id": call_id, "name": name, "response": {"result": res_obj}})

        if responses and ws is not None:
            await ws.send(json.dumps({"tool_response": {"function_responses": responses}}))

    async def _downstream_receiver(self, ws) -> None:
        async for raw_msg in ws:
            if self._stop_event.is_set():
                break
            try:
                data = json.loads(raw_msg)

                cancellation = data.get("toolCallCancellation")
                if isinstance(cancellation, dict):
                    cancelled_ids = [str(cid) for cid in (cancellation.get("ids") or []) if cid]
                    for cid in cancelled_ids:
                        self._cancelled_tool_ids.add(cid)
                    if cancelled_ids and self.on_tool_cancelled is not None:
                        try:
                            self.on_tool_cancelled(cancelled_ids)
                        except Exception:
                            pass

                tool_call = data.get("toolCall")
                if isinstance(tool_call, dict):
                    fcs = tool_call.get("functionCalls") or []
                    if fcs:
                        await self._dispatch_tool_calls(ws, fcs)

                server_content = data.get("serverContent")
                if not server_content:
                    continue

                if server_content.get("interrupted"):
                    if self.echo_gate is not None:
                        self.echo_gate.interrupted()
                    if self.on_interrupted:
                        self.on_interrupted()

                in_tr_text = self._extract_transcript_text(
                    server_content.get("inputTranscription")
                    or server_content.get("input_transcription")
                )
                if in_tr_text and self.on_input_transcript:
                    self.on_input_transcript(in_tr_text)

                out_tr_text = self._extract_transcript_text(
                    server_content.get("outputTranscription")
                    or server_content.get("output_transcription")
                )
                if out_tr_text and self.on_text_received:
                    self.on_text_received(out_tr_text)

                model_turn = server_content.get("modelTurn")
                if model_turn:
                    for part in model_turn.get("parts", []):
                        inline_data = part.get("inlineData")
                        if inline_data:
                            audio_bytes = base64.b64decode(inline_data.get("data", ""))
                            if audio_bytes:
                                if self.echo_gate is not None:
                                    self.echo_gate.speaker(audio_bytes, sample_rate=24000)
                                if self.on_audio_received:
                                    self.on_audio_received(audio_bytes)
                        text = part.get("text")
                        if text and self.on_text_received:
                            self.on_text_received(text)

                if server_content.get("turnComplete") and self.on_turn_completed:
                    self.on_turn_completed()

            except Exception as e:
                log(f"downstream message parse error: {redact(str(e))}")

    @staticmethod
    def _extract_transcript_text(payload: Any) -> str:
        if isinstance(payload, dict):
            return str(payload.get("text") or "").strip()
        if isinstance(payload, str):
            return payload.strip()
        return ""
