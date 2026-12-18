"""CLI subcommands (`doctor`, `bench`, `run`, `mcp`) for headless inspection, benchmarking, and MCP serving."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import statistics
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from jini.computer_use.decider import LocalHeuristicDecider, question_risk
from jini.computer_use.loop import ComputerUseLoop
from jini.core.config import CONFIG
from jini.core.logging_setup import set_log_to_stderr
from jini.core.telemetry import JsonlTelemetryLogger
from jini.desktop.driver_base import DesktopDriver
from jini.desktop.rust_client import create_desktop_driver, find_rust_driver_binary
from jini.mcp.server import JinniMCPServer, print_mcp_config
from jini.safety.modes import ExecutionMode, ModeManager

CLI_SUBCOMMANDS = frozenset({"doctor", "bench", "run", "mcp", "shell-rpc", "shell"})

_KEY_ENV_NAMES = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
    "XAI_API_KEY",
    "JINNI_MCP_TOKEN",
)


def _pct(values: List[float], frac: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * frac))))
    return round(ordered[idx], 3)


def run_doctor(*, driver: Optional[DesktopDriver] = None, json_output: bool = False) -> Dict[str, Any]:
    """Run non-destructive environment, driver, display, security, and dependency diagnostics."""
    drv = driver or create_desktop_driver(prefer_native=True, enable_hooks=False)
    owns_drv = driver is None
    drv.start()
    try:
        caps = drv.capabilities()
        displays = [
            {"id": d.id, "bounds": list(d.bounds), "scale": d.scale_factor, "primary": d.primary}
            for d in drv.displays()
        ]
        t0 = time.perf_counter()
        ax_table = drv.read_ax_tree()
        ax_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    finally:
        if owns_drv:
            drv.stop()

    try:
        from jini.audio.stt import list_input_microphones

        mics = list_input_microphones()
        mic_info = {"count": len(mics), "names": mics[:5]}
    except Exception:
        mic_info = {"count": 0, "names": []}

    packages = {
        pkg: bool(importlib.util.find_spec(pkg))
        for pkg in ("websockets", "httpx", "PIL", "psutil", "numpy", "google.genai", "groq", "mcp", "onnx_asr", "uiautomation")
    }
    # Never report secret values — booleans only
    keys_configured = {k: bool(os.environ.get(k, "").strip()) for k in _KEY_ENV_NAMES}

    report: Dict[str, Any] = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "driver": {
            "backend": caps.backend,
            "capture_api": caps.capture_api,
            "rust_binary": find_rust_driver_binary() or "",
            "wda_excluded": caps.wda_excluded,
            "uia_available": caps.uia_available,
            "background_mode": caps.background_mode,
        },
        "displays": displays,
        "ax_probe": {"elements": len(ax_table), "ms": ax_ms},
        "microphones": mic_info,
        "packages": packages,
        "keys_configured": keys_configured,
        "execution_mode_default": str(CONFIG.get("execution_mode", "background")),
    }
    if json_output:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"Jinni Doctor | Python {report['python']} | Platform {report['platform']}")
        print(f"Driver: {caps.backend} ({caps.capture_api}), WDA excluded={caps.wda_excluded}, Displays={len(displays)}")
        print(f"AX tree probe: {len(ax_table)} elements in {ax_ms} ms | Microphones: {mic_info['count']}")
        print(f"Configured keys: {[k for k, v in keys_configured.items() if v]}")
    return report


def run_bench(
    *,
    driver: Optional[DesktopDriver] = None,
    iterations: int = 5,
    output_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Measure real capture, JPEG encoding, UIA enumeration, and LocalHeuristicDecider latencies."""
    iters = max(1, min(50, int(iterations)))
    drv = driver or create_desktop_driver(prefer_native=True, enable_hooks=False)
    owns_drv = driver is None
    drv.start()

    cap_ms: List[float] = []
    uia_ms: List[float] = []
    dec_ms: List[float] = []
    frame_bytes: List[int] = []
    ax_counts: List[int] = []
    decider = LocalHeuristicDecider()
    q = [question_risk(5)]

    try:
        for _ in range(iters):
            t0 = time.perf_counter()
            frame = drv.capture_snapshot()
            cap_ms.append((time.perf_counter() - t0) * 1000.0)
            frame_bytes.append(len(frame.jpeg_bytes))

            t1 = time.perf_counter()
            tbl = drv.read_ax_tree()
            uia_ms.append((time.perf_counter() - t1) * 1000.0)
            ax_counts.append(len(tbl))

            t2 = time.perf_counter()
            decider.decide(q, text="Click Search field")
            dec_ms.append((time.perf_counter() - t2) * 1000.0)
    finally:
        if owns_drv:
            drv.stop()

    caps = drv.capabilities()
    report: Dict[str, Any] = {
        "platform": sys.platform,
        "backend": caps.backend,
        "iterations": iters,
        "capture_ms": {"p50": _pct(cap_ms, 0.5), "p95": _pct(cap_ms, 0.95), "mean": round(statistics.mean(cap_ms), 3)},
        "uia_ms": {"p50": _pct(uia_ms, 0.5), "p95": _pct(uia_ms, 0.95), "mean": round(statistics.mean(uia_ms), 3)},
        "decider_ms": {"p50": _pct(dec_ms, 0.5), "p95": _pct(dec_ms, 0.95)},
        "avg_jpeg_bytes": int(round(statistics.mean(frame_bytes))) if frame_bytes else 0,
        "avg_ax_elements": int(round(statistics.mean(ax_counts))) if ax_counts else 0,
    }
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
    return report


def run_cli_task(
    text: str,
    *,
    mode: str = "dry-run",
    live: bool = False,
    target_app: str = "",
    provider: str = "",
    driver: Optional[DesktopDriver] = None,
    telemetry_path: Optional[str] = None,
    planner_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> Dict[str, Any]:
    """Run a single CLI request safely (defaults to dry-run; Drive cannot run headless without consent)."""
    parsed_mode = ModeManager.parse_mode(mode or "dry-run")
    if parsed_mode == ExecutionMode.DRIVE and not CONFIG.get("drive_consent", False):
        return {"ok": False, "error": "Drive mode requires explicit HUD opt-in (drive_consent=True)"}
    if not live and parsed_mode != ExecutionMode.GUIDE:
        parsed_mode = ExecutionMode.DRY_RUN

    if provider:
        CONFIG["model"] = provider

    drv = driver or create_desktop_driver(prefer_native=True, enable_hooks=False)
    owns_drv = driver is None
    telem = JsonlTelemetryLogger(telemetry_path) if telemetry_path else JsonlTelemetryLogger()
    loop = ComputerUseLoop(
        driver=drv,
        planner_fn=planner_fn,
        mode_manager=ModeManager(parsed_mode, drive_consent=bool(CONFIG.get("drive_consent", False))),
        telemetry=telem,
    )
    try:
        res = loop.run(text, target_app=target_app or None, mode=parsed_mode)
    finally:
        if owns_drv:
            drv.stop()
    return {
        "ok": res.ok,
        "mode": parsed_mode.value,
        "summary": res.summary,
        "steps_run": res.steps_run,
        "aborted_reason": res.aborted_reason,
    }


def run_mcp_cli(args) -> int:
    if getattr(args, "print_config", False):
        print(json.dumps(print_mcp_config(http=bool(args.http)), indent=2))
        return 0
    srv = JinniMCPServer()
    if args.http:
        host, port_str = args.http.rsplit(":", 1)
        httpd = srv.build_http_server(host=host, port=int(port_str))
        print(f"Jinni MCP HTTP listening on http://{host}:{port_str}/mcp", file=sys.stderr)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
        return 0
    srv.serve_stdio()
    return 0


def dispatch_cli(argv: Optional[Sequence[str]] = None) -> Optional[int]:
    """Handle `doctor`, `bench`, `run`, `mcp` CLI commands; return None for GUI startup."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    if not args_list or args_list[0] not in CLI_SUBCOMMANDS:
        return None
    set_log_to_stderr(True)

    parser = argparse.ArgumentParser(prog="jini")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor")
    p_doc.add_argument("--json", action="store_true")

    p_bench = sub.add_parser("bench")
    p_bench.add_argument("--iterations", type=int, default=5)
    p_bench.add_argument("--output", default="")

    p_run = sub.add_parser("run")
    p_run.add_argument("--text", required=True)
    p_run.add_argument("--mode", default="dry-run")
    p_run.add_argument("--live", action="store_true")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("--target-app", default="")
    p_run.add_argument("--provider", default="")

    p_mcp = sub.add_parser("mcp")
    p_mcp.add_argument("--http", default="")
    p_mcp.add_argument("--print-config", action="store_true")

    sub.add_parser("shell-rpc")
    p_shell = sub.add_parser("shell")
    p_shell.add_argument("--no-sidecar", action="store_true")

    ns = parser.parse_args(args_list)
    if ns.cmd == "doctor":
        run_doctor(json_output=ns.json)
        return 0
    if ns.cmd == "bench":
        out = run_bench(iterations=ns.iterations, output_path=ns.output or None)
        print(json.dumps(out, indent=2))
        return 0
    if ns.cmd == "run":
        is_live = bool(ns.live) and not bool(ns.dry_run)
        res = run_cli_task(
            ns.text,
            mode=ns.mode,
            live=is_live,
            target_app=ns.target_app,
            provider=ns.provider,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if ns.cmd == "mcp":
        return run_mcp_cli(ns)
    if ns.cmd == "shell-rpc":
        from jini.ui.shell_rpc import ShellRpcServer

        ShellRpcServer().serve_stdio()
        return 0
    if ns.cmd == "shell":
        from jini.ui.shell_rpc import find_tauri_shell_binary, stage_shell_dist

        stage_shell_dist()
        exe = find_tauri_shell_binary()
        if exe:
            import subprocess

            args = [exe]
            if getattr(ns, "no_sidecar", False):
                args.append("--no-sidecar")
            proc = subprocess.run(args, check=False)
            return int(proc.returncode)
        return None
    return 0
