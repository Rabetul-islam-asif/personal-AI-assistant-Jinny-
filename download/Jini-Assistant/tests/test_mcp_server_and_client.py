"""Tests for Phase 5 Dual-Direction MCP Server (`JinniMCPServer`) and External Client (`MCPToolClient`)."""

from __future__ import annotations

import json
import sys
import threading

import httpx
import pytest

from jini.desktop.driver_base import FakeDesktopDriver
from jini.mcp.client import ExternalMcpServerConfig, MCPToolClient, load_external_mcp_tools
from jini.mcp.server import JinniMCPServer, validate_mcp_token
from jini.providers.base import callable_to_tool_spec
from jini.safety.modes import ExecutionMode


def test_validate_mcp_token_enforces_length_ascii_no_spaces():
    with pytest.raises(ValueError):
        validate_mcp_token("short")
    with pytest.raises(ValueError):
        validate_mcp_token("a" * 31 + " ")
    with pytest.raises(ValueError):
        validate_mcp_token("জ" * 35)
    valid = "jinni_test_bearer_token_0123456789_ABCDEF"
    assert validate_mcp_token(valid) == valid


def test_mcp_http_server_loopback_only_and_bearer_auth():
    drv = FakeDesktopDriver()
    drv.start()
    srv = JinniMCPServer(driver=drv)

    with pytest.raises(ValueError):
        srv.build_http_server(host="0.0.0.0", port=0, token="A" * 40)

    token = "jinni-mcp-secret-token-for-unit-test-123456"
    httpd = srv.build_http_server(host="127.0.0.1", port=0, token=token)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        url = f"http://127.0.0.1:{port}/mcp"
        with httpx.Client(trust_env=False, timeout=5.0) as http_cli:
            # Missing token -> 401
            r_no_auth = http_cli.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            assert r_no_auth.status_code == 401

            # Wrong token -> 401
            r_bad = http_cli.post(
                url,
                headers={"Authorization": "Bearer wrong-token-000000000000000000000000"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert r_bad.status_code == 401

            # Unknown path -> 404
            r_404 = http_cli.post(f"http://127.0.0.1:{port}/other", json={})
            assert r_404.status_code == 404

        # Valid bearer token via MCPToolClient(transport="http")
        cli = MCPToolClient(ExternalMcpServerConfig(name="jinni", transport="http", url=url, bearer_token=token))
        try:
            tools = cli.list_tools()
            names = {spec.name for spec in tools}
            assert {
                "jinni_observe",
                "jinni_run_task",
                "jinni_task_status",
                "jinni_act",
                "jinni_decide",
                "jinni_annotate",
                "jinni_set_mode",
                "jinni_stop",
                "jinni_memory",
                "jinni_briefing",
                "jinni_routine",
                "jinni_lab_report",
            } <= names

            obs = cli.call_tool("jinni_observe", {})
            payload = json.loads(obs["content"][0]["text"])
            assert payload["mode"] == "dry-run"
            assert payload["element_count"] >= 1
        finally:
            cli.close()
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_mcp_safety_fail_closed_constraints():
    drv = FakeDesktopDriver()
    drv.start()
    srv = JinniMCPServer(driver=drv)

    assert srv.mode_manager.mode == ExecutionMode.DRY_RUN

    # Drive cannot be enabled via MCP
    mode_res = srv.jinni_set_mode("drive")
    assert mode_res["ok"] is False
    assert srv.mode_manager.mode == ExecutionMode.DRY_RUN

    task_res = srv.jinni_run_task(goal="Click Search", mode="drive")
    assert task_res["ok"] is False

    # Destructive chord must fail closed on CONFIRM
    act_confirm = srv.jinni_act(["press alt+f4"])
    assert act_confirm["ok"] is False
    assert act_confirm["results"][0]["verdict"] == "confirm"
    assert act_confirm["results"][0]["requires_local_confirm"] is True

    # Invalid DSL command yields structured error
    act_bad = srv.jinni_act(["not_a_real_verb_xyz"])
    assert act_bad["ok"] is False

    # Secret keys cannot be saved to memory facts
    mem_res = srv.jinni_memory(op="upsert_fact", key="gemini_api_key", value="AIzaFakeSecret")
    assert mem_res["ok"] is False

    # KillSwitch releases all
    stop_res = srv.jinni_stop()
    assert stop_res["ok"] is True
    assert drv.released_count >= 1


def test_mcp_stdio_subprocess_e2e_and_external_tool_loader():
    server_script = (
        "import sys; "
        "from jini.desktop.driver_base import FakeDesktopDriver; "
        "from jini.mcp.server import JinniMCPServer; "
        "d = FakeDesktopDriver(); d.start(); "
        "JinniMCPServer(driver=d).serve_stdio(sys.stdin, sys.stdout)"
    )
    raw_cfg = {
        "local_jinni": {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-u", "-c", server_script],
        }
    }
    fns, clients = load_external_mcp_tools(raw_cfg)
    try:
        assert len(clients) == 1
        by_name = {fn.__name__: fn for fn in fns}
        assert "mcp_local_jinni_jinni_decide" in by_name
        decide_fn = by_name["mcp_local_jinni_jinni_decide"]
        spec = callable_to_tool_spec(decide_fn)
        assert "questions" in spec.parameters.get("properties", {})

        out = decide_fn(
            text="Click search",
            questions=[{"name": "risk", "kind": "score", "levels": 5}],
        )
        parsed = json.loads(out["content"][0]["text"])
        assert parsed["answers"][0]["name"] == "risk"
    finally:
        for cli in clients:
            cli.close()
