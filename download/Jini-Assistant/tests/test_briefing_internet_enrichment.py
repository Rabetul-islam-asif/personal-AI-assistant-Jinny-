"""
Unit tests for internet enrichment in Daily Briefing (tools/briefing_tool.py)
"""
from unittest.mock import patch, MagicMock
from tools.briefing_tool import tool_get_all_today_updates

@patch("tools.briefing_tool.get_weather")
@patch("tools.briefing_tool.get_live_news")
def test_briefing_with_weather_and_news(mock_news, mock_weather):
    mock_weather.return_value = {
        "status": "success",
        "temperature": 29.5,
        "condition": "পরিষ্কার আকাশ",
        "summary_bn": "ঢাকার বর্তমান তাপমাত্রা ২৯.৫° সে.।"
    }
    mock_news.return_value = {
        "status": "success",
        "articles": [
            {"title": "OpenAI releases new reasoning model", "source": "Hacker News"},
            {"title": "Dhaka metro rail update", "source": "Google News BD"}
        ],
        "summary_bn": "শীর্ষ খবর..."
    }

    res = tool_get_all_today_updates()
    assert res["done"] is True
    assert "weather" in res
    assert res["weather"]["temperature"] == 29.5
    assert "news" in res
    assert len(res["news"]["articles"]) == 2

    # Verify highlights include weather
    highlights_str = " ".join(res.get("highlights", []))
    assert "Weather" in highlights_str or "তাপমাত্রা" in highlights_str
