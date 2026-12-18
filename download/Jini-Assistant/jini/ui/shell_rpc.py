"""Python NDJSON stdio sidecar server and Overlay adapter for the native Tauri v2 desktop shell."""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence

from jini.audio.stt import list_input_microphones, resolve_microphone_index
from jini.core.config import ASSETS, BASE_DIR, CONFIG, save_config_file, save_env_secrets
from jini.core.logging_setup import log, set_log_to_stderr
from jini.core.redact import redact
from jini.desktop.rust_client import find_rust_driver_binary
from jini.safety.gate import ConfirmRegistry
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.ui.settings_helpers import (
    apply_mode_transition,
    apply_skydive_preset,
    build_diagnostics_payload,
    build_settings_response,
    process_save_settings,
)
from jini.ui.window import probe_capture_exclusion

try:
    from jini.audio.wake import has_active_hotkey, reload_hotkey
except Exception:  # pragma: no cover - optional fallback
    def has_active_hotkey() -> bool:
        return False

    def reload_hotkey(_hotkey: str):
        return False, "hotkey module unavailable"


_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_SHELL_DIR = os.path.join(_REPO_ROOT, "native", "jinni-shell")


def find_tauri_shell_binary() -> Optional[str]:
    """Locate compiled native `jinni-shell.exe` across target directories."""
    env_bin = os.environ.get("JINNI_SHELL_BIN", "").strip()
    if env_bin and os.path.isfile(env_bin):
        return env_bin
    local_base = os.environ.get("LOCALAPPDATA", "").strip()
    candidates = []
    if local_base:
        candidates.extend(
            [
                os.path.join(local_base, "jinni-build", "jinni-shell", "release", "jinni-shell.exe"),
                os.path.join(local_base, "jinni-build", "jinni-shell", "debug", "jinni-shell.exe"),
            ]
        )
    candidates.extend(
        [
            os.path.join(_SHELL_DIR, "target", "release", "jinni-shell.exe"),
            os.path.join(_SHELL_DIR, "target", "debug", "jinni-shell.exe"),
        ]
    )
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return None


def stage_shell_dist(dest_dir: Optional[str] = None) -> str:
    """Sync `overlay.html` and required frontend assets into `native/jinni-shell/dist/` cleanly."""
    target_dir = os.path.abspath(dest_dir or os.path.join(_SHELL_DIR, "dist"))
    assets_out = os.path.join(target_dir, "assets")
    robot_out = os.path.join(assets_out, "robot")
    os.makedirs(robot_out, exist_ok=True)

    overlay_src = os.path.join(_REPO_ROOT, "overlay.html")
    index_dst = os.path.join(target_dir, "index.html")
    if os.path.isfile(overlay_src):
        _copy_if_newer(overlay_src, index_dst)

    asset_names = (
        "idle.webm",
        "summon.webm",
        "talking.webm",
        "dismiss.webm",
        "listening.webm",
        "magic.webm",
        "jini.ico",
        "jini_icon.png",
        "tray_orb.png",
        "pose.png",
    )
    for fname in asset_names:
        src = os.path.join(ASSETS, fname)
        if os.path.isfile(src):
            _copy_if_newer(src, os.path.join(assets_out, fname))

    robot_src = os.path.join(ASSETS, "robot", "robot3d.bundle.js")
    if os.path.isfile(robot_src):
        _copy_if_newer(robot_src, os.path.join(robot_out, "robot3d.bundle.js"))

    return target_dir


def _copy_if_newer(src: str, dst: str) -> None:
    st_src = os.stat(src)
    if os.path.isfile(dst):
        st_dst = os.stat(dst)
        if st_dst.st_size == st_src.st_size and int(st_dst.st_mtime) >= int(st_src.st_mtime):
            return
    shutil.copy2(src, dst)


class ShellOverlay:
    """Drop-in `Overlay` replacement pushing NDJSON events to the Tauri v2 frontend."""

    def __init__(self, emit_fn: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self._emit_fn = emit_fn
        self._lock = threading.Lock()
        self.current_state = "idle"
        self.mode = "expanded"

    def _push(self, fn_name: str, *args: Any) -> None:
        msg = {"event": "jinni://push", "fn": fn_name, "args": list(args)}
        if self._emit_fn is not None:
            self._emit_fn(msg)

    def set_state(self, state: str, subtitle: Optional[str] = None) -> None:
        with self._lock:
            self.current_state = state
        self._push("setState", state, subtitle)

    def play_envelope(self, levels: Sequence[float], fps: int = 25) -> None:
        clipped = [round(max(0.0, min(1.0, float(v))), 3) for v in (levels or ())]
        if clipped:
            self._push("playEnvelope", clipped, int(fps))

    def to_expanded(self, trigger_summon: bool = True) -> None:
        with self._lock:
            self.mode = "expanded"
        self._push("onModeChanged", "expanded")
        if trigger_summon:
            self._push("setState", "summon", "")

    def to_compact(self) -> None:
        with self._lock:
            self.mode = "compact"
        self._push("onModeChanged", "compact")

    def to_robot_mode(self) -> None:
        with self._lock:
            self.mode = "robot"
        self._push("onModeChanged", "robot")

    def show_confirmation(self, confirm_id: str, summary: str, timeout_s: int = 30, reason: str = "") -> None:
        display = str(summary or "")
        if reason and str(reason) not in display:
            display = f"{display} — {reason}" if display else str(reason)
        self._push("showConfirmation", str(confirm_id), display, int(timeout_s))

    def hide_confirmation(self) -> None:
        self._push("hideConfirmation")

    def set_execution_mode(self, mode: str, active: bool = False) -> None:
        self._push("onExecutionModeUpdated", str(mode or "background"), bool(active))


class ShellRpcServer:
    """Thread-safe JSON-line RPC server backing the Tauri v2 HUD window."""

    def __init__(
        self,
        *,
        mode_manager: Optional[ModeManager] = None,
        killswitch: Optional[KillSwitch] = None,
        confirm_registry: Optional[ConfirmRegistry] = None,
        on_wake: Optional[Callable[[], None]] = None,
        on_mic: Optional[Callable[[], None]] = None,
        on_text_command: Optional[Callable[[str], Dict[str, Any]]] = None,
    ) -> None:
        self.mode_manager = mode_manager or ModeManager(
            initial_mode=str(CONFIG.get("execution_mode", "background")),
            drive_consent=bool(CONFIG.get("drive_consent", False)),
        )
        self.killswitch = killswitch or KillSwitch()
        self.confirm_registry = confirm_registry or ConfirmRegistry(
            default_ttl_s=float(CONFIG.get("confirm_timeout_s", 30))
        )
        self.on_wake = on_wake
        self.on_mic = on_mic
        self.on_text_command = on_text_command
        self._write_lock = threading.Lock()
        self._out_stream = sys.stdout
        self.overlay = ShellOverlay(emit_fn=self._write_line)

    def _write_line(self, payload: Dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False)
        with self._write_lock:
            self._out_stream.write(line + "\n")
            self._out_stream.flush()

    def get_settings(self) -> Dict[str, Any]:
        return build_settings_response(
            mode_manager=self.mode_manager,
            list_mics_fn=lambda: list_input_microphones(),
            shell_name="tauri-v2",
        )

    def save_settings(self, settings_data: Any) -> Dict[str, Any]:
        try:
            res = process_save_settings(
                settings_data,
                mode_manager=self.mode_manager,
                has_hotkey_fn=lambda: has_active_hotkey(),
                reload_hotkey_fn=lambda hk: reload_hotkey(hk),
                save_config_fn=lambda upd: save_config_file(upd),
                save_env_fn=lambda env: save_env_secrets(env),
                sync_ui_mode_fn=lambda mode, active: self.overlay.set_execution_mode(mode, active=active),
            )
            res.pop("_updates", None)
            res.pop("_env_keys", None)
            return res
        except Exception as exc:
            return {"success": False, "error": redact(str(exc))}

    def run_diagnostics(self) -> Dict[str, Any]:
        return build_diagnostics_payload(
            mode_manager=self.mode_manager,
            list_mics_fn=lambda: list_input_microphones(),
            resolve_mic_fn=lambda name: resolve_microphone_index(name),
            has_hotkey_fn=lambda: has_active_hotkey(),
            find_rust_bin_fn=lambda: find_rust_driver_binary(),
            probe_capture_excl_fn=lambda: probe_capture_exclusion(),
            shell_name="tauri-v2",
        )

    def set_execution_mode(self, mode: str, drive_consent: bool = False) -> Dict[str, Any]:
        try:
            return apply_mode_transition(
                mode,
                drive_consent=drive_consent,
                mode_manager=self.mode_manager,
                save_config_fn=lambda upd: save_config_file(upd),
                sync_ui_mode_fn=lambda m, active: self.overlay.set_execution_mode(m, active=active),
            )
        except Exception as exc:
            return {"ok": False, "error": redact(str(exc)), "mode": self.mode_manager.mode.value}

    def enable_skydive_preset(
        self,
        enable: bool = True,
        confirmed: bool = False,
        confirm_id: Optional[str] = None,
        source: str = "local_hud",
        synthetic: bool = False,
    ) -> Dict[str, Any]:
        try:
            return apply_skydive_preset(
                enable=bool(enable),
                confirmed=bool(confirmed),
                confirm_id=confirm_id,
                source=source,
                synthetic=bool(synthetic),
                mode_manager=self.mode_manager,
                confirm_registry=self.confirm_registry,
                save_config_fn=lambda upd: save_config_file(upd),
                sync_ui_mode_fn=lambda m, active: self.overlay.set_execution_mode(m, active=active),
                find_rust_bin_fn=lambda: find_rust_driver_binary(),
                show_confirm_fn=lambda item: self.overlay.show_confirmation(item.confirm_id, item.summary, 30),
            )
        except Exception as exc:
            return {"ok": False, "error": redact(str(exc)), "mode": self.mode_manager.mode.value}

    def emergency_stop(self) -> Dict[str, Any]:
        self.killswitch.trigger("Tauri HUD Stop clicked")
        self.overlay.hide_confirmation()
        return {"ok": True, "mode": self.mode_manager.mode.value}

    def get_pending_confirmation(self) -> Optional[Dict[str, Any]]:
        pending = self.confirm_registry.list_pending()
        item = pending[-1] if pending else None
        if item is None:
            return None
        return {
            "confirm_id": item.confirm_id,
            "summary": item.summary,
            "reason": item.reason,
            "tier": item.tier,
        }

    def confirm_pending_action(self, confirm_id: str, approved: bool) -> Dict[str, Any]:
        try:
            res = self.confirm_registry.resolve(confirm_id, bool(approved), source="local_hud")
            self.killswitch.mark_confirm_answered()
            self.overlay.hide_confirmation()
            return {"ok": True, "confirm_id": res.confirm_id, "approved": res.approved}
        except Exception as exc:
            return {"ok": False, "error": redact(str(exc))}

    def on_orb_clicked(self) -> Dict[str, Any]:
        if self.on_wake is not None:
            self.on_wake()
        else:
            self.overlay.set_state("summon", "জিনি প্রস্তুত! বলুন...")
        return {"ok": True}

    def on_mic_clicked(self) -> Dict[str, Any]:
        if self.on_mic is not None:
            self.on_mic()
        else:
            self.overlay.set_state("listening", "শুনছি...")
        return {"ok": True}

    def submit_text_command(self, text: str) -> Dict[str, Any]:
        cleaned = str(text or "").strip()
        if not cleaned:
            return {"ok": False, "error": "empty_command"}
        if callable(self.on_text_command):
            return dict(self.on_text_command(cleaned) or {"ok": True})
        for mod_name in ("jini_assistant", "__main__"):
            mod = sys.modules.get(mod_name)
            fn = getattr(mod, "submit_command_text", None) if mod is not None else None
            if callable(fn):
                return dict(fn(cleaned) or {"ok": True})
        return {"ok": False, "error": "command_handler_unavailable"}

    def dispatch(self, method: str, args: Sequence[Any] = ()) -> Any:
        handlers: Dict[str, Callable[..., Any]] = {
            "get_settings": self.get_settings,
            "save_settings": self.save_settings,
            "run_diagnostics": self.run_diagnostics,
            "get_execution_mode": lambda: self.mode_manager.mode.value,
            "set_execution_mode": self.set_execution_mode,
            "enable_skydive_preset": self.enable_skydive_preset,
            "emergency_stop": self.emergency_stop,
            "get_pending_confirmation": self.get_pending_confirmation,
            "confirm_pending_action": self.confirm_pending_action,
            "on_orb_clicked": self.on_orb_clicked,
            "on_mic_clicked": self.on_mic_clicked,
            "submit_text_command": self.submit_text_command,
            "to_genie_mode": lambda: (self.overlay.to_expanded(False), {"ok": True, "mode": "expanded"})[1],
            "to_compact_orb": lambda: (self.overlay.to_compact(), {"ok": True, "mode": "compact"})[1],
            "to_robot_mode": lambda: (self.overlay.to_robot_mode(), {"ok": True, "mode": "robot"})[1],
            "expand": lambda: (self.overlay.to_expanded(False), True)[1],
            "minimize": lambda: (self.overlay.to_compact(), True)[1],
            "hide_mascot": lambda: {"ok": True, "hidden": True},
        }
        fn = handlers.get(method)
        if fn is None:
            raise KeyError(f"Unknown shell RPC method: {method}")
        return fn(*list(args or ()))

    def handle_request(self, req: Dict[str, Any]) -> Dict[str, Any]:
        req_id = str(req.get("id") or uuid.uuid4())
        method = str(req.get("method") or "")
        args = req.get("args") if isinstance(req.get("args"), list) else []
        try:
            result = self.dispatch(method, args)
            return {"id": req_id, "ok": True, "result": result}
        except Exception as exc:
            return {"id": req_id, "ok": False, "error": redact(str(exc))}

    def serve_stdio(self, stdin=None, stdout=None) -> None:
        set_log_to_stderr(True)
        in_stream = stdin or sys.stdin
        if stdout is not None:
            self._out_stream = stdout
        log("shell-rpc sidecar ready")
        while True:
            raw = in_stream.readline()
            if not raw:
                break
            line = raw.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                resp = self.handle_request(req)
            except Exception as exc:
                resp = {"id": "", "ok": False, "error": redact(str(exc))}
            self._write_line(resp)
