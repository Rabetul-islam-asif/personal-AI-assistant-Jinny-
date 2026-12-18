"""Tests for AppNotesManager, safe learned UI routines (0-token replay), and additive MemoryStore schema."""

import os
import sqlite3
import sys

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_memory_store_preserves_legacy_tables_and_adds_phase3_tables(tmp_path):
    from tools.memory_store import MemoryStore

    db_path = tmp_path / "memory.db"
    store = MemoryStore(db_path=str(db_path))

    # Legacy fact & FTS API must work identically
    assert store.upsert_fact("custom_key", "custom_value", category="test") is True
    assert store.get_fact("custom_key") == "custom_value"
    store.record_turn("hello jinni", "হুকুম করো আকা!")
    assert len(store.search_history("jinni")) >= 1

    # Verify all 4 tables exist cleanly in SQLite
    with sqlite3.connect(str(db_path)) as conn:
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()}
    assert {"profile_facts", "conversation_fts", "app_notes", "ui_routines"} <= names


def test_app_notes_scoping_caps_and_secret_rejection(tmp_path):
    from jini.computer_use.app_notes import MAX_APPS, MAX_CHARS, MAX_LINES, AppNotesError, AppNotesManager
    from tools.memory_store import MemoryStore

    mgr = AppNotesManager(MemoryStore(db_path=str(tmp_path / "notes.db")))

    # .exe suffix normalizes, Mail never leaks into Mailspring
    mgr.add("Notepad.exe", "Use UTF-8 encoding")
    assert mgr.for_app("notepad") == ["Use UTF-8 encoding"]
    assert mgr.for_app("NotepadPlus") == []
    assert "Use UTF-8 encoding" in mgr.format_for_context(active_app="notepad.exe")
    assert mgr.format_for_context(active_app="Calculator") == ""
    assert "NEVER override SafetyGate" in mgr.format_for_context(target_app="notepad")

    # Secret patterns rejected
    with pytest.raises(AppNotesError):
        mgr.add("Mail", "Use key AIzaSyD1234567890123456789012345")
    with pytest.raises(AppNotesError):
        mgr.add("Mail", "x" * (MAX_CHARS + 1))

    # Per-app line cap
    for i in range(MAX_LINES):
        mgr.add("Mail", f"Rule {i + 1}")
    with pytest.raises(AppNotesError):
        mgr.add("Mail", "Rule overflow")

    # Max distinct apps cap (already have notepad + mail = 2)
    for i in range(MAX_APPS - 2):
        mgr.add(f"App{i}", "Keep sidebar open")
    with pytest.raises(AppNotesError):
        mgr.add("OneTooManyApp", "Should fail")

    # Remove single note and clear app
    rem = mgr.remove("Mail", index=1)
    assert len(rem) == MAX_LINES - 1
    assert mgr.remove("Mail") == []


def test_routine_recording_validation_and_zero_token_replay(tmp_path):
    from jini.computer_use.routines import RoutineError, RoutineManager, RoutineRecorder, RoutineStep
    from jini.desktop.commands import parse_command
    from jini.desktop.driver_base import FakeDesktopDriver
    from jini.desktop.elements import AxElement, AxElementTable
    from jini.safety.modes import ExecutionMode
    from tools.memory_store import MemoryStore

    store = MemoryStore(db_path=str(tmp_path / "routines.db"))
    rm = RoutineManager(store)

    search_el = AxElement(
        index=1, role="searchfield", name="Search contacts", automation_id="q", rect=(10, 10, 200, 30), hwnd=101
    )
    go_el = AxElement(
        index=2, role="button", name="Find", automation_id="go", rect=(220, 10, 60, 30), hwnd=101
    )

    rec = RoutineRecorder(name="find_contact", request="find alice in contacts", target_app="Contacts")
    rec.acknowledge(parse_command("el_type #1 alice"), target_el=search_el)
    rec.acknowledge(parse_command("el_press #2"), target_el=go_el)
    routine = rec.build()
    assert routine is not None and len(routine.steps) == 2
    assert rm.save(routine) is True

    # Replay cleanly on FakeDesktopDriver with 0 LLM tokens
    drv = FakeDesktopDriver(elements=[search_el, go_el])
    drv.start()
    res = rm.replay("find_contact", driver=drv, mode=ExecutionMode.BACKGROUND)
    assert res["ok"] is True and res["steps_executed"] == 2
    assert len(drv.executed) == 2
    assert drv.executed[0][0].args["text"] == "alice"

    # Ambiguous duplicate buttons in live table must fail closed
    dup_el = AxElement(index=3, role="button", name="Find", automation_id="go2", rect=(300, 10, 60, 30), hwnd=101)
    drv_dup = FakeDesktopDriver(elements=[search_el, go_el, dup_el])
    res_dup = rm.replay("find_contact", driver=drv_dup, mode=ExecutionMode.BACKGROUND)
    assert res_dup["ok"] is False and "ambiguous" in res_dup["error"].lower()

    # Password field or raw typing is never eligible for routine recording
    pwd_el = AxElement(index=5, role="field", name="Password", automation_id="pwd", rect=(10, 60, 200, 30), is_password=True)
    bad_rec = RoutineRecorder(name="bad", request="type secret", target_app="App")
    bad_rec.acknowledge(parse_command("el_press #5"), target_el=pwd_el)
    assert bad_rec.build() is None

    # Truncated table refuses replay
    step = RoutineStep(action="press", role="button", label="Find")
    assert step.resolve(AxElementTable([go_el], truncated=True), "find") is None

    # Sensitive routine request refused by validator
    with pytest.raises(RoutineError):
        RoutineManager(store).save(
            # Manually craft invalid step/request check via Routine.validate
            __import__("jini.computer_use.routines", fromlist=["Routine"]).Routine.validate(
                "leak", "enter password now", "App", [{"action": "press", "role": "button", "label": "Login"}]
            )
        )
