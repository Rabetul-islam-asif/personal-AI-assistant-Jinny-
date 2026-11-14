
def test_pyaudio_instantiation_pattern():
    import speech_recognition as sr
    pa_mod = sr.Microphone.get_pyaudio()
    assert hasattr(pa_mod, "PyAudio"), "PyAudio module must have PyAudio class"
    pa_instance = pa_mod.PyAudio()
    assert hasattr(pa_instance, "open"), "PyAudio instance must have open method"
    pa_instance.terminate()

def test_microphone_init_with_default_energy():
    import speech_recognition as sr
    rec = sr.Recognizer()
    assert rec is not None
    mic = sr.Microphone()
    assert mic is not None
    # Verify context manager works cleanly
    with mic as source:
        assert source.SAMPLE_RATE > 0
