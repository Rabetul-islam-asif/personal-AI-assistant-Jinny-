"""Shared settings validation, Skydive preset activation, and diagnostics across pywebview & Tauri."""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, Dict, Optional

from jini.audio.live_audio import (
    notify_execution_mode_changed,
    notify_voice_pipeline_reload,
    should_reload_voice_pipeline,
)
from jini.core.config import CONFIG, _is_secret_config_key
from jini.core.redact import redact
from jini.safety.modes import ExecutionMode, ModeManager

try:
    import websockets as _websockets
except Exception:
    _websockets = None

VALID_VOICE_PIPELINES = frozenset({"legacy", "modular", "live"})
VALID_GROUNDER_BACKENDS = frozenset(
    {"auto", "dexter", "openai-grounding", "gemini-flash-point", "none"}
)
SKYDIVE_PRIVACY_DISCLOSURE = (
    "Streams HUD-excluded desktop frames & audio to your chosen model; "
    "mouse moves stop immediately on double-Esc or touching the mouse."
)

_SECRET_FIELD_TO_ENV: Dict[str, str] = {
    "gemini_api_key": "GEMINI_API_KEY",
    "groq_api_key": "GROQ_API_KEY",
    "openrouter_api_key": "OPENROUTER_API_KEY",
    "xai_api_key": "XAI_API_KEY",
}


def keys_configured_snapshot() -> Dict[str, bool]:
    """Return boolean configuration status for API keys without ever returning secrets."""
    return {
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
        "groq": bool(os.environ.get("GROQ_API_KEY")),
        "openrouter": bool(os.environ.get("OPENROUTER_API_KEY")),
        "xai": bool(os.environ.get("XAI_API_KEY")),
    }


def is_live_session_ready() -> bool:
    """Return True when Gemini Live WebSocket prerequisites are present locally."""
    return _websockets is not None and bool(os.environ.get("GEMINI_API_KEY", "").strip())


def probe_driver_runtime(
    find_rust_bin_fn: Optional[Callable[[], Optional[str]]] = None,
) -> Dict[str, Any]:
    """Probe active or available DesktopDriver backend & hook readiness without spawning processes."""
    for mod_name in ("jini_assistant", "__main__"):
        mod = sys.modules.get(mod_name)
        drv = getattr(mod, "_desktop_driver", None) if mod is not None else None
        if drv is not None and hasattr(drv, "capabilities"):
            try:
                caps = drv.capabilities()
                return {
                    "driver_backend": str(getattr(caps, "backend", "python") or "python"),
                    "driver_available": True,
                    "hooks_available": bool(getattr(caps, "hooks_available", False)),
                }
            except Exception:
                pass

    rust_bin = find_rust_bin_fn() if callable(find_rust_bin_fn) else None
    pref = str(CONFIG.get("driver_backend", "auto") or "auto").strip().lower()
    use_rust = bool(rust_bin) and pref != "python"
    return {
        "driver_backend": "rust" if use_rust else "python",
        "driver_available": bool(rust_bin or sys.platform == "win32"),
        "hooks_available": bool(
            use_rust and CONFIG.get("driver_enable_hooks", True) and sys.platform == "win32"
        ),
    }


def build_settings_response(
    *,
    mode_manager: ModeManager,
    list_mics_fn: Callable[[], Any],
    shell_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Return unified settings schema consumed by both pywebview and Tauri frontends."""
    try:
        microphones = list(list_mics_fn() or [])
    except Exception:
        microphones = []
    if shell_name is None and not microphones:
        microphones = ["Default System Microphone"]

    cfg_copy: Dict[str, Any] = {
        k: v for k, v in CONFIG.items() if not _is_secret_config_key(k)
    }
    cfg_copy.setdefault("voice_pipeline", "modular")
    cfg_copy.setdefault("live_model", "gemini-2.5-flash-native-audio-preview-09-2025")
    cfg_copy.setdefault("live_video_fps", 1.0)
    cfg_copy.setdefault("double_space_live_toggle", False)
    cfg_copy.setdefault("pointer_grounder_backend", "auto")
    cfg_copy.setdefault("pointer_grounder_url", "")
    cfg_copy.setdefault("pointer_grounder_model", "gemini-3.5-flash")
    cfg_copy["execution_mode"] = mode_manager.mode.value
    cfg_copy["drive_consent"] = mode_manager.drive_consent

    payload: Dict[str, Any] = {
        "config": cfg_copy,
        "microphones": microphones,
        "execution_mode": mode_manager.mode.value,
        "drive_consent": mode_manager.drive_consent,
        "skydive_active": bool(
            mode_manager.mode == ExecutionMode.DRIVE and mode_manager.drive_consent
        ),
        "live_ready": is_live_session_ready(),
        "keys_configured": keys_configured_snapshot(),
    }
    if shell_name:
        payload["shell"] = shell_name
    return payload


def _validate_updates(
    updates: Dict[str, Any],
    *,
    has_hotkey_fn: Callable[[], bool],
    reload_hotkey_fn: Callable[[str], Any],
    mode_manager: ModeManager,
) -> tuple[Optional[ExecutionMode], Optional[str]]:
    if "hotkey" in updates:
        new_hk = str(updates["hotkey"] or "").strip().lower()
        if not new_hk:
            return None, "Hotkey cannot be empty"
        prev_hk = str(CONFIG.get("hotkey", "")).strip().lower()
        if has_hotkey_fn() and new_hk != prev_hk:
            ok_hk, err_hk = reload_hotkey_fn(new_hk)
            if not ok_hk:
                return None, f"Invalid hotkey '{new_hk}': {err_hk}"
        updates["hotkey"] = new_hk

    if "robot_scale" in updates:
        try:
            rs = float(updates["robot_scale"])
        except Exception:
            rs = 1.0
        updates["robot_scale"] = round(max(0.65, min(2.0, rs)), 2)

    if "voice_pipeline" in updates:
        vp = str(updates["voice_pipeline"] or "").strip().lower()
        if vp not in VALID_VOICE_PIPELINES:
            return None, f"Invalid voice_pipeline {vp!r}; expected one of {sorted(VALID_VOICE_PIPELINES)}"
        updates["voice_pipeline"] = vp

    if "live_model" in updates:
        lm = str(updates["live_model"] or "").strip()
        if not lm:
            lm = "gemini-2.5-flash-native-audio-preview-09-2025"
        updates["live_model"] = lm

    if "live_video_fps" in updates:
        try:
            fps = float(updates["live_video_fps"])
        except Exception:
            return None, "live_video_fps must be numeric"
        updates["live_video_fps"] = round(max(0.2, min(5.0, fps)), 2)

    if "double_space_live_toggle" in updates:
        updates["double_space_live_toggle"] = bool(updates["double_space_live_toggle"])

    if "pointer_grounder_backend" in updates:
        gb = str(updates["pointer_grounder_backend"] or "").strip().lower()
        if gb not in VALID_GROUNDER_BACKENDS:
            return (
                None,
                f"Invalid pointer_grounder_backend {gb!r}; expected one of {sorted(VALID_GROUNDER_BACKENDS)}",
            )
        updates["pointer_grounder_backend"] = gb

    if "pointer_grounder_url" in updates:
        url = str(updates["pointer_grounder_url"] or "").strip()
        if url and not (url.startswith("http://") or url.startswith("https://")):
            return None, "pointer_grounder_url must start with http:// or https://"
        updates["pointer_grounder_url"] = url

    if "pointer_grounder_model" in updates:
        gm = str(updates["pointer_grounder_model"] or "").strip()
        updates["pointer_grounder_model"] = gm or "gemini-3.5-flash"

    updated_mode: Optional[ExecutionMode] = None
    if "execution_mode" in updates or "drive_consent" in updates:
        if "drive_consent" in updates and not bool(updates["drive_consent"]) and "execution_mode" not in updates:
            mode_manager.set_drive_consent(False)
            updated_mode = mode_manager.mode
        else:
            target_mode = (
                ModeManager.parse_mode(updates["execution_mode"])
                if "execution_mode" in updates
                else mode_manager.mode
            )
            grant: Optional[bool] = (
                bool(updates["drive_consent"]) if "drive_consent" in updates else None
            )
            updated_mode = mode_manager.set_mode(target_mode, grant_drive_consent=grant)
        updates["execution_mode"] = updated_mode.value
        updates["drive_consent"] = mode_manager.drive_consent

    return updated_mode, None


def process_save_settings(
    settings_data: Any,
    *,
    mode_manager: ModeManager,
    has_hotkey_fn: Callable[[], bool],
    reload_hotkey_fn: Callable[[str], Any],
    save_config_fn: Callable[[Dict[str, Any]], bool],
    save_env_fn: Callable[[Dict[str, str]], bool],
    sync_ui_mode_fn: Callable[[str, bool], None],
    after_save_fn: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Validate, persist, and hot-reload settings identically for pywebview & Tauri."""
    if isinstance(settings_data, str):
        updates = dict(json.loads(settings_data))
    elif isinstance(settings_data, dict):
        updates = dict(settings_data)
    else:
        return {"success": False, "error": "Invalid format"}

    mode_changed, err = _validate_updates(
        updates,
        has_hotkey_fn=has_hotkey_fn,
        reload_hotkey_fn=reload_hotkey_fn,
        mode_manager=mode_manager,
    )
    if err:
        return {"success": False, "error": err}

    env_updates: Dict[str, str] = {}
    for cfg_key, env_key in _SECRET_FIELD_TO_ENV.items():
        val = updates.pop(cfg_key, None)
        if isinstance(val, str) and val.strip():
            env_updates[env_key] = val.strip()

    env_ok = save_env_fn(env_updates) if env_updates else True
    cfg_ok = save_config_fn(updates) if updates else True

    if after_save_fn is not None and cfg_ok:
        after_save_fn(updates)

    if mode_changed is not None:
        sync_ui_mode_fn(mode_changed.value, False)
        notify_execution_mode_changed(mode_changed)

    if cfg_ok and env_ok and should_reload_voice_pipeline(updates, env_updates):
        notify_voice_pipeline_reload()

    return {
        "success": bool(env_ok and cfg_ok),
        "keys_configured": keys_configured_snapshot(),
        "execution_mode": mode_manager.mode.value,
        "drive_consent": mode_manager.drive_consent,
        "skydive_active": bool(
            mode_manager.mode == ExecutionMode.DRIVE and mode_manager.drive_consent
        ),
        "_updates": updates,
        "_env_keys": list(env_updates.keys()),
    }


def apply_mode_transition(
    mode: str,
    *,
    drive_consent: bool = False,
    mode_manager: ModeManager,
    save_config_fn: Callable[[Dict[str, Any]], bool],
    sync_ui_mode_fn: Callable[[str, bool], None],
) -> Dict[str, Any]:
    """Unified execution mode setter keeping config, HUD pill, and LiveSession synced."""
    grant = True if drive_consent else None
    updated = mode_manager.set_mode(mode, grant_drive_consent=grant)
    save_config_fn(
        {
            "execution_mode": updated.value,
            "drive_consent": mode_manager.drive_consent,
        }
    )
    sync_ui_mode_fn(updated.value, False)
    notify_execution_mode_changed(updated)
    return {
        "ok": True,
        "mode": updated.value,
        "drive_consent": mode_manager.drive_consent,
    }


def apply_skydive_preset(
    *,
    enable: bool = True,
    confirmed: bool = False,
    confirm_id: Optional[str] = None,
    source: str = "local_hud",
    synthetic: bool = False,
    mode_manager: ModeManager,
    confirm_registry: Any,
    save_config_fn: Callable[[Dict[str, Any]], bool],
    sync_ui_mode_fn: Callable[[str, bool], None],
    find_rust_bin_fn: Optional[Callable[[], Optional[str]]] = None,
    show_confirm_fn: Optional[Callable[[Any], None]] = None,
) -> Dict[str, Any]:
    """One-shot Skydive Mode toggle with local prerequisite & opt-in checks."""
    if synthetic or str(source or "") not in ("local_hud", "local_cli", "local_voice"):
        return {
            "ok": False,
            "error": "Skydive preset requires local user confirmation",
            "mode": mode_manager.mode.value,
            "drive_consent": mode_manager.drive_consent,
        }

    driver_info = probe_driver_runtime(find_rust_bin_fn)
    live_ready = is_live_session_ready()

    if not enable:
        updated = mode_manager.set_mode(ExecutionMode.BACKGROUND)
        updates = {
            "execution_mode": updated.value,
            "voice_pipeline": "modular",
        }
        save_config_fn(updates)
        sync_ui_mode_fn(updated.value, False)
        notify_execution_mode_changed(updated)
        notify_voice_pipeline_reload()
        return {
            "ok": True,
            "enabled": False,
            "mode": updated.value,
            "drive_consent": mode_manager.drive_consent,
            "voice_pipeline": "modular",
            "live_ready": live_ready,
            "driver_backend": driver_info["driver_backend"],
            "hooks_available": driver_info["hooks_available"],
            "disclosure": SKYDIVE_PRIVACY_DISCLOSURE,
            "readiness_note": "Skydive Mode off: Background mode + modular voice active.",
        }

    if not driver_info["driver_available"]:
        return {
            "ok": False,
            "error": "Desktop driver unavailable on this platform.",
            "mode": mode_manager.mode.value,
            "drive_consent": mode_manager.drive_consent,
        }

    has_model_or_grounder = bool(
        os.environ.get("GEMINI_API_KEY", "").strip()
        or str(CONFIG.get("pointer_grounder_url", "") or "").strip()
        or os.environ.get("OPENROUTER_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
    )
    if not has_model_or_grounder:
        return {
            "ok": False,
            "needs_setup": True,
            "error": "Configure GEMINI_API_KEY or Pointer Grounder URL first to enable Skydive Mode.",
            "mode": mode_manager.mode.value,
            "drive_consent": mode_manager.drive_consent,
        }

    if not mode_manager.drive_consent:
        if confirm_id:
            res = (
                confirm_registry.get_resolution(confirm_id)
                if hasattr(confirm_registry, "get_resolution")
                else confirm_registry.wait_for(confirm_id, timeout_s=0.05)
            )
            if (
                res is None
                or not res.approved
                or getattr(res, "source", None) not in ("local_hud", "local_cli", "local_voice")
            ):
                return {
                    "ok": False,
                    "requires_confirmation": True,
                    "confirm_id": confirm_id,
                    "disclosure": SKYDIVE_PRIVACY_DISCLOSURE,
                    "error": "Pending local confirmation approval.",
                    "mode": mode_manager.mode.value,
                    "drive_consent": False,
                }
        elif not confirmed:
            pending = confirm_registry.create(
                summary="Enable Skydive Mode (Drive mouse control + Live audio/vision)?",
                tier=2,
                reason=SKYDIVE_PRIVACY_DISCLOSURE,
                action_repr="enable_skydive_preset drive",
            )
            if show_confirm_fn is not None:
                try:
                    show_confirm_fn(pending)
                except Exception:
                    pass
            return {
                "ok": False,
                "requires_confirmation": True,
                "confirm_id": pending.confirm_id,
                "disclosure": SKYDIVE_PRIVACY_DISCLOSURE,
                "mode": mode_manager.mode.value,
                "drive_consent": False,
            }
        else:
            audit_item = confirm_registry.create(
                summary="Enable Skydive Mode (Drive mouse control + Live audio/vision)",
                tier=2,
                reason=SKYDIVE_PRIVACY_DISCLOSURE,
                action_repr="enable_skydive_preset drive",
            )
            confirm_registry.resolve(
                audit_item.confirm_id,
                True,
                source=source,
                synthetic=False,
            )

    target_pipeline = "live" if live_ready else "modular"
    updated = mode_manager.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)
    save_config_fn(
        {
            "execution_mode": updated.value,
            "drive_consent": True,
            "voice_pipeline": target_pipeline,
        }
    )
    sync_ui_mode_fn(updated.value, False)
    notify_execution_mode_changed(updated)
    notify_voice_pipeline_reload()

    readiness_note = (
        "Skydive Mode active: Drive mouse control + Gemini Live 24 kHz voice & 1 fps vision."
        if live_ready
        else "Drive mouse control active with instant modular voice (add GEMINI_API_KEY to enable Gemini Live)."
    )
    return {
        "ok": True,
        "enabled": True,
        "mode": updated.value,
        "drive_consent": True,
        "voice_pipeline": target_pipeline,
        "live_ready": live_ready,
        "driver_backend": driver_info["driver_backend"],
        "hooks_available": driver_info["hooks_available"],
        "disclosure": SKYDIVE_PRIVACY_DISCLOSURE,
        "readiness_note": readiness_note,
    }


def build_diagnostics_payload(
    *,
    mode_manager: ModeManager,
    list_mics_fn: Callable[[], Any],
    resolve_mic_fn: Callable[[str], Optional[int]],
    has_hotkey_fn: Callable[[], bool],
    find_rust_bin_fn: Callable[[], Optional[str]],
    probe_capture_excl_fn: Callable[[], bool],
    shell_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Run unified desktop, audio, Live API, and grounder diagnostics."""
    selected_mic = str(CONFIG.get("microphone", "default") or "default")
    driver_info = probe_driver_runtime(find_rust_bin_fn)
    keys = keys_configured_snapshot()
    results: Dict[str, Any] = {
        "mic": False,
        "mic_count": 0,
        "selected_mic": selected_mic,
        "selected_mic_ok": False,
        "gemini": keys["gemini"],
        "groq": keys["groq"],
        "openrouter": keys["openrouter"],
        "xai": keys["xai"],
        "audio_out": True,
        "active_model": CONFIG.get("model", "gemini-3.5-flash-lite"),
        "stt_engine": CONFIG.get("stt_engine", "groq"),
        "hotkey": CONFIG.get("hotkey", "ctrl+alt+j"),
        "hotkey_active": has_hotkey_fn(),
        "execution_mode": mode_manager.mode.value,
        "drive_consent": mode_manager.drive_consent,
        "capture_excluded": probe_capture_excl_fn(),
        "driver_backend": driver_info["driver_backend"],
        "driver_available": driver_info["driver_available"],
        "hooks_available": driver_info["hooks_available"],
        "voice_pipeline": str(CONFIG.get("voice_pipeline", "modular") or "modular").strip().lower(),
        "live_ready": is_live_session_ready(),
        "grounder_backend": str(
            CONFIG.get("pointer_grounder_backend", "auto") or "auto"
        ).strip().lower(),
        "skydive_active": bool(
            mode_manager.mode == ExecutionMode.DRIVE and mode_manager.drive_consent
        ),
    }
    if shell_name:
        results["shell"] = shell_name
    try:
        mics = list(list_mics_fn() or [])
        results["mic"] = len(mics) > 0
        results["mic_count"] = len(mics)
        results["selected_mic_ok"] = (
            (selected_mic == "default" and len(mics) > 0)
            or (resolve_mic_fn(selected_mic) is not None)
        )
    except Exception:
        results["mic"] = False
    return results


def sanitize_error(exc: Exception) -> str:
    return redact(str(exc))
