# Technical Design: Multi-Model Management & Intelligent Task Orchestrator

**Date:** 2026-11-06  
**Status:** Approved by User  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Task-Specialized Multi-Model Routing (Groq, OpenRouter DeepSeek-R1, Google Gemini, and Local Fallback Engine) with Seamless Auto-Failover  

---

## 1. Overview & Objective

Prior to this feature, Jini relied on a single cloud model (`gemini-3.5-flash`) for every type of task. This led to rapid quota depletion on free tiers (20 requests/day limit) and potential single-point-of-failure lockouts.

The **Multi-Model Intelligent Orchestrator** decouples tasks and maps them to the optimal, 100% free AI model:
1. **Ultra-Fast Reflex Chat:** Routes smalltalk, greetings, and quick Q&A to **Groq Cloud (`llama-3.1-8b-instant`)** with sub-300ms latency and 1,000 free requests/day.
2. **Deep Academic Reasoning & Lab Reports:** Routes complex algorithms, code analysis, and Stamford University lab reports to **OpenRouter (`deepseek/deepseek-r1:free` or `meta-llama/llama-3.3-70b-instruct:free`)** for high-IQ reasoning.
3. **Multimodal Screen Vision:** Routes screen reading, desktop OCR, and UI inspection to **Google Gemini Flash (`gemini-2.5-flash` / `gemini-3.5-flash`)**.
4. **Deterministic Local Execution:** Routes volume, apps, routine, battery, and date/time commands to the **Offline Intent Engine** (0ms, 0 tokens, 100% offline).
5. **Auto-Failover Cascade:** If any provider hits 429 quota or network errors, requests automatically cascade down the chain without failing or disrupting the master's experience.

---

## 2. Architecture & Data Flow

```
                                [ User Utterance ]
                                        |
                                        v
                       +---------------------------------+
                       |    Task & Intent Classifier     |
                       +----------------+----------------+
                                        |
          +-----------------------------+-----------------------------+
          |                             |                             |
          v                             v                             v
  [ Local Intent ]             [ Vision Task ]               [ Conversational / Reasoning ]
  - Volume, Apps               - Screen capture              - Small talk, chit-chat
  - Battery, Time              - Desktop inspection          - Academic questions, Lab reports
  - Class routine                       |                    - General web / tool answers
          |                             v                                     |
          v                     [ Google Gemini ]                             v
+--------------------+          (Multimodal Flash)             +------------------------------+
| Offline Engine     |                                         | Preferred Provider Selection |
| (0ms, 100% offline)|                                         +--------------+---------------+
+--------------------+                                                        |
                                              +-------------------------------+-------------------------------+
                                              | (Quick Chat)                                                  | (Academic / Complex)
                                              v                                                               v
                                     +-----------------+                                             +-----------------+
                                     | Groq LPU API    |                                             | OpenRouter Free |
                                     | (Llama 3.1 8B)  |                                             | (DeepSeek-R1)   |
                                     +--------+--------+                                             +--------+--------+
                                              |                                                               |
                                              +---------------+-----------------------------------------------+
                                                              |
                                                      Success?|
                                                       /     \
                                                    Yes       No (429 / Timeout)
                                                    /           \
                                                   v             v
                                            [ Output ]   [ Auto-Failover Cascade ]
                                                         - Try Next Available Provider
                                                         - Fallback to Gemini Cloud
                                                         - Fallback to Context-Aware Genie
```

---

## 3. Specifications (`tools/model_manager.py`)

### 3.1 `ModelManager` Class
- **Environment Variables:**
  - `GEMINI_API_KEY`: Primary Google API Key.
  - `GROQ_API_KEY`: Optional Groq API Key (free tier at `console.groq.com`).
  - `OPENROUTER_API_KEY`: Optional OpenRouter API Key (free tier at `openrouter.ai`).
- **Methods:**
  - `classify_task(prompt: str) -> str`: Returns `"local"`, `"vision"`, `"academic"`, `"chat"`, or `"general"`.
  - `generate(prompt: str, task: str = None, system_instruction: str = None) -> Dict[str, Any]`:
    - Executes prompt using task-preferred provider.
    - If provider unconfigured or fails, automatically cascades through fallback order.
    - Returns `{"text": ..., "provider": ..., "model": ..., "status": "success"}`.
  - `query_groq(messages, model="llama-3.1-8b-instant") -> str`: Calls Groq REST API.
  - `query_openrouter(messages, model="openrouter/free") -> str`: Calls OpenRouter REST API.
  - `query_gemini(contents, system_instruction) -> str`: Calls Google GenAI SDK.

### 3.2 Setup Wizard (`tools/setup_models.py`)
- CLI helper allowing user to easily configure `GROQ_API_KEY` and `OPENROUTER_API_KEY` in `.env`.
- Tests connection and reports available free quotas.

---

## 4. Verification & Testing Strategy

1. **Unit Tests (`tests/test_model_manager.py`):**
   - Task classification accuracy (local, vision, academic, chat).
   - Mocked Groq, OpenRouter, and Gemini queries.
   - Auto-failover verification when primary provider raises 429 / ConnectionError.
2. **Setup Wizard Tests (`tests/test_setup_models.py`):**
   - Validates `.env` reading, key detection, and API ping.
3. **Brain Multi-Model Integration Tests (`tests/test_brain_multimodel.py`):**
   - Verifies `Brain.ask()` correctly routes chat to Groq (if configured) or Gemini, and academic queries to OpenRouter.
4. **Subsystem Integration Check #20 (`test_all_subsystems.py`):**
   - Verifies ModelManager provider discovery, routing, and auto-failover.
