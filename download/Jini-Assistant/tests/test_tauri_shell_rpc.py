"""Tests for Phase 6 Tauri v2 Desktop Shell RPC sidecar, staging, window.jiniHost adapter, and binary presence."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from jini.safety.gate import ConfirmRegistry
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.ui.shell_rpc import (
    ShellOverlay,
    ShellRpcServer,
    find_tauri_shell_binary,
    stage_shell_dist,
)

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_overlay_contains_unified_jinihost_and_pywebview_compat():
    with open(os.path.join(_REPO_ROOT, "overlay.html"), encoding="utf-8") as fh:
        html = fh.read()
    assert "window.jiniHost" in html
    assert "__TAURI_INTERNALS__" in html
    assert 'tauriInvoke("jinni_rpc"' in html
    assert "window.__jinniOnPush" in html
    assert "pywebviewready" in html


def test_stage_shell_dist_copies_index_and_assets(tmp_path):
    dist = stage_shell_dist(str(tmp_path / "dist"))
    assert os.path.isfile(os.path.join(dist, "index.html"))
    assert os.path.isfile(os.path.join(dist, "assets", "robot", "robot3d.bundle.js"))
    assert os.path.isfile(os.path.join(dist, "assets", "jini.ico"))
    # Idempotent re-stage
    assert stage_shell_dist(dist) == dist


def test_shell_rpc_server_settings_modes_confirm_and_no_secret_leak(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeSecretShouldNeverAppearInPayload")
    monkeypatch.setattr("jini.ui.shell_rpc.save_config_file", lambda *_a, **_kw: True)
    monkeypatch.setattr("jini.ui.shell_rpc.save_env_secrets", lambda *_a, **_kw: True)
    mm = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    ks = KillSwitch()
    reg = ConfirmRegistry()
    emitted = []

    srv = ShellRpcServer(mode_manager=mm, killswitch=ks, confirm_registry=reg)
    srv.overlay = ShellOverlay(emit_fn=emitted.append)

    settings = srv.get_settings()
    assert settings["shell"] == "tauri-v2"
    assert settings["keys_configured"]["gemini"] is True
    assert "AIzaFakeSecretShouldNeverAppearInPayload" not in json.dumps(settings)

    diag = srv.run_diagnostics()
    assert diag["shell"] == "tauri-v2"
    assert "AIzaFakeSecretShouldNeverAppearInPayload" not in json.dumps(diag)

    # Mode transition -> Drive with explicit consent
    res_mode = srv.handle_request({"id": "m1", "method": "set_execution_mode", "args": ["drive", True]})
    assert res_mode["ok"] is True
    assert res_mode["result"]["mode"] == "drive"
    assert any(ev.get("fn") == "onExecutionModeUpdated" and ev["args"] == ["drive", False] for ev in emitted)

    # Pending local HUD confirmation
    item = reg.create("Confirm Delete?", reason="risky", tier=4)
    pend = srv.get_pending_confirmation()
    assert pend is not None and pend["confirm_id"] == item.confirm_id
    ack = srv.handle_request({"id": "c1", "method": "confirm_pending_action", "args": [item.confirm_id, True]})
    assert ack["ok"] is True and ack["result"]["approved"] is True
    resolved = reg.wait_for(item.confirm_id, timeout_s=0.5)
    assert resolved is not None and resolved.source == "local_hud" and resolved.approved is True

    # Emergency stop trips KillSwitch
    stop_res = srv.handle_request({"id": "s1", "method": "emergency_stop", "args": []})
    assert stop_res["ok"] is True
    assert ks.aborted is True


def test_shell_rpc_subprocess_stdio_e2e():
    proc = subprocess.Popen(
        [sys.executable, "jini_assistant.py", "shell-rpc"],
        cwd=_REPO_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        reqs = [
            {"id": "1", "method": "get_settings", "args": []},
            {"id": "2", "method": "get_execution_mode", "args": []},
            {"id": "3", "method": "unknown_rpc_xyz", "args": []},
        ]
        for r in reqs:
            proc.stdin.write(json.dumps(r) + "\n")
        proc.stdin.flush()
        proc.stdin.close()

        lines = [json.loads(line) for line in proc.stdout.read().splitlines() if line.strip()]
        by_id = {m.get("id"): m for m in lines if "id" in m}
        assert by_id["1"]["ok"] is True
        assert by_id["1"]["result"]["shell"] == "tauri-v2"
        assert by_id["2"]["ok"] is True
        assert by_id["3"]["ok"] is False
    finally:
        proc.wait(timeout=10)
        assert proc.returncode == 0


def test_tauri_shell_release_binary_present_on_windows():
    if sys.platform != "win32":
        return
    exe = find_tauri_shell_binary()
    assert exe is not None and os.path.isfile(exe), "Expected compiled jinni-shell.exe"
    size = os.path.getsize(exe)
    assert size > 500_000
