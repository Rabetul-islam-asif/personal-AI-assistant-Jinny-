"""Anthropic Messages API adapter (`anthropic:<model>`) with images, tools, and SSE streaming."""

from __future__ import annotations

import os
from typing import Any, Dict, Iterator, List, Optional, Sequence

from jini.providers._http import iter_sse_json, post_json
from jini.providers.base import (
    ChatMessage,
    ImageFrame,
    ProviderError,
    ProviderReply,
    StreamTiming,
    ToolCall,
    ToolSpec,
)

API_VERSION = "2023-06-01"


def _build_payload(
    model: str,
    messages: List[ChatMessage],
    *,
    images: Sequence[ImageFrame],
    tools: Sequence[ToolSpec],
    temperature: float,
    max_tokens: int,
    stream: bool,
) -> Dict[str, Any]:
    system_parts = [m.content for m in messages if m.role == "system" and m.content]
    convo: List[Dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "tool":
            convo.append(
                {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": m.tool_call_id or "call_0", "content": m.content}],
                }
            )
        else:
            convo.append({"role": "assistant" if m.role == "model" else m.role, "content": [{"type": "text", "text": m.content}]})
    if images:
        if not convo or convo[-1]["role"] != "user":
            convo.append({"role": "user", "content": []})
        img_blocks = [
            {"type": "image", "source": {"type": "base64", "media_type": f.mime, "data": f.b64()}} for f in images
        ]
        convo[-1]["content"] = img_blocks + convo[-1]["content"]
    payload: Dict[str, Any] = {
        "model": model,
        "messages": convo,
        "max_tokens": int(max_tokens),
        "temperature": max(0.0, min(1.0, float(temperature))),
        "stream": bool(stream),
    }
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    if tools:
        payload["tools"] = [
            {"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools
        ]
    return payload


class AnthropicProvider:
    vendor = "anthropic"
    supports_images = True
    supports_tools = True

    def __init__(
        self,
        model: str = "claude-sonnet-4-20250514",
        *,
        api_key: Optional[str] = None,
        base_url: str = "https://api.anthropic.com/v1",
    ) -> None:
        self.model = model
        self.name = f"anthropic:{model}"
        self._api_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        self.timing = StreamTiming()

    def _headers(self) -> Dict[str, str]:
        if not self._api_key:
            raise ProviderError("No Anthropic API key configured (ANTHROPIC_API_KEY)")
        return {
            "x-api-key": self._api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }

    def generate(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.5,
        max_tokens: int = 1024,
    ) -> ProviderReply:
        self.timing = StreamTiming()
        data = post_json(
            f"{self.base_url}/messages",
            headers=self._headers(),
            payload=_build_payload(
                self.model, messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=False
            ),
            base_url=self.base_url,
            timing=self.timing,
        )
        texts: List[str] = []
        calls: List[ToolCall] = []
        for blk in data.get("content") or []:
            btype = blk.get("type")
            if btype == "text" and blk.get("text"):
                texts.append(str(blk["text"]))
            elif btype == "tool_use":
                calls.append(
                    ToolCall(
                        id=str(blk.get("id") or f"call_{len(calls)}"),
                        name=str(blk.get("name") or ""),
                        arguments=blk.get("input") if isinstance(blk.get("input"), dict) else {},
                    )
                )
        usage = data.get("usage") or {}
        self.timing.mark_done()
        return ProviderReply(
            text="".join(texts).strip(),
            tool_calls=calls,
            model=str(data.get("model") or self.model),
            provider="anthropic",
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            stop_reason=str(data.get("stop_reason") or ""),
        )

    def stream(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.5,
        max_tokens: int = 1024,
    ) -> Iterator[str]:
        self.timing = StreamTiming()
        for ev in iter_sse_json(
            f"{self.base_url}/messages",
            headers=self._headers(),
            payload=_build_payload(
                self.model, messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=True
            ),
            base_url=self.base_url,
            timing=self.timing,
        ):
            kind = ev.get("type")
            if kind == "content_block_delta":
                delta = ev.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    self.timing.mark_token()
                    yield str(delta["text"])
            elif kind == "error":
                raise ProviderError(f"Anthropic error: {(ev.get('error') or {}).get('message', 'unknown')}")
            elif kind == "message_stop":
                self.timing.mark_done()
                return


def create(model: str, *, api_key: Optional[str] = None, base_url: str = "https://api.anthropic.com/v1") -> AnthropicProvider:
    return AnthropicProvider(model or "claude-sonnet-4-20250514", api_key=api_key, base_url=base_url)
