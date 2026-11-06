# Technical Design: Human-Like Conversational Dynamics & Turn-Taking

**Date:** 2026-11-06  
**Status:** Approved for Implementation  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Full-Duplex Conversational Dynamics, Instant Barge-In Interruption, Adaptive Pause/Endpointing, and First-Sentence Streaming  

---

## 1. Overview & Objective

Traditional voice assistants follow a rigid "half-duplex" interaction loop: the user speaks, waits 3–5 seconds, the assistant speaks a long audio response without listening, and only after the audio completes does the microphone open again.

The **Human-Like Conversational Dynamics Engine** upgrades Jini into a true modern conversational companion:
1. **Instant Barge-In (Interruption):** When Jini is speaking, the user can speak at any millisecond. Jini immediately halts audio playback (<100ms), sets the avatar state to `"listening"`, drops remaining speech, and seamlessly listens to the master's new instruction.
2. **Adaptive Pause & Endpointing:** Replaces sluggish 800ms+ hard timeouts with a calibrated 450ms human turn-completion threshold, allowing natural breathing/thinking pauses without premature cut-offs.
3. **First-Sentence Streaming Pipeline:** When generating longer answers, Jini splits text into sentence chunks (at Bengali punctuation `।`, `?`, `!`, `\n`) and starts speaking the first sentence immediately while subsequent sentences synthesize in the background. Time-to-First-Audio (TTFA) drops from ~4.0s to ~800ms.
4. **Aladdin's Genie Persona Synergy:** When interrupted, Jini reacts playfully and respectfully in Bengali (e.g. *"হুকুম করুন আকা, শুনছি!"*, *"হ্যাঁ মালিক, বলুন!"*).

---

## 2. Architecture & Turn-Taking State Machine

```
                           +------------------------+
                           |         IDLE           |
                           +-----------+------------+
                                       | User speaks
                                       v
                           +------------------------+
                           |       LISTENING        |  <---+
                           +-----------+------------+      |
                                       | End-of-turn (450ms silence)
                                       v                   |
                           +------------------------+      |
                           |       THINKING         |      |
                           +-----------+------------+      |
                                       | 1st sentence ready (~300ms)
                                       v                   |
             +----------------->   TALKING          |      |
             |             +-----------+------------+      |
             | Next sentence           |                   |
             | ready                   | User interrupts   |
             +-------------------------+ (Barge-In: >150ms)|
                                       |                   |
                                       +-------------------+
                                         Halts audio & drops
                                         remaining speech
```

---

## 3. Component Specifications

### 3.1 `TurnController` (`tools/turn_controller.py`)
- `TurnState`: `IDLE`, `LISTENING`, `THINKING`, `TALKING`.
- `interrupt_event: threading.Event()`: Signaled whenever a barge-in is triggered.
- `start_talking()`: Enters `TALKING` state and clears `interrupt_event`.
- `trigger_barge_in()`: Sets `interrupt_event`, stops `VoiceOut`, sets state to `LISTENING`.
- `split_sentences(text: str) -> List[str]`: Splits Bengali/English text on `।`, `?`, `!`, `\n` while keeping sentences coherent.
- `calculate_rms(pcm_data: bytes) -> float`: Calculates real-time Root-Mean-Square energy for voice thresholding.

### 3.2 Interruptible Audio Player (`VoiceOut` in `jini_assistant.py`)
- `stop()`: Immediately stops `pygame.mixer.music`.
- `play_file(path, interrupt_event=None) -> bool`: Checks `interrupt_event.is_set()` every 20ms during playback. Returns `False` if interrupted.

### 3.3 Active Barge-In Background Listener
- During `speak_line`, an asynchronous monitor samples the microphone. If sustained speech energy above the noise floor is detected for >150ms, it triggers `turn_controller.trigger_barge_in()`.

---

## 4. Verification & Testing Strategy

1. **Unit Tests (`tests/test_turn_controller.py`):**
   - Sentence segmentation tests for Bengali `।`, `?`, `!`.
   - TurnState transitions and barge-in event signaling.
   - RMS calculation and energy threshold gating.
2. **Interruptible Playback Tests (`tests/test_interruptible_playback.py`):**
   - Verifies that audio playback halts immediately when `interrupt_event` is signaled.
3. **Subsystem Integration Check #18 (`test_all_subsystems.py`):**
   - Verifies end-to-end TurnController, sentence streaming, and interruptible playback.
