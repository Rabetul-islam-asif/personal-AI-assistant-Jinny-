"""OpenAI Responses API adapter (`openai:<model>`) with images, tool calling, and SSE streaming."""

from __future__ import annotations

import json
import os
from dataclasses import asdict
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


def _build_input(messages: List[ChatMessage], images: Sequence[ImageFrame]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            items.append({"type": "function_call_output", "call_id": m.tool_call_id or "call_0", "output": m.content})
        else:
            items.append({"role": m.role, "content": m.content})
    if images:
        if not items or items[-1].get("role") != "user":
            items.append({"role": "user", "content": ""})
        txt = items[-1]["content"]
        parts: List[Dict[str, Any]] = [{"type": "input_text", "text": str(txt)}] if txt else []
        for f in images:
            parts.append({"type": "input_image", "image_url": f.data_url()})
        items[-1]["content"] = parts
    return items


class OpenAIResponsesProvider:
    vendor = "openai"
    supports_images = True
    supports_tools = True

    def __init__(
        self,
        model: str = "gpt-4.1-mini",
        *,
        api_key: Optional[str] = None,
        base_url: str = "https://api.openai.com/v1",
    ) -> None:
        self.model = model
        self.name = f"openai:{model}"
        self._api_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        self.timing = StreamTiming()

    def _headers(self) -> Dict[str, str]:
        if not self._api_key:
            raise ProviderError("No OpenAI API key configured (OPENAI_API_KEY)")
        return {"authorization": f"Bearer {self._api_key}", "content-type": "application/json"}

    def _payload(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame],
        tools: Sequence[ToolSpec],
        temperature: float,
        max_tokens: int,
        stream: bool,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "model": self.model,
            "input": _build_input(messages, images),
            "temperature": max(0.0, min(2.0, float(temperature))),
            "max_output_tokens": int(max_tokens),
            "stream": bool(stream),
            "store": False,
        }
        if tools:
            body["tools"] = [{"type": "function", **asdict(t)} for t in tools]
        return body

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
            f"{self.base_url}/responses",
            headers=self._headers(),
            payload=self._payload(
                messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=False
            ),
            base_url=self.base_url,
            timing=self.timing,
        )
        texts: List[str] = []
        calls: List[ToolCall] = []
        for out in data.get("output") or []:
            otype = out.get("type")
            if otype == "message":
                for c in out.get("content") or []:
                    if c.get("type") in ("output_text", "text") and c.get("text"):
                        texts.append(str(c["text"]))
            elif otype == "function_call":
                raw_args = out.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except ValueError:
                    args = {}
                calls.append(
                    ToolCall(
                        id=str(out.get("call_id") or out.get("id") or f"call_{len(calls)}"),
                        name=str(out.get("name") or ""),
                        arguments=args if isinstance(args, dict) else {},
                    )
                )
        usage = data.get("usage") or {}
        self.timing.mark_done()
        return ProviderReply(
            text="".join(texts).strip() or str(data.get("output_text") or "").strip(),
            tool_calls=calls,
            model=str(data.get("model") or self.model),
            provider="openai",
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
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
            f"{self.base_url}/responses",
            headers=self._headers(),
            payload=self._payload(
                messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=True
            ),
            base_url=self.base_url,
            timing=self.timing,
        ):
            kind = ev.get("type")
            if kind == "response.output_text.delta" and ev.get("delta"):
                self.timing.mark_token()
                yield str(ev["delta"])
            elif kind == "response.completed":
                usage = (ev.get("response") or {}).get("usage") or {}
                self.timing.input_tokens = int(usage.get("input_tokens") or 0)
                self.timing.output_tokens = int(usage.get("output_tokens") or 0)
                self.timing.mark_done()
                return
            elif kind in ("error", "response.failed", "response.incomplete"):
                err = ev.get("error") or {}
                raise ProviderError(f"OpenAI Responses error ({kind}): {err}")


def create(model: str, *, api_key: Optional[str] = None, base_url: str = "https://api.openai.com/v1") -> OpenAIResponsesProvider:
    return OpenAIResponsesProvider(model or "gpt-4.1-mini", api_key=api_key, base_url=base_url)
