"""Unified desktop action grammar, validation, and focus/keyboard predicates."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any, Dict, Tuple

POINTER_VERBS = frozenset({"click", "double", "right_click", "move", "drag", "scroll"})
ELEMENT_VERBS = frozenset({"el_press", "el_type", "el_focus"})
KEY_VERBS = frozenset({"type", "press", "hold", "release"})
GUIDE_VERBS = frozenset({"draw", "say", "inspect"})
FLOW_VERBS = frozenset({"open_target", "wait", "done"})
ALL_VERBS = POINTER_VERBS | ELEMENT_VERBS | KEY_VERBS | GUIDE_VERBS | FLOW_VERBS
MUTATING_VERBS = POINTER_VERBS | ELEMENT_VERBS | KEY_VERBS | frozenset({"open_target"})

MODIFIER_KEYS = frozenset({"ctrl", "control", "alt", "option", "shift", "win", "super", "meta", "cmd"})
MAX_TYPE_CHARS = 2000
MAX_WAIT_MS = 30000
MAX_SCROLL_TICKS = 20


class CommandParseError(ValueError):
    """Raised when a desktop command string or dict violates the action schema."""


@dataclass(frozen=True)
class Command:
    verb: str
    args: Dict[str, Any] = field(default_factory=dict)

    @property
    def mutating(self) -> bool:
        return self.verb in MUTATING_VERBS

    def element_index(self) -> int | None:
        if "index" in self.args:
            return int(self.args["index"])
        target = self.args.get("target")
        if isinstance(target, dict) and "element" in target:
            return int(target["element"])
        return None


_TARGET_KEYS = ("element", "query", "norm", "at_pointer", "rel")
MAX_REL_OFFSET_PX = 8000


def _validate_target(target: Any) -> Dict[str, Any]:
    if not isinstance(target, dict):
        raise CommandParseError("target must be an object")
    keys = [k for k in _TARGET_KEYS if k in target]
    if len(keys) != 1:
        raise CommandParseError("target must contain exactly one of: element, query, norm, at_pointer, rel")
    kind = keys[0]
    if kind == "element":
        idx = target["element"]
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 1:
            raise CommandParseError("target.element must be a positive integer")
        return {"element": idx}
    if kind == "query":
        q = str(target["query"]).strip()
        if not q or len(q) > 200:
            raise CommandParseError("target.query must be 1..200 chars")
        return {"query": q}
    if kind == "at_pointer":
        if target["at_pointer"] is not True:
            raise CommandParseError("target.at_pointer must be true")
        return {"at_pointer": True}
    if kind == "rel":
        pt = target["rel"]
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise CommandParseError("target.rel must be [dx, dy]")
        dx, dy = pt
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (dx, dy)):
            raise CommandParseError("target.rel offsets must be numeric")
        idx, idy = int(round(float(dx))), int(round(float(dy)))
        if abs(idx) > MAX_REL_OFFSET_PX or abs(idy) > MAX_REL_OFFSET_PX:
            raise CommandParseError(f"target.rel offsets must lie within [-{MAX_REL_OFFSET_PX}, {MAX_REL_OFFSET_PX}]")
        return {"rel": (idx, idy)}
    pt = target["norm"]
    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
        raise CommandParseError("target.norm must be [x, y]")
    x, y = pt
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (x, y)):
        raise CommandParseError("target.norm coordinates must be numeric")
    fx, fy = float(x), float(y)
    if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        raise CommandParseError("target.norm coordinates must lie within [0.0, 1.0]")
    return {"norm": (fx, fy)}


def _parse_str_target(token: str) -> Dict[str, Any]:
    t = token.strip()
    if t.lower() in ("@pointer", "pointer", "here"):
        return {"at_pointer": True}
    if re.fullmatch(r"#\d+", t):
        return _validate_target({"element": int(t[1:])})
    if t.startswith("@"):
        return _validate_target({"query": t[1:].strip().strip("\"'")})
    raise CommandParseError(f"Unsupported string target: {token!r}")


def parse_command(raw: Command | Dict[str, Any] | str) -> Command:
    """Parse a dict or single-line command into a validated Command."""
    if isinstance(raw, Command):
        return raw
    if isinstance(raw, dict):
        verb = str(raw.get("verb", "")).strip().lower()
        args = dict(raw.get("args") or {})
        if not verb:
            raise CommandParseError("Command missing 'verb'")
        return _validate_command(verb, args)
    if not isinstance(raw, str):
        raise CommandParseError(f"Unsupported command type: {type(raw).__name__}")

    line = raw.strip()
    if not line or "\n" in line or "\r" in line:
        raise CommandParseError("Line command must be a non-empty single line")
    try:
        tokens = shlex.split(line)
    except ValueError as exc:
        raise CommandParseError(f"Malformed command line: {exc}") from exc
    if not tokens:
        raise CommandParseError("Empty command line")

    verb = tokens[0].lower()
    rest = tokens[1:]

    if verb in ("click", "double", "right_click", "move"):
        if not rest:
            if verb == "move":
                raise CommandParseError("move requires target")
            target = {"at_pointer": True}
            extra = []
        elif rest[0].lower() == "rel" and len(rest) >= 3:
            try:
                target = _validate_target({"rel": (float(rest[1]), float(rest[2]))})
            except ValueError as exc:
                raise CommandParseError(f"{verb} rel requires numeric offsets") from exc
            extra = rest[3:]
        elif len(rest) >= 2 and all(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", tok) for tok in rest[:2]):
            target = _validate_target({"norm": (float(rest[0]), float(rest[1]))})
            extra = rest[2:]
        elif verb == "click" and all(
            tok.lower() in ("left", "right", "middle") or re.fullmatch(r"x\d+", tok.lower())
            for tok in rest
        ):
            target = {"at_pointer": True}
            extra = rest
        else:
            target = _parse_str_target(rest[0])
            extra = rest[1:]
        args: Dict[str, Any] = {"target": target}
        if verb == "click":
            args["button"] = "left"
            args["count"] = 1
            for tok in extra:
                tl = tok.lower()
                if tl in ("left", "right", "middle"):
                    args["button"] = tl
                elif re.fullmatch(r"x\d+", tl):
                    args["count"] = max(1, min(5, int(tl[1:])))
        elif verb == "double":
            args["button"] = "left"
            args["count"] = 2
        elif verb == "right_click":
            args["button"] = "right"
            args["count"] = 1
        return _validate_command(verb, args)

    if verb == "drag":
        clean_rest = [tok for tok in rest if tok.lower() != "to"]
        num_re = r"[+-]?\d+(?:\.\d+)?"
        if len(clean_rest) == 4 and all(re.fullmatch(num_re, tok) for tok in clean_rest):
            return _validate_command(
                "drag",
                {
                    "from_target": _validate_target({"norm": (float(clean_rest[0]), float(clean_rest[1]))}),
                    "to_target": _validate_target({"norm": (float(clean_rest[2]), float(clean_rest[3]))}),
                },
            )
        if len(clean_rest) == 2:
            return _validate_command(
                "drag",
                {"from_target": _parse_str_target(clean_rest[0]), "to_target": _parse_str_target(clean_rest[1])},
            )
        raise CommandParseError("drag requires 4 normalized coordinates or 2 target tokens")

    if verb == "scroll":
        if len(rest) < 2:
            raise CommandParseError("scroll requires target and delta")
        target = _parse_str_target(rest[0])
        if len(rest) == 2:
            dy = int(rest[1])
            dx = 0
        else:
            dx = int(rest[1])
            dy = int(rest[2])
        return _validate_command("scroll", {"target": target, "dx": dx, "dy": dy})

    if verb == "type":
        if len(rest) != 1:
            raise CommandParseError("type requires one text argument")
        return _validate_command("type", {"text": rest[0]})

    if verb == "press":
        if len(rest) != 1:
            raise CommandParseError("press requires key or chord (e.g. ctrl+l)")
        keys = [k.strip().lower() for k in rest[0].split("+") if k.strip()]
        return _validate_command("press", {"keys": keys})

    if verb in ("el_press", "el_focus"):
        if len(rest) != 1 or not re.fullmatch(r"#?\d+", rest[0]):
            raise CommandParseError(f"{verb} requires #N")
        return _validate_command(verb, {"index": int(rest[0].lstrip("#"))})

    if verb == "el_type":
        if len(rest) != 2 or not re.fullmatch(r"#?\d+", rest[0]):
            raise CommandParseError("el_type requires #N and text")
        return _validate_command("el_type", {"index": int(rest[0].lstrip("#")), "text": rest[1]})

    if verb == "wait":
        if len(rest) != 1:
            raise CommandParseError("wait requires milliseconds")
        return _validate_command("wait", {"ms": int(rest[0])})

    if verb == "open":
        if len(rest) != 1:
            raise CommandParseError("open requires target string")
        return _validate_command("open_target", {"target": rest[0]})

    if verb in ("say", "done"):
        if len(rest) != 1:
            raise CommandParseError(f"{verb} requires a message string")
        key = "summary" if verb == "done" else "text"
        return _validate_command(verb, {key: rest[0]})

    raise CommandParseError(f"Unsupported command verb: {verb!r}")


def _validate_command(verb: str, args: Dict[str, Any]) -> Command:
    if verb == "open":
        verb = "open_target"
    if verb not in ALL_VERBS:
        raise CommandParseError(f"Unknown verb: {verb!r}")

    clean = dict(args)
    if verb in POINTER_VERBS:
        for opt_key, max_val in (("ease_ms", 1000), ("hover_settle_ms", 100)):
            if opt_key in clean and clean[opt_key] is not None:
                val = clean[opt_key]
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    raise CommandParseError(f"{opt_key} must be numeric")
                clean[opt_key] = max(0, min(max_val, int(round(float(val)))))
    if verb in ("click", "double", "right_click", "move"):
        clean["target"] = _validate_target(clean.get("target"))
        if verb == "click":
            btn = str(clean.get("button", "left")).lower()
            if btn not in ("left", "right", "middle"):
                raise CommandParseError(f"Invalid mouse button: {btn!r}")
            cnt = int(clean.get("count", 1))
            if cnt < 1 or cnt > 5:
                raise CommandParseError("click count must be 1..5")
            clean["button"] = btn
            clean["count"] = cnt
    elif verb == "drag":
        clean["from_target"] = _validate_target(clean.get("from_target"))
        clean["to_target"] = _validate_target(clean.get("to_target"))
    elif verb == "scroll":
        clean["target"] = _validate_target(clean.get("target"))
        dy = max(-MAX_SCROLL_TICKS, min(MAX_SCROLL_TICKS, int(clean.get("dy", 0))))
        dx = max(-MAX_SCROLL_TICKS, min(MAX_SCROLL_TICKS, int(clean.get("dx", 0))))
        clean["dx"] = dx
        clean["dy"] = dy
    elif verb == "type":
        text = clean.get("text")
        if not isinstance(text, str) or not text:
            raise CommandParseError("type text must be a non-empty string")
        if len(text) > MAX_TYPE_CHARS:
            raise CommandParseError(f"type text exceeds {MAX_TYPE_CHARS} chars")
        clean["text"] = text
    elif verb == "press":
        keys = clean.get("keys")
        if not isinstance(keys, (list, tuple)) or not keys or any(not str(k).strip() for k in keys):
            raise CommandParseError("press requires non-empty keys list")
        clean["keys"] = [str(k).strip().lower() for k in keys]
    elif verb in ("hold", "release"):
        key = str(clean.get("key", "")).strip().lower()
        if not key:
            raise CommandParseError(f"{verb} requires a key or 'mouse' or 'all'")
        clean["key"] = key
    elif verb in ("el_press", "el_focus"):
        idx = clean.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 1:
            raise CommandParseError(f"{verb} requires positive integer index")
        clean["index"] = idx
    elif verb == "el_type":
        idx = clean.get("index")
        text = clean.get("text")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 1:
            raise CommandParseError("el_type requires positive integer index")
        if not isinstance(text, str) or len(text) > MAX_TYPE_CHARS:
            raise CommandParseError("el_type requires valid text string")
        clean["index"] = idx
        clean["text"] = text
    elif verb == "wait":
        ms = int(clean.get("ms", 0))
        clean["ms"] = max(0, min(MAX_WAIT_MS, ms))
    elif verb == "open_target":
        tgt = str(clean.get("target", "")).strip()
        if not tgt or len(tgt) > 512:
            raise CommandParseError("open_target requires 1..512 char target")
        clean["target"] = tgt

    return Command(verb=verb, args=clean)


def moves_focus(cmd: Command) -> bool:
    """True when executing cmd may shift keyboard focus to another control/window."""
    if cmd.verb in ("el_focus", "el_type", "el_press", "click", "double", "right_click", "drag", "open_target"):
        return True
    if cmd.verb in ("hold", "release"):
        return cmd.args.get("key") not in MODIFIER_KEYS
    if cmd.verb == "press":
        return not (set(cmd.args.get("keys", [])) <= MODIFIER_KEYS)
    return False


def sends_keys(cmd: Command) -> bool:
    """True when cmd injects keyboard events into the focused target."""
    if cmd.verb in ("type", "press", "el_type", "el_press"):
        return True
    return cmd.verb == "hold" and cmd.args.get("key") not in ("mouse", "left", "right", "middle")
