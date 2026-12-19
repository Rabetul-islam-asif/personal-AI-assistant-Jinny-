"""Regression tests for installed-app/PWA priority, WhatsApp.Root.exe, offline intent fixes, and in-window search."""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.desktop.driver_base import FakeDesktopDriver, WindowInfo
from jini.desktop.elements import AxElement
from jini.desktop.start_apps import InstalledApp, _is_safe_app_id, find_installed_app, launch_installed_app
from jini.desktop.window_control import (
    find_app_window,
    find_site_window,
    format_open_windows_for_prompt,
)
from jini.safety.modes import ExecutionMode
from tools.offline_intent_engine import execute_offline_intent, parse_offline_intent

_SAMPLE_APPS = [
    InstalledApp(name="YouTube", app_id="Brave._crx_agimnkijcamfeangaknmldooml"),
    InstalledApp(name="Google Classroom", app_id="Chrome._crx_kjcjfjccmpldfijeanhihmolck"),
    InstalledApp(name="WhatsApp", app_id="5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"),
    InstalledApp(name="Gmail", app_id="Chrome._crx_fmgjjmmmlfcabfkddbjimcfncm"),
]


def test_start_apps_matches_and_launches_pwas_and_store_apps():
    yt = find_installed_app("youtube", apps=_SAMPLE_APPS)
    assert yt is not None and yt.is_pwa
    cls = find_installed_app("classroom", apps=_SAMPLE_APPS)
    assert cls is not None and cls.name == "Google Classroom" and cls.is_pwa
    wa = find_installed_app("হোয়াটসঅ্যাপ", apps=_SAMPLE_APPS)
    assert wa is not None and wa.name == "WhatsApp" and not wa.is_pwa

    assert not _is_safe_app_id("bad;calc")
    assert not _is_safe_app_id("..\\evil")
    assert not _is_safe_app_id('foo"bar')

    spawned = []
    launched = launch_installed_app("youtube", apps=_SAMPLE_APPS, spawn_fn=lambda cmd: spawned.append(cmd))
    assert launched is not None
    assert spawned == [["explorer.exe", "shell:AppsFolder\\Brave._crx_agimnkijcamfeangaknmldooml"]]


def test_window_control_matches_whatsapp_root_and_standalone_pwas():
    wins = [
        WindowInfo(hwnd=11, pid=1, title="WhatsApp", process_name="WhatsApp.Root.exe"),
        WindowInfo(hwnd=22, pid=2, title="YouTube", process_name="brave.exe"),
        WindowInfo(hwnd=33, pid=3, title="Home - Classroom - Google Chrome", process_name="chrome.exe"),
    ]
    wa = find_app_window(wins, "whatsapp")
    assert wa is not None and wa.hwnd == 11
    yt = find_site_window(wins, "https://www.youtube.com")
    assert yt is not None and yt.hwnd == 22
    cls = find_site_window(wins, "https://classroom.google.com")
    assert cls is not None and cls.hwnd == 33

    desc = format_open_windows_for_prompt(wins)
    assert "Open windows" in desc and "WhatsApp" in desc and "YouTube" in desc


def test_offline_intent_fixes_love_song_and_classroom_open(monkeypatch):
    # "play love song" must keep "love song" instead of truncating to "love"
    assert parse_offline_intent("play love song") == {"action": "play_youtube", "query": "love song"}
    assert parse_offline_intent("play a song") == {"action": "play_youtube", "query": "popular bangla songs"}
    assert parse_offline_intent("play sad music") == {"action": "play_youtube", "query": "sad music"}

    # "open google classroom" must NOT be hijacked into get_deadlines
    assert parse_offline_intent("open google classroom") is None
    assert parse_offline_intent("ক্লাসরুম খোলো") is None
    assert parse_offline_intent("check google classroom assignments") == {"action": "get_deadlines"}
    assert parse_offline_intent("আজকে কী অ্যাসাইনমেন্ট আছে") == {"action": "get_deadlines"}

    # execute_offline_intent prefers jini_assistant PWA-first & tab-reuse helpers
    import jini_assistant as ja

    calls = []
    monkeypatch.setattr(ja, "_open_app_or_site", lambda app, url: (calls.append(("open", app, url)), {"ok": True, "launched_app": "YouTube"})[1])
    monkeypatch.setattr(ja, "tool_play_youtube_video", lambda q: (calls.append(("play", q)), {"done": True, "reused_tab": True})[1])
    r_open = execute_offline_intent({"action": "open_youtube"})
    r_play = execute_offline_intent({"action": "play_youtube", "query": "love song"})
    assert "ইউটিউব অ্যাপ" in r_open
    assert "love song" in r_play
    assert ("open", "youtube", "https://www.youtube.com") in calls
    assert ("play", "love song") in calls


def test_in_window_search_and_youtube_background_reuse(monkeypatch):
    import jini_assistant as ja

    assert ja._parse_in_window_search_query("search love song") == "love song"
    assert ja._parse_in_window_search_query("love song সার্চ করো") == "love song"
    assert ja._parse_in_window_search_query("search product laptop") is None
    assert ja._parse_in_window_search_query("search online for python") is None

    drv = FakeDesktopDriver()
    drv._windows = [WindowInfo(hwnd=77, pid=1, title="YouTube", process_name="brave.exe")]
    drv._active = drv._windows[0]
    drv._elements = [
        AxElement(index=1, role="combobox", name="Search", automation_id="search", rect=(400, 30, 360, 36), hwnd=77),
        AxElement(index=2, role="button", name="Search", automation_id="search-btn", rect=(770, 30, 48, 36), hwnd=77),
    ]
    monkeypatch.setattr(ja, "get_desktop_driver", lambda: drv)
    ja.get_mode_manager().set_mode(ExecutionMode.BACKGROUND)
    ja.get_kill_switch().reset()
    ja.get_action_journal().clear()

    # Follow-up "search love song" reuses the open YouTube PWA in BACKGROUND mode via UIA (zero new tab!)
    reply = ja.try_instant_desktop_text("search love song")
    assert reply is not None and "love song" in reply
    assert [c.verb for c, _ in drv.executed] == ["el_type", "el_press"]
    assert drv.executed[0][0].args["text"] == "love song"

    # tool_play_youtube_video also reuses the open YouTube PWA in BACKGROUND mode
    drv.executed.clear()
    res = ja.tool_play_youtube_video("habib songs")
    assert res["done"] is True and res["reused_tab"] is True and res["via"] == "uia-search"
    assert drv.executed[0][0].args["text"] == "habib songs"

    # _open_url_instant launches installed YouTube PWA when no YouTube window is open
    drv._windows = []
    launched = []
    from jini.desktop import start_apps

    monkeypatch.setattr(
        start_apps,
        "launch_installed_app",
        lambda name: (launched.append(name), InstalledApp(name="YouTube", app_id="Brave._crx_test"))[1]
        if name == "youtube"
        else None,
    )
    out_u = ja._open_url_instant("https://www.youtube.com", drv)
    assert out_u["ok"] is True and out_u.get("launched_app") == "YouTube"
    assert launched == ["youtube"]
