"""End-to-end verification tests for all Jini Settings options and controls."""

import os
import re
import sys
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


def _patch_brain_attr(monkeypatch, engine_mod, attr, value):
    """Patch attribute on engine_mod and jini_assistant facade if loaded."""
    monkeypatch.setattr(engine_mod, attr, value)
    facade = sys.modules.get("jini_assistant")
    if facade is not None and hasattr(facade, attr):
        monkeypatch.setattr(facade, attr, value)


@pytest.fixture
def isolated_config(monkeypatch, tmp_path):
    """Snapshot CONFIG and redirect config.json/.env writes to tmp_path."""
    import json

    from jini.core import config as cfg_mod

    snap = json.loads(json.dumps(cfg_mod.CONFIG))
    monkeypatch.setattr(cfg_mod, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(cfg_mod, "_CONFIG_PATH", str(tmp_path / "config.json"))
    yield cfg_mod
    cfg_mod.CONFIG.clear()
    cfg_mod.CONFIG.update(snap)


def test_temperature_zero_and_style_and_model_in_brain(monkeypatch):
    """Temperature=0.0, system_style, and explicit model selection propagate to LLM calls."""
    from jini.brain import engine as engine_mod
    from jini.core.config import CONFIG

    monkeypatch.setenv("GEMINI_API_KEY", "test-gem-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setitem(CONFIG, "temperature", 0.0)
    monkeypatch.setitem(CONFIG, "system_style", "professional")
    monkeypatch.setitem(CONFIG, "model", "groq:llama-3.1-8b-instant")

    captured = {}

    class DummyMM:
        def is_groq_available(self):
            return True

        def is_openrouter_available(self):
            return False

        def generate(
            self,
            prompt,
            task=None,
            system_instruction="",
            history=None,
            temperature=None,
            preferred_provider=None,
            preferred_model=None,
        ):
            captured["prompt"] = prompt
            captured["system_instruction"] = system_instruction
            captured["temperature"] = temperature
            captured["preferred_provider"] = preferred_provider
            captured["preferred_model"] = preferred_model
            return {"status": "success", "text": "Professional reply"}

    _patch_brain_attr(monkeypatch, engine_mod, "model_manager", DummyMM())
    _patch_brain_attr(monkeypatch, engine_mod, "parse_offline_intent", lambda _t: None)

    brain = engine_mod.Brain(tools={}, tool_functions={}, on_state=None)
    reply = brain.ask("Explain distributed consensus briefly", speak=lambda _t: None, listen_once=lambda: None)

    assert reply == "Professional reply"
    assert captured["temperature"] == 0.0
    assert captured["preferred_provider"] == "groq"
    assert captured["preferred_model"] == "llama-3.1-8b-instant"
    assert "professional Bengali" in captured["system_instruction"]


def test_brain_gemini_explicit_model_and_tech_style(monkeypatch):
    """Selecting gemini-3.5-flash + tech style calls Gemini directly with configured temperature."""
    from jini.brain import engine as engine_mod
    from jini.core.config import CONFIG

    monkeypatch.setenv("GEMINI_API_KEY", "test-gem-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setitem(CONFIG, "model", "gemini-3.5-flash")
    monkeypatch.setitem(CONFIG, "temperature", 0.25)
    monkeypatch.setitem(CONFIG, "system_style", "tech")

    call_log = {}

    class DummyModels:
        def generate_content(self, model=None, contents=None, config=None):
            call_log["model"] = model
            call_log["config"] = config
            part = SimpleNamespace(text="Tech reply!", function_call=None)
            cand = SimpleNamespace(content=SimpleNamespace(parts=[part]))
            return SimpleNamespace(candidates=[cand], text="Tech reply!")

    dummy_client = SimpleNamespace(models=DummyModels())
    _patch_brain_attr(monkeypatch, engine_mod, "genai_client", lambda: dummy_client)
    _patch_brain_attr(monkeypatch, engine_mod, "parse_offline_intent", lambda _t: None)
    monkeypatch.setattr(engine_mod, "genai", SimpleNamespace(__name__="google.genai"))

    brain = engine_mod.Brain(tools={}, tool_functions={}, on_state=None)
    reply = brain.ask("Explain async await", speak=lambda _t: None, listen_once=lambda: None)

    assert reply == "Tech reply!"
    assert call_log["model"] == "gemini-3.5-flash"
    assert getattr(call_log["config"], "temperature", None) == 0.25
    assert "Bangladeshi CSE tech companion" in getattr(call_log["config"], "system_instruction", "")


def test_brain_available_and_groq_only_fallback(monkeypatch):
    """brain_available() supports Groq/OpenRouter without GEMINI_API_KEY and tool loop falls back safely."""
    from jini.brain import client as client_mod
    from jini.brain import engine as engine_mod
    from jini.core.config import CONFIG

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert client_mod.genai_client() is None
    assert client_mod.brain_available() is False

    monkeypatch.setenv("GROQ_API_KEY", "test-groq-only")
    assert client_mod.brain_available() is True

    class DummyMM:
        def is_groq_available(self):
            return True

        def is_openrouter_available(self):
            return False

        def generate(self, *_args, **kwargs):
            return {"status": "success", "text": "Groq fallback reply", "temp": kwargs.get("temperature")}

    monkeypatch.setitem(CONFIG, "model", "gemini-3.5-flash")
    _patch_brain_attr(monkeypatch, engine_mod, "model_manager", DummyMM())
    _patch_brain_attr(monkeypatch, engine_mod, "parse_offline_intent", lambda _t: None)

    brain = engine_mod.Brain(tools={"dummy": lambda: "ok"}, tool_functions=[lambda: "ok"], on_state=None)
    # Prompt includes a tool-hint word so it enters the Gemini tool loop, sees no Gemini key, and falls back to ModelManager.
    reply = brain.ask("please remember that I drink tea", speak=lambda _t: None, listen_once=lambda: None)
    assert reply == "Groq fallback reply"


def test_microphone_filtering_resolution_and_worker_open(monkeypatch):
    """list_input_microphones excludes output-only devices and preserves original PyAudio device indices."""
    import speech_recognition as sr_pkg

    import jini_assistant
    from jini.audio import stt as stt_mod
    from jini.core.config import CONFIG

    all_devices = [
        {"name": "Speakers (Realtek Audio)", "maxInputChannels": 0},
        {"name": "Headset Microphone (HyperX)", "maxInputChannels": 2},
        {"name": "USB Studio Mic", "maxInputChannels": 1},
    ]

    class FakePyAudioInstance:
        def get_device_count(self):
            return len(all_devices)

        def get_device_info_by_index(self, i):
            return all_devices[i]

        def terminate(self):
            pass

    opened_indices = []

    class FakeMicrophone:
        @staticmethod
        def list_microphone_names():
            return [d["name"] for d in all_devices]

        @staticmethod
        def get_pyaudio():
            return SimpleNamespace(PyAudio=lambda: FakePyAudioInstance())

        def __init__(self, device_index=None):
            opened_indices.append(device_index)

        def __enter__(self):
            return object()

        def __exit__(self, *args):
            return False

    fake_sr = SimpleNamespace(Microphone=FakeMicrophone)
    monkeypatch.setattr(sr_pkg, "Microphone", FakeMicrophone)

    input_mics = stt_mod.list_input_microphones()
    assert input_mics == ["Headset Microphone (HyperX)", "USB Studio Mic"]
    assert stt_mod.resolve_microphone_index("default") is None
    assert stt_mod.resolve_microphone_index("USB Studio Mic") == 2
    assert stt_mod.resolve_microphone_index("NonExistent Mic") is None

    monkeypatch.setitem(CONFIG, "microphone", "USB Studio Mic")
    fake_rec = MagicMock()
    opened_indices.clear()
    jini_assistant._open_configured_microphone(fake_sr, fake_rec, MagicMock())
    assert opened_indices == [2]

    monkeypatch.setitem(CONFIG, "microphone", "default")
    opened_indices.clear()
    jini_assistant._open_configured_microphone(fake_sr, fake_rec, MagicMock())
    assert opened_indices == [None]


def test_transcribe_gemini_sanitizes_groq_model(monkeypatch):
    """transcribe_gemini never passes a 'groq:...' model string to Google GenAI."""
    from jini.audio import stt as stt_mod
    from jini.core.config import CONFIG

    monkeypatch.setitem(CONFIG, "model", "groq:llama-3.3-70b-versatile")
    used_models = []

    class FakeModels:
        def generate_content(self, model=None, contents=None):
            used_models.append(model)
            return SimpleNamespace(text="Hello Jini")

    fake_client = SimpleNamespace(models=FakeModels())
    monkeypatch.setattr(stt_mod, "brain_available", lambda: True)
    monkeypatch.setattr(stt_mod, "genai_client", lambda: fake_client)
    monkeypatch.setattr(stt_mod, "gtypes", SimpleNamespace(Part=SimpleNamespace(from_bytes=lambda **kw: kw)))

    fake_audio = SimpleNamespace(get_wav_data=lambda: b"RIFF0000WAVEfmt ")
    text = stt_mod.transcribe_gemini(fake_audio)
    assert text == "Hello Jini"
    assert used_models == ["gemini-3.5-flash-lite"]


def test_sound_effects_chime_gating(monkeypatch, tmp_path):
    """VoiceOut.play_chime honors CONFIG['sound_effects'] and plays on channel when enabled."""
    from jini.audio import tts as tts_mod
    from jini.core.config import CONFIG

    monkeypatch.setattr(tts_mod, "TTS_CACHE", str(tmp_path))

    played = []

    class FakeSound:
        def __init__(self, path):
            self.path = path

        def set_volume(self, _v):
            pass

        def play(self):
            played.append(self.path)

    fake_mixer = SimpleNamespace(
        init=lambda: None,
        get_init=lambda: True,
        Sound=FakeSound,
        music=SimpleNamespace(get_busy=lambda: False),
    )
    fake_pygame = SimpleNamespace(mixer=fake_mixer)
    monkeypatch.setattr(tts_mod, "pygame", fake_pygame)

    vo = tts_mod.VoiceOut()
    monkeypatch.setitem(CONFIG, "sound_effects", False)
    assert vo.play_chime("summon") is False
    assert played == []

    monkeypatch.setitem(CONFIG, "sound_effects", True)
    assert vo.play_chime("summon") is True
    assert len(played) == 1
    assert os.path.exists(played[0])


def test_memory_enabled_flag_gates_memory_tools(monkeypatch):
    """When memory_enabled is False, remember/recall tools do not store or expose personal facts."""
    from jini.core.config import CONFIG
    from tools import memory_store

    monkeypatch.setitem(CONFIG, "memory_enabled", False)
    res_save = memory_store.tool_remember_user_fact("favorite_food", "Biryani")
    assert res_save.get("done") is False
    assert "disabled" in res_save.get("why", "").lower()

    res_recall = memory_store.tool_recall_past_conversations("Biryani")
    assert res_recall.get("done") is False
    assert res_recall.get("matches") == []


def test_to_compact_orb_and_always_on_top(monkeypatch):
    """JiniBridge.to_compact_orb shrinks to circular compact window and save_settings syncs TopMost."""
    from jini.ui import bridge as bridge_mod

    calls = []
    fake_robot = SimpleNamespace(
        hwnd=999,
        hide=lambda: calls.append(("robot_hide",)),
        set_topmost=lambda v: calls.append(("robot_top", v)),
        get_rect=lambda: (100, 100, 180, 220),
    )
    fake_win = SimpleNamespace(uid="test", evaluate_js=lambda js: calls.append(("eval", js)), on_top=True)

    monkeypatch.setattr(bridge_mod, "get_hwnd", lambda _w: 12345)
    monkeypatch.setattr(bridge_mod, "is_host_parked", lambda _h: False)
    monkeypatch.setattr(bridge_mod, "get_window_rect", lambda _h: (500, 300, 470, 560))
    monkeypatch.setattr(bridge_mod, "park_host_window", lambda _w, _h, p: calls.append(("park", p)))
    monkeypatch.setattr(bridge_mod, "get_dpi_scale", lambda _h: 1.0)
    monkeypatch.setattr(bridge_mod, "_cursor_working_area", lambda: (0, 0, 1920, 1040))
    monkeypatch.setattr(
        bridge_mod,
        "set_window_pos",
        lambda hwnd, x, y, w, h, f, topmost=True, shape_mode="": calls.append(("pos", w, h, shape_mode, topmost)),
    )
    monkeypatch.setattr(bridge_mod, "set_form_topmost", lambda _w, v: calls.append(("form_top", v)) or True)

    br = bridge_mod.JiniBridge(threading.Event(), threading.Event())
    br._window = fake_win
    br._robot_win = fake_robot

    assert br.to_compact_orb() is True
    assert br._mode == "compact"
    assert ("robot_hide",) in calls
    assert any(c[0] == "pos" and c[3] == "compact" and c[1] == 86 and c[2] == 86 for c in calls)
    assert any(c[0] == "eval" and "onModeChanged('compact')" in c[1] for c in calls)

    br._apply_always_on_top(False)
    assert ("form_top", False) in calls
    assert ("robot_top", False) in calls


def test_hotkey_reload_and_invalid_rollback(monkeypatch, isolated_config):
    """Changing hotkey hot-swaps active registration; invalid combo fails cleanly and keeps prior hotkey."""
    from jini.ui import bridge as bridge_mod
    from jini.ui import window as window_mod

    registered = {}

    class FakeKeyboard:
        def add_hotkey(self, combo, cb):
            if "bad" in combo:
                raise ValueError(f"unsupported key {combo}")
            handle = object()
            registered[handle] = (combo, cb)
            return handle

        def remove_hotkey(self, handle):
            registered.pop(handle, None)

    monkeypatch.setitem(sys.modules, "keyboard", FakeKeyboard())
    monkeypatch.setitem(isolated_config.CONFIG, "hotkey", "ctrl+alt+j")

    wake_ev = threading.Event()
    br = bridge_mod.JiniBridge(wake_ev, threading.Event())
    try:
        window_mod.start_hotkey(wake_ev, br)
        assert window_mod.has_active_hotkey() is True
        assert [v[0] for v in registered.values()] == ["ctrl+alt+j"]

        res_ok = br.save_settings({"hotkey": "ctrl+shift+k"})
        assert res_ok["success"] is True
        assert [v[0] for v in registered.values()] == ["ctrl+shift+k"]
        assert isolated_config.CONFIG["hotkey"] == "ctrl+shift+k"

        res_bad = br.save_settings({"hotkey": "ctrl+bad+key"})
        assert res_bad["success"] is False
        assert "Invalid hotkey" in res_bad["error"]
        assert [v[0] for v in registered.values()] == ["ctrl+shift+k"]
        assert isolated_config.CONFIG["hotkey"] == "ctrl+shift+k"
    finally:
        window_mod._HOTKEY_HANDLE = None
        window_mod._HOTKEY_COMBO = None
        window_mod._HOTKEY_CALLBACK = None


def test_save_settings_secrets_and_enriched_diagnostics(monkeypatch, isolated_config):
    """save_settings writes keys to isolated .env and run_diagnostics reports selected mic + providers."""
    from jini.ui import bridge as bridge_mod

    monkeypatch.setenv("GEMINI_API_KEY", "g-123")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(bridge_mod, "list_input_microphones", lambda: ["Blue Yeti", "Webcam Mic"])
    monkeypatch.setattr(bridge_mod, "resolve_microphone_index", lambda name: 1 if name == "Blue Yeti" else None)

    br = bridge_mod.JiniBridge(threading.Event(), threading.Event())
    save_res = br.save_settings({"openrouter_api_key": "sk-or-v1-abc", "microphone": "Missing Mic"})
    assert save_res["success"] is True
    assert save_res["keys_configured"]["openrouter"] is True
    assert os.environ.get("OPENROUTER_API_KEY") == "sk-or-v1-abc"

    diag = br.run_diagnostics()
    assert diag["mic"] is True
    assert diag["mic_count"] == 2
    assert diag["selected_mic"] == "Missing Mic"
    assert diag["selected_mic_ok"] is False
    assert diag["gemini"] is True
    assert diag["openrouter"] is True


def test_robot_scale_clamping_and_live_resize(monkeypatch, isolated_config):
    """robot_scale clamps cleanly to [0.65, 2.0], updates geometry, and live-resizes in robot mode."""
    from jini.ui import bridge as bridge_mod

    monkeypatch.setattr(bridge_mod, "_cursor_working_area", lambda: (0, 0, 1920, 1040))
    monkeypatch.setattr(bridge_mod, "get_dpi_scale", lambda _h: 1.0)

    br = bridge_mod.JiniBridge(threading.Event(), threading.Event())
    isolated_config.CONFIG["robot_scale"] = 0.65
    w_small, h_small = br._calc_robot_geometry(None)
    assert w_small == 143 and h_small == 169

    isolated_config.CONFIG["robot_scale"] = 1.7
    w_large, h_large = br._calc_robot_geometry(None)
    assert w_large == 374 and h_large == 442

    res_low = br.save_settings({"robot_scale": 0.2})
    assert res_low["success"] is True
    assert isolated_config.CONFIG["robot_scale"] == 0.65

    res_high = br.save_settings({"robot_scale": 5.0})
    assert res_high["success"] is True
    assert isolated_config.CONFIG["robot_scale"] == 2.0

    # When already in robot mode, saving robot_scale triggers live resize preserving window position
    calls = []

    class FakeRobotWin:
        hwnd = 999

        def get_rect(self):
            return (700, 240, 220, 260)

        def is_visible(self):
            return True

        def show(self, x, y, w, h, topmost=True):
            calls.append(("robot_show", x, y, w, h, topmost))
            return True

    fake_win = SimpleNamespace(hide=lambda: None, show=lambda: None, evaluate_js=lambda js: calls.append(("eval", js)))
    br._window = fake_win
    br._robot_win = FakeRobotWin()
    br._mode = "robot"

    monkeypatch.setattr(bridge_mod, "get_hwnd", lambda _w: 42)
    monkeypatch.setattr(
        bridge_mod,
        "set_window_pos",
        lambda hwnd, x, y, w, h, f, topmost=True, shape_mode="": calls.append(("pos", w, h)),
    )

    res_live = br.save_settings({"robot_scale": 1.35})
    assert res_live["success"] is True
    assert isolated_config.CONFIG["robot_scale"] == 1.35
    assert ("robot_show", 700, 240, 297, 351, True) in calls

    # Saving again with matching active dimensions must NOT trigger a redundant switch
    calls.clear()

    class AlreadySizedRobotWin(FakeRobotWin):
        def get_rect(self):
            return (700, 240, 297, 351)

    br._robot_win = AlreadySizedRobotWin()
    res_repeat = br.save_settings({"robot_scale": 1.35})
    assert res_repeat["success"] is True
    assert not any(c[0] == "robot_show" for c in calls)


def test_tts_engine_auto_fallback_on_no_audio_received(monkeypatch, tmp_path):
    """TTSEngine.synth transparently falls back to bn-IN-BashkarNeural when primary fails."""
    from jini.audio import tts as tts_mod
    from jini.core.config import CONFIG

    monkeypatch.setattr(tts_mod, "TTS_CACHE", str(tmp_path))
    monkeypatch.setitem(CONFIG, "voice", "bn-BD-PradeepNeural")
    monkeypatch.setitem(CONFIG, "rate", "+4%")

    eng = tts_mod.TTSEngine.__new__(tts_mod.TTSEngine)
    eng.voice = "bn-BD-PradeepNeural"
    eng.rate = "+4%"
    eng.ok = True
    eng._fallback_notice_logged = set()

    tried = []

    def fake_synth(text, path, voice=None, rate=None):
        tried.append(voice)
        if voice == "bn-BD-PradeepNeural":
            raise RuntimeError("NoAudioReceived: No audio was received.")
        with open(path, "wb") as f:
            f.write(b"ID3" + b"\x00" * 600)

    monkeypatch.setattr(eng, "_synthesize", fake_synth)
    out = eng.synth("হ্যালো আকা, কেমন আছেন?")
    assert out is not None and os.path.exists(out)
    assert tried == ["bn-BD-PradeepNeural", "bn-IN-BashkarNeural"]

    # Second synthesis skips failed primary during cooldown and hits fallback directly
    tried.clear()
    out2 = eng.synth("সবকিছু ঠিক আছে আকা!")
    assert out2 is not None and os.path.exists(out2)
    assert tried == ["bn-IN-BashkarNeural"]


def test_overlay_settings_ui_contracts():
    """overlay.html exposes modern English Settings UI with single-row tabs and robot_scale controls."""
    html_path = os.path.join(ROOT_DIR, "overlay.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert "grid-template-columns: repeat(5, 1fr)" in html
    assert "overflow-x: hidden" in html
    assert "--accent-soft:" in html
    assert "--accent-border:" in html
    assert "cfg-robot-scale" in html
    assert "robot-scale-presets" in html
    assert "setRobotScale" in html
    assert "cfg-openrouter-key" in html
    assert "badge-key-gemini" in html
    assert "groq:llama-3.1-8b-instant" in html
    assert '<option value="gemini">' in html
    assert "to_compact_orb" in html
    assert 'id="cfg-avatar" onchange=' not in html
    assert "Save Changes" in html
    assert "Run Diagnostics" in html
    assert "_savingSettings" in html
    assert 'id="cfg-rate" min="-25" max="40" step="1"' in html

    # All Settings modal markup must be English (no Bengali script)
    modal_start = html.index('<div id="settings-modal">')
    script_start = html.index("<script>", modal_start)
    modal_html = html[modal_start:script_start]
    assert re.search(r"[\u0980-\u09FF]", modal_html) is None

    # Settings JS status / diagnostic strings must be English
    open_settings_idx = html.index("openSettings() {")
    play_env_idx = html.index("playEnvelope(", open_settings_idx)
    settings_js = html[open_settings_idx:play_env_idx]
    assert re.search(r"[\u0980-\u09FF]", settings_js) is None
