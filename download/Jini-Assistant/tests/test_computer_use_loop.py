"""Tests for Phase 3 ComputerUseLoop, Instant, verify_os, Decider, Motion, Resolver, and rebuilt Brain tools."""

import os
import sys
from types import SimpleNamespace

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_instant_command_parsing_and_browser_gating():
    from jini.computer_use.instant import execute_instant_command, parse_instant_command
    from jini.desktop.driver_base import FakeDesktopDriver, WindowInfo
    from jini.safety.modes import ExecutionMode

    # Universal instant commands
    c_clear = parse_instant_command("clear annotations!")
    assert c_clear is not None and c_clear.verb == "draw" and c_clear.args.get("action") == "clear"

    c_scroll = parse_instant_command("scroll down 12")
    assert c_scroll is not None and c_scroll.verb == "scroll" and c_scroll.args["dy"] == -12

    c_open = parse_instant_command("open https://example.com/docs")
    assert c_open is not None and c_open.verb == "open_target"

    # Malformed URL / multi-clause connectors rejected
    assert parse_instant_command("open -rf") is None
    assert parse_instant_command("scroll down and delete") is None

    # Browser shortcuts allowed ONLY when active window is a browser
    assert parse_instant_command("next tab", active_window_title="Notepad") is None
    c_tab = parse_instant_command("next tab", active_window_title="Docs - Google Chrome")
    assert c_tab is not None and c_tab.verb == "press" and c_tab.args["keys"] == ["ctrl", "tab"]

    drv = FakeDesktopDriver(windows=[WindowInfo(hwnd=1, pid=10, title="Notes", process_name="notepad.exe")])
    drv.start()
    res = execute_instant_command("clear overlay", driver=drv, mode=ExecutionMode.BACKGROUND)
    assert res is not None and res.ok is True and res.via == "overlay"


def test_verify_os_predicates_and_hybrid_verifier():
    from PIL import Image, ImageDraw
    from jini.computer_use.verify_os import (
        ElementStateChanged,
        FocusChanged,
        HybridVerifier,
        RoiChanged,
        VerifyResult,
        VerifyVerdict,
        WindowTitleContains,
        verify_os,
    )
    from jini.desktop.elements import AxElement, AxElementTable
    from jini.desktop.frame_ring import Frame

    img_a = Image.new("RGB", (100, 100), color=(0, 0, 0))
    img_b = Image.new("RGB", (100, 100), color=(0, 0, 0))
    ImageDraw.Draw(img_b).rectangle([60, 60, 90, 90], fill=(255, 255, 255))

    f1 = Frame(seq=1, ts=0.1, width=100, height=100, scale=1.0, jpeg_bytes=b"a", digest="111", active_window_title="Inbox", active_window_pid=10, image=img_a)
    f2 = Frame(seq=2, ts=0.2, width=100, height=100, scale=1.0, jpeg_bytes=b"b", digest="222", active_window_title="Compose - Mail", active_window_pid=20, image=img_b)

    assert verify_os(f1, f2, predicate=WindowTitleContains("Compose")).verdict == VerifyVerdict.CONFIRMED
    assert verify_os(f1, f2, predicate=WindowTitleContains("Settings")).verdict == VerifyVerdict.CONTRADICTED
    assert verify_os(f1, f2, predicate=FocusChanged()).verdict == VerifyVerdict.CONFIRMED
    assert verify_os(f1, f2, predicate=RoiChanged(bounds=(0, 0, 30, 30))).verdict == VerifyVerdict.CONTRADICTED
    assert verify_os(f1, f2, predicate=RoiChanged(bounds=(55, 55, 40, 40))).verdict == VerifyVerdict.CONFIRMED

    t1 = AxElementTable([AxElement(index=1, role="checkbox", name="Agree", automation_id="a", rect=(0, 0, 20, 20), value="off")])
    t2 = AxElementTable([AxElement(index=1, role="checkbox", name="Agree", automation_id="a", rect=(0, 0, 20, 20), value="on")])
    assert verify_os(f1, f2, predicate=ElementStateChanged(1), before_ax=t1, after_ax=t2).verdict == VerifyVerdict.CONFIRMED

    # HybridVerifier skips vision_fn when OS proves result, calls vision_fn only when UNCERTAIN
    vision_calls = []
    hv = HybridVerifier(vision_fn=lambda exp, b, a: (vision_calls.append(exp), VerifyResult(VerifyVerdict.CONFIRMED, "v"))[1])
    r_os = hv.verify("open compose", f1, f2, predicate=WindowTitleContains("Compose"))
    assert r_os.method == "os" and vision_calls == []
    r_vis = hv.verify("unchanged", f1, f1)
    assert r_vis.method == "vision" and len(vision_calls) == 1


def test_decider_local_and_structured_fail_closed():
    from jini.computer_use.decider import (
        LocalHeuristicDecider,
        MalformedDecision,
        StructuredDecider,
        make_gate_decider,
        question_addressed,
        question_risk,
    )
    from jini.desktop.elements import AxElement
    from jini.safety.gate import GateVerdict, SafetyGate

    dec = LocalHeuristicDecider()
    # Zero-width + Cyrillic lookalike ("Sеnd" with Cyrillic е) caught cleanly
    ans_obf = dec.decide([question_risk(5)], text="S\u200b\u0435nd Email")
    assert ans_obf[0].score == 4.0

    ans_cancel = dec.decide([question_risk(5)], text="বাতিল")
    assert ans_cancel[0].score == 0.0

    ans_addr = dec.decide([question_addressed()], text="Jinni open Chrome")
    assert ans_addr[0].probability >= 0.8

    bad_struct = StructuredDecider(lambda *_a: [{"score": 99}])  # out of range 0..4
    with pytest.raises(MalformedDecision):
        bad_struct.decide([question_risk(5)], text="click OK")

    # SafetyGate integration fails closed if StructuredDecider raises MalformedDecision
    gate = SafetyGate(decider_fn=make_gate_decider(bad_struct))
    btn = AxElement(index=1, role="button", name="OK", automation_id="ok", rect=(0, 0, 50, 20))
    d = gate.evaluate("el_press #1", target_el=btn)
    assert d.verdict == GateVerdict.CONFIRM


def test_hybrid_resolver_and_minimum_jerk_motion():
    from jini.computer_use.resolver import HybridResolver, match_ax
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement, AxElementTable
    from jini.desktop.motion import drive_eased_move, minimum_jerk_points
    from jini.safety.killswitch import KillSwitch

    els = [
        AxElement(index=1, role="button", name="Open", automation_id="o1", rect=(10, 10, 80, 30), hwnd=1),
        AxElement(index=2, role="button", name="Result", automation_id="r1", rect=(10, 60, 120, 30), hwnd=1),
        AxElement(index=3, role="button", name="Result", automation_id="r2", rect=(10, 100, 120, 30), hwnd=1),
        AxElement(index=4, role="field", name="Password", automation_id="pwd", rect=(10, 150, 120, 30), is_password=True, hwnd=1),
    ]
    tbl = AxElementTable(els)
    hit = match_ax("second result button", tbl)
    assert hit is not None and hit[0].index == 3

    grounder_calls = []
    drv = FakeDesktopDriver(elements=els)
    drv.start()
    res = HybridResolver(driver=drv, grounder_fn=lambda t, _f: (grounder_calls.append(t), (500, 400))[1])
    found_ax = res.resolve("Open button")
    assert found_ax is not None and found_ax.via == "ax" and grounder_calls == []

    # Password element must NEVER match via AX
    found_miss = res.resolve("hidden icon not in tree")
    assert found_miss is not None and found_miss.via.startswith("grounder:") and len(grounder_calls) == 1

    pts = minimum_jerk_points((0.1, 0.1), (0.8, 0.7), steps=6)
    assert len(pts) == 6 and pts[-1] == pytest.approx((0.8, 0.7))

    ks = KillSwitch()
    ks.trigger("stop mid move")
    assert drive_eased_move(drv, (0.1, 0.1), (0.9, 0.9), kill_switch=ks, sleep_fn=lambda _s: None) is False


def test_computer_use_loop_executes_guards_confirm_and_telemetry(tmp_path):
    from jini.computer_use.app_notes import AppNotesManager
    from jini.computer_use.loop import ComputerUseLoop
    from jini.computer_use.routines import RoutineManager
    from jini.core.telemetry import JsonlTelemetryLogger
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement
    from jini.safety.killswitch import KillSwitch
    from jini.safety.modes import ExecutionMode, ModeManager
    from tools.memory_store import MemoryStore

    db = MemoryStore(db_path=str(tmp_path / "cu.db"))
    notes = AppNotesManager(db)
    notes.add("FixtureApp", "Prefer clicking Search first")
    routines = RoutineManager(db)
    log_path = tmp_path / "computer_use.jsonl"
    telem = JsonlTelemetryLogger(str(log_path))

    drv = FakeDesktopDriver(
        elements=[
            AxElement(index=1, role="searchfield", name="Search contacts", automation_id="q", rect=(200, 200, 200, 30), hwnd=1001),
            AxElement(index=2, role="button", name="Find", automation_id="go", rect=(420, 200, 60, 30), hwnd=1001),
            AxElement(index=3, role="button", name="Delete Account", automation_id="del", rect=(500, 200, 90, 30), hwnd=1001),
        ]
    )

    seen_notes = []

    def _planner(ctx):
        seen_notes.append(ctx["app_notes"])
        if ctx["step"] == 1:
            return {"commands": ['el_type #1 "alice"', 'click @"Find"', 'done "Completed lookup"']}
        return {"commands": ['done "Finished"']}

    loop = ComputerUseLoop(
        driver=drv,
        planner_fn=_planner,
        mode_manager=ModeManager(ExecutionMode.BACKGROUND),
        telemetry=telem,
        app_notes=notes,
        routine_manager=routines,
    )
    res = loop.run("find alice in contacts", target_app="FixtureApp", routine_name="lookup_alice")
    assert res.ok is True
    assert drv.released_count >= 1
    assert any("Prefer clicking Search first" in n for n in seen_notes)
    # `click @"Find"` converted automatically to pointer-free `el_press #2` in Background mode
    assert any(cmd.verb == "el_press" and cmd.args.get("index") == 2 for cmd, _m in drv.executed)
    assert res.routine_saved == "lookup_alice"
    assert log_path.exists() and len(log_path.read_text(encoding="utf-8").splitlines()) >= 2

    # Confirmation required for destructive button fails closed when declined/missing confirm_fn
    declined_loop = ComputerUseLoop(
        driver=FakeDesktopDriver(
            elements=[AxElement(index=3, role="button", name="Delete Account", automation_id="del", rect=(500, 200, 90, 30), hwnd=1001)]
        ),
        planner_fn=lambda _c: ['el_press #3'],
        telemetry=JsonlTelemetryLogger(str(tmp_path / "dec.jsonl")),
    )
    res_declined = declined_loop.run("delete account")
    assert res_declined.ok is False and res_declined.aborted_reason == "confirmation_denied"

    # Double-Esc KillSwitch aborts loop cleanly
    ks = KillSwitch()
    ks.on_escape(1.0)
    ks.on_escape(1.2)
    res_ks = ComputerUseLoop(
        driver=FakeDesktopDriver(),
        planner_fn=lambda _c: ['el_press #2'],
        kill_switch=ks,
        telemetry=JsonlTelemetryLogger(str(tmp_path / "ks.jsonl")),
    ).run("click Go")
    assert res_ks.ok is False and "Esc" in res_ks.aborted_reason


def test_brain_streaming_clauses_and_jini_assistant_phase3_tools(monkeypatch, tmp_path):
    import jini_assistant
    from jini.brain import engine as engine_mod
    from jini.core.config import CONFIG
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.safety.modes import ExecutionMode

    # Verify new Phase 3 tools registered
    for name in ("tool_computer_use", "tool_annotate_screen", "tool_run_ui_routine", "tool_manage_app_note"):
        assert name in jini_assistant.TOOLS
        assert name.removeprefix("tool_") in jini_assistant.TOOLS

    # Verify clause-pipelined streaming Brain.ask works and honors last_turn_spoken
    monkeypatch.setenv("GEMINI_API_KEY", "test-stream-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setitem(CONFIG, "model", "gemini-3.5-flash")

    class DummyModelsStream:
        def generate_content_stream(self, **_kwargs):
            for tok in ("হুকুম করো আকা! ", "কাজ শেষ করেছি।"):
                p = SimpleNamespace(text=tok, function_call=None, thought=False)
                yield SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[p]))])

    dummy_client = SimpleNamespace(models=DummyModelsStream())
    for mod in (engine_mod, jini_assistant):
        monkeypatch.setattr(mod, "genai_client", lambda: dummy_client, raising=False)
        monkeypatch.setattr(mod, "genai", SimpleNamespace(__name__="google.genai"), raising=False)
        monkeypatch.setattr(mod, "parse_offline_intent", lambda _t: None, raising=False)

    spoken = []
    brain = engine_mod.Brain(tools={}, tool_functions=[], on_state=None)
    reply = brain.ask("স্ক্রিনে কী আছে দেখাও", speak=lambda txt, end_state="idle": spoken.append(txt), listen_once=lambda: None, stream_speak=True)
    assert brain.last_turn_spoken is True
    assert len(spoken) >= 1 and "হুকুম করো আকা!" in spoken[0]
    assert "কাজ শেষ করেছি" in reply

    # Verify rebuilt tool_keyboard_mouse_media refuses Background typing and routes Drive typing via DesktopDriver
    fake_drv = FakeDesktopDriver()
    monkeypatch.setattr(jini_assistant, "_desktop_driver", fake_drv)
    mm = jini_assistant.get_mode_manager()
    mm.set_mode(ExecutionMode.BACKGROUND, grant_drive_consent=False)
    refused = jini_assistant.tool_keyboard_mouse_media("type", "হ্যালো")
    assert refused["done"] is False and refused.get("requires_drive_consent") is True

    mm.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)
    ok_type = jini_assistant.tool_keyboard_mouse_media("type", "হ্যালো জিনি")
    assert ok_type["done"] is True
    assert any(c.verb == "type" and c.args.get("text") == "হ্যালো জিনি" for c, _m in fake_drv.executed)
    mm.set_mode(ExecutionMode.BACKGROUND, grant_drive_consent=False)


def test_tool_look_at_screen_uses_desktop_driver_jpeg(monkeypatch):
    import jini_assistant
    from jini.desktop.driver_base import FakeDesktopDriver

    fake_drv = FakeDesktopDriver()
    seen = {}

    class DummyModelsVision:
        def generate_content(self, model=None, contents=None):
            seen["model"] = model
            seen["contents"] = contents
            return SimpleNamespace(text="নোটপ্যাড খোলা আছে আকা!")

    monkeypatch.setattr(jini_assistant, "_desktop_driver", fake_drv)
    monkeypatch.setattr(jini_assistant, "pyautogui", None)  # proves DesktopDriver handles capture without pyautogui
    monkeypatch.setattr(jini_assistant, "genai", SimpleNamespace(__name__="google.genai"))
    monkeypatch.setattr(jini_assistant, "genai_client", lambda: SimpleNamespace(models=DummyModelsVision()))

    res = jini_assistant.tool_look_at_screen("স্ক্রিনে কী খোলা আছে?")
    assert res["done"] is True and "নোটপ্যাড" in res["answer"]
    assert seen["contents"][0].inline_data.mime_type == "image/jpeg"
