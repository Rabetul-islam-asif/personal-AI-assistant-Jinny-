"""Shared BYOM provider dataclasses, tool schema builders, and redacted error types."""

from __future__ import annotations

import base64
import inspect
import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Protocol, Sequence, Tuple, runtime_checkable

from jini.core.redact import redact


@dataclass(frozen=True)
class ImageFrame:
    jpeg_bytes: bytes
    mime: str = "image/jpeg"

    def b64(self) -> str:
        return base64.b64encode(self.jpeg_bytes).decode("ascii")

    def data_url(self) -> str:
        return f"data:{self.mime};base64,{self.b64()}"


@dataclass(frozen=True)
class ChatMessage:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str
    name: str = ""
    tool_call_id: str = ""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderReply:
    text: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    model: str = ""
    provider: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str = ""


@dataclass
class StreamTiming:
    started_at: float = field(default_factory=time.monotonic)
    headers_at: Optional[float] = None
    first_token_at: Optional[float] = None
    done_at: Optional[float] = None
    input_tokens: int = 0
    output_tokens: int = 0
    truncated: bool = False

    def mark_headers(self) -> None:
        if self.headers_at is None:
            self.headers_at = time.monotonic()

    def mark_token(self) -> None:
        if self.first_token_at is None:
            self.first_token_at = time.monotonic()

    def mark_done(self) -> None:
        self.done_at = time.monotonic()


class ProviderError(RuntimeError):
    """HTTP or protocol error with credentials/tokens automatically redacted."""

    def __init__(self, *args: object, status: Optional[int] = None, retry_after: Optional[float] = None) -> None:
        cleaned = tuple(redact(a) if isinstance(a, str) else a for a in args)
        super().__init__(*cleaned)
        self.status = status
        self.retry_after = retry_after


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    try:
        s = float((value or "").strip())
    except ValueError:
        return None
    return s if (s >= 0.0 and math.isfinite(s)) else None


_PY_TYPE_MAP = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}


def callable_to_tool_spec(fn: Callable[..., Any]) -> ToolSpec:
    """Convert a standard Python tool function into a provider-neutral JSON Schema ToolSpec."""
    preset = getattr(fn, "_tool_spec", None)
    if isinstance(preset, ToolSpec):
        return ToolSpec(
            name=fn.__name__ or preset.name,
            description=preset.description,
            parameters=preset.parameters,
        )
    doc = inspect.getdoc(fn) or fn.__name__
    sig = inspect.signature(fn)
    props: Dict[str, Any] = {}
    required: List[str] = []
    for pname, param in sig.parameters.items():
        if pname.startswith("_"):
            continue
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        ann = param.annotation
        jtype = _PY_TYPE_MAP.get(ann, "string")
        props[pname] = {"type": jtype}
        if param.default is inspect.Parameter.empty:
            required.append(pname)
    schema: Dict[str, Any] = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    return ToolSpec(name=fn.__name__, description=doc.splitlines()[0][:240], parameters=schema)


@runtime_checkable
class Provider(Protocol):
    vendor: str
    model: str
    supports_images: bool
    supports_tools: bool
    timing: StreamTiming

    def generate(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.5,
        max_tokens: int = 1024,
    ) -> ProviderReply: ...

    def stream(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.5,
        max_tokens: int = 1024,
    ) -> Iterator[str]: ...
