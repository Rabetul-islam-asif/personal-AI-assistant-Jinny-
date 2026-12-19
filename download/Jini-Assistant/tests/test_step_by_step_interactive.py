"""Tests for universal step-by-step interactive workflow across apps, SafetyGate 'Post' confirm, and window handoff."""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.brain.router import select_tools_for_query
from jini.computer_use.instant import parse_instant_command
from jini.computer_use.loop import ComputerUseLoop
from jini.computer_use.resolver import match_ax
from jini.desktop.driver_base import FakeDesktopDriver, WindowInfo
from jini.desktop.elements import AxElement, AxElementTable
from jini.desktop.open_links import instant_link
from jini.desktop.start_apps import list_installed_apps
from jini.safety.gate import GateVerdict, SafetyGate
from jini.safety.modes import ExecutionMode
from tools.offline_intent_engine import parse_offline_intent


def test_s1_safety_gate_post_vs_posts_and_composer_typing():
    gate = SafetyGate()
    post_btn = AxElement(index=1, role="button", name="Post", automation_id="", rect=(0, 0, 80, 32))
    posts_tab = AxElement(index=2, role="tab", name="Posts", automation_id="", rect=(0, 0, 80, 32))
    composer = AxElement(index=3, role="textarea", name="Create a post", automation_id="", rect=(0, 0, 300, 120))

    # Clicking singular "Post" button -> CONFIRM (tier 4) in ANY app
    dec_btn = gate.evaluate({"verb": "el_press", "args": {"index": 1}}, mode=ExecutionMode.BACKGROUND, target_el=post_btn)
    assert dec_btn.verdict == GateVerdict.CONFIRM and dec_btn.tier == 4

    # Clicking plural "Posts" tab -> ALLOW
    dec_tab = gate.evaluate({"verb": "el_press", "args": {"index": 2}}, mode=ExecutionMode.BACKGROUND, target_el=posts_tab)
    assert dec_tab.verdict == GateVerdict.ALLOW

    # Typing draft into "Create a post" composer -> ALLOW so user can review before clicking Post
    dec_type = gate.evaluate(
        {"verb": "el_type", "args": {"index": 3, "text": "life is beautiful"}},
        mode=ExecutionMode.BACKGROUND,
        target_el=composer,
    )
    assert dec_type.verdict == GateVerdict.ALLOW


def test_s2_and_s4_all_9_interactive_steps_never_drop_tools():
    import jini_assistant as ja

    # All 9 exact step-by-step commands must either match Lane 0 instant OR get GUI tools armed!
    steps = [
        "open browser",
        "select 1st profile",
        "open facebook",
        "scroll down",
        "check friend request",
        "check notification",
        "scroll down",
        "select 2nd notification",
        "make a post that life is beautiful",
    ]
    for cmd in steps:
        off = parse_offline_intent(cmd)
        inst = parse_instant_command(cmd)
        qurl = ja._parse_quick_open_url(cmd)
        sel = ja._parse_select_target_intent(cmd)
        tools, is_act = select_tools_for_query(cmd, ja.TOOL_FUNCTIONS, max_tools=8)
        names = [t.__name__ for t in tools]
        handled_locally = any(x is not None for x in (off, inst, qurl, sel))
        has_gui = "tool_computer_use" in names and "tool_look_at_screen" in names
        assert handled_locally or (is_act and has_gui), f"Step {cmd!r} dropped tools: {names}"

    # Pure chat & knowledge explanations stay 0-tool fast path
    for chat in ("hello jini", "কেমন আছো জিমি?", "অপারেটিং সিস্টেমে fork সিস্টেম কল কীভাবে কাজ করে?"):
        t_chat, act_chat = select_tools_for_query(chat, ja.TOOL_FUNCTIONS, max_tools=8)
        assert t_chat == [] and act_chat is False

    # Everyday site aliases resolve instantaneously
    assert instant_link("facebook") == "https://www.facebook.com"
    assert instant_link("ফেসবুক") == "https://www.facebook.com"
    assert instant_link("instagram") == "https://www.instagram.com"
    assert instant_link("reddit") == "https://www.reddit.com"


def test_s3_popover_first_ordinal_matching_and_instant_select_any_app(monkeypatch):
    # Background page items + open popover dialog items: dialog wins for "2nd notification"
    tbl = AxElementTable([
        AxElement(index=1, role="listitem", name="Background row A", automation_id="", rect=(50, 100, 200, 40), in_dialog=False),
        AxElement(index=2, role="listitem", name="Background row B", automation_id="", rect=(50, 150, 200, 40), in_dialog=False),
        AxElement(index=10, role="listitem", name="Rahim commented", automation_id="", rect=(900, 100, 260, 50), in_dialog=True),
        AxElement(index=11, role="listitem", name="Karim sent request", automation_id="", rect=(900, 160, 260, 50), in_dialog=True),
    ])
    hit = match_ax("2nd notification", tbl)
    assert hit is not None and hit[0].index == 11

    # Cross-app examples: Explorer 2nd file, Chrome 1st profile, YouTube 3rd video
    prof_tbl = AxElementTable([
        AxElement(index=1, role="button", name="Asif", automation_id="p1", rect=(200, 300, 150, 180)),
        AxElement(index=2, role="button", name="Work", automation_id="p2", rect=(400, 300, 150, 180)),
    ])
    assert match_ax("1st profile", prof_tbl)[0].index == 1

    files_tbl = AxElementTable([
        AxElement(index=1, role="listitem", name="notes.docx", automation_id="", rect=(100, 100, 200, 28)),
        AxElement(index=2, role="listitem", name="report.pdf", automation_id="", rect=(100, 136, 200, 28)),
    ])
    assert match_ax("2nd file", files_tbl)[0].index == 2

    # Instant 0-LLM execution through try_instant_desktop_text
    import jini_assistant as ja

    drv = FakeDesktopDriver()
    drv._elements = list(prof_tbl)
    monkeypatch.setattr(ja, "get_desktop_driver", lambda: drv)
    monkeypatch.setattr(ja, "_make_hybrid_resolver", lambda d: __import__("jini.computer_use.resolver", fromlist=["HybridResolver"]).HybridResolver(driver=d))
    ja.get_mode_manager().set_mode(ExecutionMode.BACKGROUND)
    ja.get_kill_switch().reset()

    out = ja.try_instant_desktop_text("select 1st profile")
    assert out is not None
    assert drv.executed[-1][0].verb == "el_press"
    assert drv.executed[-1][0].args["index"] == 1


def test_s4_window_handoff_and_cross_platform_start_apps(monkeypatch):
    from jini.computer_use.journal import Journal

    class _SpawnerDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self._active = WindowInfo(hwnd=10, pid=1, title="Who's using Chrome?", process_name="chrome.exe")
            self._elements = [
                AxElement(index=1, role="button", name="Asif", automation_id="p1", rect=(200, 200, 120, 120), hwnd=10),
            ]

        def execute(self, command, **kwargs):
            res = super().execute(command, **kwargs)
            # Clicking profile card closes picker and focuses a newly opened Chrome window
            if command.verb == "el_press":
                self._active = WindowInfo(hwnd=20, pid=1, title="New Tab - Google Chrome", process_name="chrome.exe")
            return res

    drv = _SpawnerDriver()
    j = Journal()
    calls = [0]

    def _planner(_ctx):
        calls[0] += 1
        if calls[0] == 1:
            return {"commands": ["el_press #1"], "done": False}
        return {"commands": ['done "opened profile"'], "done": True}

    res = ComputerUseLoop(driver=drv, planner_fn=_planner, journal=j).run(
        "select 1st profile", mode=ExecutionMode.BACKGROUND, try_instant=False
    )
    assert res.ok
    assert any("New Tab - Google Chrome" in w for w, _ in j.recent())

    # Cross-platform guard: list_installed_apps returns [] cleanly on non-Windows via query_fn or platform mock
    from jini.desktop import start_apps

    monkeypatch.setattr(start_apps.sys, "platform", "linux")
    assert start_apps._query_windows_start_apps() == []
    assert list_installed_apps(force_refresh=True) == []
