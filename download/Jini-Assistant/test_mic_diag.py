import traceback
import sys

try:
    import speech_recognition as sr
    pa_module = sr.Microphone.get_pyaudio()
    p = pa_module.PyAudio()
    count = p.get_device_count()
    print("Total audio devices:", count)
    for i in range(count):
        info = p.get_device_info_by_index(i)
        if info.get("maxInputChannels", 0) > 0:
            print(f"  Input Device {i}: {info.get('name')}, hostApi: {info.get('hostApi')}, rate: {info.get('defaultSampleRate')}")
    
    print("\nDefault input device:")
    try:
        def_info = p.get_default_input_device_info()
        print("  Default input device:", def_info)
    except Exception as e:
        print("  get_default_input_device_info failed:", e)

    print("\nAttempting sr.Microphone():")
    mic = sr.Microphone()
    print("  Created mic object. device_index:", mic.device_index)
    rec = sr.Recognizer()
    with mic as source:
        print("  Successfully opened mic source! Rate:", source.SAMPLE_RATE)
        rec.adjust_for_ambient_noise(source, duration=0.5)
        print("  Ambient noise energy threshold:", rec.energy_threshold)
    print("\n>>> MICROPHONE TEST PASSED! <<<")
except Exception as e:
    print("\n>>> MICROPHONE TEST FAILED! <<<")
    print("Error:", e)
    traceback.print_exc()
