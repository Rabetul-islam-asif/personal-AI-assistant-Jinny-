"""
Unit tests for the modular jini architecture.
Verifies that all submodules (core, audio, brain, ui) and facade symbols export properly.
"""


def test_jini_package_exports():
    import jini

    assert hasattr(jini, "__version__")
    assert jini.__version__ == "2.2.0"
    assert hasattr(jini, "CONFIG")
    assert hasattr(jini, "Brain")
    assert hasattr(jini, "TTSEngine")
    assert hasattr(jini, "VoiceOut")
    assert hasattr(jini, "CloudWake")
    assert hasattr(jini, "LocalWake")
    assert hasattr(jini, "JiniBridge")
    assert hasattr(jini, "Overlay")


def test_jini_core_exports():
    from jini.core.config import (
        BASE_DIR,
        CONFIG,
        EXIT_PHRASES,
        PREWARM,
        TTS_CACHE,
        YES_WORDS,
        L,
    )
    from jini.core.logging_setup import Perf, log

    assert isinstance(CONFIG, dict)
    assert "greeting" in L
    assert len(PREWARM) > 0
    assert "yes" in YES_WORDS
    assert len(EXIT_PHRASES) > 0
    assert isinstance(BASE_DIR, str)
    assert isinstance(TTS_CACHE, str)
    assert callable(log)
    p = Perf()
    p.lap("test")


def test_jini_audio_exports():
    from jini.audio.tts import TTSEngine, VoiceOut, speak_line
    from jini.audio.wake import CloudWake, LocalWake, build_wake

    assert TTSEngine is not None
    assert VoiceOut is not None
    assert callable(speak_line)
    assert CloudWake is not None
    assert LocalWake is not None
    assert callable(build_wake)


def test_jini_brain_exports():
    from jini.brain.client import brain_available, disable_afc, genai_client
    from jini.brain.engine import CONFIRMED_ACTIONS, SYSTEM_PROMPT, Brain

    assert callable(genai_client)
    assert callable(brain_available)
    assert callable(disable_afc)
    assert "আকা" in SYSTEM_PROMPT
    assert "shutdown" in CONFIRMED_ACTIONS
    b = Brain()
    assert b is not None


def test_jini_ui_exports():
    from jini.ui.bridge import JiniBridge, Overlay
    from jini.ui.window import (
        _cursor_working_area,
        configure_native_window,
        make_window,
        screen_size,
        start_hotkey,
        start_tray,
        window_geometry,
    )

    sw, sh = screen_size()
    assert sw > 0 and sh > 0
    x, y, w, h = window_geometry("compact")
    assert w > 0 and h > 0
    assert callable(_cursor_working_area)
    assert callable(configure_native_window)
    assert callable(make_window)
    assert callable(start_hotkey)
    assert callable(start_tray)

    bridge = JiniBridge()
    overlay = Overlay(None, bridge)
    assert hasattr(overlay, "to_expanded")
    assert hasattr(overlay, "to_compact")


def test_jini_facade_backward_compatibility():
    import jini_assistant

    assert hasattr(jini_assistant, "CONFIG")
    assert hasattr(jini_assistant, "Brain")
    assert hasattr(jini_assistant, "TOOL_FUNCTIONS")
    assert hasattr(jini_assistant, "TOOLS")
    assert hasattr(jini_assistant, "CONFIRMED_ACTIONS")
    assert hasattr(jini_assistant, "main")
    assert hasattr(jini_assistant, "jini_worker")
