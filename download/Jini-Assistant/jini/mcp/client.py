"""External MCP Client connecting Brain to configured third-party MCP servers (stdio + HTTP)."""

from __future__ import annotations

import inspect
import itertools
import json
import os
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from jini.core.logging_setup import log
from jini.core.redact import redact
from jini.providers._http import is_loopback_host
from jini.providers.base import ToolSpec


@dataclass(frozen=True)
class ExternalMcpServerConfig:
    name: str
    transport: str = "stdio"  # "stdio" | "http"
    command: str = ""
    args: Tuple[str, ...] = ()
    url: str = ""
    bearer_token: str = ""
    env: Dict[str, str] = field(default_factory=dict)


class MCPToolClient:
    """Thread-safe MCP JSON-RPC 2.0 client over stdio subprocess or HTTP endpoint."""

    def __init__(self, cfg: ExternalMcpServerConfig, *, timeout_s: float = 8.0) -> None:
        self.cfg = cfg
        self.timeout_s = float(timeout_s)
        self._id_gen = itertools.count(1)
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._http: Optional[httpx.Client] = None
        self._initialized = False

    def connect(self) -> None:
        if self._initialized:
            return
        if self.cfg.transport == "stdio":
            if not self.cfg.command:
                raise ValueError(f"MCP server {self.cfg.name!r} missing command")
            env = dict(os.environ)
            env.update(self.cfg.env)
            self._proc = subprocess.Popen(
                [self.cfg.command, *self.cfg.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
                env=env,
            )
        elif self.cfg.transport == "http":
            if not self.cfg.url:
                raise ValueError(f"MCP server {self.cfg.name!r} missing url")
            parsed = httpx.URL(self.cfg.url)
            self._http = httpx.Client(
                timeout=self.timeout_s,
                trust_env=not is_loopback_host(parsed.host),
                follow_redirects=False,
            )
        else:
            raise ValueError(f"Unsupported MCP transport: {self.cfg.transport!r}")

        self._request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "jinni", "version": "3.0"}})
        self._initialized = True

    def _request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        req_id = next(self._id_gen)
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        with self._lock:
            if self.cfg.transport == "stdio":
                if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
                    raise RuntimeError("MCP stdio process not connected")
                self._proc.stdin.write(json.dumps(payload) + "\n")
                self._proc.stdin.flush()
                line = self._proc.stdout.readline()
                if not line:
                    raise RuntimeError(f"MCP stdio server {self.cfg.name!r} closed pipe")
                resp = json.loads(line)
            else:
                if self._http is None:
                    raise RuntimeError("MCP HTTP client not connected")
                headers = {"Content-Type": "application/json"}
                if self.cfg.bearer_token:
                    headers["Authorization"] = f"Bearer {self.cfg.bearer_token}"
                r = self._http.post(self.cfg.url, headers=headers, json=payload)
                if r.status_code >= 400:
                    raise RuntimeError(f"MCP HTTP {r.status_code} from {self.cfg.name}")
                resp = r.json()
        if "error" in resp:
            raise RuntimeError(redact(str(resp["error"])))
        return dict(resp.get("result") or {})

    def list_tools(self) -> List[ToolSpec]:
        self.connect()
        res = self._request("tools/list", {})
        specs: List[ToolSpec] = []
        for t in res.get("tools") or []:
            specs.append(
                ToolSpec(
                    name=str(t.get("name") or ""),
                    description=str(t.get("description") or ""),
                    parameters=dict(t.get("inputSchema") or {"type": "object", "properties": {}}),
                )
            )
        return specs

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        self.connect()
        return self._request("tools/call", {"name": name, "arguments": dict(arguments or {})})

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=1.5)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                self._proc = None
            if self._http is not None:
                try:
                    self._http.close()
                except Exception:
                    pass
                self._http = None
            self._initialized = False


def parse_mcp_servers_config(raw: Any) -> List[ExternalMcpServerConfig]:
    if not isinstance(raw, dict):
        return []
    configs: List[ExternalMcpServerConfig] = []
    for name, entry in raw.items():
        if not isinstance(entry, dict) or not entry.get("enabled", True):
            continue
        transport = str(entry.get("type") or entry.get("transport") or ("http" if entry.get("url") else "stdio")).lower()
        configs.append(
            ExternalMcpServerConfig(
                name=str(name).strip(),
                transport=transport,
                command=str(entry.get("command") or ""),
                args=tuple(str(a) for a in (entry.get("args") or ())),
                url=str(entry.get("url") or ""),
                bearer_token=str(entry.get("bearer_token") or ""),
                env={str(k): str(v) for k, v in (entry.get("env") or {}).items()},
            )
        )
    return configs


_JSON_TO_PY_TYPE = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _schema_to_signature(schema: Dict[str, Any]) -> inspect.Signature:
    props = schema.get("properties") if isinstance(schema, dict) else {}
    req = set(schema.get("required") or []) if isinstance(schema, dict) else set()
    params: List[inspect.Parameter] = []
    if isinstance(props, dict):
        for pname, pinfo in props.items():
            if not str(pname).isidentifier():
                continue
            jtype = pinfo.get("type") if isinstance(pinfo, dict) else "string"
            ann = _JSON_TO_PY_TYPE.get(str(jtype), str)
            default = inspect.Parameter.empty if pname in req else None
            params.append(
                inspect.Parameter(
                    str(pname),
                    inspect.Parameter.KEYWORD_ONLY if len(params) >= 0 else inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    default=default,
                    annotation=ann,
                )
            )
    return inspect.Signature(params)


def load_external_mcp_tools(raw_cfg: Any) -> Tuple[List[Callable[..., Any]], List[MCPToolClient]]:
    """Connect to configured external MCP servers and expose callable Brain tools."""
    configs = parse_mcp_servers_config(raw_cfg)
    callables: List[Callable[..., Any]] = []
    clients: List[MCPToolClient] = []
    for cfg in configs:
        client = MCPToolClient(cfg)
        try:
            specs = client.list_tools()
        except Exception as exc:
            log(f"mcp client {cfg.name} connect failed: {redact(str(exc))}")
            client.close()
            continue
        clients.append(client)
        for spec in specs:
            tool_name = spec.name
            safe_fn_name = f"mcp_{cfg.name}_{tool_name}".replace("-", "_")

            def _make_wrapper(_client=client, _tname=tool_name):
                def _wrapped(**kwargs: Any) -> Any:
                    return _client.call_tool(_tname, kwargs)
                return _wrapped

            fn = _make_wrapper()
            fn.__name__ = safe_fn_name
            desc = spec.description or f"External MCP tool {cfg.name}:{tool_name}"
            fn.__doc__ = desc
            fn._tool_spec = ToolSpec(name=safe_fn_name, description=desc, parameters=spec.parameters)
            try:
                fn.__signature__ = _schema_to_signature(spec.parameters)
            except Exception:
                pass
            callables.append(fn)
    return callables, clients
