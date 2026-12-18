"""Phase B tests: 1-click Skydive preset, pywebview/Tauri settings parity, diagnostics & overlay contracts."""

from __future__ import annotations

import io
import json
import os
import re

import pytest

import jini.core.config as config_mod
import jini_assistant
from jini.safety.gate import ConfirmRegistry
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.ui.bridge import JiniBridge
from jini.ui.settings_helpers import SKYDIVE_PRIVACY_DISCLOSURE
from jini.ui.shell_rpc import ShellOverlay, ShellRpcServer, stage_shell_dist

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture()
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path):
    snapshot = dict(config_mod.CONFIG)
    cfg_file = str(tmp_path / "config.json")
    env_calls: list[dict[str, str]] = []
    monkeypatch.setattr(config_mod, "_CONFIG_PATH", cfg_file)
    monkeypatch.setattr("jini.ui.bridge.save_env_secrets", lambda d: (env_calls.append(dict(d)), True)[1])
    monkeypatch.setattr("jini.ui.shell_rpc.save_env_secrets", lambda d: (env_calls.append(dict(d)), True)[1])
    try:
        yield cfg_file, env_calls
    finally:
        config_mod.CONFIG.clear()
        config_mod.CONFIG.update(snapshot)


def test_overlay_html_exposes_skydive_preset_and_stages_cleanly(tmp_path) -> None:
    overlay_path = os.path.join(_REPO_ROOT, "overlay.html")
    with open(overlay_path, encoding="utf-8") as fh:
        html = fh.read()

    required = [
        'id="btn-skydive-preset"',
        'id="skydive-status-badge"',
        'id="skydive-disclosure"',
        'id="skydive-readiness-note"',
        'id="cfg-exec-mode"',
        'id="cfg-drive-consent"',
        'id="cfg-voice-pipeline"',
        'id="cfg-live-model"',
        'id="cfg-live-fps"',
        'id="cfg-grounder-backend"',
        'id="cfg-grounder-url"',
        'id="cfg-grounder-model"',
        'id="btn-exec-mode"',
        "toggleSkydivePreset",
        "enable_skydive_preset",
        "cycleExecutionMode",
        "double-Esc",
    ]
    for token in required:
        assert token in html, f"Missing {token!r} in overlay.html"

    # Settings modal HTML and Settings JS block remain strictly English
    modal_start = html.index('<div id="settings-modal">')
    script_start = html.index("<script>", modal_start)
    assert re.search(r"[\u0980-\u09FF]", html[modal_start:script_start]) is None

    open_settings_idx = html.index("openSettings() {")
    play_env_idx = html.index("playEnvelope(", open_settings_idx)
    assert re.search(r"[\u0980-\u09FF]", html[open_settings_idx:play_env_idx]) is None

    # Tauri staging copies updated overlay.html cleanly
    dist = stage_shell_dist(str(tmp_path / "dist"))
    with open(os.path.join(dist, "index.html"), encoding="utf-8") as dfh:
        staged_html = dfh.read()
    assert 'id="btn-skydive-preset"' in staged_html


def test_bridge_and_shell_rpc_settings_parity_and_validation(
    isolated_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeSecretShouldNeverLeak")
    mm_b = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    mm_s = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)

    bridge = JiniBridge(mode_manager=mm_b, killswitch=KillSwitch(), confirm_registry=ConfirmRegistry())
    rpc = ShellRpcServer(mode_manager=mm_s, killswitch=KillSwitch(), confirm_registry=ConfirmRegistry())
    rpc._out_stream = io.StringIO()

    s_bridge = bridge.get_settings()
    s_rpc = rpc.get_settings()
    for key in (
        "voice_pipeline",
        "live_model",
        "live_video_fps",
        "pointer_grounder_backend",
        "pointer_grounder_url",
        "pointer_grounder_model",
        "execution_mode",
        "drive_consent",
    ):
        assert key in s_bridge["config"], f"bridge missing {key}"
        assert key in s_rpc["config"], f"shell_rpc missing {key}"
    assert "AIzaFakeSecretShouldNeverLeak" not in json.dumps(s_bridge)
    assert "AIzaFakeSecretShouldNeverLeak" not in json.dumps(s_rpc)

    # Validation checks across both bridges
    for endpoint in (bridge, rpc):
        bad_vp = endpoint.save_settings({"voice_pipeline": "invalid-mode"})
        assert bad_vp["success"] is False

        bad_gb = endpoint.save_settings({"pointer_grounder_backend": "bogus"})
        assert bad_gb["success"] is False

        bad_url = endpoint.save_settings({"pointer_grounder_url": "ftp://bad.local"})
        assert bad_url["success"] is False

        bad_drive = endpoint.save_settings({"execution_mode": "drive"})
        assert bad_drive["success"] is False

    # Valid save persists and clamps values cleanly + syncs mode
    jini_assistant._voice_reload_event.clear()
    ok_res = rpc.save_settings(
        {
            "voice_pipeline": "live",
            "live_video_fps": 2.5,
            "pointer_grounder_backend": "dexter",
            "pointer_grounder_url": "http://127.0.0.1:8080/v1",
            "execution_mode": "drive",
            "drive_consent": True,
        }
    )
    assert ok_res["success"] is True
    assert ok_res["execution_mode"] == "drive"
    assert ok_res["drive_consent"] is True
    assert ok_res["skydive_active"] is True
    assert mm_s.mode == ExecutionMode.DRIVE
    assert config_mod.CONFIG["pointer_grounder_backend"] == "dexter"
    assert jini_assistant._voice_reload_event.is_set() is True

    # Revoking drive_consent drops active Drive mode back to Background cleanly
    revoked = rpc.save_settings({"drive_consent": False})
    assert revoked["success"] is True
    assert mm_s.mode == ExecutionMode.BACKGROUND
    assert mm_s.drive_consent is False


def test_enable_skydive_preset_safety_prereqs_and_flow(
    isolated_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setitem(config_mod.CONFIG, "pointer_grounder_url", "")

    mm = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    reg = ConfirmRegistry()
    bridge = JiniBridge(mode_manager=mm, killswitch=KillSwitch(), confirm_registry=reg)

    # 1. Never permits remote or synthetic activation
    rem = bridge.enable_skydive_preset(enable=True, confirmed=True, source="remote_llm")
    assert rem["ok"] is False
    syn = bridge.enable_skydive_preset(enable=True, confirmed=True, synthetic=True)
    assert syn["ok"] is False

    # 2. Fails cleanly when neither GEMINI_API_KEY nor grounder URL is configured
    missing = bridge.enable_skydive_preset(enable=True, confirmed=True)
    assert missing["ok"] is False
    assert missing.get("needs_setup") is True

    # 3. With local pointer_grounder_url only -> requires opt-in if unconfirmed, activates Drive + Modular
    monkeypatch.setitem(config_mod.CONFIG, "pointer_grounder_url", "http://127.0.0.1:8080/v1")
    unconfirmed = bridge.enable_skydive_preset(enable=True, confirmed=False)
    assert unconfirmed["ok"] is False
    assert unconfirmed.get("requires_confirmation") is True
    assert unconfirmed["disclosure"] == SKYDIVE_PRIVACY_DISCLOSURE
    cid = unconfirmed["confirm_id"]

    # Remote confirm must fail closed; local HUD confirm unlocks
    with pytest.raises(PermissionError):
        reg.resolve(cid, True, source="remote_llm")
    bridge.confirm_pending_action(cid, True)
    activated_local = bridge.enable_skydive_preset(enable=True, confirm_id=cid)
    assert activated_local["ok"] is True
    assert activated_local["mode"] == "drive"
    assert activated_local["drive_consent"] is True
    assert activated_local["voice_pipeline"] == "modular"
    assert activated_local["live_ready"] is False
    assert "modular" in activated_local["readiness_note"].lower()

    # 4. With GEMINI_API_KEY set -> ShellRpcServer enables Drive + Live voice+vision in 1 click
    emitted: list[dict] = []
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeSkydiveTestKey")
    rpc = ShellRpcServer(
        mode_manager=ModeManager(ExecutionMode.BACKGROUND, drive_consent=False),
        killswitch=KillSwitch(),
        confirm_registry=ConfirmRegistry(),
    )
    rpc.overlay = ShellOverlay(emit_fn=emitted.append)

    jini_assistant._voice_reload_event.clear()
    live_res = rpc.handle_request({"id": "sky1", "method": "enable_skydive_preset", "args": [True, True]})
    assert live_res["ok"] is True
    payload = live_res["result"]
    assert payload["ok"] is True
    assert payload["mode"] == "drive"
    assert payload["drive_consent"] is True
    assert payload["voice_pipeline"] == "live"
    assert payload["live_ready"] is True
    assert jini_assistant._voice_reload_event.is_set() is True
    assert any(ev.get("fn") == "onExecutionModeUpdated" and ev["args"] == ["drive", False] for ev in emitted)

    # 5. Disabling returns to Background + Modular safely
    off_res = rpc.handle_request({"id": "sky2", "method": "enable_skydive_preset", "args": [False, True]})
    assert off_res["ok"] is True
    assert off_res["result"]["mode"] == "background"
    assert off_res["result"]["voice_pipeline"] == "modular"


def test_diagnostics_reports_driver_hooks_live_and_grounder(
    isolated_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeDiagKey")
    monkeypatch.setitem(config_mod.CONFIG, "voice_pipeline", "live")
    monkeypatch.setitem(config_mod.CONFIG, "pointer_grounder_backend", "dexter")

    bridge = JiniBridge(mode_manager=ModeManager(ExecutionMode.DRIVE, drive_consent=True))
    rpc = ShellRpcServer(mode_manager=ModeManager(ExecutionMode.DRIVE, drive_consent=True))
    rpc._out_stream = io.StringIO()

    for res in (bridge.run_diagnostics(), rpc.run_diagnostics()):
        assert res["driver_backend"] in ("rust", "python")
        assert isinstance(res["hooks_available"], bool)
        assert res["voice_pipeline"] == "live"
        assert res["live_ready"] is True
        assert res["grounder_backend"] == "dexter"
        assert res["skydive_active"] is True
