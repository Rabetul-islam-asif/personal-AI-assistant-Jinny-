# Technical Design: Jini Internet Intelligence Hub

**Date:** 2026-11-06  
**Status:** Approved by User  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Real-Time Internet Search, Live Weather, Bangladesh News, International News, Tech News, and Wikipedia Lookup  

---

## 1. Overview & Objective

Prior to this feature, Jini was strictly limited to local system automation and pre-authenticated Google/Meta/Telegram channels. When asked about current affairs, weather forecasts, or breaking tech stories, Jini had no real-time internet sensory tool.

The **Internet Intelligence Hub** equips Jini with 100% free, open-source, zero-API-key internet sensory capabilities:
1. **Live Weather (`tool_get_weather`):** Instant temperature, feels-like, humidity, rain forecast, and weather conditions for Dhaka (or any district in Bangladesh) powered by Open-Meteo REST API and `wttr.in`.
2. **Curated Live News (`tool_get_live_news`):**
   - **Tech News (`category="tech"`):** Top stories, scores, and developer discussions from Hacker News Firebase API and Dev.to.
   - **Bangladesh News (`category="bd"`):** National, campus, and economic headlines from Google News BD (Bangla & English) and Prothom Alo RSS.
   - **International News (`category="international"`):** Global headlines from Google News World & BBC.
   - **Composite (`category="all"`):** Brief mix of top tech, BD, and world headlines.
3. **Live Web Search (`tool_search_web`):** Full web text search powered by DuckDuckGo (`ddgs`), providing organic search results, snippets, and source titles without tracking or API keys.
4. **Instant Knowledge Lookup (`tool_lookup_wikipedia`):** Clean, crisp encyclopedic summaries from Bengali (`bn.wikipedia.org`) and English (`en.wikipedia.org`) Wikipedia REST APIs.
5. **Morning Briefing Integration:** Enriches `tool_get_all_today_updates()` with today's Dhaka weather and top headlines alongside academic routine, assignments, and unread emails.

---

## 2. Architecture & Data Flow

```
                           +------------------------+
                           |  User Voice / Hotkey   |
                           +-----------+------------+
                                       |
                                       v
                           +------------------------+
                           |   Jini Gemini Brain    |
                           +-----------+------------+
                                       |
                     +-----------------+-----------------+
                     |                                   |
                     v                                   v
         +-----------------------+           +-----------------------+
         | tools/briefing_tool   |           |  tools/internet_tool  |
         | (All-in-One Briefing) |           +-----------+-----------+
         +-----------+-----------+                       |
                     |                                   |
                     +-----------------+-----------------+
                                       |
         +-----------------------------+-----------------------------+
         |                             |                             |
         v                             v                             v
+------------------+         +--------------------+        +-------------------+
|   Open-Meteo     |         | Google News / HN   |        | DuckDuckGo / Wiki |
| (Live Weather)   |         | (Live BD/Tech RSS) |        | (Search & Summary)|
+------------------+         +--------------------+        +-------------------+
```

---

## 3. Tool Specifications & APIs (`tools/internet_tool.py`)

### 3.1 Weather Intelligence (`tool_get_weather`)
- **Primary Endpoint:** `https://api.open-meteo.com/v1/forecast?latitude=23.8103&longitude=90.4125&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m&daily=temperature_2m_max,temperature_2m_min&timezone=Asia%2FDhaka`
- **Geocoding Support:** If `city != "Dhaka"`, queries `https://geocoding-api.open-meteo.com/v1/search?name={city}&count=1` to retrieve latitude & longitude.
- **Fallback Endpoint:** `https://wttr.in/{city}?format=j1`
- **Output Dict:**
  ```python
  {
      "city": "Dhaka",
      "temperature": 31.2,
      "feels_like": 36.5,
      "humidity": 68,
      "condition": "আংশিক মেঘলা (Partly Cloudy)",
      "precipitation_mm": 0.0,
      "temp_max": 33.0,
      "temp_min": 24.5,
      "status": "success",
      "summary_bn": "ঢাকার বর্তমান তাপমাত্রা ৩১.২° সে. (অনুভূত ৩৬.৫° সে.), আর্দ্রতা ৬৮%, আকাশ আংশিক মেঘলা।"
  }
  ```

### 3.2 Live News Aggregator (`tool_get_live_news`)
- **Tech News:** `https://hacker-news.firebaseio.com/v0/topstories.json` (fetches top 5 item IDs, then `https://hacker-news.firebaseio.com/v0/item/{id}.json`).
- **BD News:** `https://news.google.com/rss?hl=bn&gl=BD&ceid=BD:bn` (parsed with standard library `xml.etree.ElementTree`).
- **International News:** `https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-US&gl=US&ceid=US:en`.
- **Output Dict:**
  ```python
  {
      "category": "tech",
      "count": 3,
      "articles": [
          {"title": "OpenAI releases new reasoning model", "source": "Hacker News", "score": 450},
          ...
      ],
      "status": "success",
      "summary_bn": "আজকের শীর্ষ টেক খবর..."
  }
  ```

### 3.3 Live Web Search (`tool_search_web`)
- **Engine:** `ddgs` Python SDK (`from ddgs import DDGS` or `from duckduckgo_search import DDGS`).
- **Fallback:** Instant answer JSON endpoint or DuckDuckGo HTML parser via `requests`.
- **Output Dict:**
  ```python
  {
      "query": "...",
      "results_count": 5,
      "results": [
          {"title": "...", "snippet": "...", "url": "..."},
          ...
      ],
      "status": "success"
  }
  ```

### 3.4 Wikipedia Lookup (`tool_lookup_wikipedia`)
- **Endpoint:** `https://{language}.wikipedia.org/api/rest_v1/page/summary/{topic}`
- **Output Dict:**
  ```python
  {
      "topic": "...",
      "title": "...",
      "extract": "...",
      "status": "success"
  }
  ```

---

## 4. Aladdin Genie Persona Integration

1. **Natural Bengali Delivery:** No raw URLs or HTML tags in conversational summaries.
2. **Master-Centric Tone:** Loyal, enthusiastic, friendly Aladdin's Genie character ("আকা", "আমার মালিক").
3. **Safety & Robustness:** 5-second HTTP request timeouts to prevent blocking assistant loop.
