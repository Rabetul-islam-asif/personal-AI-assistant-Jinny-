# Technical Design: Resilient Brain & Offline Fallback Architecture

**Date:** 2026-11-06  
**Status:** Approved by User  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Deterministic Offline Intent Engine, Precise Failure Classifier, and Graceful Aladdin's Genie Error Responses  

---

## 1. Overview & Objective

Prior to this feature, Jini relied exclusively on Google's Gemini Cloud API for decision-making. When cloud API limits were reached (e.g. Free Tier 20 req/day quota 429), internet disconnected, or servers overloaded, Jini failed completely with a generic error message—even for offline local tasks like adjusting volume, opening Notepad, checking class routine, or reporting battery levels.

The **Resilient Brain & Offline Fallback Architecture** solves this through a dual-defense system:
1. **Deterministic Local Intent Engine (`tools/offline_intent_engine.py`):**
   - Automatically handles local PC tasks (Volume, Apps, Routine, Battery, Time, Lab Reports) with zero API tokens and zero network latency.
   - Runs locally in 0 milliseconds, 100% offline.
2. **Context-Aware Failure Classifier (`classify_model_error`):**
   - Accurately classifies failure modes (`429 Quota Exhausted`, `Network Disconnected`, `503 Server Overload`, `Invalid Key`, `Safety Filter Block`).
   - Speaks warm, honest, and helpful Bengali responses in Aladdin's Genie persona ("আকা") explaining the exact situation and highlighting what Jini can still do locally.

---

## 2. Architecture & Data Flow

```
                             [ User Utterance ]
                                     |
                                     v
                   +-----------------------------------+
                   |   tools/offline_intent_engine     |
                   |   parse_offline_intent(text)      |
                   +-----------------+-----------------+
                                     |
                     Matched? -------+------- Not Matched
                        |                           |
                       Yes                          v
                        |           +-------------------------------+
                        |           |   Gemini Cloud Brain (Flash)  |
                        |           +---------------+---------------+
                        |                           |
                        v                Success? --+-- Failure (Exception)
            [ Local Execution ]             |                    |
            - Volume/Media                 Yes                   v
            - App Opener                    |         +-----------------------+
            - Class Routine                 v         | classify_model_error  |
            - Battery Status          [ Model Reply ] | - 429: Quota alert    |
            - Date & Time                             | - Net: Offline alert  |
            - Lab Report                              | - 503: Server busy    |
                        |                             +-----------+-----------+
                        +-----------------------------------------+
                                            |
                                            v
                             [ Natural Bengali Speech ]
```

---

## 3. Specifications

### 3.1 `OfflineIntentEngine` (`tools/offline_intent_engine.py`)
- `parse_offline_intent(text: str) -> Optional[Dict[str, Any]]`:
  - Returns dict with keys `matched`, `action`, `reply_bn`, `result` if intent is matched, or `None`.
  - Categories:
    1. **Volume & Media:** `"ভলিউম বাড়াও"`, `"ভলিউম কমাও"`, `"মিউট"`, `"volume up"`, `"mute"`.
    2. **App Launcher:** `"নোটপ্যাড খোলো"`, `"ক্রোম খোলো"`, `"ক্যালকুলেটর খোলো"`, `"open notepad"`.
    3. **Class Routine:** `"আজকে কী ক্লাস"`, `"রুটিন"`, `"আজকের ক্লাস"`, `"schedule"`.
    4. **Battery & PC Status:** `"ব্যাটারি কত"`, `"চার্জ কত"`, `"পিসির অবস্থা"`, `"battery"`.
    5. **Date & Time:** `"কয়টা বাজে"`, `"সময় কত"`, `"আজকে কী বার"`, `"time"`, `"date"`.
    6. **Lab Report:** `"ল্যাব রিপোর্ট ১ বানাও"`, `"lab report"`.

### 3.2 Error Classifier (`classify_model_error(error: Exception) -> str`)
- Detects `429` / `RESOURCE_EXHAUSTED` -> Returns Bengali Genie Quota line.
- Detects `ConnectionError` / `Timeout` / `socket.gaierror` -> Returns Bengali Genie Offline line.
- Detects `500` / `503` / `SERVICE_UNAVAILABLE` -> Returns Bengali Genie Server Busy line.
- Detects `401` / `403` / `API_KEY_INVALID` -> Returns Bengali Genie Key Config line.
- Default fallback -> Returns graceful Aladdin's Genie sorry line.

---

## 4. Verification & Testing Strategy

1. **Unit Tests (`tests/test_offline_intent_engine.py`):**
   - Matches volume, routine, battery, time, app commands in Bengali & English.
   - Verifies execution returns valid results and warm Bengali replies.
   - Verifies error classifier returns specific Bengali strings for 429, ConnectionError, 503, 401.
2. **Brain Integration Tests (`tests/test_brain_resilience.py`):**
   - Verifies that `Brain.ask()` resolves offline commands when Gemini raises 429.
   - Verifies that when Gemini raises 429 on a general question, the classified quota message is spoken.
3. **Subsystem Integration Check #19 (`test_all_subsystems.py`):**
   - Subsystem #19 verifies offline intent parsing and error classification.
