"""
Unit tests for Jini Internet Intelligence Tool (tools/internet_tool.py)
"""
import pytest
from unittest.mock import patch, MagicMock

from tools.internet_tool import (
    get_weather,
    get_live_news,
    search_web,
    lookup_wikipedia,
    tool_get_weather,
    tool_get_live_news,
    tool_search_web,
    tool_lookup_wikipedia,
    WMO_WEATHER_CODES_BN,
)

def test_wmo_weather_codes():
    assert 0 in WMO_WEATHER_CODES_BN
    assert "পরিষ্কার" in WMO_WEATHER_CODES_BN[0]
    assert 95 in WMO_WEATHER_CODES_BN
    assert "বজ্রবৃষ্টি" in WMO_WEATHER_CODES_BN[95]

@patch("requests.get")
def test_get_weather_success(mock_get):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "current": {
            "temperature_2m": 31.5,
            "relative_humidity_2m": 65,
            "apparent_temperature": 37.0,
            "precipitation": 0.0,
            "weather_code": 2,
            "wind_speed_10m": 12.0
        },
        "daily": {
            "temperature_2m_max": [33.0],
            "temperature_2m_min": [25.0]
        }
    }
    mock_get.return_value = mock_resp

    res = get_weather("Dhaka")
    assert res["status"] == "success"
    assert res["city"] in ("Dhaka", "ঢাকা")
    assert res["temperature"] == 31.5
    assert res["feels_like"] == 37.0
    assert "আংশিক মেঘলা" in res["condition"]
    assert "ঢাকা" in res["summary_bn"]

@patch("requests.get")
def test_get_live_news_tech(mock_get):
    # Mock HN top stories
    top_resp = MagicMock()
    top_resp.status_code = 200
    top_resp.json.return_value = [101, 102]

    # Mock HN item
    item_resp = MagicMock()
    item_resp.status_code = 200
    item_resp.json.return_value = {
        "title": "New AI Architecture Announced",
        "score": 350,
        "url": "https://example.com/ai"
    }

    mock_get.side_effect = [top_resp, item_resp, item_resp]

    res = get_live_news("tech", count=2)
    assert res["status"] == "success"
    assert res["category"] == "tech"
    assert len(res["articles"]) == 2
    assert "New AI Architecture Announced" in res["articles"][0]["title"]
    assert "টেক দুনিয়ার" in res["summary_bn"]

@patch("requests.get")
def test_get_live_news_bd(mock_get):
    xml_content = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Google News</title>
        <item>
          <title>Stamford University campus festival begins</title>
          <link>https://news.google.com/item1</link>
        </item>
        <item>
          <title>Dhaka metro rail extends operating hours</title>
          <link>https://news.google.com/item2</link>
        </item>
      </channel>
    </rss>
    """
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.content = xml_content
    mock_get.return_value = mock_resp

    res = get_live_news("bd", count=2)
    assert res["status"] == "success"
    assert res["category"] == "bd"
    assert len(res["articles"]) == 2
    assert "Stamford University" in res["articles"][0]["title"]
    assert "বাংলাদেশের শীর্ষ" in res["summary_bn"]

@patch("requests.get")
def test_lookup_wikipedia(mock_get):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "title": "কৃত্রিম বুদ্ধিমত্তা",
        "extract": "কৃত্রিম বুদ্ধিমত্তা হলো মানব বুদ্ধিমত্তার অনুকরণের একটি প্রযুক্তি।"
    }
    mock_get.return_value = mock_resp

    res = lookup_wikipedia("কৃত্রিম বুদ্ধিমত্তা", language="bn")
    assert res["status"] == "success"
    assert "কৃত্রিম বুদ্ধিমত্তা" in res["title"]
    assert "অনুকরণ" in res["extract"]

def test_tool_wrappers_smoke():
    with patch("tools.internet_tool.get_weather") as mock_w:
        mock_w.return_value = {"status": "success", "summary_bn": "আবহাওয়া ঠিক আছে"}
        assert tool_get_weather("Dhaka")["status"] == "success"

    with patch("tools.internet_tool.get_live_news") as mock_n:
        mock_n.return_value = {"status": "success", "summary_bn": "খবর পাওয়া গেছে"}
        assert tool_get_live_news("tech")["status"] == "success"

    with patch("tools.internet_tool.search_web") as mock_s:
        mock_s.return_value = {"status": "success", "results": []}
        assert tool_search_web("query")["status"] == "success"

    with patch("tools.internet_tool.lookup_wikipedia") as mock_wiki:
        mock_wiki.return_value = {"status": "success", "extract": "summary"}
        assert tool_lookup_wikipedia("topic")["status"] == "success"
