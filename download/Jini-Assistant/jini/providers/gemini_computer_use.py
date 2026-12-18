"""Google Gemini Computer Use adapter (`gemini-computer-use:<model>`, 0-999 grid -> [0,1] norm)."""

from __future__ import annotations

import os
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from jini.desktop.commands import MAX_TYPE_CHARS, MAX_WAIT_MS, Command, parse_command
from jini.providers._http import post_json
from jini.providers.base import (
    ChatMessage,
    ImageFrame,
    ProviderError,
    ProviderReply,
    StreamTiming,
    ToolCall,
    ToolSpec,
)

DEFAULT_MODEL = "gemini-2.5-computer-use-preview-10-2025"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_ENVIRONMENT = "ENVIRONMENT_DESKTOP"
GRID_SIZE = 1000

_KEY_ALIASES: Dict[str, str] = {
    "control_l": "ctrl",
    "control_r": "ctrl",
    "ctrl_l": "ctrl",
    "ctrl_r": "ctrl",
    "control": "ctrl",
    "shift_l": "shift",
    "shift_r": "shift",
    "alt_l": "alt",
    "alt_r": "alt",
    "option_l": "alt",
    "option_r": "alt",
    "super_l": "win",
    "super_r": "win",
    "meta_l": "win",
    "meta_r": "win",
    "command_l": "win",
    "command_r": "win",
    "arrow_left": "left",
    "arrow_right": "right",
    "arrow_up": "up",
    "arrow_down": "down",
    "kp_enter": "enter",
    "return": "enter",
    "prior": "pageup",
    "next": "pagedown",
}


def denormalize_coord(value: int | float, size: int) -> int:
    """Map a normalized 0-999 coordinate into [0, size - 1] screenshot pixels."""
    if size <= 0:
        raise ValueError(f"size must be positive, got {size}")
    clamped = max(0.0, min(float(GRID_SIZE - 1), float(value)))
    px = int((clamped / float(GRID_SIZE)) * size)
    return max(0, min(size - 1, px))


def grid_to_norm(x: int | float, y: int | float) -> Tuple[float, float]:
    """Convert Gemini 0-999 grid coordinates cleanly into Jinni [0.0, 1.0] normalized coordinates."""
    nx = max(0.0, min(1.0, float(x) / float(GRID_SIZE - 1)))
    ny = max(0.0, min(1.0, float(y) / float(GRID_SIZE - 1)))
    return nx, ny


def normalize_gemini_key(raw: str) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    if raw == " ":
        return "space"
    tok = raw.strip().lower()
    if not tok:
        return None
    return _KEY_ALIASES.get(tok, tok)


def action_to_commands(
    name: str,
    args: Optional[Mapping[str, Any]],
    *,
    require_confirmation_blocks: bool = True,
) -> List[Command]:
    """Convert a Gemini Computer Use native action call into validated Jinni Commands."""
    action = (name or "").strip().lower()
    data: Mapping[str, Any] = args if isinstance(args, Mapping) else {}

    safety = data.get("safety_decision")
    if isinstance(safety, Mapping):
        decision = str(safety.get("decision", "")).strip().lower()
        explanation = str(safety.get("explanation") or "").strip()
        if decision == "blocked" or (decision == "require_confirmation" and require_confirmation_blocks):
            msg = f"Safety check for {action}: {explanation}" if explanation else f"Confirmation needed for {action}"
            return [parse_command({"verb": "say", "args": {"text": msg[:200]}})]

    if action in ("click", "click_at", "double_click", "right_click", "middle_click", "hover_at", "move"):
        if "x" not in data or "y" not in data:
            return [parse_command({"verb": "say", "args": {"text": f"Missing coordinates for {action}"}})]
        norm = grid_to_norm(data["x"], data["y"])
        if action in ("hover_at", "move"):
            return [parse_command({"verb": "move", "args": {"target": {"norm": norm}}})]
        if action == "double_click":
            return [parse_command({"verb": "double", "args": {"target": {"norm": norm}}})]
        if action == "right_click":
            return [parse_command({"verb": "right_click", "args": {"target": {"norm": norm}}})]
        btn = "middle" if action == "middle_click" else "left"
        return [parse_command({"verb": "click", "args": {"target": {"norm": norm}, "button": btn, "count": 1}})]

    if action == "drag_and_drop":
        sx = data.get("start_x", data.get("x"))
        sy = data.get("start_y", data.get("y"))
        ex = data.get("end_x", data.get("destination_x"))
        ey = data.get("end_y", data.get("destination_y"))
        if any(v is None for v in (sx, sy, ex, ey)):
            return [parse_command({"verb": "say", "args": {"text": "Missing coordinates for drag_and_drop"}})]
        return [
            parse_command(
                {
                    "verb": "drag",
                    "args": {"from_target": {"norm": grid_to_norm(sx, sy)}, "to_target": {"norm": grid_to_norm(ex, ey)}},
                }
            )
        ]

    if action in ("scroll", "scroll_at", "scroll_document"):
        norm = grid_to_norm(data.get("x", 500), data.get("y", 500))
        direction = str(data.get("direction", "down")).strip().lower()
        ticks = 5 if direction in ("up", "left") else -5
        dx = ticks if direction in ("left", "right") else 0
        dy = ticks if direction in ("up", "down") else 0
        return [parse_command({"verb": "scroll", "args": {"target": {"norm": norm}, "dx": dx, "dy": dy}})]

    if action in ("type", "type_text_at"):
        cmds: List[Command] = []
        if "x" in data and "y" in data:
            cmds.append(parse_command({"verb": "click", "args": {"target": {"norm": grid_to_norm(data["x"], data["y"])}}}))
        if data.get("clear_before_typing"):
            cmds.append(parse_command({"verb": "press", "args": {"keys": ["ctrl", "a"]}}))
            cmds.append(parse_command({"verb": "press", "args": {"keys": ["delete"]}}))
        text = str(data.get("text") or "")
        for idx in range(0, len(text), MAX_TYPE_CHARS):
            chunk = text[idx : idx + MAX_TYPE_CHARS]
            if chunk:
                cmds.append(parse_command({"verb": "type", "args": {"text": chunk}}))
        if data.get("press_enter"):
            cmds.append(parse_command({"verb": "press", "args": {"keys": ["enter"]}}))
        return cmds or [parse_command({"verb": "say", "args": {"text": "Empty type command"}})]

    if action == "press_key":
        k = normalize_gemini_key(str(data.get("key") or ""))
        if not k:
            return [parse_command({"verb": "say", "args": {"text": "Invalid press_key argument"}})]
        return [parse_command({"verb": "press", "args": {"keys": [k]}})]

    if action in ("hotkey", "key_combination"):
        raw = data.get("keys")
        parts = raw.split("+") if isinstance(raw, str) else list(raw or ())
        keys = [k for k in (normalize_gemini_key(str(p)) for p in parts) if k]
        if not keys:
            return [parse_command({"verb": "say", "args": {"text": "Invalid key_combination"}})]
        return [parse_command({"verb": "press", "args": {"keys": keys}})]

    if action == "navigate" and isinstance(data.get("url"), str):
        return [parse_command({"verb": "open_target", "args": {"target": data["url"].strip()}})]
    if action == "go_back":
        return [parse_command({"verb": "press", "args": {"keys": ["alt", "left"]}})]
    if action == "go_forward":
        return [parse_command({"verb": "press", "args": {"keys": ["alt", "right"]}})]
    if action == "wait_5_seconds":
        return [parse_command({"verb": "wait", "args": {"ms": min(5000, MAX_WAIT_MS)}})]

    return [parse_command({"verb": "say", "args": {"text": f"Unsupported computer-use action: {action}"}})]


class GeminiComputerUseProvider:
    vendor = "gemini-computer-use"
    supports_images = True
    supports_tools = True

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        api_key: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
        environment: str = DEFAULT_ENVIRONMENT,
    ) -> None:
        self.model = (model or DEFAULT_MODEL).strip()
        self.name = f"gemini-computer-use:{self.model}"
        self._api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        self.environment = environment
        self.timing = StreamTiming()

    def build_payload(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> Dict[str, Any]:
        sys_parts = [{"text": m.content} for m in messages if m.role == "system" and m.content]
        contents = [
            {"role": "model" if m.role in ("assistant", "model") else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role != "system"
        ]
        if images:
            if not contents or contents[-1]["role"] != "user":
                contents.append({"role": "user", "parts": []})
            contents[-1]["parts"] = [{"inlineData": {"mimeType": f.mime, "data": f.b64()}} for f in images] + contents[-1]["parts"]
        payload: Dict[str, Any] = {
            "contents": contents,
            "tools": [{"computerUse": {"environment": self.environment}}],
            "generationConfig": {"temperature": max(0.0, min(2.0, float(temperature))), "maxOutputTokens": int(max_tokens)},
        }
        if sys_parts:
            payload["systemInstruction"] = {"parts": sys_parts}
        return payload

    def generate(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> ProviderReply:
        if not self._api_key:
            raise ProviderError("No Gemini API key configured (GEMINI_API_KEY)")
        self.timing = StreamTiming()
        data = post_json(
            f"{self.base_url}/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self._api_key, "content-type": "application/json"},
            payload=self.build_payload(messages, images=images, temperature=temperature, max_tokens=max_tokens),
            base_url=self.base_url,
            timing=self.timing,
        )
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        texts: List[str] = []
        calls: List[ToolCall] = []
        for idx, p in enumerate(parts):
            if isinstance(p.get("text"), str) and not p.get("thought", False):
                texts.append(p["text"])
            fc = p.get("functionCall")
            if isinstance(fc, dict):
                calls.append(ToolCall(id=f"cua_{idx}", name=str(fc.get("name") or ""), arguments=dict(fc.get("args") or {})))
        self.timing.mark_done()
        return ProviderReply(text="".join(texts).strip(), tool_calls=calls, model=self.model, provider=self.vendor)

    def stream(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> Iterator[str]:
        rep = self.generate(messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens)
        if rep.text:
            yield rep.text


def create(model: str = DEFAULT_MODEL, *, api_key: Optional[str] = None, base_url: str = DEFAULT_BASE_URL) -> GeminiComputerUseProvider:
    return GeminiComputerUseProvider(model or DEFAULT_MODEL, api_key=api_key, base_url=base_url)
