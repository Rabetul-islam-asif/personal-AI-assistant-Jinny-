"""Bridge wiring Gemini LiveSession tools directly to DesktopDriver, HybridResolver, SafetyGate & KillSwitch."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from jini.computer_use.grounder import build_default_grounder_fn
from jini.computer_use.instant import command_requires_drive, safe_background_target_app
from jini.computer_use.loop import ComputerUseLoop
from jini.computer_use.resolver import FoundTarget, HybridResolver
from jini.core.logging_setup import log
from jini.desktop.commands import Command, parse_command
from jini.desktop.driver_base import DesktopDriver, OverlayShape, pixel_to_norm
from jini.desktop.elements import AxElement, AxElementTable
from jini.safety.gate import GateVerdict, SafetyGate
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager


class LiveDesktopBridge:
    """Direct low-latency desktop & tool dispatcher for Gemini LiveSession `toolCall` events."""

    def __init__(
        self,
        *,
        driver: DesktopDriver,
        resolver: Optional[HybridResolver] = None,
        mode_manager: Optional[ModeManager] = None,
        safety_gate: Optional[SafetyGate] = None,
        kill_switch: Optional[KillSwitch] = None,
        confirm_fn: Optional[Callable[[Command, str, int], bool]] = None,
        drive_consent_fn: Optional[Callable[[str], bool]] = None,
        exclude_hwnds_fn: Optional[Callable[[], Sequence[int]]] = None,
        planner_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
        tool_functions: Optional[Sequence[Callable[..., Any]]] = None,
        audio_output: Optional[Any] = None,
    ) -> None:
        self.driver = driver
        self.resolver = resolver or HybridResolver(
            driver=driver,
            grounder_fn=build_default_grounder_fn(),
            grounder_name="auto",
        )
        self.mode_manager = mode_manager or ModeManager(ExecutionMode.BACKGROUND)
        self.safety_gate = safety_gate or SafetyGate()
        self.kill_switch = kill_switch or KillSwitch()
        self.confirm_fn = confirm_fn
        self.drive_consent_fn = drive_consent_fn
        self.exclude_hwnds_fn = exclude_hwnds_fn
        self.planner_fn = planner_fn
        self.audio_output = audio_output
        self.tool_map: Dict[str, Callable[..., Any]] = {
            fn.__name__: fn for fn in (tool_functions or ()) if callable(fn)
        }
        self._task_lock = threading.Lock()
        self._task_thread: Optional[threading.Thread] = None
        self._last_task_result: Optional[Dict[str, Any]] = None
        self._stream_stop = threading.Event()
        self._stream_thread: Optional[threading.Thread] = None

    @property
    def mode(self) -> ExecutionMode:
        return self.mode_manager.mode

    def _exclude_hwnds(self) -> Sequence[int]:
        if self.exclude_hwnds_fn is not None:
            try:
                return tuple(self.exclude_hwnds_fn())
            except Exception:
                pass
        return ()

    def handle_cancellation(self, cancelled_ids: List[str]) -> None:
        """Release any held keys/mouse buttons immediately on Gemini toolCallCancellation."""
        try:
            self.driver.release_all()
        except Exception:
            pass
        log(f"live toolCallCancellation released inputs for ids={cancelled_ids}")

    def _resolve_target(
        self,
        *,
        target: Any = None,
        point: Any = None,
        rel: Any = None,
        allow_at_pointer: bool = True,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[AxElement], Optional[AxElementTable], str]:
        if point is not None:
            return {"norm": (float(point[0]), float(point[1]))}, None, None, "point"
        if rel is not None:
            return {"rel": (int(round(float(rel[0]))), int(round(float(rel[1]))))}, None, None, "rel"
        query = str(target or "").strip()
        if not query:
            if allow_at_pointer:
                return {"at_pointer": True}, None, None, "at_pointer"
            return None, None, None, "missing_target"

        self.driver.start()
        if query.startswith("#") and query[1:].isdigit():
            idx = int(query[1:])
            ax_table = self.driver.read_ax_tree()
            el = ax_table.get(idx)
            if el is None:
                return None, None, ax_table, "stale_target"
            return {"norm": pixel_to_norm(self.driver, *el.center)}, el, ax_table, "ax_index"

        ax_table = self.driver.read_ax_tree()
        found: Optional[FoundTarget] = self.resolver.resolve(query, ax_table=ax_table)
        if found is None:
            return None, None, ax_table, "not_found"
        el = ax_table.get(found.element_index) if found.element_index is not None else None
        return {"norm": pixel_to_norm(self.driver, found.x, found.y)}, el, ax_table, found.via

    def _run_pointer_or_action(
        self,
        cmd: Command,
        *,
        target_el: Optional[AxElement] = None,
        ax_table: Optional[AxElementTable] = None,
        finish_on_success: bool = False,
    ) -> Dict[str, Any]:
        if self.kill_switch.aborted:
            return {"ok": False, "error": self.kill_switch.reason or "aborted by KillSwitch"}

        mode = self.mode
        if (
            mode == ExecutionMode.BACKGROUND
            and cmd.verb == "click"
            and target_el is not None
            and target_el.hwnd
            and cmd.args.get("button", "left") == "left"
            and cmd.args.get("count", 1) == 1
        ):
            cmd = parse_command({"verb": "el_press", "args": {"index": target_el.index}})

        decision = self.safety_gate.evaluate(cmd, mode=mode, target_el=target_el)
        if decision.verdict == GateVerdict.DENY:
            return {"ok": False, "error": decision.reason, "gate": "deny"}
        if decision.verdict == GateVerdict.CONFIRM:
            approved = bool(self.confirm_fn(cmd, decision.reason, decision.tier)) if self.confirm_fn else False
            if not approved:
                return {"ok": False, "requires_confirm": True, "error": decision.reason, "gate": "confirm_denied"}

        eff_app = None
        if mode == ExecutionMode.BACKGROUND and target_el is None:
            eff_app = safe_background_target_app(self.driver, self._exclude_hwnds())

        def _try_escalate_drive(reason: str) -> bool:
            if self.mode_manager.drive_consent:
                self.mode_manager.set_mode(ExecutionMode.DRIVE)
                return True
            if self.drive_consent_fn is not None:
                approved = bool(self.drive_consent_fn(reason))
                if approved and self.mode_manager.drive_consent:
                    self.mode_manager.set_mode(ExecutionMode.DRIVE)
                    return True
            return False

        if mode == ExecutionMode.BACKGROUND and command_requires_drive(cmd, target_el):
            reason = f"'{cmd.verb}' requires Drive mode opt-in in HUD"
            if _try_escalate_drive(reason):
                mode = ExecutionMode.DRIVE
                eff_app = None
            else:
                return {
                    "ok": False,
                    "requires_drive_consent": True,
                    "error": reason,
                }

        def _with_drive_ease(target_cmd: Command) -> Command:
            if (
                target_cmd.verb in ("click", "double", "right_click", "move", "drag")
                and getattr(self.driver.capabilities(), "backend", "") == "rust"
            ):
                updated = dict(target_cmd.args)
                updated.setdefault("ease_ms", 80)
                return Command(verb=target_cmd.verb, args=updated)
            return target_cmd

        exec_cmd = _with_drive_ease(cmd) if mode == ExecutionMode.DRIVE else cmd
        res = self.driver.execute(
            exec_cmd,
            mode=mode,
            target_el=target_el,
            ax_table=ax_table,
            target_app=eff_app,
        )
        if (
            not res.ok
            and mode == ExecutionMode.BACKGROUND
            and res.error_code in ("off_target_window", "bad_command", "no_target_app", "stale_target")
        ):
            esc_reason = res.message or "Action requires Drive mode opt-in in HUD"
            if _try_escalate_drive(esc_reason):
                res = self.driver.execute(
                    _with_drive_ease(cmd),
                    mode=ExecutionMode.DRIVE,
                    target_el=target_el,
                    ax_table=ax_table,
                    target_app=None,
                )
            else:
                return {
                    "ok": False,
                    "requires_drive_consent": True,
                    "via": res.via,
                    "error": esc_reason,
                }
        return {
            "ok": bool(res.ok),
            "via": res.via,
            "elapsed_ms": round(res.elapsed_ms, 2),
            "finish_on_success": bool(finish_on_success),
            "error": res.message if not res.ok else "",
        }

    def execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatch a LiveSession function call immediately with full resolution & SafetyGate enforcement."""
        self.driver.start()

        if name in ("click", "move", "scroll"):
            tgt, el, ax_table, via = self._resolve_target(
                target=args.get("target"),
                point=args.get("point"),
                rel=args.get("rel"),
                allow_at_pointer=(name != "move"),
            )
            if tgt is None:
                return {"ok": False, "error": f"Could not locate target ({via})"}
            cmd_args: Dict[str, Any] = {"target": tgt}
            if name == "click":
                btn = str(args.get("button") or "left").lower()
                cnt = int(args.get("count") or 1)
                verb = "double" if (btn == "left" and cnt == 2) else ("right_click" if btn == "right" and cnt == 1 else "click")
                cmd_args["button"] = btn
                cmd_args["count"] = cnt
                cmd = parse_command({"verb": verb, "args": cmd_args})
            elif name == "scroll":
                cmd_args["dy"] = int(args.get("dy") if args.get("dy") is not None else -3)
                cmd_args["dx"] = int(args.get("dx") or 0)
                cmd = parse_command({"verb": "scroll", "args": cmd_args})
            else:
                cmd = parse_command({"verb": "move", "args": cmd_args})

            out = self._run_pointer_or_action(
                cmd,
                target_el=el,
                ax_table=ax_table,
                finish_on_success=bool(args.get("finish_on_success", False)),
            )
            out["resolved_via"] = via
            return out

        if name == "drag":
            ft, f_el, ax1, via1 = self._resolve_target(
                target=args.get("from_target"),
                point=args.get("from_point"),
                allow_at_pointer=False,
            )
            tt, _t_el, _ax2, via2 = self._resolve_target(
                target=args.get("to_target"),
                point=args.get("to_point"),
                allow_at_pointer=False,
            )
            if ft is None or tt is None:
                return {"ok": False, "error": f"Could not locate drag bounds ({via1}, {via2})"}
            cmd = parse_command({"verb": "drag", "args": {"from_target": ft, "to_target": tt}})
            out = self._run_pointer_or_action(cmd, target_el=f_el, ax_table=ax1)
            out["resolved_via"] = f"{via1}->{via2}"
            return out

        if name == "find":
            target_q = str(args.get("target") or "").strip()
            if not target_q:
                return {"ok": False, "error": "target is required"}
            found = self.resolver.resolve(target_q)
            if found is None:
                return {"ok": True, "found": False, "target": target_q}
            nx, ny = pixel_to_norm(self.driver, found.x, found.y)
            self.driver.draw_overlay([OverlayShape(kind="circle", point=(nx, ny), radius=20.0, text=found.label)])
            return {"ok": True, "found": True, "label": found.label, "via": found.via, "point": [round(nx, 4), round(ny, 4)]}

        if name == "draw":
            lines = [str(x).strip() for x in (args.get("lines") or []) if str(x).strip()]
            if not lines or any(ln.lower() == "clear" for ln in lines):
                return {"ok": self.driver.clear_overlay(), "action": "clear"}
            shapes: List[OverlayShape] = []
            for ln in lines[:8]:
                tgt, _el, _ax, _via = self._resolve_target(target=ln, allow_at_pointer=False)
                if tgt and "norm" in tgt:
                    shapes.append(OverlayShape(kind="circle", point=tgt["norm"], radius=22.0, text=ln))
            if not shapes:
                shapes.append(OverlayShape(kind="label", point=(0.5, 0.1), text=lines[0]))
            return {"ok": self.driver.draw_overlay(shapes), "count": len(shapes)}

        if name == "check":
            win = self.driver.active_window()
            ax = self.driver.read_ax_tree()
            return {
                "ok": True,
                "active_window": win.title if win else "",
                "elements_count": len(ax),
                "question": str(args.get("question") or ""),
            }

        if name == "act":
            lines = args.get("lines") or []
            if isinstance(lines, str):
                lines = [ln for ln in lines.splitlines() if ln.strip()]
            done = []
            for ln in lines[:8]:
                cmd = parse_command(str(ln))
                el = None
                ax_table = None
                tgt = cmd.args.get("target")
                if isinstance(tgt, dict) and "query" in tgt:
                    rtgt, el, ax_table, via = self._resolve_target(target=tgt["query"], allow_at_pointer=False)
                    if rtgt is None:
                        return {"ok": False, "done": done, "error": f"Could not find {tgt['query']!r} ({via})"}
                    new_args = dict(cmd.args)
                    new_args["target"] = rtgt
                    cmd = Command(verb=cmd.verb, args=new_args)
                elif cmd.element_index() is not None:
                    ax_table = self.driver.read_ax_tree()
                    el = ax_table.get(cmd.element_index())
                step_res = self._run_pointer_or_action(cmd, target_el=el, ax_table=ax_table)
                done.append(step_res)
                if not step_res.get("ok"):
                    return {"ok": False, "done": done, "error": step_res.get("error", "action failed")}
            return {"ok": True, "done": done}

        if name == "task":
            op = str(args.get("op") or "status").strip().lower()
            if op == "stop":
                self.kill_switch.trigger("live task stop")
                self.driver.release_all()
                return {"ok": True, "status": "stopped"}
            if op == "delegate":
                goal = str(args.get("text") or "").strip()
                if not goal:
                    return {"ok": False, "error": "task text is required for delegate"}
                with self._task_lock:
                    if self._task_thread is not None and self._task_thread.is_alive():
                        return {"ok": False, "error": "another background task is active"}
                    self.kill_switch.reset()
                    self._last_task_result = {"running": True, "goal": goal}

                    def _bg_run():
                        try:
                            loop = ComputerUseLoop(
                                driver=self.driver,
                                planner_fn=self.planner_fn,
                                mode_manager=self.mode_manager,
                                safety_gate=self.safety_gate,
                                kill_switch=self.kill_switch,
                                resolver=self.resolver,
                            )
                            res = loop.run(goal, exclude_hwnds=self._exclude_hwnds())
                            self._last_task_result = {
                                "running": False,
                                "ok": res.ok,
                                "summary": res.summary,
                                "steps_run": res.steps_run,
                            }
                        except Exception as exc:
                            self._last_task_result = {"running": False, "ok": False, "error": str(exc)}

                    self._task_thread = threading.Thread(target=_bg_run, daemon=True, name="LiveTaskWorker")
                    self._task_thread.start()
                return {"ok": True, "status": "started", "goal": goal}
            return {"ok": True, "status": self._last_task_result or {"running": False}}

        if name in self.tool_map:
            return dict(self.tool_map[name](**args) or {"ok": True})

        return {"ok": False, "error": f"Unknown tool: {name}"}

    def start_video_streamer(
        self,
        live_session: Any,
        *,
        poll_interval_s: float = 0.35,
        active_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        """Start daemon screen streamer obeying LiveSession FPS limit, private mode & active gate."""
        if self._stream_thread is not None and self._stream_thread.is_alive():
            return
        self._stream_stop.clear()

        def _pump():
            while not self._stream_stop.is_set():
                if getattr(live_session, "is_connected", False) and (active_fn is None or active_fn()):
                    try:
                        live_session.capture_and_stream_tick(
                            self.driver,
                            exclude_hwnds=self._exclude_hwnds(),
                        )
                    except Exception:
                        pass
                self._stream_stop.wait(max(0.1, float(poll_interval_s)))

        self._stream_thread = threading.Thread(target=_pump, daemon=True, name="LiveVideoStreamer")
        self._stream_thread.start()

    def stop(self) -> None:
        self._stream_stop.set()
        if self.audio_output is not None and hasattr(self.audio_output, "stop"):
            try:
                self.audio_output.stop()
            except Exception:
                pass
        try:
            self.driver.release_all()
        except Exception:
            pass
