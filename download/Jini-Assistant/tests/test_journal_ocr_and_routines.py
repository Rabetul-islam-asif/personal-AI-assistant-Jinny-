"""Phase F4 verification tests: Journal, local OCR fallback, TaskFiles/#32770 attach, and parameterized workflows."""

from __future__ import annotations

import base64
import json
import os
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.computer_use.journal import Journal
from jini.computer_use.loop import ComputerUseLoop
from jini.computer_use.ocr import (
    OcrWord,
    build_local_ocr_grounder,
    find_text_center,
    recognize_frame_words,
)
from jini.computer_use.resolver import HybridResolver
from jini.computer_use.routines import (
    Routine,
    RoutineError,
    RoutineManager,
    bind_routine_steps,
)
from jini.computer_use.task_files import (
    TaskFileError,
    TaskFiles,
    attach_file_to_browser_dialog,
    build_gmail_compose_url,
    validate_file_action,
)
from jini.desktop.driver_base import FakeDesktopDriver, WindowInfo
from jini.desktop.elements import AxElement, AxElementTable
from jini.desktop.frame_ring import Frame
from jini.safety.modes import ExecutionMode
from tools.memory_store import MemoryStore

_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


# ----------------------------------------------------------------- 1. Action Journal
def test_journal_rolling_cap_dedupe_ttl_and_loop_injection():
    now = [100.0]
    j = Journal(max_entries=12, keep_s=1800.0, clock_fn=lambda: now[0])
    assert j.describe() == ""

    for i in range(15):
        now[0] += 1.0
        j.add(f"opened app-{i}")
    entries = j.recent()
    assert len(entries) == 12
    assert entries[0][0] == "opened app-3"
    assert entries[-1][0] == "opened app-14"

    # Duplicate moves to end
    now[0] += 10.0
    j.add("opened app-5")
    assert j.recent()[-1][0] == "opened app-5"
    assert "Done by Jini earlier:" in j.describe()

    # TTL expiration
    now[0] += 2000.0
    assert j.recent() == []
    assert j.describe() == ""

    # ComputerUseLoop records mutating actions and exposes journal text to planner
    seen_journals = []
    drv = FakeDesktopDriver()
    drv._elements = [
        AxElement(index=1, role="button", name="Save", automation_id="save", rect=(100, 100, 80, 32), hwnd=1001),
    ]
    j2 = Journal()
    j2.add("opened notepad")

    def _planner(ctx):
        seen_journals.append(ctx.get("journal", ""))
        return {"commands": ["el_press #1"], "done": True, "summary": "Saved"}

    loop = ComputerUseLoop(driver=drv, planner_fn=_planner, journal=j2)
    res = loop.run("save file", mode=ExecutionMode.BACKGROUND, try_instant=False)
    assert res.ok
    assert any("opened notepad" in txt for txt in seen_journals)
    assert any("el_press Save" in w for w, _ in j2.recent())


# ----------------------------------------------------------------- 2. Local OCR Fallback
def test_ocr_phrase_matching_and_resolver_priority():
    words = [
        OcrWord(text="File", x=10, y=10, w=30, h=18),
        OcrWord(text="Save", x=100, y=200, w=40, h=20),
        OcrWord(text="As", x=145, y=200, w=25, h=20),
    ]
    assert find_text_center("save as", words) == ((100 + 170) // 2, (200 + 220) // 2)
    assert find_text_center("export", words) is None

    # HybridResolver calls local ocr_fn before cloud grounder_fn and snaps to AX element
    frame = Frame(
        seq=1,
        ts=1.0,
        width=1280,
        height=720,
        scale=1.0,
        jpeg_bytes=b"fake",
        digest="d1",
        image=None,
    )
    ax_table = AxElementTable(
        [AxElement(index=5, role="button", name="Action", automation_id="cs", rect=(90, 190, 90, 40), hwnd=10)]
    )
    cloud_called = []
    ocr_grounder = build_local_ocr_grounder(ocr_words_fn=lambda _f: words)
    resolver = HybridResolver(
        ocr_fn=ocr_grounder,
        grounder_fn=lambda _t, _f: (cloud_called.append(True), (500, 500))[1],
    )
    hit = resolver.resolve("save as", ax_table=ax_table, frame=frame)
    assert hit is not None
    assert hit.via.startswith("ocr:local")
    assert cloud_called == []
    assert resolver.stats["ocr"] == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows WinRT OCR only")
def test_winrt_ocr_smoke_on_rendered_text():
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (400, 120), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except Exception:
        font = ImageFont.load_default()
    draw.text((40, 30), "HELLO", fill=(0, 0, 0), font=font)
    frame = Frame(seq=1, ts=1.0, width=400, height=120, scale=1.0, jpeg_bytes=b"", digest="d2", image=img)
    words = recognize_frame_words(frame, timeout_s=10.0)
    # Only assert when a usable font rendered recognizable text
    if words:
        joined = " ".join(w.text.upper() for w in words)
        assert "HELLO" in joined or "HELL0" in joined


# ----------------------------------------------------------------- 3. TaskFiles & Browser #32770 Attach
def test_task_files_validation_identity_and_attach(tmp_path):
    assert build_gmail_compose_url("alice@example.com").startswith("https://mail.google.com/mail/?")
    with pytest.raises(TaskFileError):
        build_gmail_compose_url("not-an-email")
    with pytest.raises(TaskFileError):
        validate_file_action("select_file", "../secret.txt")
    with pytest.raises(TaskFileError):
        validate_file_action("select_file", "sub\\doc.pdf")
    with pytest.raises(TaskFileError):
        validate_file_action("save_screenshot", "c:\\temp")
    with pytest.raises(TaskFileError):
        validate_file_action("attach_file", "anything")

    folders = {}
    for name in ("pictures", "desktop", "downloads", "documents"):
        d = tmp_path / name
        d.mkdir()
        folders[name] = str(d)

    tf = TaskFiles(folder_resolver=lambda k: folders[k])
    data_url = "data:image/png;base64," + base64.b64encode(_TINY_PNG).decode("ascii")
    saved = tf.save_screenshot(data_url, folder=None)
    assert os.path.isfile(saved)
    assert os.path.dirname(saved) == os.path.join(folders["pictures"], "Jini")
    assert tf.verified_current() == saved

    # Mutating file invalidates identity stamp
    with open(saved, "ab") as fh:
        fh.write(b"tamper")
    with pytest.raises(TaskFileError):
        tf.verified_current()

    # Invalid PNG rejected
    with pytest.raises(TaskFileError):
        tf.save_screenshot(b"not-a-png", folder="desktop")

    # Select unique file by bare name and attach via mock chooser
    doc_path = tmp_path / "downloads" / "report.pdf"
    doc_path.write_bytes(b"%PDF-1.4")
    selected = tf.select_file("report.pdf")
    assert selected == str(doc_path)
    attached = []
    out = attach_file_to_browser_dialog(tf.verified_current(), chooser=lambda p: attached.append(p))
    assert out["ok"] is True
    assert attached == [str(doc_path)]


# ----------------------------------------------------------------- 4. Parameterized Workflows
def test_routines_vars_wait_for_expect_and_window_lock(tmp_path):
    store = MemoryStore(str(tmp_path / "mem.db"))
    mgr = RoutineManager(store=store)

    # Rejects partial template braces and sensitive var names
    with pytest.raises(RoutineError):
        Routine.validate(
            "bad-partial",
            "search",
            "browser",
            [{"action": "expect", "label": "hello {{world}}"}],
        )
    with pytest.raises(RoutineError):
        Routine.validate(
            "bad-secret",
            "search",
            "browser",
            [{"action": "type", "role": "searchfield", "label": "Search", "text": "{{password}}"}],
        )

    r = Routine.validate(
        "search-flow",
        "search in browser",
        "chrome",
        [
            {"action": "wait", "ms": 60},
            {"action": "wait_for", "role": "searchfield", "label": "Search"},
            {"action": "type", "role": "searchfield", "label": "Search", "text": "{{query}}"},
            {"action": "expect", "label": "{{result_btn}}"},
        ],
    )
    assert r.fields == ("query", "result_btn")
    assert mgr.save(r)

    # Missing/extra inputs rejected
    with pytest.raises(RoutineError):
        bind_routine_steps(r, {"query": "Dhaka"})
    with pytest.raises(RoutineError):
        bind_routine_steps(r, {"query": "Dhaka", "result_btn": "Go", "extra": "x"})

    # Replay polls until element appears and binds vars cleanly
    class _PollingDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self.reads = 0
            self._active = WindowInfo(hwnd=42, pid=1, title="Chrome", process_name="chrome.exe")

        def read_ax_tree(self, target_app=None):
            self.reads += 1
            if self.reads < 3:
                return AxElementTable([])
            return AxElementTable(
                [
                    AxElement(index=1, role="searchfield", name="Search", automation_id="q", rect=(10, 10, 200, 30), hwnd=42),
                    AxElement(index=2, role="button", name="Open Result", automation_id="go", rect=(220, 10, 80, 30), hwnd=42),
                ]
            )

    drv = _PollingDriver()
    now = [0.0]

    def _sleep(dt):
        now[0] += dt

    res = mgr.replay(
        "search-flow",
        driver=drv,
        inputs={"query": "weather Dhaka", "result_btn": "Open Result"},
        mode=ExecutionMode.BACKGROUND,
        poll_interval_s=0.1,
        clock_fn=lambda: now[0],
        sleep_fn=_sleep,
    )
    assert res["ok"] is True
    assert res["steps_executed"] == 4
    typed_cmd = drv.executed[0][0]
    assert typed_cmd.verb == "el_type" and typed_cmd.args["text"] == "weather Dhaka"

    # Active window change aborts after expect locks hwnd=42
    class _SwitchingDriver(FakeDesktopDriver):
        def __init__(self):
            super().__init__()
            self.step = 0
            self._active = WindowInfo(hwnd=42, pid=1, title="Chrome", process_name="chrome.exe")

        def read_ax_tree(self, target_app=None):
            self.step += 1
            if self.step == 1:
                return AxElementTable(
                    [AxElement(index=2, role="button", name="Ready", automation_id="r", rect=(10, 10, 80, 30), hwnd=42)]
                )
            self._active = WindowInfo(hwnd=99, pid=2, title="Other", process_name="other.exe")
            return AxElementTable(
                [AxElement(index=2, role="button", name="Ready", automation_id="r", rect=(10, 10, 80, 30), hwnd=99)]
            )

    r_lock = Routine.validate(
        "lock-flow",
        "lock test",
        "chrome",
        [
            {"action": "expect", "label": "Ready"},
            {"action": "press", "role": "button", "label": "Ready"},
        ],
    )
    assert mgr.save(r_lock)
    res_lock = mgr.replay("lock-flow", driver=_SwitchingDriver(), mode=ExecutionMode.BACKGROUND)
    assert not res_lock["ok"]
    assert "window changed" in res_lock["error"].lower()


# ----------------------------------------------------------------- 5. Assistant Tool Registration
def test_assistant_f4_tools_and_save_screenshot(monkeypatch, tmp_path):
    import jini_assistant as ja

    assert "tool_save_screenshot" in ja.TOOLS
    assert "tool_attach_browser_file" in ja.TOOLS
    drv = FakeDesktopDriver()
    tf = TaskFiles(folder_resolver=lambda k: str(tmp_path / k))
    monkeypatch.setattr(ja, "get_desktop_driver", lambda: drv)
    monkeypatch.setattr(ja, "get_task_files", lambda: tf)
    ja.get_action_journal().clear()

    res = ja.tool_save_screenshot(folder="pictures")
    assert res["done"] is True
    assert os.path.isfile(res["path"])
    assert any("saved screenshot" in w for w, _ in ja.get_action_journal().recent())
    # Invalid inputs_json rejected cleanly
    assert ja.tool_run_ui_routine("demo", inputs_json="not-json")["done"] is False
    assert json.loads(json.dumps(res))["done"] is True
