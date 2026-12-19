"""Project Jini core configuration and environment loader."""

import json
import os

# Directory anchors
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASSETS = os.path.join(BASE_DIR, "assets")
TTS_CACHE = os.path.join(BASE_DIR, "tts_cache")
os.makedirs(TTS_CACHE, exist_ok=True)


from jini.core.secrets import load_dpapi_secrets, store_dpapi_secrets


def _dpapi_secrets_path() -> str:
    return os.path.join(BASE_DIR, "data", "secrets.dpapi.json")


def _load_env_fallback():
    keys_to_load = ["GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "XAI_API_KEY"]
    for env_file in [
        os.path.join(BASE_DIR, ".env"),
        os.path.join(os.path.dirname(BASE_DIR), ".env"),
        os.path.join(os.path.dirname(os.path.dirname(BASE_DIR)), ".env")
    ]:
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        for k in keys_to_load:
                            if not os.environ.get(k) and line.startswith(f"{k}="):
                                os.environ[k] = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass


# Precedence: exported env vars > DPAPI encrypted store > legacy plaintext .env
try:
    load_dpapi_secrets(path=_dpapi_secrets_path(), override=False)
except Exception:
    pass
_load_env_fallback()

CONFIG = {
    "voice": "bn-BD-PradeepNeural",   # the character's voice (unchanged from V1)
    "rate": "+4%",
    "model": "gemini-3.5-flash-lite",
    "window": {"w": 470, "h": 620, "margin": 36},
    "compact_window": {"w": 86, "h": 86, "margin": 36},
    "robot_window": {"w": 220, "h": 260, "margin": 36},
    "default_mode": "expanded",        # "compact" (Siri Orb) | "expanded" (Full Genie) | "robot"
    "active_avatar": "genie",          # "genie" | "robot" | "orb"
    "robot_renderer": "3d",            # "3d" | "svg"
    "robot_blinking": True,
    "robot_hover": True,
    "robot_scale": 1.0,
    "accent_color": "#00f0ff",
    "always_on_top": True,
    "temperature": 0.7,
    "system_style": "genie",
    "volume": 1.0,
    "pitch": "+0Hz",
    "sound_effects": True,
    "launch_on_startup": False,
    "visible_at_boot": True,          # Always visible: Siri Orb in standby
    "boot_hint": True,
    "hotkey": "ctrl+alt+j",
    "wake_mode": "auto",              # auto | local | cloud
    "custom_wake_model": os.path.join(BASE_DIR, "models", "hey_jini.onnx"),
    "wake_threshold": 0.5,
    "command_max_s": 9,
    "history_turns": 10,
    # ---- Modernization Engine Flags ---------------------------------------
    "voice_pipeline": "modular",       # "legacy" | "modular" | "live"
    "stt_engine": "auto",              # "auto" (groq -> google -> gemini) | "groq" | "google"
    "groq_stt_model": "whisper-large-v3-turbo",
    "vad_mode": "auto",                # "auto" (silero -> rms) | "silero" | "rms"
    "tts_mode": "clause_pipelined",    # "clause_pipelined" | "file_cached"
    "memory_enabled": True,            # SQLite profile facts & conversation FTS
    "memory_db": os.path.join(BASE_DIR, "data", "memory.db"),
    "memory_facts_limit": 15,
    "microphone": "default",
    # ---- Computer-Use & Safety Flags ---------------------------------------
    "execution_mode": "background",    # "dry-run" | "background" | "drive" | "guide"
    "drive_consent": False,
    "capture_exclude_hud": True,
    "capture_exclude_fallback_hide": True,
    "visualize_actions": True,
    "cursor_style": "rounded_black",
    "driver_backend": "auto",          # "auto" | "rust" | "python"
    "driver_prewarm": True,
    "driver_enable_hooks": True,
    "confirm_timeout_s": 30,
    "computer_use_max_steps": 20,
    "computer_use_timeout_s": 90.0,
    "verify_os_enabled": True,
    "decider_backend": "local",        # "local" | "structured"
    "computer_use_log": os.path.join(BASE_DIR, "logs", "computer_use.jsonl"),
    "app_notes_enabled": True,
    "routines_enabled": True,
    "stt_early": "auto",               # "auto" (local STT only) | "on" | "off"
    "whisper_local_url": "http://127.0.0.1:8178/inference",
    "onnx_asr_model": "whisper-base",
    "echo_gate_enabled": True,
    "live_model": "gemini-2.5-flash-native-audio-preview-09-2025",
    "live_video_fps": 1.0,
    "double_space_live_toggle": False,
    "local_ocr_enabled": True,
    "pointer_grounder_backend": "auto",  # "none" | "auto" | "dexter" | "openai-grounding" | "gemini-flash-point"
    "pointer_grounder_url": "",
    "pointer_grounder_model": "gemini-3.5-flash",
    "pointer_grounder_jpeg_quality": 50,
    "pointer_grounder_max_edge": 1280,
    "mcp_servers": {},
}

_SECRET_CONFIG_KEYS = {
    "gemini_api_key",
    "groq_api_key",
    "openrouter_api_key",
    "xai_api_key",
    "openai_api_key",
    "anthropic_api_key",
    "deepseek_api_key",
    "mcp_bearer_token",
    "driver_token",
    "api_key",
    "telegram_bot_token",
    "email_password",
}


def _is_secret_config_key(key: str) -> bool:
    kl = str(key).strip().lower()
    return kl in _SECRET_CONFIG_KEYS or kl.endswith(("_api_key", "_secret", "_password", "_token"))


_RETIRED_GEMINI_MODELS = {
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-flash": "gemini-3.5-flash",
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-exp": "gemini-3.5-flash-lite",
}

# Optional user overrides via config.json (deep merge, top-level keys only)
_CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
if os.path.exists(_CONFIG_PATH):
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as _cf:
            _overrides = json.load(_cf)
        if isinstance(_overrides, dict):
            for _k, _v in _overrides.items():
                if _is_secret_config_key(_k):
                    continue
                if _k == "model" and isinstance(_v, str) and _v in _RETIRED_GEMINI_MODELS:
                    _v = _RETIRED_GEMINI_MODELS[_v]
                if isinstance(_v, dict) and isinstance(CONFIG.get(_k), dict):
                    CONFIG[_k].update(_v)
                else:
                    CONFIG[_k] = _v
    except Exception:
        pass


def save_config_file(updates: dict) -> bool:
    """Atomic update of in-memory CONFIG and persistence to config.json (excluding secrets)."""
    if not isinstance(updates, dict):
        return False
    safe_updates = {k: v for k, v in updates.items() if not _is_secret_config_key(k)}
    if not safe_updates:
        return True
    try:
        for k, v in safe_updates.items():
            if isinstance(v, dict) and isinstance(CONFIG.get(k), dict):
                CONFIG[k].update(v)
            else:
                CONFIG[k] = v

        current_disk = {}
        if os.path.exists(_CONFIG_PATH):
            try:
                with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                    raw_disk = json.load(f)
                if isinstance(raw_disk, dict):
                    current_disk = {k: v for k, v in raw_disk.items() if not _is_secret_config_key(k)}
            except Exception:
                current_disk = {}

        for k, v in safe_updates.items():
            if isinstance(v, dict) and isinstance(current_disk.get(k), dict):
                current_disk[k].update(v)
            else:
                current_disk[k] = v

        tmp_path = _CONFIG_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(current_disk, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, _CONFIG_PATH)
        return True
    except Exception:
        return False


def save_env_secrets(env_updates: dict) -> bool:
    """Update os.environ and persist secrets via Windows DPAPI (falling back to .env if unavailable)."""
    if not isinstance(env_updates, dict) or not env_updates:
        return True
    clean_updates = {
        str(k).strip(): str(v).strip()
        for k, v in env_updates.items()
        if k and isinstance(v, str) and v.strip()
    }
    if not clean_updates:
        return True
    for k, v in clean_updates.items():
        os.environ[k] = v
    if store_dpapi_secrets(clean_updates, path=_dpapi_secrets_path()):
        return True
    env_path = os.path.join(BASE_DIR, ".env")
    try:
        existing_lines = []
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                existing_lines = f.read().splitlines()
        remaining = dict(clean_updates)
        new_lines = []
        for line in existing_lines:
            matched = False
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key_part = stripped.split("=", 1)[0].strip()
                if key_part in remaining:
                    new_lines.append(f"{key_part}={remaining.pop(key_part)}")
                    matched = True
            if not matched:
                new_lines.append(line)
        for k, v in remaining.items():
            new_lines.append(f"{k}={v}")
        tmp_path = env_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines) + "\n")
        os.replace(tmp_path, env_path)
        return True
    except Exception:
        return False

# Character's lines
L = {
    "greeting": "হুকুম করো আকা! চেরাগের জ্বীন তোমার জিনি এক চুটকিতে হাজির—বলো আজ আমার মালিকের জন্য কী জাদু দেখাব?",
    "farewell": "যে হুকুম আকা, তোমার জিনি এখন চেরাগের ভেতর একটু বিশ্রাম নিচ্ছে। দরকার হলেই শুধু ডাক দেবে—এক ফুৎকারে হাজির হয়ে যাব!",
    "confirm": "এটা আসলেই করব তো আকা? তুমি শুধু মুখে 'হ্যাঁ' বলো, তোমার জিনি এক চুটকিতে তামিল করছে!",
    "cancelled": "যে হুকুম আকা! আমার মালিকের কথার ওপরে তো আর কোনো কথা চলে না, এক্ষুনি বাতিল করে দিলাম।",
    "not_understood": "মাফ করো আকা, তোমার জিনির কানে কথাটা ঠিকমতো পৌঁছায়নি। আরেকবার একটু বলবে কি?",
    "sorry": "দুঃখিত আকা, জিনির জাদুমন্ত্রে হঠাৎ একটু জট লেগে গেছে! একটু পরেই আবার হুকুম করো না?",
    "offline": "হায় হায় আকা, জাদুকরী ইন্টারনেটের তারটা বোধহয় ছিঁড়ে গেছে! কানেকশনটা একটু দেখে নেবে কি?",
    "thinking_hint": "চেরাগের জাদু দিয়ে একটু খুঁজে দেখছি, আকা...",
}
PREWARM = list(L.values())

YES_WORDS = {
    "হ্যাঁ", "হা", "হ্যা", "ha", "haa", "haan", "han", "yes", "yeah",
    "yep", "ok", "okay", "ঠিক", "ঠিক আছে", "acha", "achcha"
}
EXIT_PHRASES = [
    "bye", "goodbye", "tata", "ekhon jao", "jini jao", "jao jini",
    "accha jao", "যাও", "এখন যাও", "বিদায়"
]
