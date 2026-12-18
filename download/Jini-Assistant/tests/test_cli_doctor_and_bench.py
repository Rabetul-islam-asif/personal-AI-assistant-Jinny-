"""Tests for Phase 5 CLI subcommands (`doctor`, `bench`, `run`, `mcp`) and secret redaction."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from jini.core.cli import run_bench, run_cli_task, run_doctor
from jini.desktop.driver_base import FakeDesktopDriver
from jini.mcp.server import print_mcp_config

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_run_doctor_reports_structure_and_never_leaks_secret(monkeypatch):
    secret = "sk-unit-test-top-secret-token-99999"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    drv = FakeDesktopDriver()
    report = run_doctor(driver=drv, json_output=False)
    serialized = json.dumps(report)
    assert secret not in serialized
    assert report["driver"]["backend"] == "fake"
    assert report["keys_configured"]["OPENAI_API_KEY"] is True
    assert "packages" in report and "websockets" in report["packages"]


def test_run_bench_writes_latency_metrics_json(tmp_path):
    drv = FakeDesktopDriver()
    out_file = tmp_path / "bench.json"
    report = run_bench(driver=drv, iterations=4, output_path=str(out_file))
    assert out_file.exists()
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["iterations"] == 4
    assert loaded["capture_ms"]["p50"] >= 0.0
    assert loaded["capture_ms"]["p95"] >= loaded["capture_ms"]["p50"]
    assert loaded["uia_ms"]["p95"] >= 0.0
    assert loaded["avg_jpeg_bytes"] > 0
    assert loaded == report


def test_run_cli_task_defaults_dry_run_and_executes_instant_live():
    drv = FakeDesktopDriver()
    drv.start()

    # Drive without HUD opt-in is refused
    denied = run_cli_task("Click Save", mode="drive", live=True, driver=drv)
    assert denied["ok"] is False
    assert "consent" in denied["error"].lower()

    # Dry-run stays safe on instant scroll without moving OS scroll wheel? Instant command returns ok
    dry = run_cli_task("scroll down", driver=drv)
    assert dry["mode"] == "dry-run"

    # Live background execution on safe instant command succeeds in 0 planner tokens
    res = run_cli_task("scroll down", mode="background", live=True, driver=drv)
    assert res["ok"] is True
    assert res["steps_run"] == 1


def test_print_mcp_config_and_subprocess_cli_dispatch():
    stdio_cfg = print_mcp_config(http=False)
    entry_path = stdio_cfg["mcpServers"]["jinni"]["args"][0]
    assert os.path.isfile(entry_path)

    http_cfg = print_mcp_config(http=True, host="127.0.0.1", port=8766)
    assert http_cfg["mcpServers"]["jinni"]["headers"]["Authorization"] == "Bearer ${JINNI_MCP_TOKEN}"

    proc = subprocess.run(
        [sys.executable, "jini_assistant.py", "mcp", "--print-config"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0
    parsed = json.loads(proc.stdout)
    assert "jinni" in parsed["mcpServers"]
