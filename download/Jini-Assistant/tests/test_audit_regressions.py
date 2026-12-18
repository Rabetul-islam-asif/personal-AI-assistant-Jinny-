import json
import time
from unittest.mock import MagicMock, patch

import jini.core.config as cfg
import jini_assistant
import tools.memory_store as memory_store
import tools.ui_automation as ui_automation
from jini.brain.engine import _is_affirmative, polish_jini_reply
from jini.core.logging_setup import Perf
from tools.offline_intent_engine import execute_offline_intent, parse_offline_intent
from tools.proactive_scheduler import ProactiveScheduler
from tools.sanitizers import validate_shell_command


def test_is_affirmative_word_boundaries_and_negations():
    assert _is_affirmative("হ্যাঁ করো", cfg.YES_WORDS) is True
    assert _is_affirmative("ok", cfg.YES_WORDS) is True
    assert _is_affirmative("ঠিক আছে", cfg.YES_WORDS) is True
    assert _is_affirmative("yes please", cfg.YES_WORDS) is True

    assert _is_affirmative("na, thak", cfg.YES_WORDS) is False
    assert _is_affirmative("what? no!", cfg.YES_WORDS) is False
    assert _is_affirmative("না, থাক", cfg.YES_WORDS) is False
    assert _is_affirmative("not ok", cfg.YES_WORDS) is False
    assert _is_affirmative("do not do it", cfg.YES_WORDS) is False


def test_validate_shell_command_blocks_obfuscation_and_dangerous_cmdlets():
    blocked_commands = [
        "d`e`l C:\\important.txt",
        "r`e`m`o`v`e-item C:\\important.txt",
        "powershell -enc SQBFAFgA",
        "powershell -EncodedCommand SQBFAFgA",
        "powershell -ec SQBFAFgA",
        "powershell -e SQBFAFgA",
        "powershell -en SQBFAFgA",
        "Start-Process powershell",
        "saps cmd.exe",
        "Stop-Process -Name explorer",
        "spps explorer",
        "Invoke-Command -ScriptBlock { whoami }",
        "icm { whoami }",
        "[System.IO.File]::Delete('C:\\a.txt')",
        "[System.Diagnostics.Process]::Start('cmd.exe')",
        "reg delete HKCU\\Software\\Test /f",
        "Set-Content C:\\Windows\\System32\\drivers\\etc\\hosts 'x'",
        "Clear-Content C:\\Windows\\win.ini",
        "echo hello\x00&& del *.*",
    ]
    for cmd in blocked_commands:
        safe, reason = validate_shell_command(cmd)
        assert safe is False, f"Expected command to be blocked: {cmd!r}"
        assert reason

    safe_ok, _ = validate_shell_command("echo hello")
    assert safe_ok is True


def test_offline_intent_guards_and_execution_schemas():
    assert parse_offline_intent("explain time complexity of quicksort") is None
    assert parse_offline_intent("write python code for fibonacci") is None

    yesterday_routine = parse_offline_intent("গতকাল ক্লাস রুটিন")
    assert not yesterday_routine or yesterday_routine.get("day") != "tomorrow"

    with patch(
        "tools.classroom_tool.tool_check_classroom_deadlines",
        return_value={
            "done": True,
            "configured": True,
            "deadlines": [
                {"title": "Lab Report 1", "course": "CSE301", "due_date": "Tomorrow"}
            ],
        },
    ):
        res_deadlines = execute_offline_intent({"action": "get_deadlines"})
        assert "Lab Report 1" in res_deadlines
        assert "Tomorrow" in res_deadlines

    with patch(
        "tools.email_tool.tool_read_unread_emails",
        return_value={"done": True, "configured": True, "count": 3, "emails": []},
    ):
        res_emails = execute_offline_intent({"action": "get_emails"})
        assert "৩" in res_emails

    with (
        patch(
            "tools.internet_tool.tool_search_web",
            return_value={
                "status": "success",
                "results": [
                    {
                        "title": "Bad",
                        "url": "javascript:alert(1)",
                        "snippet": "Suspicious link",
                    }
                ],
            },
        ),
        patch("webbrowser.open") as mock_open,
    ):
        execute_offline_intent({"action": "search_web", "query": "python"})
        assert not mock_open.called

    with (
        patch(
            "tools.internet_tool.tool_search_web",
            return_value={
                "status": "success",
                "results": [
                    {
                        "title": "Python",
                        "url": "https://www.python.org",
                        "snippet": "Official Python site",
                    }
                ],
            },
        ),
        patch("webbrowser.open") as mock_open,
    ):
        execute_offline_intent({"action": "search_web", "query": "python"})
        mock_open.assert_called_once_with("https://www.python.org")


def test_proactive_scheduler_time_validation():
    scheduler = ProactiveScheduler()
    for bad_time in ("25:99", "noon", "12:60", "24:00", "-1:10"):
        bad_res = scheduler.add_reminder(bad_time, "Check homework")
        assert bad_res.get("done") is False
    assert scheduler.reminders == []

    good_res = scheduler.add_reminder("09:05", "Morning briefing")
    assert good_res.get("done") is True
    assert len(scheduler.reminders) == 1


def test_perf_lap_accumulates_repeated_stages():
    perf = Perf("test-session")
    time.sleep(0.02)
    perf.lap("stt")
    first_stt = perf.stages_ms["stt"]

    time.sleep(0.02)
    perf.lap("llm")
    time.sleep(0.02)
    perf.lap("stt")
    result = perf.stop({"mode": "test"})

    assert "stt" in result
    assert "llm" in result
    assert result["stt"] > first_stt
    assert result["llm"] >= 10.0
    assert perf.stages_ms["stt"] == result["stt"]


def test_save_config_file_strips_api_secrets(tmp_path, monkeypatch):
    cfg_file = tmp_path / "config.json"
    monkeypatch.setattr(cfg, "_CONFIG_PATH", str(cfg_file))
    orig_temp = cfg.CONFIG.get("temperature")

    try:
        saved = cfg.save_config_file(
            {
                "temperature": 0.4,
                "gemini_api_key": "secret-123",
                "groq_api_key": "gsk-secret",
            }
        )
        assert saved is True
        disk_data = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert disk_data["temperature"] == 0.4
        assert "gemini_api_key" not in disk_data
        assert "groq_api_key" not in disk_data
        assert "gemini_api_key" not in cfg.CONFIG
        assert "groq_api_key" not in cfg.CONFIG
    finally:
        cfg.CONFIG.pop("gemini_api_key", None)
        cfg.CONFIG.pop("groq_api_key", None)
        if orig_temp is not None:
            cfg.CONFIG["temperature"] = orig_temp


def test_memory_and_uia_tools_registered_and_functional(tmp_path, monkeypatch):
    for tool_name in (
        "tool_remember_user_fact",
        "tool_recall_past_conversations",
        "tool_focus_window",
        "tool_list_open_windows",
    ):
        assert tool_name in jini_assistant.TOOLS

    db_path = tmp_path / "test_memory.db"
    test_mem = memory_store.MemoryStore(db_path=str(db_path))
    monkeypatch.setattr(memory_store, "_global_memory", test_mem)

    remember_res = memory_store.tool_remember_user_fact(
        "favorite_editor", "Neovim", category="preferences"
    )
    assert remember_res.get("done") is True
    assert test_mem.get_fact("favorite_editor") == "Neovim"

    test_mem.record_turn("What is my CSE301 lab deadline?", "Friday at 5 PM.")
    recall_res = memory_store.tool_recall_past_conversations("CSE301", limit=5)
    assert recall_res.get("done") is True
    assert len(recall_res.get("matches", [])) >= 1

    mock_uia = MagicMock()
    mock_uia.list_open_windows.return_value = ["Visual Studio Code", "Notepad"]
    mock_uia.focus_window.return_value = True
    monkeypatch.setattr(ui_automation, "_ui_automation", mock_uia)

    list_res = ui_automation.tool_list_open_windows()
    assert list_res.get("done") is True
    assert "Visual Studio Code" in list_res.get("windows", [])

    focus_res = ui_automation.tool_focus_window("Visual Studio")
    assert focus_res.get("done") is True
    mock_uia.focus_window.assert_called_once_with("Visual Studio")


def test_groq_primary_routing_and_gemini_3_5_upgrade():
    brain = jini_assistant.Brain()
    with (
        patch("jini_assistant.model_manager") as mock_mm,
        patch("jini_assistant.genai_client") as mock_genai,
    ):
        mock_mm.is_groq_available.return_value = True
        mock_mm.is_openrouter_available.return_value = False
        mock_mm.generate.return_value = {
            "status": "success",
            "provider": "groq",
            "model": "llama-3.1-8b-instant",
            "text": "আকা, আমি আপনার ডেস্কে সজাগ আছি!",
        }

        reply = brain.ask("What are you doing now, Gini?", speak=None, listen_once=None)
        assert mock_mm.generate.called
        assert not mock_genai.called
        assert "আকা" in reply
        assert cfg.CONFIG["model"] == "gemini-3.5-flash-lite"

    raw = "আরে আকা, তোমার চেরাগের জিনিস সব ঠিকঠাক আছে, শুধু তোমার খবর জানতে উন্মুখ হয়ে পড়ে আছি!"
    polished = polish_jini_reply(raw)
    assert "জিনিস" not in polished
    assert "আরে আকা, তোমার জিনি ঠিকঠাক আছে, শুধু তোমার খবর জানতে উন্মুখ হয়ে পড়ে আছি!" == polished


def test_window_drag_resize_and_button_isolation():
    import os

    from jini.ui.bridge import JiniBridge

    bridge = JiniBridge()
    for method in (
        "start_drag",
        "drag_step",
        "end_drag",
        "start_resize",
        "resize_step",
        "end_resize",
        "resize_window",
        "get_window_bounds",
        "toggle_size",
        "minimize",
    ):
        assert hasattr(bridge, method), f"Missing JiniBridge.{method}"

    # Verify 8-direction resize geometry clamping
    nx, ny, nw, nh = bridge._compute_resized_rect(
        "se", 100, 100, 470, 620, 80, 90, 320, 420, 1600, 950
    )
    assert (nx, ny, nw, nh) == (100, 100, 550, 710)

    nx_nw, ny_nw, nw_nw, nh_nw = bridge._compute_resized_rect(
        "nw", 200, 200, 470, 620, -40, -50, 320, 420, 1600, 950
    )
    assert (nx_nw, ny_nw, nw_nw, nh_nw) == (160, 150, 510, 670)

    overlay_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "overlay.html"
    )
    with open(overlay_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert "startResize" in html
    assert "id=\"resize-grip\"" in html
    assert "onmousedown=\"event.stopPropagation()\"" in html
