"""Phase D tests: PointerGrounder box_2d/[0..1000] formats, auto fallback chain, health_check & compact planner."""

from __future__ import annotations

import http.server
import io
import json
import socket
import threading
from types import SimpleNamespace

import pytest
from PIL import Image

import jini_assistant
from jini.computer_use.grounder import PointerGrounder, parse_grounded_point
from jini.desktop.elements import AxElementTable
from jini.desktop.frame_ring import Frame


def test_parse_grounded_point_supports_all_box_and_scale_formats() -> None:
    # Existing [0..1] and pixel formats preserved
    assert parse_grounded_point('```json\n{"x": 0.5, "y": 0.25}\n```', 1920, 1080) == (960, 270)
    assert parse_grounded_point({"point": [400, 300]}, 1920, 1080) == (400, 300)

    # Gemini box_2d [ymin, xmin, ymax, xmax] in [0..1000]
    pt_b2d = parse_grounded_point({"box_2d": [200, 400, 400, 600]}, 1001, 1001)
    assert pt_b2d == (500, 300)
    pt_list = parse_grounded_point('[{"box_2d": [0, 500, 1000, 1000]}]', 1001, 501)
    assert pt_list == (750, 250)

    # box_2d in [0..1]
    assert parse_grounded_point({"box_2d": [0.2, 0.4, 0.6, 0.8]}, 1001, 1001) == (600, 400)

    # bbox / box_xyxy [x1, y1, x2, y2] in [0..1000] and [0..1]
    assert parse_grounded_point({"bbox": [100, 200, 300, 600]}, 1920, 1080) == (384, 432)
    assert parse_grounded_point({"box_xyxy": [0.0, 0.5, 0.5, 1.0]}, 1001, 1001) == (250, 750)

    # Gemini point_2d [y, x] in [0..1000], point_1000 [x, y], explicit scale=1000 & coord_space
    assert parse_grounded_point({"point_2d": [250, 500]}, 1001, 1001) == (500, 250)
    assert parse_grounded_point({"point_1000": [500, 250]}, 1001, 1001) == (500, 250)
    assert parse_grounded_point({"scale": 1000, "x": 500, "y": 250}, 1001, 1001) == (500, 250)
    assert parse_grounded_point({"x": 500, "y": 250}, 1001, 1001, coord_space="norm1000") == (500, 250)

    # Malformed / inverted / negative / out-of-range / not-found rejected cleanly
    assert parse_grounded_point({"found": False}, 1920, 1080) is None
    assert parse_grounded_point({"box_2d": [600, 200, 400, 500]}, 1920, 1080) is None
    assert parse_grounded_point({"box_2d": [-10, 200, 400, 500]}, 1920, 1080) is None
    assert parse_grounded_point({"box_2d": [100, 200, 300]}, 1920, 1080) is None
    assert parse_grounded_point({"point_2d": [True, 200]}, 1920, 1080) is None
    assert parse_grounded_point({"x": float("nan"), "y": 0.5}, 1920, 1080) is None
    assert parse_grounded_point("not json at all", 1920, 1080) is None
    assert parse_grounded_point({"x": 5000, "y": 100}, 1920, 1080) is None


def test_pointer_grounder_auto_fallback_chain_and_explicit_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    img = Image.new("RGB", (1000, 500), (40, 40, 40))
    frame = Frame(seq=1, ts=1.0, width=1000, height=500, scale=1.0, jpeg_bytes=b"", digest="d", image=img)

    # 1. Full ordered chain: dexter -> gemini-flash-point -> openai-grounding
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    g = PointerGrounder(
        backend="auto",
        endpoint_url="http://127.0.0.1:9/locate",
        api_key="AIzaTest",
        client_fn=lambda: SimpleNamespace(
            models=SimpleNamespace(generate_content=lambda **_kw: SimpleNamespace(text="{}"))
        ),
    )
    assert g.resolved_backends() == ["dexter", "gemini-flash-point", "openai-grounding"]

    # 2. When GEMINI_API_KEY absent and Dexter errors -> falls back cleanly to OpenRouter openai-grounding
    seen_urls: list[str] = []
    g_fb = PointerGrounder(
        backend="auto",
        endpoint_url="http://127.0.0.1:9/locate",
        api_key="",
    )
    assert g_fb.resolved_backends() == ["dexter", "openai-grounding"]

    def _fake_post(payload, headers=None, *, endpoint_url=None):
        seen_urls.append(str(endpoint_url))
        if "127.0.0.1:9" in str(endpoint_url):
            raise ConnectionRefusedError("dexter down")
        return {"choices": [{"message": {"content": '{"box_2d": [200, 400, 400, 600]}'}}]}

    monkeypatch.setattr(g_fb, "_post_json_keepalive", _fake_post)
    pt = g_fb.locate("Save icon", frame)
    assert pt == (500, 150)
    assert g_fb.last_backend_used == "openai-grounding"
    assert len(seen_urls) == 2

    # 3. Explicit {"found": false} stops immediately without hitting fallback
    seen_urls.clear()

    def _fake_miss(payload, headers=None, *, endpoint_url=None):
        seen_urls.append(str(endpoint_url))
        return {"found": False}

    monkeypatch.setattr(g_fb, "_post_json_keepalive", _fake_miss)
    assert g_fb.locate("Missing button", frame) is None
    assert g_fb.last_backend_used == "dexter"
    assert len(seen_urls) == 1


def test_pointer_grounder_health_check_sends_no_image_payload() -> None:
    posts: list[int] = []

    class QuietHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            posts.append(1)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        g_ok = PointerGrounder(backend="dexter", endpoint_url=f"http://127.0.0.1:{port}/locate")
        res_ok = g_ok.health_check(timeout_s=0.8)
        assert res_ok["reachable"] is True
        assert res_ok["resolved_backend"] == "dexter"
        assert posts == []  # zero screen pixels or POSTs transmitted
    finally:
        srv.shutdown()
        srv.server_close()

    # Closed ephemeral port reports reachable=False cleanly
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    closed_port = sock.getsockname()[1]
    sock.close()
    g_down = PointerGrounder(backend="dexter", endpoint_url=f"http://127.0.0.1:{closed_port}/locate")
    res_down = g_down.health_check(timeout_s=0.4)
    assert res_down["reachable"] is False
    assert res_down["error"]

    # Cloud backend reports key readiness without network calls
    g_cloud = PointerGrounder(backend="gemini-flash-point", api_key="AIzaTest")
    res_cloud = g_cloud.health_check()
    assert res_cloud["reachable"] is True
    assert res_cloud["resolved_backend"] == "gemini-flash-point"


def test_default_desktop_planner_uses_compact_jpeg_and_shell_guidance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict = {}
    big_img = Image.new("RGB", (2560, 1440), (20, 80, 160))
    raw_buf = io.BytesIO()
    big_img.save(raw_buf, format="JPEG", quality=90)
    raw_bytes = raw_buf.getvalue()
    frame = Frame(
        seq=1,
        ts=1.0,
        width=2560,
        height=1440,
        scale=1.0,
        jpeg_bytes=raw_bytes,
        digest="big",
        image=big_img,
        active_window_title="Desktop",
    )

    def _fake_gen(model, contents):
        captured["model"] = model
        captured["img_bytes"] = contents[0].inline_data.data
        captured["prompt"] = contents[1]
        return SimpleNamespace(text='press win\nwait 400\ntype "Spotify"\npress enter\ndone "launched"')

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=_fake_gen))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaPlannerTest")
    monkeypatch.setattr(jini_assistant, "genai_client", lambda: fake_client)

    out = jini_assistant._default_desktop_planner(
        {
            "goal": "Open Spotify",
            "mode": "drive",
            "frame": frame,
            "ax_table": AxElementTable(),
            "app_notes": "",
        }
    )
    assert out["done"] is True
    assert "press win" in out["commands"]
    assert "press win" in captured["prompt"]
    assert "[0..1]" in captured["prompt"]
    # Encoded JPEG was resized to <=1280px edge
    decoded = Image.open(io.BytesIO(captured["img_bytes"]))
    assert max(decoded.size) <= 1280
    assert len(captured["img_bytes"]) < len(raw_bytes)
