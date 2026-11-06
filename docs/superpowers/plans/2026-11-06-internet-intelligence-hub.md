# Internet Intelligence Hub Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Equip Jini with zero-key, open-source real-time internet intelligence (Live Weather, Tech News, Bangladesh News, International News, DuckDuckGo Search, and Wikipedia Lookup) integrated into Jini's Gemini Brain and Daily Briefing.

**Architecture:** A native Python module (`tools/internet_tool.py`) integrates Open-Meteo REST API, Hacker News Firebase API, Google News RSS, DuckDuckGo (`ddgs`), and Wikipedia REST API using standard Python `requests` and `xml.etree.ElementTree`. Registers 4 new tools in Jini's Gemini Brain and enriches `tools/briefing_tool.py`.

**Tech Stack:** Python 3.10–3.13, `requests`, `ddgs` (or `duckduckgo_search`), `xml.etree.ElementTree`, `pytest`.

---

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- 100% free, zero-API-key required: no paid accounts or API keys required to use weather, news, search, or Wikipedia.
- Strict 5-second network request timeouts to ensure the assistant loop never hangs.
- All voice-delivered outputs are natural Bengali text without markdown asterisks, raw URLs, or emojis.
- Jini persona addresses the user as "আকা" or "আমার মালিক" with loyal, friendly Aladdin's Genie tone.

---

### Task 1: Implement Internet Intelligence Core (`tools/internet_tool.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/internet_tool.py`
- Create: `download/Jini-Assistant/tests/test_internet_tool.py`

**Interfaces:**
- Produces:
  - `get_weather(city: str = "Dhaka") -> dict`
  - `get_live_news(category: str = "tech", count: int = 5) -> dict`
  - `search_web(query: str, max_results: int = 5) -> dict`
  - `lookup_wikipedia(topic: str, language: str = "bn") -> dict`
  - `tool_get_weather(city: str = "Dhaka") -> dict`
  - `tool_get_live_news(category: str = "tech", count: int = 5) -> dict`
  - `tool_search_web(query: str, max_results: int = 5) -> dict`
  - `tool_lookup_wikipedia(topic: str, language: str = "bn") -> dict`

- [ ] **Step 1: Write unit tests in `tests/test_internet_tool.py`**
- [ ] **Step 2: Implement `tools/internet_tool.py`**
- [ ] **Step 3: Run pytest on `tests/test_internet_tool.py` to verify PASS**
- [ ] **Step 4: Commit Task 1**

---

### Task 2: Integrate Weather & Top Headlines into Daily Briefing (`tools/briefing_tool.py`)

**Files:**
- Modify: `download/Jini-Assistant/tools/briefing_tool.py`
- Create: `download/Jini-Assistant/tests/test_briefing_internet_enrichment.py`

**Interfaces:**
- Modifies `tool_get_all_today_updates()` to fetch today's Dhaka weather and top headlines, seamlessly appending them to the master's morning briefing.

- [ ] **Step 1: Write unit test in `tests/test_briefing_internet_enrichment.py`**
- [ ] **Step 2: Update `tools/briefing_tool.py`**
- [ ] **Step 3: Run pytest on briefing tests to verify PASS**
- [ ] **Step 4: Commit Task 2**

---

### Task 3: Register Internet Intelligence Tools in Brain (`jini_assistant.py`)

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_brain_internet_tools.py`

**Interfaces:**
- Imports `tool_get_weather`, `tool_get_live_news`, `tool_search_web`, `tool_lookup_wikipedia` from `tools.internet_tool`.
- Adds internet search & live information guidelines to `SYSTEM_PROMPT`.
- Appends tools to `TOOL_FUNCTIONS` and `TOOLS`.

- [ ] **Step 1: Write unit test in `tests/test_brain_internet_tools.py`**
- [ ] **Step 2: Update `jini_assistant.py`**
- [ ] **Step 3: Run pytest on brain tests to verify PASS**
- [ ] **Step 4: Commit Task 3**

---

### Task 4: Subsystem Integration Test Suite (#17) & Full Regression

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

- [ ] **Step 1: Add check #17 (`test_internet_intelligence_hub`) to `test_all_subsystems.py`**
- [ ] **Step 2: Run full subsystem verification (17/17 PASS)**
- [ ] **Step 3: Run full pytest suite (all 70+ tests PASS)**
- [ ] **Step 4: Commit and merge `feature/internet-intelligence-hub` into `main`**
