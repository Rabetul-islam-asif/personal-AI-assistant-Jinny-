import json
import math
import os
import struct
import sys
import wave
from types import SimpleNamespace
from unittest.mock import MagicMock

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_robot_bundle_and_overlay_integration():
    """Verify compiled Three.js bundle and lazy WebGL + SVG fallback hooks in overlay.html."""
    bundle_path = os.path.join(BASE_DIR, "assets", "robot", "robot3d.bundle.js")
    assert os.path.isfile(bundle_path), "robot3d.bundle.js must exist"
    with open(bundle_path, "r", encoding="utf-8") as f:
        bundle_js = f.read()
    assert len(bundle_js) > 50_000
    assert "JiniRobot3D" in bundle_js

    overlay_path = os.path.join(BASE_DIR, "overlay.html")
    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    for token in (
        'id="robot-canvas"',
        'id="robot-avatar"',
        'id="cfg-robot-3d"',
        "robot3dManager",
        "robot-3d-active",
        "assets/robot/robot3d.bundle.js",
        "playEnvelope",
        '"working"',
    ):
        assert token in html, f"Expected {token!r} in overlay.html"


def test_config_robot_dimensions_and_renderer():
    """Verify enlarged floating robot box dimensions and default 3D renderer flag."""
    from jini.core.config import CONFIG

    assert CONFIG["robot_window"]["w"] >= 180
    assert CONFIG["robot_window"]["h"] >= 220
    assert CONFIG.get("robot_renderer") == "3d"


def test_bridge_and_overlay_robot_3d_methods():
    """Verify JiniBridge & Overlay expose silhouette mask, cursor look-at, and RMS envelope APIs."""
    from jini.ui.bridge import JiniBridge, Overlay

    bridge = JiniBridge()
    assert hasattr(bridge, "set_robot_region")
    assert hasattr(bridge, "get_cursor_pos_normalized")
    assert bridge.get_cursor_pos_normalized() == {"nx": 0.0, "ny": 0.0, "inside": False}

    mock_win = MagicMock()
    overlay = Overlay(mock_win, bridge)
    overlay.play_envelope([0.1, 0.85, 0.4], fps=25)
    mock_win.evaluate_js.assert_called_once()
    js_call = mock_win.evaluate_js.call_args[0][0]
    assert "window.jini.playEnvelope(" in js_call
    assert json.dumps([0.1, 0.85, 0.4]) in js_call


def test_compute_audio_envelope_wav(tmp_path):
    """Verify WAV RMS envelope analyzer distinguishes silence from speech/tone."""
    from jini.audio.envelope import compute_audio_envelope

    wav_path = os.path.join(tmp_path, "sample.wav")
    rate = 16000
    n_half = int(rate * 0.2)
    samples = []
    # First 200ms: silence
    samples.extend([0] * n_half)
    # Next 200ms: 440Hz tone at 50% peak
    for i in range(n_half):
        val = int(16000 * math.sin(2.0 * math.pi * 440.0 * i / rate))
        samples.append(val)

    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    env = compute_audio_envelope(wav_path, fps=25)
    assert 8 <= len(env) <= 12
    assert max(env[:3]) < 0.05
    assert max(env[-4:]) > 0.7


def test_brain_emits_working_state_during_tool_call():
    """Verify Brain._run_tool emits 'working' around tool execution and restores 'thinking'."""
    from jini.brain.engine import Brain

    states = []

    def dummy_tool(x=1):
        states.append("inside_tool")
        return {"done": True, "val": x + 1}

    brain = Brain(
        tools={"dummy_tool": dummy_tool},
        tool_functions=[dummy_tool],
        on_state=lambda st, sub="": states.append(st),
    )
    call = SimpleNamespace(name="dummy_tool", args={"x": 4})
    res = brain._run_tool(call, speak=lambda *_: None, listen_once=lambda **_: "")

    assert res == {"done": True, "val": 5}
    assert states == ["working", "inside_tool", "thinking"]


def test_rgba_to_premultiplied_bgra_conversion():
    """Verify RGBA -> bottom-up premultiplied BGRA conversion and alpha clamping."""
    from jini.ui.robot_window import rgba_to_premultiplied_bgra

    # Bottom-up premultiplied input (R=200 clamped to A=100, G=50, B=80, A=100)
    raw = bytes([200, 50, 80, 100, 0, 0, 0, 0, 10, 20, 30, 255, 255, 128, 64, 255])
    out = rgba_to_premultiplied_bgra(raw, 2, 2, bottom_up=True, already_premultiplied=True)
    # Row 0 stays Row 0: [B, G, R_clamped, A]
    assert list(out[0:4]) == [80, 50, 100, 100]
    assert list(out[4:8]) == [0, 0, 0, 0]
    # Top-down un-premultiplied input flips rows and premultiplies by A=128 (~50%)
    raw_td = bytes([200, 100, 50, 128, 0, 0, 0, 0, 10, 20, 30, 255, 255, 255, 255, 255])
    out_td = rgba_to_premultiplied_bgra(raw_td, 2, 2, bottom_up=False, already_premultiplied=False)
    # Original top row (0) becomes bottom row (index 1 in bottom-up output)
    assert list(out_td[0:4]) == [30, 20, 10, 255]
    assert list(out_td[8:12]) == [(50 * 128 + 127) // 255, (100 * 128 + 127) // 255, (200 * 128 + 127) // 255, 128]


def test_robot_layered_window_loopback_and_hit_test():
    """Verify Win32 ULW_ALPHA layered sprite window has no DWM rounded corner/region and passes corner clicks."""
    if sys.platform != "win32":
        return

    import ctypes
    import time
    import urllib.error
    import urllib.request
    from ctypes import wintypes

    from jini.ui.robot_window import RobotLayeredWindow

    rw = RobotLayeredWindow()
    try:
        assert rw.start() is True
        assert rw.hwnd != 0
        assert rw.url.startswith("http://127.0.0.1:")

        # Place within visible screen at clean coordinates
        w, h = 64, 64
        x0, y0 = 120, 120
        rw.show(x0, y0, w, h, topmost=True)

        # Build test RGBA image: outer border completely transparent (A=0), inner 32x32 solid blue (A=255)
        rgba = bytearray(w * h * 4)
        for y in range(16, 48):
            for x in range(16, 48):
                idx = (y * w + x) * 4
                rgba[idx] = 47
                rgba[idx + 1] = 128
                rgba[idx + 2] = 255
                rgba[idx + 3] = 255

        # Unauthorized HTTP POST must be rejected with 403
        req_bad = urllib.request.Request(
            rw.url,
            data=bytes(rgba),
            method="POST",
            headers={
                "X-Jini-Token": "wrong-token",
                "X-Frame-W": str(w),
                "X-Frame-H": str(h),
            },
        )
        try:
            urllib.request.urlopen(req_bad, timeout=2.0)
            raise AssertionError("Expected 403 for invalid token")
        except urllib.error.HTTPError as err:
            assert err.code == 403

        # Valid HTTP POST pushes frame cleanly -> sprite appears with ULW_ALPHA
        req_ok = urllib.request.Request(
            rw.url,
            data=bytes(rgba),
            method="POST",
            headers={
                "X-Jini-Token": rw.token,
                "X-Frame-W": str(w),
                "X-Frame-H": str(h),
                "X-Bottom-Up": "1",
                "X-Premultiplied": "1",
            },
        )
        with urllib.request.urlopen(req_ok, timeout=2.0) as resp:
            assert resp.status == 204

        # Give Win32 UI thread a short moment to dequeue WM_APP_FRAME and show window
        user32 = ctypes.windll.user32
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not user32.IsWindowVisible(rw.hwnd):
            time.sleep(0.02)

        assert user32.IsWindowVisible(rw.hwnd)

        # Verify extended style includes WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        exstyle = user32.GetWindowLongW(rw.hwnd, -20)
        assert exstyle & 0x00080000  # WS_EX_LAYERED
        assert exstyle & 0x00000080  # WS_EX_TOOLWINDOW
        assert exstyle & 0x08000000  # WS_EX_NOACTIVATE

        # Verify zero DWM corner rounding (DWMWCP_DONOTROUND == 1)
        pref = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(rw.hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref)
        )
        assert pref.value == 1

        # Verify zero SetWindowRgn applied (GetWindowRgnBox == ERROR / 0)
        rc_rgn = wintypes.RECT()
        assert user32.GetWindowRgnBox(wintypes.HWND(rw.hwnd), ctypes.byref(rc_rgn)) == 0

        # Per-pixel hit testing: corner (A=0) passes through, center (A=255) hits sprite HWND
        class PT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        rect = rw.get_rect()
        corner_hwnd = user32.WindowFromPoint(PT(rect[0] + 2, rect[1] + 2))
        center_hwnd = user32.WindowFromPoint(PT(rect[0] + w // 2, rect[1] + h // 2))
        assert corner_hwnd != rw.hwnd
        assert center_hwnd == rw.hwnd
    finally:
        rw.close()


def test_bridge_preserves_robot_mode_on_mic_and_restore():
    """Verify clicking/waking the floating robot stays in robot mode without expanding Genie."""
    import threading
    from unittest.mock import patch

    from jini.ui.bridge import JiniBridge

    wake = threading.Event()
    bridge = JiniBridge(wake_event=wake)
    bridge._window = MagicMock()
    bridge._mode = "robot"
    bridge._pre_minimize_mode = "robot"
    bridge._robot_win = MagicMock()
    bridge._robot_win.hwnd = 12345

    assert bridge.on_mic_clicked() is True
    assert wake.is_set()
    assert bridge._mode == "robot"
    bridge._window.evaluate_js.assert_called_once()
    assert "'listening'" in bridge._window.evaluate_js.call_args[0][0]

    # Restoring after hiding robot must call to_robot_mode instead of expanding Genie card
    bridge._mode = "minimized"
    bridge._pre_minimize_mode = "robot"
    with patch.object(bridge, "to_robot_mode", return_value=True) as mock_robot:
        assert bridge.bring_to_front() is True
        mock_robot.assert_called_once()


def test_overlay_single_instance_robot3d_guard():
    """Verify overlay.html and bundle prevent duplicate concurrent Robot3D instances/streams."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    overlay = (root / "overlay.html").read_text(encoding="utf-8")
    assert "let initPromise = null;" in overlay
    assert "if (initPromise) {" in overlay
    assert "function syncActiveInstance()" in overlay
    assert "let fallbackGen = 0;" in overlay
    bundle = (root / "assets" / "robot" / "robot3d.bundle.js").read_text(encoding="utf-8")
    assert "__jiniRobotInstance" in bundle
