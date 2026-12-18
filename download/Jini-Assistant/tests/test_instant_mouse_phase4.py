"""Phase 4 tests: PointerGrounder (q=50, Dexter/OpenAI/Gemini), LiveDesktopBridge direct mouse tools, & cancellation."""

from __future__ import annotations

import asyncio
import http.server
import json
import os
import sys
import threading
from types import SimpleNamespace

import pytest
from PIL import Image

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


class _MockWS:
    def __init__(self, incoming):
        self.sent = []
        self._incoming = [json.dumps(m) for m in incoming]

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        if not self._incoming:
            raise StopAsyncIteration
        return self._incoming.pop(0)


def test_pointer_grounder_encoding_parsing_and_http_dexter():
    from jini.computer_use.grounder import PointerGrounder, encode_grounding_jpeg, parse_grounded_point
    from jini.desktop.frame_ring import Frame

    img = Image.new("RGB", (2560, 1440), (32, 64, 96))
    frame = Frame(seq=1, ts=1.0, width=2560, height=1440, scale=1.0, jpeg_bytes=b"", digest="d1", image=img)
    jpg, w, h = encode_grounding_jpeg(frame, max_edge=1280, quality=50)
    assert jpg.startswith(b"\xff\xd8")
    assert (w, h) == (2560, 1440)

    # Parses normalized [0..1], wrapped markdown JSON, pixel tuples, and rejects invalid/not-found
    assert parse_grounded_point('```json\n{"x": 0.5, "y": 0.25}\n```', 1920, 1080) == (960, 270)
    assert parse_grounded_point({"point": [400, 300]}, 1920, 1080) == (400, 300)
    assert parse_grounded_point({"found": False}, 1920, 1080) is None
    assert parse_grounded_point({"x": 5000, "y": 100}, 1920, 1080) is None

    # Local keep-alive HTTP Dexter grounder server round-trip
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            seen.append(body["target"])
            resp = json.dumps({"x": 0.5, "y": 0.5}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, *_args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        g = PointerGrounder(backend="dexter", endpoint_url=f"http://127.0.0.1:{port}/locate")
        pt = g.locate("Play icon", frame)
        assert pt is not None
        assert abs(pt[0] - 1280) <= 2 and abs(pt[1] - 720) <= 2
        assert seen == ["Play icon"]
        assert g.last_latency_ms >= 0.0
        import socket
        assert g._conn is not None and g._conn.sock is not None
        sock_fd = g._conn.sock.fileno()
        assert bool(g._conn.sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))
        pt2 = g.locate("Play icon", frame)
        assert pt2 == pt and g._conn.sock is not None and g._conn.sock.fileno() == sock_fd
        g.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_pointer_grounder_gemini_flash_point_backend():
    from jini.computer_use.grounder import PointerGrounder
    from jini.desktop.frame_ring import Frame

    img = Image.new("RGB", (800, 600), (12, 12, 12))
    frame = Frame(seq=1, ts=1.0, width=800, height=600, scale=1.0, jpeg_bytes=b"\xff\xd8\xff\xd9", digest="d2", image=img)

    dummy_client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: SimpleNamespace(text='{"x": 0.25, "y": 0.5}')
        )
    )
    g = PointerGrounder(backend="gemini-flash-point", api_key="test-key", client_fn=lambda: dummy_client)
    pt = g.locate("Download arrow", frame)
    assert pt is not None
    assert abs(pt[0] - 200) <= 2 and abs(pt[1] - 300) <= 2


def test_live_session_and_live_desktop_bridge_direct_mouse_and_cancellation():
    from jini.audio.live_session import LiveSession
    from jini.computer_use.live_bridge import LiveDesktopBridge
    from jini.computer_use.resolver import HybridResolver
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement
    from jini.safety.gate import SafetyGate
    from jini.safety.killswitch import KillSwitch
    from jini.safety.modes import ExecutionMode, ModeManager

    els = [
        AxElement(index=1, role="button", name="Go", automation_id="go_btn", rect=(400, 200, 80, 32), hwnd=1001),
        AxElement(index=2, role="button", name="Delete Account", automation_id="del_btn", rect=(520, 200, 100, 32), hwnd=1001),
    ]
    drv = FakeDesktopDriver(elements=els)
    mm = ModeManager(ExecutionMode.DRIVE, drive_consent=True)
    ks = KillSwitch()
    resolver = HybridResolver(
        driver=drv,
        grounder_fn=lambda tgt, _f: (500, 400) if "canvas" in tgt.lower() else None,
        grounder_name="dexter",
    )
    bridge = LiveDesktopBridge(
        driver=drv,
        resolver=resolver,
        mode_manager=mm,
        safety_gate=SafetyGate(),
        kill_switch=ks,
        confirm_fn=lambda _cmd, _r, _t: False,
    )

    incoming = [
        {
            "toolCall": {
                "functionCalls": [
                    {"id": "c1", "name": "click", "args": {"target": "Go", "finish_on_success": True}},
                    {"id": "c2", "name": "click", "args": {"target": "canvas play button"}},
                    {"id": "c3", "name": "move", "args": {"rel": [40, -20]}},
                    {"id": "c4", "name": "scroll", "args": {"dy": -4}},
                    {"id": "c5", "name": "find", "args": {"target": "Go"}},
                    {"id": "c6", "name": "drag", "args": {"from_point": [0.1, 0.2], "to_point": [0.5, 0.6]}},
                    {"id": "c7", "name": "click", "args": {"target": "Delete Account"}},
                ]
            }
        },
        {"toolCallCancellation": {"ids": ["c_abort"]}},
    ]
    ws = _MockWS(incoming)
    session = LiveSession(
        api_key="mock-live-key",
        safety_gate=bridge.safety_gate,
        execution_mode=ExecutionMode.DRIVE,
        tool_executor=bridge.execute_tool,
        on_tool_cancelled=bridge.handle_cancellation,
    )

    async def run():
        await session._send_setup(ws)
        decls = {d["name"] for d in ws.sent[0]["setup"]["tools"][0]["function_declarations"]}
        assert {"click", "move", "drag", "scroll", "act", "find", "check", "draw", "task"} <= decls
        await session._downstream_receiver(ws)

    asyncio.run(run())
    # tool_response message was emitted cleanly
    resps = ws.sent[1]["tool_response"]["function_responses"]
    by_id = {r["id"]: r["response"]["result"] for r in resps}

    assert by_id["c1"]["ok"] is True and by_id["c1"]["resolved_via"] == "ax"
    assert by_id["c2"]["ok"] is True and by_id["c2"]["resolved_via"] == "grounder:dexter"
    assert by_id["c3"]["ok"] is True
    assert by_id["c4"]["ok"] is True
    assert by_id["c5"]["ok"] is True and by_id["c5"]["found"] is True
    assert len(drv.overlays) == 1 and drv.overlays[0].kind == "circle"
    assert by_id["c6"]["ok"] is True
    # Risky target 'Delete Account' fails closed via LiveSession SafetyGate AND direct bridge confirm_fn!
    assert by_id["c7"]["ok"] is False
    assert "SafetyGate" in by_id["c7"]["error"] and "delete" in by_id["c7"]["error"].lower()
    direct_del = bridge.execute_tool("click", {"target": "Delete Account"})
    assert direct_del["ok"] is False and direct_del.get("requires_confirm") is True
    # toolCallCancellation released inputs immediately
    assert drv.released_count >= 1


def test_jini_assistant_creates_live_desktop_session_and_hybrid_grounder(monkeypatch):
    import jini_assistant
    from jini.core.config import CONFIG
    from jini.desktop.driver_base import FakeDesktopDriver

    fake_drv = FakeDesktopDriver()
    monkeypatch.setattr(jini_assistant, "_desktop_driver", fake_drv)
    monkeypatch.setitem(CONFIG, "pointer_grounder_backend", "gemini-flash-point")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    session, bridge = jini_assistant.create_live_desktop_session(api_key="test-key")
    assert session.is_available() is True
    assert session.tool_executor == bridge.execute_tool
    assert session.on_tool_cancelled == bridge.handle_cancellation
    assert bridge.resolver.grounder_fn is not None

    resolver = jini_assistant._make_hybrid_resolver(fake_drv)
    assert resolver.grounder_fn is not None
    bridge.stop()
