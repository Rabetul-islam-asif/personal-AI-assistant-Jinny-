"""Tests for query router, streaming loop, warm OCR, URL launcher, and hybrid Classroom/product tools."""

from __future__ import annotations

import os
import sys
import time

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.brain.router import (
    direct_tool_reply,
    parse_direct_fast_route,
    parse_direct_product_intent,
    select_tools_for_query,
)
from jini.computer_use.loop import ComputerUseLoop
from jini.computer_use.ocr import _digest_misses, recognize_frame_words
from jini.desktop.driver_base import FakeDesktopDriver, WindowInfo
from jini.desktop.elements import AxElement
from jini.desktop.frame_ring import Frame
from jini.desktop.open_links import instant_link, link_error
from jini.desktop.window_control import find_site_window
from jini.safety.modes import ExecutionMode
from tools.classroom_tool import ClassroomManager
from tools.internet_tool import search_products


def _make_dummy_tools():
    names = [
        "tool_control_applications", "tool_keyboard_mouse_media", "tool_system_power_and_shell",
        "tool_play_youtube_video", "tool_focus_window", "tool_list_open_windows",
        "tool_get_today_class_schedule", "tool_check_class_changes", "tool_check_today_classroom",
        "tool_check_classroom_deadlines", "tool_get_classroom_announcements", "tool_get_all_today_updates",
        "tool_generate_lab_report", "tool_read_unread_emails", "tool_search_emails", "tool_send_email",
        "tool_draft_linkedin_post", "tool_publish_linkedin_post", "tool_get_linkedin_status",
        "tool_get_class_messenger_updates", "tool_summarize_messenger_announcements",
        "tool_send_telegram_message", "tool_get_telegram_status", "tool_search_products",
        "tool_search_web", "tool_lookup_wikipedia", "tool_get_weather", "tool_get_live_news",
        "tool_computer_use", "tool_look_at_screen", "tool_annotate_screen", "tool_run_ui_routine",
        "tool_manage_app_note", "tool_save_screenshot", "tool_attach_browser_file",
        "tool_set_voice_reminder", "tool_get_active_reminders", "tool_check_upcoming_departure_alerts",
        "tool_get_model_status", "tool_run_system_self_diagnostic", "tool_heal_model_registry",
    ]
    out = []
    for n in names:
        fn = lambda: None
        fn.__name__ = n
        out.append(fn)
    return out


# ----------------------------------------------------------------- P1: Router & Tool Scoping
def test_p1_tool_scoping_and_direct_routing():
    all_tools = _make_dummy_tools()
    chat_tools, is_action = select_tools_for_query("hello jini", all_tools, max_tools=8)
    assert chat_tools == [] and is_action is False

    acad_tools, acad_act = select_tools_for_query("আজকে ক্লাসরুমে কী অ্যাসাইনমেন্ট আছে?", all_tools, max_tools=8)
    assert acad_act is True and 1 <= len(acad_tools) <= 8
    assert any(f.__name__ == "tool_check_today_classroom" for f in acad_tools)

    prod_tools, prod_act = select_tools_for_query("search product sony xm5 price on daraz", all_tools, max_tools=8)
    assert prod_act is True and 1 <= len(prod_tools) <= 8
    assert any(f.__name__ == "tool_search_products" for f in prod_tools)

    route_cls = parse_direct_fast_route("check google classroom today")
    assert route_cls is not None and route_cls["kind"] == "classroom_today"

    route_prod = parse_direct_product_intent("find price of laptop under 60000 on startech")
    assert route_prod is not None
    assert route_prod["budget_bdt"] == 60000
    assert route_prod["store"] == "startech"

    assert direct_tool_reply({"summary_bn": "হয়ে গেছে আকা!"}) == "হয়ে গেছে আকা!"
    assert direct_tool_reply({"done": True}) is None

    # Confirm engine.py dead UnboundLocalError blocks are gone
    src = open(os.path.join(ROOT_DIR, "jini", "brain", "engine.py"), "r", encoding="utf-8").read()
    assert src.count("notes_mgr = AppNotesManager()") == 1


# ----------------------------------------------------------------- P2: Streaming Planner & Optimistic Cue
def test_p2_streaming_line_dispatch_and_optimistic_overlay():
    timestamps = {}
    overlays_seen_at_gate = []

    class _StreamDriver(FakeDesktopDriver):
        def draw_overlay(self, shapes):
            self.overlays = list(shapes)
            return True

        def execute(self, command, **kwargs):
            if command.verb == "el_press":
                timestamps["first_exec"] = time.perf_counter()
            return super().execute(command, **kwargs)

    class _SpyGate:
        def evaluate(self, cmd, mode=ExecutionMode.BACKGROUND, target_el=None):
            from jini.safety.gate import GateDecision, GateVerdict

            overlays_seen_at_gate.append(len(drv.overlays))
            return GateDecision(verdict=GateVerdict.ALLOW, reason="ok", tier=0)

    drv = _StreamDriver()
    drv._elements = [
        AxElement(index=1, role="button", name="Go", automation_id="go", rect=(100, 100, 80, 32), hwnd=1001),
    ]
    seen_frame_changed = []

    def _planner(ctx):
        seen_frame_changed.append(ctx.get("frame_changed"))

        def _gen():
            yield "el_press #1"
            time.sleep(0.06)
            timestamps["second_yield"] = time.perf_counter()
            yield 'done "finished"'

        return {"commands": _gen(), "done": False}

    res = ComputerUseLoop(driver=drv, planner_fn=_planner, safety_gate=_SpyGate()).run(
        "click go", mode=ExecutionMode.BACKGROUND, try_instant=False
    )
    assert res.ok
    assert seen_frame_changed == [True]
    # Line #1 executed BEFORE line #2 even finished yielding
    assert timestamps["first_exec"] < timestamps["second_yield"]
    # Optimistic target circle was visible WHILE SafetyGate decided
    assert overlays_seen_at_gate and overlays_seen_at_gate[0] >= 1
    # Cleared after execution
    assert len(drv.overlays) == 0


# ----------------------------------------------------------------- P3: OCR Miss Circuit Breaker
def test_p3_ocr_digest_miss_circuit_breaker():
    class _EmptyWorker:
        def __init__(self):
            self.calls = 0

        def recognize(self, _path, timeout_s=0.7):
            self.calls += 1
            return []

    _digest_misses.clear()
    fr = Frame(seq=1, ts=1.0, width=100, height=40, scale=1.0, jpeg_bytes=b"", digest="miss-digest-1", image=None)
    # Without image pixels, falls through safely; test digest cache directly
    _digest_misses["miss-digest-1"] = 2
    worker = _EmptyWorker()
    assert recognize_frame_words(fr, worker=worker) == []
    assert worker.calls == 0
    _digest_misses.clear()


# ----------------------------------------------------------------- P4: 0ms URLs & Hybrid Classroom
def test_p4_open_links_tab_reuse_and_classroom_today(monkeypatch):
    assert instant_link("classroom.google.com") == "https://classroom.google.com"
    assert instant_link("classroom") == "https://classroom.google.com"
    assert instant_link("দারাজ") == "https://www.daraz.com.bd"
    assert instant_link("notes.txt") is None
    assert instant_link("calc.exe") is None
    assert link_error("https://classroom.google.com") is None
    assert link_error("file:///etc/passwd") is not None
    assert link_error("javascript:alert(1)") is not None

    # Classroom site-tab matching
    drv = FakeDesktopDriver()
    drv._windows = [
        WindowInfo(hwnd=55, pid=1, title="Home - Google Classroom - Google Chrome", process_name="chrome.exe"),
    ]
    found = find_site_window(drv.list_windows(), "https://classroom.google.com")
    assert found is not None and found.hwnd == 55

    # Classroom days_ahead=0 catches assignments due at 23:59 today
    mgr = ClassroomManager()
    cw = [{"id": "c1", "title": "OS Lab 3", "dueDate": {"year": 2026, "month": 12, "day": 20}, "dueTime": {"hours": 23, "minutes": 59}}]
    due_today = mgr.filter_pending_coursework("CSE 301", cw, {}, 2026, 12, 20, 0)
    assert len(due_today) == 1 and due_today[0]["title"] == "OS Lab 3"

    # try_instant_desktop_text opens safe URL in Background mode WITHOUT Drive consent popup
    import jini_assistant as ja

    opened = []
    monkeypatch.setattr(ja, "get_desktop_driver", lambda: drv)
    monkeypatch.setattr(ja, "_open_url_instant", lambda url, _d=None: (opened.append(url), {"ok": True, "url": url})[1])
    reply = ja.try_instant_desktop_text("open classroom.google.com")
    assert reply is not None
    assert opened == ["https://classroom.google.com"]

    # Hybrid Classroom fallback opens Chrome when API not configured
    monkeypatch.setattr(ja, "tool_check_classroom_deadlines", lambda days_ahead=0: {"done": False, "configured": False})
    monkeypatch.setattr(ja, "tool_get_today_class_schedule", lambda _d="today": {"classes": [{"course": "Compiler"}]})
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ja.time, "sleep", lambda _s: None)
    hc = ja.tool_check_today_classroom()
    assert hc["done"] is True and hc["browser_fallback"] is True and hc["opened"] is True
    assert "Compiler" in hc["summary_bn"]


# ----------------------------------------------------------------- P5: Hybrid Product Search
def test_p5_search_products_parallel_budget_and_open_top():
    def _mock_search(q_str: str, _n: int):
        if "daraz.com.bd" in q_str:
            return [{"title": "Logitech G102 Gaming Mouse", "snippet": "Price Tk 2,150", "url": "https://www.daraz.com.bd/g102"}]
        if "startech.com.bd" in q_str:
            return [
                {"title": "Logitech G102 Lightsync", "snippet": "Price ৳1,990", "url": "https://www.startech.com.bd/g102"},
                {"title": "Logitech G Pro X Superlight", "snippet": "Price ৳16,500", "url": "https://www.startech.com.bd/gprox"},
            ]
        return []

    opened = []
    res = search_products(
        "logitech mouse",
        budget_bdt=3000,
        open_top=True,
        search_fn=_mock_search,
        open_url_fn=lambda u: opened.append(u),
    )
    assert res["status"] == "success"
    assert res["count"] == 2  # G Pro X (16,500) filtered out by budget=3000
    assert res["products"][0]["store"] == "Star Tech"
    assert res["products"][0]["price_num"] == 1990.0
    assert opened == ["https://www.startech.com.bd/g102"]
    assert "Star Tech" in res["summary_bn"]
