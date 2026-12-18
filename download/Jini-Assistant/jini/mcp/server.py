"""Dual-direction MCP Server (stdio + bearer-auth 127.0.0.1 HTTP, SafeMode & SafetyGate enforced)."""

from __future__ import annotations

import base64
import hmac
import http.server
import json
import os
import secrets
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from jini.computer_use.decider import LocalHeuristicDecider, Question
from jini.computer_use.loop import ComputerUseLoop
from jini.computer_use.routines import RoutineManager
from jini.core.config import CONFIG
from jini.core.logging_setup import set_log_to_stderr
from jini.core.redact import redact
from jini.desktop.commands import parse_command
from jini.desktop.driver_base import DesktopDriver, OverlayShape
from jini.desktop.python_driver import PythonDesktopDriver
from jini.safety.gate import GateVerdict, SafetyGate
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.safety.repeat_guard import RepeatGuard

MCP_PROTOCOL_VERSION = "2024-11-05"


def validate_mcp_token(token: Optional[str]) -> str:
    raw = str(token or "")
    if len(raw) < 32 or not raw.isascii() or not raw.isprintable() or " " in raw:
        raise ValueError(
            "JINNI_MCP_TOKEN / mcp_bearer_token must be at least 32 printable ASCII characters with no spaces"
        )
    return raw


def authorize_bearer_header(auth_header: Optional[str], expected_token: str) -> bool:
    if not auth_header or not expected_token:
        return False
    expected = f"Bearer {expected_token}".encode("utf-8")
    actual = auth_header.strip().encode("utf-8")
    return hmac.compare_digest(actual, expected)


@dataclass
class _McpToolDef:
    name: str
    description: str
    input_schema: Dict[str, Any]
    fn: Callable[..., Any]


class JinniMCPServer:
    """
    Safety-gated MCP JSON-RPC 2.0 server exposing Jinni's 12 desktop & companion tools.
    - Headless default mode is `dry-run` (Drive cannot be enabled via MCP).
    - Confirmations flagged by `SafetyGate` fail closed over MCP (`requires_local_confirm=True`).
    - HTTP mode is strictly restricted to loopback (`127.0.0.1` / `localhost` / `::1`) + Bearer HMAC.
    """

    def __init__(
        self,
        *,
        driver: Optional[DesktopDriver] = None,
        mode_manager: Optional[ModeManager] = None,
        safety_gate: Optional[SafetyGate] = None,
        kill_switch: Optional[KillSwitch] = None,
        repeat_guard: Optional[RepeatGuard] = None,
        planner_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> None:
        self.driver: DesktopDriver = driver or PythonDesktopDriver(enable_hooks=False)
        self.mode_manager = mode_manager or ModeManager(ExecutionMode.DRY_RUN, drive_consent=False)
        self.safety_gate = safety_gate or SafetyGate()
        self.kill_switch = kill_switch or KillSwitch()
        self.repeat_guard = repeat_guard or RepeatGuard()
        self.planner_fn = planner_fn
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._task_lock = threading.Lock()
        self._tools: Dict[str, _McpToolDef] = {}
        self._register_tools()

    def _register(self, name: str, description: str, schema: Dict[str, Any], fn: Callable[..., Any]) -> None:
        self._tools[name] = _McpToolDef(name=name, description=description, input_schema=schema, fn=fn)

    def _register_tools(self) -> None:
        self._register(
            "jinni_observe",
            "Capture HUD-excluded screenshot JPEG (base64), active window metadata, and element summary.",
            {"type": "object", "properties": {"target_app": {"type": "string"}}},
            self.jinni_observe,
        )
        self._register(
            "jinni_run_task",
            "Run a bounded desktop/assistant task in dry-run (default) or background/guide mode.",
            {
                "type": "object",
                "properties": {
                    "goal": {"type": "string"},
                    "target_app": {"type": "string"},
                    "mode": {"type": "string", "enum": ["dry-run", "background", "guide"]},
                },
                "required": ["goal"],
            },
            self.jinni_run_task,
        )
        self._register(
            "jinni_task_status",
            "Inspect status of a submitted task_id (or list recent tasks if empty).",
            {"type": "object", "properties": {"task_id": {"type": "string"}}},
            self.jinni_task_status,
        )
        self._register(
            "jinni_act",
            "Execute validated desktop command lines sequentially through SafetyGate and RepeatGuard.",
            {
                "type": "object",
                "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
                "required": ["lines"],
            },
            self.jinni_act,
        )
        self._register(
            "jinni_decide",
            "Run fast local Decider risk/choice/predicate evaluation over typed questions.",
            {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "questions": {"type": "array", "items": {"type": "object"}},
                },
                "required": ["questions"],
            },
            self.jinni_decide,
        )
        self._register(
            "jinni_annotate",
            "Render or clear non-intrusive Guide screen overlay labels/boxes.",
            {
                "type": "object",
                "properties": {
                    "instruction": {"type": "string"},
                    "action": {"type": "string", "enum": ["draw", "clear"]},
                },
            },
            self.jinni_annotate,
        )
        self._register(
            "jinni_set_mode",
            "Set MCP/desktop mode (`dry-run`, `background`, `guide`; Drive mode requires local HUD consent).",
            {
                "type": "object",
                "properties": {"mode": {"type": "string"}},
                "required": ["mode"],
            },
            self.jinni_set_mode,
        )
        self._register(
            "jinni_stop",
            "Immediately trigger KillSwitch abort and release all held OS keys/mouse buttons.",
            {"type": "object", "properties": {}},
            self.jinni_stop,
        )
        self._register(
            "jinni_memory",
            "Search conversation FTS memory or read/upsert non-secret profile facts.",
            {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": ["search", "get_fact", "upsert_fact", "facts"]},
                    "key": {"type": "string"},
                    "value": {"type": "string"},
                    "query": {"type": "string"},
                },
                "required": ["op"],
            },
            self.jinni_memory,
        )
        self._register(
            "jinni_briefing",
            "Aggregate daily academic, email, and system briefing updates.",
            {"type": "object", "properties": {}},
            self.jinni_briefing,
        )
        self._register(
            "jinni_routine",
            "List, replay in 0 LLM tokens, or delete learned UI routines.",
            {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "run", "delete"]},
                    "name": {"type": "string"},
                },
            },
            self.jinni_routine,
        )
        self._register(
            "jinni_lab_report",
            "Generate Stamford University CSE lab report (.docx/.md).",
            {
                "type": "object",
                "properties": {
                    "course_code": {"type": "string"},
                    "experiment_no": {"type": "string"},
                    "topic": {"type": "string"},
                },
                "required": ["topic"],
            },
            self.jinni_lab_report,
        )

    # ---- MCP Tool Implementations -----------------------------------------

    def jinni_observe(self, target_app: str = "") -> Dict[str, Any]:
        frame = self.driver.capture_snapshot(target_app=target_app or None)
        ax = self.driver.read_ax_tree(target_app=target_app or None)
        return {
            "seq": frame.seq,
            "width": frame.width,
            "height": frame.height,
            "scale": frame.scale,
            "digest": frame.digest,
            "mode": self.mode_manager.mode.value,
            "active_window": frame.active_window_title,
            "active_pid": frame.active_window_pid,
            "element_count": len(ax),
            "jpeg_b64": base64.b64encode(frame.jpeg_bytes).decode("ascii") if frame.jpeg_bytes else "",
        }

    def jinni_run_task(self, goal: str, target_app: str = "", mode: Optional[str] = None) -> Dict[str, Any]:
        chosen = self.mode_manager.mode
        if mode:
            parsed = ModeManager.parse_mode(mode)
            if parsed == ExecutionMode.DRIVE:
                return {"ok": False, "error": "Drive mode consent cannot be granted over MCP"}
            chosen = parsed
        tid = f"task_{int(time.time() * 1000)}_{secrets.token_hex(3)}"
        loop = ComputerUseLoop(
            driver=self.driver,
            planner_fn=self.planner_fn,
            mode_manager=self.mode_manager,
            safety_gate=self.safety_gate,
            repeat_guard=self.repeat_guard,
            kill_switch=self.kill_switch,
        )
        res = loop.run(goal, target_app=target_app or None, mode=chosen)
        record = {
            "task_id": tid,
            "goal": goal,
            "mode": chosen.value,
            "ok": res.ok,
            "summary": res.summary,
            "steps_run": res.steps_run,
            "aborted_reason": res.aborted_reason,
            "outcome": "completed" if res.ok else ("stopped" if res.aborted_reason else "failed"),
        }
        with self._task_lock:
            self._tasks[tid] = record
        return record

    def jinni_task_status(self, task_id: str = "") -> Dict[str, Any]:
        with self._task_lock:
            if not task_id:
                return {"tasks": list(self._tasks.values())[-20:]}
            item = self._tasks.get(task_id)
            if item is None:
                return {"ok": False, "error": f"Unknown task_id: {task_id}"}
            return item

    def jinni_act(self, lines: Sequence[str]) -> Dict[str, Any]:
        if not isinstance(lines, (list, tuple)) or not lines:
            return {"ok": False, "results": [], "error": "lines must be a non-empty list"}
        results: List[Dict[str, Any]] = []
        mode = self.mode_manager.mode
        ax = self.driver.read_ax_tree()
        for raw_line in lines:
            if self.kill_switch.aborted:
                self.driver.release_all()
                results.append({"line": raw_line, "ok": False, "error": self.kill_switch.reason or "aborted"})
                break
            try:
                cmd = parse_command(str(raw_line))
            except Exception as exc:
                results.append({"line": raw_line, "ok": False, "error": redact(str(exc))})
                break
            if self.repeat_guard.blocks(cmd):
                results.append({"line": raw_line, "ok": False, "error": "repeat_guard_blocked"})
                break
            idx = cmd.element_index()
            el = ax.get(idx) if idx is not None else None
            dec = self.safety_gate.evaluate(cmd, mode=mode, target_el=el)
            if dec.verdict == GateVerdict.DENY:
                results.append({"line": raw_line, "ok": False, "verdict": "deny", "error": dec.reason})
                break
            if dec.verdict == GateVerdict.CONFIRM:
                # Headless MCP NEVER self-approves destructive confirmations
                results.append(
                    {
                        "line": raw_line,
                        "ok": False,
                        "verdict": "confirm",
                        "requires_local_confirm": True,
                        "error": dec.reason,
                    }
                )
                break
            res = self.driver.execute(cmd, mode=mode, target_el=el, ax_table=ax)
            results.append({"line": raw_line, "ok": res.ok, "via": res.via, "error": res.error_code})
            if not res.ok:
                break
        return {"ok": all(r.get("ok") for r in results), "mode": mode.value, "results": results}

    def jinni_decide(self, questions: List[Dict[str, Any]], text: str = "") -> Dict[str, Any]:
        decider = LocalHeuristicDecider()
        q_objs = [
            Question(
                name=str(q.get("name") or "risk"),
                kind=q.get("kind") if q.get("kind") in ("predicate", "choice", "score") else "score",
                instructions=str(q.get("instructions") or ""),
                options=list(q["options"]) if q.get("options") else None,
                levels=int(q["levels"]) if q.get("levels") else None,
            )
            for q in (questions or [])
        ]
        answers = decider.decide(q_objs, text=text)
        return {
            "answers": [
                {
                    "name": a.name,
                    "kind": a.kind,
                    "score": a.score,
                    "probability": a.probability,
                    "choice": a.choice,
                    "backend": a.backend,
                }
                for a in answers
            ]
        }

    def jinni_annotate(self, instruction: str = "", action: str = "draw") -> Dict[str, Any]:
        if action == "clear":
            return {"ok": bool(self.driver.clear_overlay()), "action": "clear"}
        txt = (instruction or "").strip()
        if not txt:
            return {"ok": False, "error": "instruction is required"}
        return {"ok": bool(self.driver.draw_overlay([OverlayShape(kind="label", point=(960, 120), text=txt[:160])])), "text": txt[:160]}

    def jinni_set_mode(self, mode: str) -> Dict[str, Any]:
        parsed = ModeManager.parse_mode(mode)
        if parsed == ExecutionMode.DRIVE and not self.mode_manager.drive_consent:
            return {
                "ok": False,
                "mode": self.mode_manager.mode.value,
                "error": "Drive mode requires explicit local HUD opt-in (drive_consent=True); refused over MCP",
            }
        updated = self.mode_manager.set_mode(parsed)
        return {"ok": True, "mode": updated.value}

    def jinni_stop(self) -> Dict[str, Any]:
        self.kill_switch.trigger("MCP jinni_stop called")
        self.driver.release_all()
        return {"ok": True, "stopped": True, "reason": self.kill_switch.reason}

    def jinni_memory(self, op: str, key: str = "", value: str = "", query: str = "") -> Dict[str, Any]:
        from tools.memory_store import get_memory_store

        store = get_memory_store()
        if op == "search":
            return {"ok": True, "matches": store.search_history(query, limit=10)}
        if op == "get_fact":
            return {"ok": True, "key": key, "value": store.get_fact(key)}
        if op == "upsert_fact":
            if any(tok in (key or "").lower() for tok in ("key", "token", "secret", "password")):
                return {"ok": False, "error": "Credential keys cannot be stored in profile_facts"}
            return {"ok": bool(store.upsert_fact(key, value))}
        if op == "facts":
            return {"ok": True, "facts": store.get_facts(limit=15)}
        return {"ok": False, "error": f"Unsupported op: {op}"}

    def jinni_briefing(self) -> Dict[str, Any]:
        try:
            from tools.briefing_tool import tool_get_all_today_updates

            return tool_get_all_today_updates()
        except Exception as exc:
            return {"ok": False, "error": redact(str(exc))}

    def jinni_routine(self, name: str = "", action: str = "list") -> Dict[str, Any]:
        mgr = RoutineManager()
        if action == "list":
            return {"ok": True, "routines": [r["name"] for r in mgr.list_routines()]}
        if action == "delete":
            return {"ok": bool(mgr.delete(name)), "name": name}
        return mgr.replay(
            name,
            driver=self.driver,
            safety_gate=self.safety_gate,
            repeat_guard=self.repeat_guard,
            kill_switch=self.kill_switch,
            mode=self.mode_manager.mode,
        )

    def jinni_lab_report(self, topic: str, course_code: str = "CSE", experiment_no: str = "1") -> Dict[str, Any]:
        try:
            from tools.lab_report_tool import tool_generate_lab_report

            return tool_generate_lab_report(topic=topic, course_code=course_code, experiment_no=experiment_no)
        except Exception as exc:
            return {"ok": False, "error": redact(str(exc))}

    # ---- MCP JSON-RPC 2.0 Transport Layer --------------------------------

    def list_tool_defs(self) -> List[Dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "inputSchema": t.input_schema}
            for t in self._tools.values()
        ]

    def handle_rpc(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None, "error": {"code": -32600, "message": "Invalid Request"}}
        req_id = msg.get("id")
        method = str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

        if method == "notifications/initialized" and req_id is None:
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "jinni", "version": "3.0.0"},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self.list_tool_defs()}}
        if method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            tdef = self._tools.get(tname)
            if tdef is None:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"Unknown tool: {tname}"}}
            try:
                out = tdef.fn(**targs)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": redact(str(exc))})}],
                        "isError": True,
                    },
                }
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def serve_stdio(self, stdin=None, stdout=None) -> None:
        set_log_to_stderr(True)
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout
        while True:
            raw = in_stream.readline()
            if not raw:
                break
            line = raw.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                resp = self.handle_rpc(req)
            except Exception as exc:
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()

    def build_http_server(self, *, host: str = "127.0.0.1", port: int = 8766, token: Optional[str] = None) -> http.server.ThreadingHTTPServer:
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("MCP HTTP binds exclusively to loopback (127.0.0.1 / localhost)")
        valid_token = validate_mcp_token(token or os.environ.get("JINNI_MCP_TOKEN") or CONFIG.get("mcp_bearer_token"))
        owner = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):  # noqa: A002
                pass

            def _drain_body(self) -> bytes:
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0:
                    return b""
                return self.rfile.read(min(length, 16 << 20))

            def _send_empty(self, code: int, *, auth_challenge: bool = False) -> None:
                self._drain_body()
                self.send_response(code)
                if auth_challenge:
                    self.send_header("WWW-Authenticate", "Bearer")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True

            def do_POST(self):  # noqa: N802
                if self.path not in ("/", "/mcp"):
                    self._send_empty(404)
                    return
                if not authorize_bearer_header(self.headers.get("Authorization"), valid_token):
                    self._send_empty(401, auth_challenge=True)
                    return
                raw = self._drain_body()
                try:
                    req = json.loads(raw.decode("utf-8"))
                    resp = owner.handle_rpc(req)
                except Exception as exc:
                    resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
                body = json.dumps(resp or {}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return http.server.ThreadingHTTPServer((host, int(port)), _Handler)


def build_fastmcp(server: Optional[JinniMCPServer] = None):
    """Wrap JinniMCPServer tools into `mcp.server.fastmcp.FastMCP` when `mcp` SDK is installed."""
    from mcp.server.fastmcp import FastMCP

    core = server or JinniMCPServer()
    app = FastMCP("jinni")
    for tname, tdef in core._tools.items():
        app.tool(name=tname, description=tdef.description)(tdef.fn)
    return app


def print_mcp_config(*, http: bool = False, host: str = "127.0.0.1", port: int = 8766) -> Dict[str, Any]:
    if http:
        return {
            "mcpServers": {
                "jinni": {
                    "type": "http",
                    "url": f"http://{host}:{port}/mcp",
                    "headers": {"Authorization": "Bearer ${JINNI_MCP_TOKEN}"},
                }
            }
        }
    entry = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "jini_assistant.py"))
    return {
        "mcpServers": {
            "jinni": {
                "command": sys.executable,
                "args": [entry, "mcp"],
            }
        }
    }
