"""
Unit tests for Brain Internet Intelligence Tools registration in jini_assistant.py
"""
import pytest
from jini_assistant import TOOL_FUNCTIONS, TOOLS, SYSTEM_PROMPT

def test_brain_internet_tools_registered():
    tool_names = [fn.__name__ for fn in TOOL_FUNCTIONS]
    assert "tool_get_weather" in tool_names
    assert "tool_get_live_news" in tool_names
    assert "tool_search_web" in tool_names
    assert "tool_lookup_wikipedia" in tool_names

    assert "tool_get_weather" in TOOLS
    assert "get_weather" in TOOLS
    assert "tool_get_live_news" in TOOLS
    assert "get_live_news" in TOOLS
    assert "tool_search_web" in TOOLS
    assert "search_web" in TOOLS
    assert "tool_lookup_wikipedia" in TOOLS
    assert "lookup_wikipedia" in TOOLS

def test_brain_internet_instructions_in_prompt():
    assert "tool_get_weather" in SYSTEM_PROMPT or "আবহাওয়া" in SYSTEM_PROMPT
    assert "tool_get_live_news" in SYSTEM_PROMPT or "tech news" in SYSTEM_PROMPT
    assert "tool_search_web" in SYSTEM_PROMPT or "search" in SYSTEM_PROMPT
