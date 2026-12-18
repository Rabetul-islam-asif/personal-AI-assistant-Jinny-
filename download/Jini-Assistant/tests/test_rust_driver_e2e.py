"""E2E tests for Phase 2 Native Rust Windows Driver (`jinni-driver.exe`, `jinni-fixture.exe`, `RustDesktopDriver`)."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time

import pytest
from websockets.sync.client import connect as ws_connect

from jini.core.cli import run_bench, run_doctor
from jini.desktop.driver_base import OverlayShape
from jini.desktop.protocol import make_envelope, parse_envelope
from jini.desktop.rust_client import (
    RustDesktopDriver,
    find_fixture_binary,
    find_rust_driver_binary,
)
from jini.safety.modes import ExecutionMode


def test_rust_driver_graceful_fallback_when_binary_missing(tmp_path):
    missing = str(tmp_path / "does_not_exist.exe")
    drv_fallback = RustDesktopDriver(binary_path=missing, auto_fallback=True)
    assert drv_fallback.start() is True
    try:
        assert drv_fallback.capabilities().backend == "python"
    finally:
        drv_fallback.stop()

    drv_strict = RustDesktopDriver(binary_path=missing, auto_fallback=False)
    assert drv_strict.start() is False


@pytest.mark.skipif(sys.platform != "win32" or not find_rust_driver_binary(), reason="Windows + jinni-driver.exe required")
def test_rust_driver_rejects_bad_hmac_proof():
    bin_path = find_rust_driver_binary()
    assert bin_path is not None
    env = dict(os.environ)
    env["JINNI_DRIVER_TOKEN"] = secrets.token_hex(32)
    proc = subprocess.Popen(
        [bin_path, "--port", "0", "--parent-pid", str(os.getpid()), "--token-env", "JINNI_DRIVER_TOKEN"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
        env=env,
    )
    try:
        assert proc.stdout is not None
        info = json.loads(proc.stdout.readline())
        port = int(info["port"])
        with ws_connect(f"ws://127.0.0.1:{port}/v1/driver", open_timeout=5.0) as ws:
            bad_req = make_envelope(
                "session.init",
                {"owner_nonce": "0123456789abcdef0123", "owner_proof": "0" * 64},
            )
            ws.send(json.dumps(bad_req))
            reply = parse_envelope(ws.recv(timeout=5.0))
            assert reply["type"] == "error"
            assert reply["data"]["error_code"] == "unauthorized"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.mark.skipif(
    sys.platform != "win32" or not find_rust_driver_binary() or not find_fixture_binary(),
    reason="Windows + jinni-driver.exe + jinni-fixture.exe required",
)
def test_rust_driver_fixture_e2e_background_private_password_and_overlay():
    driver_bin = find_rust_driver_binary()
    fixture_bin = find_fixture_binary()
    assert driver_bin and fixture_bin

    fix = subprocess.Popen(
        [fixture_bin],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
    )
    drv = RustDesktopDriver(binary_path=driver_bin, auto_fallback=False, target_app="Jinni Fixture")
    try:
        assert fix.stdout is not None
        ready_line = fix.stdout.readline().strip()
        assert ready_line.startswith("ready pid="), f"Unexpected fixture line: {ready_line!r}"
        time.sleep(0.25)

        assert drv.start() is True
        caps = drv.capabilities()
        assert caps.backend == "rust"
        assert caps.wda_excluded is True
        assert caps.uia_available is True
        assert caps.background_mode is True

        # Screen snapshot works & carries >BdI binary JPEG
        snap = drv.capture_snapshot(capture_scope="screen")
        assert snap.width > 0 and snap.height > 0
        assert snap.jpeg_bytes.startswith(b"\xff\xd8")
        assert len(snap.digest) >= 8

        # Private Mode strictly fails closed on nonexistent target app
        with pytest.raises(RuntimeError, match="no_target_app"):
            drv.capture_snapshot(capture_scope="private", target_app="NoSuchAppWindow_XYZ_999")

        # Private Mode on live fixture succeeds when WGC supports per-window capture
        if caps.private_mode:
            priv = drv.capture_snapshot(capture_scope="private", target_app="Jinni Fixture")
            assert priv.width > 0 and priv.jpeg_bytes.startswith(b"\xff\xd8")

        # UIA tree sees Name field, Submit button, Checkbox, and masks password secret
        ax = drv.read_ax_tree(target_app="Jinni Fixture")
        serialized = json.dumps([el.to_dict() for el in ax])
        assert "jinni-secret-9f2c" not in serialized

        pw_el = next((el for el in ax if el.is_password), None)
        assert pw_el is not None
        assert pw_el.name == "" and pw_el.value is None

        # Password field must block typing cleanly
        pw_res = drv.execute(
            {"verb": "el_type", "args": {"index": pw_el.index, "text": "override"}},
            mode=ExecutionMode.BACKGROUND,
            target_el=pw_el,
            ax_table=ax,
        )
        assert pw_res.ok is False
        assert pw_res.error_code == "password_protected"

        name_el = next((el for el in ax if el.role == "field" and not el.is_password), None)
        btn_el = next((el for el in ax if el.role == "button" and "submit" in el.name.lower()), None)
        assert name_el is not None and btn_el is not None

        # Pointer-free Background ValuePattern typing & InvokePattern submit
        t_res = drv.execute(
            {"verb": "el_type", "args": {"index": name_el.index, "text": "Rust E2E", "replace": True}},
            mode=ExecutionMode.BACKGROUND,
            target_el=name_el,
            ax_table=ax,
        )
        assert t_res.ok is True
        assert t_res.via in ("ax-value", "bg-wm_char")

        b_res = drv.execute(
            {"verb": "el_press", "args": {"index": btn_el.index}},
            mode=ExecutionMode.BACKGROUND,
            target_el=btn_el,
            ax_table=ax,
        )
        assert b_res.ok is True
        assert b_res.via == "ax-invoke"

        pressed_line = fix.stdout.readline().strip()
        assert pressed_line == "pressed name=Rust E2E"

        # tiny-skia Guide overlay draw + clear + release_all
        assert drv.draw_overlay([OverlayShape(kind="box", bounds=(140, 140, 200, 60), text="Fixture OK")]) is True
        assert drv.clear_overlay() is True
        drv.release_all()
    finally:
        drv.stop()
        fix.terminate()
        try:
            fix.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            fix.kill()


@pytest.mark.skipif(sys.platform != "win32" or not find_rust_driver_binary(), reason="Windows + jinni-driver.exe required")
def test_rust_driver_doctor_and_bench_metrics(tmp_path):
    drv = RustDesktopDriver(auto_fallback=False)
    assert drv.start() is True
    try:
        doc = run_doctor(driver=drv, json_output=False)
        assert doc["driver"]["backend"] == "rust"
        assert len(doc["displays"]) >= 1

        bench_out = tmp_path / "rust_bench.json"
        bench = run_bench(driver=drv, iterations=4, output_path=str(bench_out))
        assert bench["backend"] == "rust"
        assert bench["capture_ms"]["p50"] > 0.0
        assert bench_out.exists()
    finally:
        drv.stop()
