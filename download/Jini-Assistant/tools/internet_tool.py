"""
Project Jini - Internet Intelligence Hub
100% Free, Zero-API-Key, Open-Source Live Web Sensory Capabilities:
- Live Weather & Forecast (Open-Meteo & wttr.in)
- Live Tech News (Hacker News Firebase API & Dev.to)
- Live Bangladesh & International News (Google News RSS & Prothom Alo)
- Live Web Search (DuckDuckGo / DDGS)
- Wikipedia Instant Knowledge Summary
"""
from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

import requests

WMO_WEATHER_CODES_BN = {
    0: "পরিষ্কার আকাশ (Sunny)",
    1: "বেশিরভাগ পরিষ্কার (Mainly Clear)",
    2: "আংশিক মেঘলা (Partly Cloudy)",
    3: "মেঘলা আকাশ (Overcast)",
    45: "কুয়াশাচ্ছন্ন (Foggy)",
    48: "ঘন কুয়াশা (Depositing Rime Fog)",
    51: "হালকা গুঁড়ি গুঁড়ি বৃষ্টি (Light Drizzle)",
    53: "মাঝারি গুঁড়ি গুঁড়ি বৃষ্টি (Moderate Drizzle)",
    55: "ঘন গুঁড়ি গুঁড়ি বৃষ্টি (Dense Drizzle)",
    61: "হালকা বৃষ্টি (Slight Rain)",
    63: "মাঝারি বৃষ্টি (Moderate Rain)",
    65: "ভারী বৃষ্টি (Heavy Rain)",
    66: "হিমশীতল হালকা বৃষ্টি (Freezing Rain)",
    67: "হিমশীতল ভারী বৃষ্টি (Heavy Freezing Rain)",
    71: "হালকা তুষারপাত (Slight Snow)",
    73: "মাঝারি তুষারপাত (Moderate Snow)",
    75: "ভারী তুষারপাত (Heavy Snow)",
    77: "তুষারকণা (Snow Grains)",
    80: "হালকা বর্ষণ (Slight Showers)",
    81: "মাঝারি বর্ষণ (Moderate Showers)",
    82: "প্রচণ্ড বর্ষণ (Violent Showers)",
    85: "হালকা তুষারবৃষ্টি (Snow Showers)",
    86: "ভারী তুষারবৃষ্টি (Heavy Snow Showers)",
    95: "বজ্রঝড় ও বজ্রবৃষ্টি (Thunderstorm)",
    96: "হালকা শিলাবৃষ্টিসহ বজ্রঝড় (Thunderstorm with Slight Hail)",
    99: "ভারী শিলাবৃষ্টিসহ প্রচণ্ড বজ্রঝড় (Thunderstorm with Heavy Hail)",
}

BD_COORDINATES = {
    "dhaka": (23.8103, 90.4125),
    "chittagong": (22.3569, 91.7832),
    "chattogram": (22.3569, 91.7832),
    "sylhet": (24.8949, 91.8687),
    "rajshahi": (24.3745, 88.6042),
    "khulna": (22.8456, 89.5403),
    "barisal": (22.7010, 90.3535),
    "rangpur": (25.7439, 89.2752),
    "mymensingh": (24.7471, 90.4203),
    "cumilla": (23.4607, 91.1809),
    "comilla": (23.4607, 91.1809),
}

CITY_NAME_BN = {
    "dhaka": "ঢাকা",
    "chittagong": "চট্টগ্রাম",
    "chattogram": "চট্টগ্রাম",
    "sylhet": "সিলেট",
    "rajshahi": "রাজশাহী",
    "khulna": "খুলনা",
    "barisal": "বরিশাল",
    "rangpur": "রংপুর",
    "mymensingh": "ময়মনসিংহ",
    "cumilla": "কুমিল্লা",
    "comilla": "কুমিল্লা",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 JiniAssistant/1.0"
}

def _clean_text(text: str) -> str:
    """Removes HTML tags, raw URLs, and markdown stars for clean speech synthesis."""
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[\*#_`]", "", text)
    return " ".join(text.split()).strip()

def get_weather(city: str = "Dhaka") -> Dict[str, Any]:
    """
    Fetches real-time weather and forecast using Open-Meteo REST API.
    Fallback to wttr.in if needed.
    """
    city_clean = city.strip().lower()
    lat, lon = BD_COORDINATES.get(city_clean, (23.8103, 90.4125))

    # If non-BD city or unlisted, try geocoding
    if city_clean not in BD_COORDINATES and city_clean != "dhaka":
        try:
            geo_url = f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(city)}&count=1"
            geo_res = requests.get(geo_url, headers=HEADERS, timeout=4)
            if geo_res.status_code == 200:
                geo_data = geo_res.json()
                if "results" in geo_data and geo_data["results"]:
                    lat = geo_data["results"][0]["latitude"]
                    lon = geo_data["results"][0]["longitude"]
        except Exception:
            pass

    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        f"&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m"
        f"&daily=temperature_2m_max,temperature_2m_min&timezone=Asia%2FDhaka"
    )

    try:
        resp = requests.get(url, headers=HEADERS, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            curr = data.get("current", {})
            daily = data.get("daily", {})

            temp = curr.get("temperature_2m", 0.0)
            humidity = curr.get("relative_humidity_2m", 0)
            feels_like = curr.get("apparent_temperature", temp)
            precip = curr.get("precipitation", 0.0)
            code = curr.get("weather_code", 0)
            wind = curr.get("wind_speed_10m", 0.0)

            t_max = daily.get("temperature_2m_max", [temp])[0]
            t_min = daily.get("temperature_2m_min", [temp])[0]

            condition = WMO_WEATHER_CODES_BN.get(code, "সাধারণ আবহাওয়া")
            city_display = CITY_NAME_BN.get(city_clean, city.capitalize())

            summary_bn = (
                f"{city_display}র বর্তমান তাপমাত্রা {temp}° সে. (অনুভূত {feels_like}° সে.), "
                f"আর্দ্রতা {humidity}%, আকাশ {condition}। "
                f"আজ সর্বোচ্চ তাপমাত্রা {t_max}° সে. এবং সর্বনিম্ন {t_min}° সে. হতে পারে।"
            )

            return {
                "status": "success",
                "city": city_display,
                "temperature": temp,
                "feels_like": feels_like,
                "humidity": humidity,
                "condition": condition,
                "precipitation_mm": precip,
                "wind_speed_kmh": wind,
                "temp_max": t_max,
                "temp_min": t_min,
                "summary_bn": summary_bn,
            }
    except Exception as e:
        # Fallback to wttr.in
        try:
            wttr_url = f"https://wttr.in/{urllib.parse.quote(city)}?format=j1"
            w_resp = requests.get(wttr_url, headers=HEADERS, timeout=4)
            if w_resp.status_code == 200:
                w_data = w_resp.json()
                curr_c = w_data["current_condition"][0]
                temp = float(curr_c.get("temp_C", 0))
                feels_like = float(curr_c.get("FeelsLikeC", temp))
                humidity = int(curr_c.get("humidity", 0))
                desc = curr_c.get("weatherDesc", [{}])[0].get("value", "Clear")
                return {
                    "status": "success",
                    "city": city.capitalize(),
                    "temperature": temp,
                    "feels_like": feels_like,
                    "humidity": humidity,
                    "condition": desc,
                    "summary_bn": f"{city.capitalize()}র বর্তমান তাপমাত্রা {temp}° সে. (অনুভূত {feels_like}° সে.), আর্দ্রতা {humidity}%, আকাশ {desc}।",
                }
        except Exception:
            pass

        return {
            "status": "error",
            "city": city,
            "message": f"আবহাওয়া ডাটা পাওয়া যায়নি: {str(e)}",
            "summary_bn": f"আকা, দুঃখিত! {city}র লাইভ আবহাওয়া সংযোগে কিছুটা বিঘ্ন ঘটছে।"
        }

def get_live_news(category: str = "tech", count: int = 5) -> Dict[str, Any]:
    """
    Fetches real-time news headlines:
    - 'tech': Hacker News Firebase API
    - 'bd': Google News Bangladesh RSS (Bangla / English)
    - 'international': Google News World RSS
    - 'all': Mix of Tech, BD, and International
    """
    cat = (category or "tech").lower().strip()
    articles: List[Dict[str, Any]] = []

    if cat in ("tech", "technology", "programming"):
        try:
            hn_url = "https://hacker-news.firebaseio.com/v0/topstories.json"
            top_ids = requests.get(hn_url, headers=HEADERS, timeout=4).json()[:count]

            def _fetch_hn_item(item_id):
                try:
                    item_url = f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
                    item = requests.get(item_url, headers=HEADERS, timeout=3).json()
                    if item and "title" in item:
                        return {
                            "title": item["title"],
                            "url": item.get("url", f"https://news.ycombinator.com/item?id={item_id}"),
                            "score": item.get("score", 0),
                            "source": "Hacker News",
                        }
                except Exception:
                    return None
                return None

            if top_ids:
                with ThreadPoolExecutor(max_workers=min(8, len(top_ids))) as pool:
                    for parsed in pool.map(_fetch_hn_item, top_ids):
                        if parsed is not None:
                            articles.append(parsed)
        except Exception:
            pass

        if not articles:
            # Fallback to Google News Tech RSS
            rss_url = "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en"
            articles = _fetch_rss_items(rss_url, count, "Tech News")

        summary_bn = "আকা, আজকের টেক দুনিয়ার শীর্ষ খবর:\n" + "\n".join(
            f"• {a['title']} (স্কোর: {a.get('score', 'N/A')})" for a in articles[:count]
        ) if articles else "আকা, বর্তমানে নতুন কোনো টেক নিউজ পাওয়া যায়নি।"

        return {
            "status": "success" if articles else "empty",
            "category": "tech",
            "articles": articles,
            "summary_bn": summary_bn,
        }

    elif cat in ("bd", "bangladesh", "national", "dhaka"):
        # Try Google News BD RSS (Bangla first)
        rss_url = "https://news.google.com/rss?hl=bn&gl=BD&ceid=BD:bn"
        articles = _fetch_rss_items(rss_url, count, "Google News BD")
        if not articles:
            rss_url_en = "https://news.google.com/rss?hl=en-US&gl=BD&ceid=BD:en"
            articles = _fetch_rss_items(rss_url_en, count, "Google News BD")

        summary_bn = "আকা, বাংলাদেশের শীর্ষ শিরোনাম:\n" + "\n".join(
            f"• {a['title']}" for a in articles[:count]
        ) if articles else "আকা, এই মুহূর্তে নতুন কোনো দেশীয় সংবাদ পাওয়া যায়নি।"

        return {
            "status": "success" if articles else "empty",
            "category": "bd",
            "articles": articles,
            "summary_bn": summary_bn,
        }

    elif cat in ("international", "world", "global"):
        rss_url = "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-US&gl=US&ceid=US:en"
        articles = _fetch_rss_items(rss_url, count, "World News")

        summary_bn = "আকা, আজকের আন্তর্জাতিক শীর্ষ সংবাদ:\n" + "\n".join(
            f"• {a['title']}" for a in articles[:count]
        ) if articles else "আকা, এই মুহূর্তে আন্তর্জাতিক সংবাদে কোনো আপডেট পাওয়া যায়নি।"

        return {
            "status": "success" if articles else "empty",
            "category": "international",
            "articles": articles,
            "summary_bn": summary_bn,
        }

    else: # 'all' or composite
        tech_res = get_live_news("tech", count=2)
        bd_res = get_live_news("bd", count=2)
        intl_res = get_live_news("international", count=1)

        combined = tech_res.get("articles", []) + bd_res.get("articles", []) + intl_res.get("articles", [])
        summary_bn = (
            "আকা, আজকের দিনটির নির্বাচিত সংবাদ:\n"
            + tech_res.get("summary_bn", "") + "\n\n"
            + bd_res.get("summary_bn", "")
        )
        return {
            "status": "success" if combined else "empty",
            "category": "all",
            "articles": combined,
            "summary_bn": summary_bn,
        }

def _fetch_rss_items(rss_url: str, count: int, default_source: str) -> List[Dict[str, Any]]:
    """Helper to parse standard RSS feeds safely with xml.etree.ElementTree."""
    items: List[Dict[str, Any]] = []
    try:
        resp = requests.get(rss_url, headers=HEADERS, timeout=5)
        if resp.status_code == 200:
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item")[:count]:
                title = item.findtext("title", "").strip()
                link = item.findtext("link", "").strip()
                # Clean title: Google news often appends ' - Source'
                clean_title = _clean_text(title)
                if clean_title:
                    items.append({
                        "title": clean_title,
                        "url": link,
                        "source": default_source,
                    })
    except Exception:
        pass
    return items

def search_web(query: str, max_results: int = 5) -> Dict[str, Any]:
    """
    Performs real-time web search via DuckDuckGo (DDGS).
    Zero API key required.
    """
    clean_q = (query or "").strip()
    if not clean_q:
        return {"status": "error", "message": "Search query cannot be empty"}

    results: List[Dict[str, Any]] = []

    # Try DDGS SDK
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS

        with DDGS() as ddgs:
            raw_results = list(ddgs.text(clean_q, max_results=max_results))
            for r in raw_results:
                results.append({
                    "title": _clean_text(r.get("title", "")),
                    "snippet": _clean_text(r.get("body", "")),
                    "url": r.get("href", ""),
                })
    except Exception:
        # Fallback to DuckDuckGo instant answer or HTML API if library hits transient block
        try:
            ia_url = f"https://api.duckduckgo.com/?q={urllib.parse.quote(clean_q)}&format=json&no_html=1&skip_disambig=1"
            resp = requests.get(ia_url, headers=HEADERS, timeout=4)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("AbstractText"):
                    results.append({
                        "title": data.get("Heading", clean_q),
                        "snippet": data.get("AbstractText"),
                        "url": data.get("AbstractURL", ""),
                    })
                for rel in data.get("RelatedTopics", [])[:max_results]:
                    if "Text" in rel:
                        results.append({
                            "title": rel.get("FirstURL", "").split("/")[-1].replace("_", " "),
                            "snippet": rel.get("Text"),
                            "url": rel.get("FirstURL", ""),
                        })
        except Exception:
            pass

    summary_bn = (
        f"আকা, '{clean_q}' নিয়ে ইন্টারনেটে যা পাওয়া গেছে:\n"
        + "\n".join(f"• {r['title']}: {r['snippet'][:120]}..." for r in results[:3])
    ) if results else f"আকা, '{clean_q}' সম্পর্কে সরাসরি কোনো তথ্য মেলেনি।"

    return {
        "status": "success" if results else "empty",
        "query": clean_q,
        "results_count": len(results),
        "results": results,
        "summary_bn": summary_bn,
    }

def lookup_wikipedia(topic: str, language: str = "bn") -> Dict[str, Any]:
    """
    Retrieves crisp Wikipedia summary in Bengali or English.
    """
    clean_top = (topic or "").strip()
    if not clean_top:
        return {"status": "error", "message": "Topic cannot be empty"}

    lang = "bn" if language == "bn" else "en"
    encoded = urllib.parse.quote(clean_top)
    url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{encoded}"

    try:
        resp = requests.get(url, headers=HEADERS, timeout=8)
        if resp.status_code == 200:
            data = resp.json()
            title = data.get("title", clean_top)
            extract = _clean_text(data.get("extract", ""))
            return {
                "status": "success",
                "topic": clean_top,
                "title": title,
                "extract": extract,
                "summary_bn": f"আকা, উইকিপিডিয়া অনুযায়ী '{title}': {extract}",
            }
        elif lang == "bn":
            # Fallback to English if Bengali page not found
            return lookup_wikipedia(clean_top, language="en")
    except Exception:
        pass

    return {
        "status": "not_found",
        "topic": clean_top,
        "message": "Wikipedia summary not available",
        "summary_bn": f"আকা, দুঃখিত! উইকিপিডিয়াতে '{clean_top}' সম্পর্কে সরাসরি নিবন্ধ পাওয়া যায়নি।"
    }

# ---------------------------------------------------------------------------
# GEMINI BRAIN CALLABLE TOOLS
# ---------------------------------------------------------------------------

def tool_get_weather(city: str = "Dhaka") -> Dict[str, Any]:
    """
    জ্বীনের লাইভ আবহাওয়া পূর্বাভাস টুল। ঢাকা বা বাংলাদেশের যেকোনো শহরের বর্তমান তাপমাত্রা,
    আর্দ্রতা, বৃষ্টি ও মেঘের অবস্থা জানতে এটি ব্যবহার করুন।
    """
    return get_weather(city=city)

def tool_get_live_news(category: str = "tech", count: int = 5) -> Dict[str, Any]:
    """
    জ্বীনের রিয়েল-টাইম সংবাদ পরিবেশন টুল।
    ক্যাটাগরি:
      - 'tech': Hacker News ও আজকের সেরা টেকনোলজি নিউজ
      - 'bd': বাংলাদেশের আজকের জাতীয় ও প্রধান সংবাদ
      - 'international': বৈশ্বিক ও বিশ্ব রাজনীতি সংবাদ
      - 'all': সব বিভাগের মিশ্রিত নির্বাচিত সংবাদ
    """
    return get_live_news(category=category, count=count)

def tool_search_web(query: str, max_results: int = 5) -> Dict[str, Any]:
    """
    জ্বীনের লাইভ ইন্টারনেট সার্চ টুল (DuckDuckGo Search)।
    যেকোনো তথ্য, সাম্প্রতিক ঘটনা বা প্রশ্নের সরাসরি উত্তর ইন্টারনেট থেকে খুঁজে পেতে এটি ব্যবহার করুন।
    """
    return search_web(query=query, max_results=max_results)

def tool_lookup_wikipedia(topic: str, language: str = "bn") -> Dict[str, Any]:
    """
    উইকিপিডিয়া থেকে বাংলা বা ইংরেজিতে যেকোনো বিষয়ের তাৎক্ষণিক অথেনটিক সংজ্ঞা ও বিবরণ পাওয়ার টুল।
    """
    return lookup_wikipedia(topic=topic, language=language)


_PRODUCT_STORES: Dict[str, Tuple[str, str]] = {
    "daraz": ("Daraz", "daraz.com.bd"),
    "startech": ("Star Tech", "startech.com.bd"),
    "ryans": ("Ryans", "ryans.com"),
    "pickaboo": ("Pickaboo", "pickaboo.com"),
    "amazon": ("Amazon", "amazon.com"),
}
_PRICE_RE = re.compile(
    r"(?:(৳|bdt|tk\.?|taka)\s*([\d,]+(?:\.\d{1,2})?)|([\d,]+(?:\.\d{1,2})?)\s*(৳|bdt|tk\.?|taka)|(\$)\s*([\d,]+(?:\.\d{1,2})?))",
    re.IGNORECASE,
)


def _extract_price(text: str) -> Tuple[str, float, str]:
    m = _PRICE_RE.search(str(text or ""))
    if not m:
        return "", 0.0, ""
    if m.group(1) and m.group(2):
        raw_num = m.group(2).replace(",", "")
        cur = "BDT"
        disp = f"৳{m.group(2)}"
    elif m.group(3) and m.group(4):
        raw_num = m.group(3).replace(",", "")
        cur = "BDT"
        disp = f"৳{m.group(3)}"
    elif m.group(5) and m.group(6):
        raw_num = m.group(6).replace(",", "")
        cur = "USD"
        disp = f"${m.group(6)}"
    else:
        return "", 0.0, ""
    try:
        val = float(raw_num)
    except ValueError:
        return "", 0.0, ""
    return disp, val, cur


def _infer_store(url: str) -> str:
    low = str(url or "").lower()
    for _key, (label, dom) in _PRODUCT_STORES.items():
        if dom in low:
            return label
    try:
        host = urllib.parse.urlsplit(low).hostname or ""
        return host.removeprefix("www.") or "Web"
    except Exception:
        return "Web"


def search_products(
    query: str,
    *,
    budget_bdt: int = 0,
    store: str = "",
    max_per_store: int = 3,
    open_top: bool = False,
    search_fn: Any = None,
    open_url_fn: Any = None,
) -> Dict[str, Any]:
    """Hybrid BD-first product search (parallel DDGS store queries + optional browser open)."""
    clean_q = (query or "").strip()
    if not clean_q:
        return {"status": "error", "message": "Product query cannot be empty", "products": []}

    store_key = str(store or "").strip().lower()
    if store_key in _PRODUCT_STORES:
        targets = [_PRODUCT_STORES[store_key]]
    else:
        # BD-first default store mix; Amazon included when explicitly asked above.
        targets = [
            _PRODUCT_STORES["daraz"],
            _PRODUCT_STORES["startech"],
            _PRODUCT_STORES["ryans"],
            _PRODUCT_STORES["pickaboo"],
        ]

    runner = search_fn or (lambda q_str, n: search_web(q_str, max_results=n).get("results", []))
    queries = [(label, f"site:{dom} {clean_q}") for label, dom in targets]

    collected: List[Dict[str, Any]] = []
    seen_urls = set()

    def _fetch(item):
        label, q_str = item
        try:
            return label, list(runner(q_str, max_per_store) or [])
        except Exception:
            return label, []

    with ThreadPoolExecutor(max_workers=min(4, len(queries))) as ex:
        for store_label, rows in ex.map(_fetch, queries):
            for r in rows:
                url = str(r.get("url") or "").strip()
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                title = _clean_text(r.get("title", ""))
                snippet = _clean_text(r.get("snippet", ""))
                price_text, price_num, currency = _extract_price(f"{title} {snippet}")
                if budget_bdt > 0 and currency == "BDT" and price_num > float(budget_bdt):
                    continue
                collected.append(
                    {
                        "title": title,
                        "store": _infer_store(url) or store_label,
                        "price_text": price_text,
                        "price_num": price_num,
                        "currency": currency,
                        "url": url,
                        "snippet": snippet[:160],
                    }
                )

    if not collected:
        fallback_rows = runner(f"{clean_q} price in Bangladesh", 5) or []
        for r in fallback_rows:
            url = str(r.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            title = _clean_text(r.get("title", ""))
            snippet = _clean_text(r.get("snippet", ""))
            price_text, price_num, currency = _extract_price(f"{title} {snippet}")
            if budget_bdt > 0 and currency == "BDT" and price_num > float(budget_bdt):
                continue
            collected.append(
                {
                    "title": title,
                    "store": _infer_store(url),
                    "price_text": price_text,
                    "price_num": price_num,
                    "currency": currency,
                    "url": url,
                    "snippet": snippet[:160],
                }
            )

    # Sort priced matches first (lowest price within budget), then unpriced matches.
    collected.sort(key=lambda p: (0 if p["price_num"] > 0 else 1, p["price_num"] if p["price_num"] > 0 else 1e18))
    top_items = collected[:8]

    opened_url = ""
    if open_top and top_items:
        opened_url = top_items[0]["url"]
        opener = open_url_fn
        if opener is None:
            import webbrowser

            opener = webbrowser.open
        try:
            opener(opened_url)
        except Exception:
            opened_url = ""

    if top_items:
        lines = []
        for item in top_items[:3]:
            p_part = f" — {item['price_text']}" if item["price_text"] else ""
            lines.append(f"{item['store']}: {item['title'][:60]}{p_part}")
        budget_note = f" (বাজেট ৳{budget_bdt}-এর মধ্যে)" if budget_bdt > 0 else ""
        summary_bn = f"আকা, '{clean_q}'{budget_note}-এর সেরা ফলাফল: " + "; ".join(lines) + "।"
        if opened_url:
            summary_bn += " প্রথম লিংকটি ব্রাউজারে খুলে দিয়েছি!"
    else:
        summary_bn = f"আকা, '{clean_q}'-এর জন্য সরাসরি কোনো প্রোডাক্ট ম্যাচ পাইনি।"

    return {
        "status": "success" if top_items else "empty",
        "query": clean_q,
        "budget_bdt": budget_bdt,
        "store": store_key or "bd-default",
        "count": len(top_items),
        "products": top_items,
        "opened_url": opened_url,
        "summary_bn": summary_bn,
    }


def tool_search_products(
    query: str,
    budget_bdt: int = 0,
    store: str = "",
    open_top: bool = False,
) -> Dict[str, Any]:
    """Search BD-first online stores (Daraz, Star Tech, Ryans, Pickaboo, or Amazon) with optional budget & browser open."""
    return search_products(query=query, budget_bdt=budget_bdt, store=store, open_top=open_top)
