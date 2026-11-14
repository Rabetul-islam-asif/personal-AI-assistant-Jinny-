"""Project Jini core configuration and environment loader."""

import json
import os

# Directory anchors
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASSETS = os.path.join(BASE_DIR, "assets")
TTS_CACHE = os.path.join(BASE_DIR, "tts_cache")
os.makedirs(TTS_CACHE, exist_ok=True)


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


_load_env_fallback()

CONFIG = {
    "voice": "bn-BD-PradeepNeural",   # the character's voice (unchanged from V1)
    "rate": "+4%",
    "model": "gemini-3.5-flash-lite",
    "window": {"w": 470, "h": 620, "margin": 36},
    "compact_window": {"w": 86, "h": 86, "margin": 36},
    "robot_window": {"w": 105, "h": 130, "margin": 36},
    "default_mode": "expanded",        # "compact" (Siri Orb) | "expanded" (Full Genie) | "robot"
    "active_avatar": "genie",          # "genie" | "robot" | "orb"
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
}

# Optional user overrides via config.json (deep merge, top-level keys only)
_CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
if os.path.exists(_CONFIG_PATH):
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as _cf:
            _overrides = json.load(_cf)
        if isinstance(_overrides, dict):
            for _k, _v in _overrides.items():
                if isinstance(_v, dict) and isinstance(CONFIG.get(_k), dict):
                    CONFIG[_k].update(_v)
                else:
                    CONFIG[_k] = _v
    except Exception:
        pass


def save_config_file(updates: dict) -> bool:
    """Atomic update of in-memory CONFIG and persistence to config.json."""
    if not isinstance(updates, dict):
        return False
    try:
        for k, v in updates.items():
            if isinstance(v, dict) and isinstance(CONFIG.get(k), dict):
                CONFIG[k].update(v)
            else:
                CONFIG[k] = v

        current_disk = {}
        if os.path.exists(_CONFIG_PATH):
            try:
                with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                    current_disk = json.load(f)
            except Exception:
                current_disk = {}

        for k, v in updates.items():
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

# Character's lines
L = {
    "greeting": "হুকুম করুন আকা! চেরাগের জ্বীন আপনার সেবায় হাজির। বলুন আজ আমার মালিকের জন্য কী করতে হবে?",
    "farewell": "যে হুকুম আকা, আমি চেরাগের ভেতর বিশ্রাম নিচ্ছি। দরকার হলেই শুধু ডাকবেন—এক ফুৎকারে হাজির হব!",
    "confirm": "আসলেই করব, আকা? আপনি শুধু মুখে 'হ্যাঁ' বলুন, এক চুটকিতে করে দিচ্ছি!",
    "cancelled": "যে হুকুম আকা! আপনার কথার ওপরে তো কোনো কথা নেই, বাতিল করে দিলাম।",
    "not_understood": "মাফ করবেন আকা, জিনির কানে ঠিকমতো পৌঁছায়নি। দয়া করে আরেকবার বলুন না?",
    "sorry": "দুঃখিত আকা, জিনির জাদুমন্ত্রে একটু জট লেগেছে। একটু পরে আমাকে আবার হুকুম করুন।",
    "offline": "মাফ করবেন আকা, জাদুকরী ইন্টারনেটের তার ছিঁড়ে গেছে! একটু কানেকশনটা দেখে নিন না?",
    "thinking_hint": "একটু জাদুমন্ত্র দিয়ে ঘেঁটে দেখছি, আকা...",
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
