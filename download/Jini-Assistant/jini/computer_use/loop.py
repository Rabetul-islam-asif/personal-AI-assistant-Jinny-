"""Bounded autonomous Perceive -> Plan -> Gate -> Act -> Verify desktop loop."""

from __future__ import annotations

import collections.abc
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from jini.computer_use.app_notes import AppNotesManager
from jini.computer_use.decider import LocalHeuristicDecider, make_gate_decider
from jini.computer_use.instant import execute_instant_command
from jini.computer_use.journal import Journal
from jini.computer_use.resolver import FoundTarget, HybridResolver
from jini.computer_use.routines import RoutineManager, RoutineRecorder
from jini.computer_use.verify_os import HybridVerifier, OsPredicate, VerifyResult, VerifyVerdict
from jini.core.config import CONFIG
from jini.core.telemetry import ActionTiming, JsonlTelemetryLogger, SessionClock
from jini.desktop.commands import POINTER_VERBS, Command, parse_command
from jini.desktop.driver_base import CommandResult, DesktopDriver, OverlayShape, pixel_to_norm
from jini.desktop.elements import TEXT_ROLES, AxElement, AxElementTable
from jini.desktop.frame_ring import Frame
from jini.desktop.motion import drive_eased_move
from jini.safety.gate import ConfirmRegistry, GateVerdict, PendingConfirmation, SafetyGate
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.safety.repeat_guard import RepeatGuard

PlannerFn = Callable[[Dict[str, Any]], Any]
ConfirmCallback = Callable[[PendingConfirmation], bool]


@dataclass(frozen=True)
class StepRecord:
    step: int
    command: str
    gate_verdict: str
    exec_ok: bool
    exec_via: str
    verify: Optional[VerifyResult] = None
    clocks_ms: Dict[str, Optional[float]] = field(default_factory=dict)
    note: str = ""


@dataclass
class LoopResult:
    ok: bool
    summary: str
    steps_run: int
    aborted_reason: str = ""
    records: List[StepRecord] = field(default_factory=list)
    routine_saved: Optional[str] = None


_pixel_to_norm = pixel_to_norm


def _normalize_planner_output(raw: Any) -> Tuple[Iterable[Any], Optional[OsPredicate], str, bool, bool]:
    predicate: Optional[OsPredicate] = None
    summary = ""
    done_flag = False
    if raw is None:
        return [], None, "", True, False
    if isinstance(raw, dict):
        cmds = raw.get("commands")
        if cmds is None:
            cmds = ()
        predicate = raw.get("predicate")
        summary = str(raw.get("summary") or raw.get("reply") or "")
        done_flag = bool(raw.get("done", False))
        is_stream = isinstance(cmds, collections.abc.Iterator)
        return (cmds if is_stream else list(cmds)), predicate, summary, done_flag, is_stream
    if isinstance(raw, collections.abc.Iterator):
        return raw, None, "", False, True
    if isinstance(raw, (list, tuple)):
        return list(raw), None, "", False, False
    return [raw], None, "", False, False


def _focus_matches(expected: Tuple[int, str, str, str], el: AxElement) -> bool:
    exp_hwnd, exp_role, exp_name, exp_aid = expected
    if exp_hwnd and el.hwnd and el.hwnd != exp_hwnd:
        return False
    if exp_role and el.role and el.role != exp_role:
        return False
    if exp_aid and el.automation_id:
        return el.automation_id == exp_aid
    if exp_name and el.name:
        en = exp_name.strip().lower()
        cn = el.name.strip().lower()
        return en == cn or en in cn or cn in en
    return True


def check_typing_focus(
    driver: DesktopDriver,
    *,
    expected_hwnd: int = 0,
    expected_focus: Optional[Tuple[int, str, str, str]] = None,
    ax_table: Optional[AxElementTable] = None,
) -> Optional[Tuple[str, str]]:
    """Return `(error_code, reason)` when window/pane focus drifted before physical `type`, else None."""
    try:
        cur_win = driver.active_window()
    except Exception:
        cur_win = None
    if expected_hwnd and cur_win is not None and cur_win.hwnd and int(cur_win.hwnd) != int(expected_hwnd):
        lbl = cur_win.title or cur_win.process_name or f"hwnd={cur_win.hwnd}"
        return "focus_changed", f"Focus drifted to '{lbl}' before typing; aborted to avoid misdirected input"

    if ax_table is None:
        return None
    focused_els = [el for el in ax_table if getattr(el, "has_focus", False)]
    if not focused_els:
        return None
    if any(el.is_password for el in focused_els):
        return "password_protected", "Password field has keyboard focus; refusing to type"
    if expected_focus is not None and not any(_focus_matches(expected_focus, el) for el in focused_els):
        cur_lbl = focused_els[0].name or focused_els[0].role or "unknown"
        return "focus_changed", f"Focused control changed to '{cur_lbl}' before typing; aborted"
    return None


class ComputerUseLoop:
    """Streaming desktop execution orchestrator guarded by SafetyGate, KillSwitch, RepeatGuard, and verify_os."""

    def __init__(
        self,
        *,
        driver: DesktopDriver,
        planner_fn: Optional[PlannerFn] = None,
        mode_manager: Optional[ModeManager] = None,
        safety_gate: Optional[SafetyGate] = None,
        repeat_guard: Optional[RepeatGuard] = None,
        kill_switch: Optional[KillSwitch] = None,
        confirm_registry: Optional[ConfirmRegistry] = None,
        confirm_fn: Optional[ConfirmCallback] = None,
        resolver: Optional[HybridResolver] = None,
        verifier: Optional[HybridVerifier] = None,
        telemetry: Optional[JsonlTelemetryLogger] = None,
        app_notes: Optional[AppNotesManager] = None,
        routine_manager: Optional[RoutineManager] = None,
        journal: Optional[Journal] = None,
        max_steps: Optional[int] = None,
        max_wall_s: Optional[float] = None,
        eased_motion: bool = True,
    ) -> None:
        self.driver = driver
        self.planner_fn = planner_fn
        self.mode_manager = mode_manager or ModeManager(
            CONFIG.get("execution_mode", "background"),
            drive_consent=bool(CONFIG.get("drive_consent", False)),
        )
        self.safety_gate = safety_gate or SafetyGate(decider_fn=make_gate_decider(LocalHeuristicDecider()))
        self.repeat_guard = repeat_guard or RepeatGuard()
        self.kill_switch = kill_switch or KillSwitch()
        self.confirm_registry = confirm_registry or ConfirmRegistry(
            default_ttl_s=float(CONFIG.get("confirm_timeout_s", 30))
        )
        self.confirm_fn = confirm_fn
        self.resolver = resolver or HybridResolver(driver=driver)
        self.verifier = verifier or HybridVerifier()
        self.telemetry = telemetry or JsonlTelemetryLogger()
        self.app_notes = app_notes
        self.routine_manager = routine_manager
        self.journal = journal
        self.max_steps = int(max_steps if max_steps is not None else CONFIG.get("computer_use_max_steps", 20))
        self.max_wall_s = float(max_wall_s if max_wall_s is not None else CONFIG.get("computer_use_timeout_s", 90.0))
        self.eased_motion = bool(eased_motion)

    def _resolve_command(
        self,
        cmd: Command,
        *,
        ax_table: AxElementTable,
        frame: Frame,
        target_app: Optional[str],
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
    ) -> Tuple[Command, Optional[AxElement], Optional[str]]:
        idx = cmd.element_index()
        if idx is not None:
            el = ax_table.get(idx)
            if el is None:
                return cmd, None, "stale_target"
            return cmd, el, None
        target = cmd.args.get("target")
        if isinstance(target, dict) and "query" in target:
            found: Optional[FoundTarget] = self.resolver.resolve(
                target["query"],
                ax_table=ax_table,
                frame=frame,
                target_app=target_app,
            )
            if found is None:
                return cmd, None, "stale_target"
            el = ax_table.get(found.element_index) if found.element_index is not None else None
            if mode == ExecutionMode.BACKGROUND and cmd.verb == "click" and el is not None and el.hwnd:
                return parse_command({"verb": "el_press", "args": {"index": el.index}}), el, None
            norm = _pixel_to_norm(self.driver, found.x, found.y)
            new_args = dict(cmd.args)
            new_args["target"] = {"norm": norm}
            return Command(verb=cmd.verb, args=new_args), el, None
        return cmd, None, None

    def _await_confirmation(self, cmd: Command, reason: str, tier: int) -> bool:
        pending = self.confirm_registry.create(
            summary=f"{cmd.verb}: {reason}",
            tier=tier,
            reason=reason,
            action_repr=f"{cmd.verb} {cmd.args}",
        )
        self.kill_switch.set_reviewing(True)
        try:
            if self.confirm_fn is None:
                return False
            return bool(self.confirm_fn(pending))
        finally:
            self.kill_switch.mark_confirm_answered()

    def run(
        self,
        goal: str,
        *,
        target_app: Optional[str] = None,
        mode: Optional[ExecutionMode] = None,
        exclude_hwnds: Sequence[int] = (),
        routine_name: Optional[str] = None,
        try_instant: bool = True,
    ) -> LoopResult:
        active_mode = mode if mode is not None else self.mode_manager.mode
        clock = SessionClock()
        deadline = time.monotonic() + self.max_wall_s
        self.repeat_guard.reset()
        records: List[StepRecord] = []
        recorder = (
            RoutineRecorder(name=routine_name, request=goal, target_app=target_app or "desktop")
            if routine_name
            else None
        )
        # Ensure driver is started cleanly before probing cursor/capabilities
        if self.kill_switch.aborted:
            return LoopResult(
                ok=False,
                summary="Aborted by KillSwitch",
                steps_run=0,
                aborted_reason=self.kill_switch.reason or "killswitch",
                records=records,
            )
        self.driver.start()
        caps = self.driver.capabilities()
        native_easing = getattr(caps, "backend", "") == "rust"
        last_cursor_norm: Tuple[float, float] = self.driver.cursor_pos()
        action_index = 0
        summary = ""
        aborted_reason = ""
        try:
            if try_instant:
                instant_res = execute_instant_command(
                    goal,
                    driver=self.driver,
                    safety_gate=self.safety_gate,
                    mode=active_mode,
                    target_app=target_app,
                    confirm_fn=self._await_confirmation if self.confirm_fn is not None else None,
                )
                if instant_res is not None:
                    denied = instant_res.error_code == "requires_confirm"
                    gate_v = "confirm_denied" if denied else ("allow" if instant_res.ok else instant_res.error_code or "blocked")
                    abort_why = "" if instant_res.ok else ("confirmation_denied" if denied else (instant_res.error_code or instant_res.message))
                    records.append(
                        StepRecord(
                            step=0,
                            command=f"instant:{goal}",
                            gate_verdict=gate_v,
                            exec_ok=instant_res.ok,
                            exec_via=instant_res.via,
                            note=instant_res.message,
                        )
                    )
                    return LoopResult(
                        ok=instant_res.ok,
                        summary=instant_res.message or ("Executed instant command" if instant_res.ok else "Instant command blocked"),
                        steps_run=1,
                        aborted_reason=abort_why,
                        records=records,
                    )

            if self.planner_fn is None:
                return LoopResult(
                    ok=False,
                    summary="No planner_fn configured for multi-step ComputerUseLoop",
                    steps_run=0,
                    aborted_reason="no_planner",
                    records=records,
                )

            history_notes: List[Dict[str, Any]] = []
            last_frame_digest: Optional[str] = None
            last_active_hwnd: int = 0
            expected_focus: Optional[Tuple[int, str, str, str]] = None
            for step_num in range(1, max(1, self.max_steps) + 1):
                if self.kill_switch.aborted:
                    aborted_reason = self.kill_switch.reason or "killswitch"
                    break
                if time.monotonic() >= deadline:
                    aborted_reason = "timeout"
                    break

                frame = self.driver.capture_snapshot(target_app=target_app, exclude_hwnds=exclude_hwnds)
                frame_t = clock.now()
                cur_digest = getattr(frame, "digest", None)
                frame_changed = (last_frame_digest is None) or (cur_digest != last_frame_digest)
                last_frame_digest = cur_digest
                ax_table = self.driver.read_ax_tree(target_app=target_app)
                active_app = frame.active_window_title or (target_app or "")
                if not last_active_hwnd:
                    try:
                        aw0 = self.driver.active_window()
                        last_active_hwnd = int(aw0.hwnd) if aw0 is not None else 0
                    except Exception:
                        pass
                notes_block = ""
                if self.app_notes is not None and CONFIG.get("app_notes_enabled", True):
                    notes_block = self.app_notes.format_for_context(
                        target_app=target_app or "",
                        active_app=active_app,
                    )

                request_t = clock.now()
                journal_block = self.journal.describe() if self.journal is not None else ""
                raw_plan = self.planner_fn(
                    {
                        "goal": goal,
                        "step": step_num,
                        "mode": active_mode.value,
                        "frame": frame,
                        "frame_changed": frame_changed,
                        "ax_table": ax_table,
                        "app_notes": notes_block,
                        "journal": journal_block,
                        "history": list(history_notes),
                    }
                )
                headers_t = clock.now()
                raw_cmds, predicate, turn_summary, turn_done, is_stream = _normalize_planner_output(raw_plan)
                if turn_summary:
                    summary = turn_summary

                if not is_stream and not raw_cmds:
                    if turn_done:
                        break
                    aborted_reason = "empty_plan"
                    break

                completed_turn = False
                saw_any_cmd = False
                total_cmds = None if is_stream else len(raw_cmds)  # type: ignore[arg-type]
                for cmd_pos, raw_cmd in enumerate(raw_cmds):
                    saw_any_cmd = True
                    if self.kill_switch.aborted:
                        aborted_reason = self.kill_switch.reason or "killswitch"
                        break
                    finish_hint = isinstance(raw_cmd, dict) and bool(raw_cmd.get("finish_on_success", False))
                    line_start_t = headers_t
                    line_done_t = clock.now()
                    cmd = parse_command(raw_cmd)

                    resolved_cmd, target_el, res_err = self._resolve_command(
                        cmd,
                        ax_table=ax_table,
                        frame=frame,
                        target_app=target_app,
                        mode=active_mode,
                    )
                    if res_err is not None:
                        records.append(
                            StepRecord(
                                step=step_num,
                                command=f"{cmd.verb}",
                                gate_verdict="allow",
                                exec_ok=False,
                                exec_via="resolver",
                                note=res_err,
                            )
                        )
                        history_notes.append({"step": step_num, "command": cmd.verb, "error": res_err})
                        break

                    if self.repeat_guard.blocks(resolved_cmd):
                        aborted_reason = "repeat_guard_blocked"
                        records.append(
                            StepRecord(
                                step=step_num,
                                command=resolved_cmd.verb,
                                gate_verdict="deny",
                                exec_ok=False,
                                exec_via="repeat-guard",
                                note="Loop blocked repeated action",
                            )
                        )
                        break

                    # Optimistic target feedback while SafetyGate evaluates
                    drew_target_cue = False
                    if target_el is not None and resolved_cmd.mutating:
                        try:
                            cx, cy = target_el.center
                            self.driver.draw_overlay([OverlayShape(kind="circle", point=(cx, cy), radius=18, color="#00f0ff")])
                            drew_target_cue = True
                        except Exception:
                            pass

                    decision = self.safety_gate.evaluate(
                        resolved_cmd,
                        mode=active_mode,
                        target_el=target_el,
                    )
                    if decision.verdict == GateVerdict.DENY:
                        if drew_target_cue:
                            try:
                                self.driver.clear_overlay()
                            except Exception:
                                pass
                        aborted_reason = decision.reason
                        records.append(
                            StepRecord(
                                step=step_num,
                                command=resolved_cmd.verb,
                                gate_verdict="deny",
                                exec_ok=False,
                                exec_via="safety-gate",
                                note=decision.reason,
                            )
                        )
                        break

                    if decision.verdict == GateVerdict.CONFIRM:
                        approved = self._await_confirmation(resolved_cmd, decision.reason, decision.tier)
                        if not approved:
                            aborted_reason = "confirmation_denied"
                            records.append(
                                StepRecord(
                                    step=step_num,
                                    command=resolved_cmd.verb,
                                    gate_verdict="confirm_denied",
                                    exec_ok=False,
                                    exec_via="confirm-gate",
                                    note=decision.reason,
                                )
                            )
                            break

                    if (
                        self.eased_motion
                        and active_mode == ExecutionMode.DRIVE
                        and resolved_cmd.verb in POINTER_VERBS
                    ):
                        tgt = resolved_cmd.args.get("target")
                        if native_easing:
                            if (isinstance(tgt, dict) and ("norm" in tgt or "rel" in tgt)) or resolved_cmd.verb == "drag":
                                updated_args = dict(resolved_cmd.args)
                                updated_args.setdefault("ease_ms", 140 if (isinstance(tgt, dict) and "norm" in tgt) or resolved_cmd.verb == "drag" else 35)
                                resolved_cmd = Command(verb=resolved_cmd.verb, args=updated_args)
                        elif isinstance(tgt, dict) and "norm" in tgt:
                            end_norm = tuple(tgt["norm"])
                            moved_ok = drive_eased_move(
                                self.driver,
                                last_cursor_norm,
                                end_norm,
                                kill_switch=self.kill_switch,
                            )
                            last_cursor_norm = (float(end_norm[0]), float(end_norm[1]))
                            if not moved_ok:
                                aborted_reason = self.kill_switch.reason or "motion_aborted"
                                break

                    if resolved_cmd.verb == "type" and active_mode == ExecutionMode.DRIVE:
                        check_ax = ax_table
                        if cmd_pos > 0:
                            try:
                                check_ax = self.driver.read_ax_tree(target_app=target_app)
                            except Exception:
                                check_ax = ax_table
                        focus_err = check_typing_focus(
                            self.driver,
                            expected_hwnd=last_active_hwnd,
                            expected_focus=expected_focus,
                            ax_table=check_ax,
                        )
                        if focus_err is not None:
                            err_code, err_msg = focus_err
                            if drew_target_cue:
                                try:
                                    self.driver.clear_overlay()
                                except Exception:
                                    pass
                            aborted_reason = err_code
                            records.append(
                                StepRecord(
                                    step=step_num,
                                    command=resolved_cmd.verb,
                                    gate_verdict="deny",
                                    exec_ok=False,
                                    exec_via="focus-guard",
                                    note=err_msg,
                                )
                            )
                            break

                    exec_res: CommandResult = self.driver.execute(
                        resolved_cmd,
                        mode=active_mode,
                        target_el=target_el,
                        ax_table=ax_table,
                    )
                    if drew_target_cue:
                        try:
                            # Clear only static target cue so live ActionFx ripples/cursor/typing pills finish animating.
                            self.driver.draw_overlay([])
                        except Exception:
                            pass
                    dispatched_t = clock.now()
                    if exec_res.ok and resolved_cmd.verb in POINTER_VERBS and active_mode == ExecutionMode.DRIVE:
                        tgt = resolved_cmd.args.get("target")
                        if resolved_cmd.verb == "drag" and isinstance(resolved_cmd.args.get("to_target"), dict) and "norm" in resolved_cmd.args["to_target"]:
                            end_p = resolved_cmd.args["to_target"]["norm"]
                            last_cursor_norm = (float(end_p[0]), float(end_p[1]))
                        elif isinstance(tgt, dict) and "norm" in tgt:
                            last_cursor_norm = (float(tgt["norm"][0]), float(tgt["norm"][1]))
                        elif isinstance(tgt, dict) and "rel" in tgt:
                            last_cursor_norm = self.driver.cursor_pos()

                    if resolved_cmd.verb == "done":
                        summary = str(resolved_cmd.args.get("summary") or summary or "Completed task.")
                        records.append(
                            StepRecord(
                                step=step_num,
                                command="done",
                                gate_verdict=decision.verdict.value,
                                exec_ok=True,
                                exec_via="done",
                                note=summary,
                            )
                        )
                        completed_turn = True
                        break

                    if exec_res.ok and resolved_cmd.mutating:
                        try:
                            cur_win = self.driver.active_window()
                            cur_hwnd = int(cur_win.hwnd) if cur_win is not None else 0
                            if cur_hwnd and last_active_hwnd and cur_hwnd != last_active_hwnd:
                                # New window spawned/focused (e.g. profile picker -> main browser): record handoff cleanly.
                                if self.journal is not None:
                                    self.journal.add(f"switched to {cur_win.title or cur_win.process_name}")
                                last_frame_digest = None
                                expected_focus = None
                            if cur_hwnd:
                                last_active_hwnd = cur_hwnd
                            if resolved_cmd.verb in ("el_focus", "el_press", "click") and target_el is not None:
                                if target_el.role in (TEXT_ROLES | {"document", "group", "window"}):
                                    expected_focus = (
                                        int(target_el.hwnd or last_active_hwnd),
                                        target_el.role,
                                        target_el.name,
                                        target_el.automation_id,
                                    )
                        except Exception:
                            pass
                    if recorder is not None and exec_res.ok:
                        recorder.acknowledge(resolved_cmd, target_el=target_el)
                    if self.journal is not None and exec_res.ok and resolved_cmd.mutating:
                        lbl = (target_el.name if target_el is not None and target_el.name else "") or active_app or "desktop"
                        self.journal.add(f"{resolved_cmd.verb} {lbl}")

                    ver_res: Optional[VerifyResult] = None
                    app_response_t: Optional[float] = None
                    feedback_t: Optional[float] = None
                    is_final_in_turn = (total_cmds is not None) and (cmd_pos == total_cmds - 1)
                    skip_heavy_verify = predicate is None and (
                        resolved_cmd.verb in ("move", "scroll", "el_focus", "wait")
                        or (is_stream and not finish_hint)
                        or (finish_hint and is_final_in_turn)
                        or (turn_done and is_final_in_turn and resolved_cmd.verb in POINTER_VERBS)
                    )
                    if exec_res.ok and resolved_cmd.mutating and CONFIG.get("verify_os_enabled", True):
                        if skip_heavy_verify:
                            app_response_t = clock.now()
                            ver_res = VerifyResult(
                                verdict=VerifyVerdict.CONFIRMED,
                                reason="lightweight-pointer-ack",
                                method="driver-ack",
                            )
                            feedback_t = app_response_t
                        else:
                            after_frame = self.driver.capture_snapshot(target_app=target_app, exclude_hwnds=exclude_hwnds)
                            after_ax = self.driver.read_ax_tree(target_app=target_app)
                            app_response_t = clock.now()
                            ver_res = self.verifier.verify(
                                goal,
                                frame,
                                after_frame,
                                predicate=predicate,
                                before_ax=ax_table,
                                after_ax=after_ax,
                            )
                            feedback_t = clock.now()
                            frame = after_frame
                            ax_table = after_ax

                    action_index += 1
                    timing = ActionTiming(
                        turn=step_num,
                        index=action_index,
                        command=resolved_cmd.verb,
                        frame_t=frame_t,
                        request_t=request_t,
                        headers_t=headers_t,
                        line_start_t=line_start_t,
                        line_done_t=line_done_t,
                        dispatched_t=dispatched_t,
                        app_response_t=app_response_t,
                        feedback_t=feedback_t,
                        extra={"ok": exec_res.ok, "via": exec_res.via, "verify": ver_res.verdict.value if ver_res else None},
                    )
                    self.telemetry.write(timing.to_dict())
                    records.append(
                        StepRecord(
                            step=step_num,
                            command=resolved_cmd.verb,
                            gate_verdict=decision.verdict.value,
                            exec_ok=exec_res.ok,
                            exec_via=exec_res.via,
                            verify=ver_res,
                            clocks_ms=timing.clocks(),
                            note=exec_res.message or (ver_res.reason if ver_res else ""),
                        )
                    )
                    history_notes.append(
                        {
                            "step": step_num,
                            "command": resolved_cmd.verb,
                            "ok": exec_res.ok,
                            "via": exec_res.via,
                            "verify": ver_res.verdict.value if ver_res else "skipped",
                        }
                    )

                if not saw_any_cmd and is_stream:
                    if turn_done:
                        break
                    aborted_reason = "empty_plan"
                    break

                if aborted_reason or completed_turn or turn_done:
                    break
        finally:
            self.driver.release_all()

        saved_routine: Optional[str] = None
        if not aborted_reason and recorder is not None and self.routine_manager is not None and CONFIG.get("routines_enabled", True):
            built = recorder.build()
            if built is not None and self.routine_manager.save(built):
                saved_routine = built.name

        ok_final = (not aborted_reason) and (any(r.exec_ok for r in records) or bool(summary))
        if not summary:
            summary = f"Stopped ({aborted_reason})" if aborted_reason else f"Completed {len(records)} desktop action(s)."
        return LoopResult(
            ok=ok_final,
            summary=summary,
            steps_run=len(records),
            aborted_reason=aborted_reason,
            records=records,
            routine_saved=saved_routine,
        )
