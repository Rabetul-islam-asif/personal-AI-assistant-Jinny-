"""Safe learned UI routines recorded by (action, role, label) and replayed in 0 LLM tokens."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from jini.desktop.commands import Command, parse_command
from jini.desktop.driver_base import CommandResult, DesktopDriver
from jini.desktop.elements import INTERACTIVE_ROLES, AxElement, AxElementTable
from jini.safety.gate import GateVerdict, SafetyGate, fast_name_ok
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode
from jini.safety.repeat_guard import RepeatGuard
from tools.memory_store import MemoryStore, get_memory_store
from tools.sanitizers import is_dangerous_shell_text

MAX_STEPS = 40
_VAR_PLACEHOLDER_RE = re.compile(r"^\{\{([a-z][a-z0-9_]{0,31})\}\}$", re.IGNORECASE)
_SENSITIVE_WORD_RE = re.compile(
    r"\b(password|passcode|pin|otp|cvv|cvc|secret|token|api[\s_-]*key|credit\s*card)\b",
    re.I,
)


class RoutineError(ValueError):
    """Raised when a recorded/loaded UI routine violates safety or structural rules."""


def _is_search_field_el(el: AxElement) -> bool:
    if el.is_password or el.in_dialog or not el.enabled:
        return False
    if el.role == "searchfield":
        return True
    return el.role in ("field", "edit", "combobox") and "search" in el.name.lower() and fast_name_ok(el.name)


def _extract_word(request: str, word_index: Optional[int]) -> str:
    words = str(request or "").split()
    if not isinstance(word_index, int) or isinstance(word_index, bool) or not (1 <= word_index <= len(words)):
        raise RoutineError("Invalid search word index in routine")
    word = words[word_index - 1]
    if len(word) > 40 or not word.isalpha() or not fast_name_ok(word):
        raise RoutineError("Routine typed term must be a single safe alphabetic word")
    return word


def _validate_public_line(val: Any, max_len: int, field_name: str) -> str:
    if not isinstance(val, str):
        raise RoutineError(f"{field_name} must be a string")
    clean = val.strip()
    if not clean or len(clean) > max_len or not clean.isprintable():
        raise RoutineError(f"{field_name} must be 1..{max_len} printable chars")
    if _SENSITIVE_WORD_RE.search(clean):
        raise RoutineError(f"{field_name} contains sensitive keywords and cannot be saved")
    dangerous, _ = is_dangerous_shell_text(clean)
    if dangerous:
        raise RoutineError(f"{field_name} rejected by sanitizer")
    return clean


def _parse_var_name(val: Any) -> Optional[str]:
    if not isinstance(val, str):
        return None
    m = _VAR_PLACEHOLDER_RE.fullmatch(val.strip())
    return m.group(1).lower() if m else None


def _validate_var_identifier(name: Any) -> str:
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name.strip(), re.IGNORECASE):
        raise RoutineError("Workflow variable names must match [a-z][a-z0-9_]{0,31}")
    clean = name.strip().lower()
    if _SENSITIVE_WORD_RE.search(clean):
        raise RoutineError("Workflow variable name contains sensitive keywords")
    return clean


@dataclass(frozen=True)
class RoutineStep:
    action: str  # "press" | "focus" | "type" | "plan" | "wait" | "wait_for" | "expect"
    role: str = ""
    label: str = ""
    word: Optional[int] = None
    var: Optional[str] = None
    ms: Optional[int] = None
    timeout_s: Optional[float] = None
    text: Optional[str] = None  # runtime-only bound value for {{var}} `type` steps (never persisted)

    def to_dict(self) -> Dict[str, Any]:
        if self.action == "plan" and not self.role:
            return {"action": "plan"}
        if self.action == "wait":
            return {"action": "wait", "ms": int(self.ms if self.ms is not None else 400)}
        if self.action in ("wait_for", "expect"):
            out: Dict[str, Any] = {"action": self.action}
            if self.role:
                out["role"] = self.role
            if self.label:
                out["label"] = self.label
            if self.var:
                out["var"] = self.var
            if self.action == "wait_for" and self.timeout_s is not None:
                out["timeout_s"] = float(self.timeout_s)
            return out
        out = {"action": self.action, "role": self.role, "label": self.label}
        if self.word is not None:
            out["word"] = self.word
        if self.var is not None:
            out["var"] = self.var
        return out

    @classmethod
    def from_dict(cls, raw: Dict[str, Any], request: str) -> "RoutineStep":
        if raw == {"action": "plan"}:
            return cls(action="plan")
        if not isinstance(raw, dict):
            raise RoutineError("Routine step must be an object")
        action = str(raw.get("action") or "").strip().lower()
        if action == "wait for":
            action = "wait_for"
        if action not in ("press", "focus", "type", "plan", "wait", "wait_for", "expect"):
            raise RoutineError(f"Unsupported routine action: {action!r}")

        if action == "wait":
            ms_val = raw.get("ms", 400)
            if isinstance(ms_val, bool) or not isinstance(ms_val, (int, float)):
                raise RoutineError("wait.ms must be numeric")
            ms_int = max(50, min(5000, int(round(float(ms_val)))))
            return cls(action="wait", ms=ms_int)

        if action in ("wait_for", "expect"):
            role = str(raw.get("role") or "").strip().lower()
            if role and role not in INTERACTIVE_ROLES:
                raise RoutineError(f"Routine role {role!r} is not replayable")
            raw_var = raw.get("var")
            raw_label = raw.get("label", raw.get("text", ""))
            var_name: Optional[str] = None
            clean_label = ""
            if raw_var is not None:
                var_name = _validate_var_identifier(raw_var)
            else:
                parsed_v = _parse_var_name(raw_label)
                if parsed_v is not None:
                    var_name = _validate_var_identifier(parsed_v)
                else:
                    if isinstance(raw_label, str) and ("{" in raw_label or "}" in raw_label):
                        raise RoutineError("Use a standalone placeholder like {{target}}")
                    clean_label = _validate_public_line(raw_label, 96, "step.label")
            timeout_val: Optional[float] = None
            if action == "wait_for" and raw.get("timeout_s") is not None:
                tv = raw["timeout_s"]
                if isinstance(tv, bool) or not isinstance(tv, (int, float)):
                    raise RoutineError("wait_for.timeout_s must be numeric")
                timeout_val = max(0.1, min(15.0, float(tv)))
            return cls(action=action, role=role, label=clean_label, var=var_name, timeout_s=timeout_val)

        role = raw.get("role", "")
        label = raw.get("label", "")
        word = raw.get("word")
        raw_var = raw.get("var")
        raw_text = raw.get("text")
        if role not in INTERACTIVE_ROLES:
            raise RoutineError(f"Routine role {role!r} is not replayable")
        if isinstance(label, str) and ("{" in label or "}" in label):
            raise RoutineError("Control labels cannot contain template braces")
        clean_label = _validate_public_line(label, 200, "step.label")
        var_name = None
        if action == "type":
            if "search" not in clean_label.lower() and role != "searchfield":
                raise RoutineError("Routine `type` steps are allowed only in search fields")
            if raw_var is not None:
                var_name = _validate_var_identifier(raw_var)
                word = None
            elif raw_text is not None:
                parsed_v = _parse_var_name(raw_text)
                if parsed_v is None:
                    raise RoutineError("Use a standalone input such as {{query}} for parameterized type steps")
                var_name = _validate_var_identifier(parsed_v)
                word = None
            else:
                _extract_word(request, word)
        elif word is not None or raw_var is not None:
            raise RoutineError("Only `type`, `wait_for`, or `expect` steps may reference a word or variable")
        return cls(action=action, role=role, label=clean_label, word=word, var=var_name)

    def match_element(self, ax_table: AxElementTable) -> Optional[AxElement]:
        """Return strictly 1 live enabled non-password non-dialog element matching (role?, label)."""
        if ax_table.truncated or not self.label:
            return None
        matches = [
            el
            for el in ax_table
            if (not self.role or el.role == self.role)
            and el.name.strip() == self.label
            and not el.is_password
        ]
        if len(matches) != 1:
            return None
        el = matches[0]
        if not el.enabled or el.in_dialog:
            return None
        return el

    def resolve(self, ax_table: AxElementTable, request: str) -> Optional[Tuple[Command, AxElement]]:
        """Match strictly 1 live non-password enabled element matching (role, label)."""
        if self.action in ("plan", "wait", "wait_for", "expect") or ax_table.truncated:
            return None
        el = self.match_element(ax_table)
        if el is None:
            return None
        if self.action == "type":
            if not _is_search_field_el(el):
                return None
            typed = self.text if self.text is not None else _extract_word(request, self.word)
            cmd = parse_command({"verb": "el_type", "args": {"index": el.index, "text": typed}})
            return cmd, el
        verb = "el_focus" if self.action == "focus" else "el_press"
        return parse_command({"verb": verb, "args": {"index": el.index}}), el


@dataclass(frozen=True)
class Routine:
    name: str
    request: str
    target_app: str
    steps: Tuple[RoutineStep, ...]

    @property
    def fields(self) -> Tuple[str, ...]:
        seen: List[str] = []
        for st in self.steps:
            if st.var and st.var not in seen:
                seen.append(st.var)
        return tuple(seen)

    def to_payload(self) -> List[Dict[str, Any]]:
        return [s.to_dict() for s in self.steps]

    @classmethod
    def validate(cls, name: str, request: str, target_app: str, raw_steps: List[Dict[str, Any]]) -> "Routine":
        clean_name = _validate_public_line(name, 128, "routine.name").lower()
        clean_req = _validate_public_line(request, 512, "routine.request")
        clean_tgt = _validate_public_line(target_app, 256, "routine.target_app")
        if not isinstance(raw_steps, list) or not (1 <= len(raw_steps) <= MAX_STEPS):
            raise RoutineError(f"Routine requires 1..{MAX_STEPS} steps")
        steps = tuple(RoutineStep.from_dict(st, clean_req) for st in raw_steps)
        return cls(name=clean_name, request=clean_req, target_app=clean_tgt, steps=steps)


def bind_routine_steps(routine: Routine, inputs: Optional[Dict[str, Any]] = None) -> List[RoutineStep]:
    """Bind exact required `{{var}}` inputs into concrete steps without mutating the stored Routine."""
    req_fields = list(routine.fields)
    provided = inputs if isinstance(inputs, dict) else ({} if inputs is None else None)
    if provided is None:
        raise RoutineError("Routine inputs must be a dict")
    norm_inputs = {str(k).strip().lower(): v for k, v in provided.items()}
    if set(norm_inputs.keys()) != set(req_fields):
        if req_fields:
            raise RoutineError(f"Expected inputs: {', '.join(req_fields)}")
        raise RoutineError("This routine takes no inputs")

    clean_vals: Dict[str, str] = {}
    for key in req_fields:
        val = norm_inputs[key]
        if not isinstance(val, str):
            raise RoutineError(f"Input {key!r} must be a non-empty string")
        cleaned = _validate_public_line(val, 200, f"inputs.{key}")
        clean_vals[key] = cleaned

    bound: List[RoutineStep] = []
    for st in routine.steps:
        if not st.var:
            bound.append(st)
            continue
        val = clean_vals[st.var]
        if st.action in ("wait_for", "expect"):
            if len(val) > 96:
                raise RoutineError(f"Control name for {st.var!r} must be <= 96 characters")
            bound.append(
                RoutineStep(
                    action=st.action,
                    role=st.role,
                    label=val,
                    timeout_s=st.timeout_s,
                )
            )
        elif st.action == "type":
            bound.append(
                RoutineStep(
                    action="type",
                    role=st.role,
                    label=st.label,
                    text=val,
                )
            )
        else:
            bound.append(st)
    return bound


@dataclass
class RoutineRecorder:
    """Builds a safe Routine from live interactive element actions."""

    name: str
    request: str
    target_app: str
    steps: List[RoutineStep] = field(default_factory=list)
    eligible: bool = True

    def acknowledge(self, cmd: Command, target_el: Optional[AxElement] = None) -> None:
        if not self.eligible or not cmd.mutating:
            return
        if len(self.steps) >= MAX_STEPS or cmd.verb == "type":
            self.eligible = False
            return
        if target_el is None:
            self.steps.append(RoutineStep(action="plan"))
            return
        if target_el.is_password or target_el.in_dialog or not fast_name_ok(target_el.name):
            self.eligible = False
            return
        if cmd.verb == "el_type":
            if not _is_search_field_el(target_el):
                self.eligible = False
                return
            txt = str(cmd.args.get("text", "")).strip()
            words = self.request.split()
            try:
                w_idx = words.index(txt) + 1
                _extract_word(self.request, w_idx)
            except ValueError:
                self.eligible = False
                return
            self.steps.append(
                RoutineStep(action="type", role=target_el.role, label=target_el.name.strip(), word=w_idx)
            )
            return
        if cmd.verb in ("el_press", "el_focus"):
            act = "focus" if cmd.verb == "el_focus" else "press"
            self.steps.append(RoutineStep(action=act, role=target_el.role, label=target_el.name.strip()))
            return
        self.eligible = False

    def build(self) -> Optional[Routine]:
        if not self.eligible or not self.steps:
            return None
        try:
            return Routine.validate(
                self.name,
                self.request,
                self.target_app,
                [s.to_dict() for s in self.steps],
            )
        except RoutineError:
            return None


class RoutineManager:
    """SQLite-backed CRUD + 0-token gated replay for learned UI routines."""

    def __init__(self, store: Optional[MemoryStore] = None) -> None:
        self._store = store or get_memory_store()

    def save(self, routine: Routine) -> bool:
        validated = Routine.validate(routine.name, routine.request, routine.target_app, routine.to_payload())
        return self._store.upsert_ui_routine(
            validated.name,
            validated.request,
            validated.target_app,
            json.dumps(validated.to_payload(), ensure_ascii=False),
        )

    def get(self, name: str) -> Optional[Routine]:
        row = self._store.get_ui_routine(name)
        if row is None:
            return None
        raw_steps = json.loads(row["steps_json"])
        return Routine.validate(row["name"], row["request"], row["target_app"], raw_steps)

    def list_routines(self) -> List[Dict[str, Any]]:
        return self._store.list_ui_routines()

    def delete(self, name: str) -> bool:
        return self._store.delete_ui_routine(name)

    def replay(
        self,
        name: str,
        *,
        driver: DesktopDriver,
        safety_gate: Optional[SafetyGate] = None,
        repeat_guard: Optional[RepeatGuard] = None,
        kill_switch: Optional[KillSwitch] = None,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        inputs: Optional[Dict[str, Any]] = None,
        poll_interval_s: float = 0.15,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> Dict[str, Any]:
        routine = self.get(name)
        if routine is None:
            return {"ok": False, "error": f"Routine {name!r} not found", "steps_executed": 0}
        try:
            steps = bind_routine_steps(routine, inputs) if (routine.fields or inputs) else list(routine.steps)
        except RoutineError as exc:
            return {"ok": False, "error": str(exc), "steps_executed": 0}

        gate = safety_gate or SafetyGate()
        rg = repeat_guard or RepeatGuard()
        executed = 0
        expected_hwnd: Optional[int] = None

        def _window_changed(cur_table: AxElementTable) -> bool:
            if expected_hwnd is None:
                return False
            active = driver.active_window()
            if active is not None and active.hwnd and active.hwnd != expected_hwnd:
                return True
            if len(cur_table) > 0 and all(el.hwnd and el.hwnd != expected_hwnd for el in cur_table):
                return True
            return False

        for step in steps:
            if kill_switch is not None and kill_switch.aborted:
                driver.release_all()
                return {"ok": False, "error": kill_switch.reason or "aborted", "steps_executed": executed}
            if step.action == "plan":
                return {"ok": False, "error": "Routine contains unresolved `plan` step", "steps_executed": executed}

            if step.action == "wait":
                wait_s = max(0.05, min(5.0, float(step.ms if step.ms is not None else 400) / 1000.0))
                deadline = clock_fn() + wait_s
                while clock_fn() < deadline:
                    if kill_switch is not None and kill_switch.aborted:
                        driver.release_all()
                        return {"ok": False, "error": kill_switch.reason or "aborted", "steps_executed": executed}
                    rem = deadline - clock_fn()
                    if rem > 0:
                        sleep_fn(min(0.05, rem))
                executed += 1
                continue

            if step.action in ("wait_for", "expect"):
                timeout_s = float(step.timeout_s if step.timeout_s is not None else 4.0)
                deadline = clock_fn() + timeout_s
                found_el: Optional[AxElement] = None
                while True:
                    if kill_switch is not None and kill_switch.aborted:
                        driver.release_all()
                        return {"ok": False, "error": kill_switch.reason or "aborted", "steps_executed": executed}
                    ax_table = driver.read_ax_tree(target_app=routine.target_app)
                    if _window_changed(ax_table):
                        return {"ok": False, "error": "Active window changed during routine", "steps_executed": executed}
                    found_el = step.match_element(ax_table)
                    if found_el is not None:
                        if expected_hwnd is None and found_el.hwnd:
                            expected_hwnd = found_el.hwnd
                        break
                    if step.action == "expect" or clock_fn() >= deadline:
                        return {
                            "ok": False,
                            "error": f"Expected control {step.label!r} not found or ambiguous",
                            "steps_executed": executed,
                        }
                    sleep_fn(max(0.01, min(poll_interval_s, max(0.01, deadline - clock_fn()))))
                executed += 1
                continue

            ax_table = driver.read_ax_tree(target_app=routine.target_app)
            if _window_changed(ax_table):
                return {"ok": False, "error": "Active window changed during routine", "steps_executed": executed}
            resolved = step.resolve(ax_table, routine.request)
            if resolved is None:
                return {"ok": False, "error": f"Target {step.label!r} missing or ambiguous", "steps_executed": executed}
            cmd, el = resolved
            if expected_hwnd is not None and el.hwnd and el.hwnd != expected_hwnd:
                return {"ok": False, "error": "Active window changed during routine", "steps_executed": executed}
            if rg.blocks(cmd):
                return {"ok": False, "error": "RepeatGuard blocked loop", "steps_executed": executed}
            dec = gate.evaluate(cmd, mode=mode, target_el=el)
            if dec.verdict != GateVerdict.ALLOW:
                return {"ok": False, "error": f"SafetyGate {dec.verdict.value}: {dec.reason}", "steps_executed": executed}
            res: CommandResult = driver.execute(cmd, mode=mode, target_el=el, ax_table=ax_table)
            if not res.ok:
                return {"ok": False, "error": res.message or res.error_code, "steps_executed": executed}
            executed += 1
        return {"ok": True, "routine": routine.name, "steps_executed": executed}
