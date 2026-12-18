"""Deterministic offline FakeProvider for BYOM, streaming, and tool-calling tests."""

from __future__ import annotations

from typing import Iterator, List, Optional, Sequence

from jini.providers.base import (
    ChatMessage,
    ImageFrame,
    ProviderReply,
    StreamTiming,
    ToolCall,
    ToolSpec,
)


class FakeProvider:
    vendor = "fake"
    supports_images = True
    supports_tools = True

    def __init__(
        self,
        model: str = "fake-v1",
        *,
        reply_text: str = "হুকুম করো আকা, কাজ শেষ করেছি!",
        tool_calls: Optional[List[ToolCall]] = None,
    ) -> None:
        self.model = model
        self.name = f"fake:{model}"
        self.reply_text = reply_text
        self.scripted_calls = list(tool_calls or ())
        self.calls: List[dict] = []
        self.timing = StreamTiming()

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
        self.timing.mark_headers()
        self.calls.append({"messages": list(messages), "images": len(images), "tools": [t.name for t in tools]})
        # Return scripted tool calls on first turn only unless caller has tools absent
        has_tool_result = any(m.role == "tool" for m in messages)
        out_calls = [] if has_tool_result else list(self.scripted_calls)
        text = "" if out_calls else self.reply_text
        self.timing.mark_token()
        self.timing.mark_done()
        return ProviderReply(text=text, tool_calls=out_calls, model=self.model, provider="fake")

    def stream(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.5,
        max_tokens: int = 1024,
    ) -> Iterator[str]:
        rep = self.generate(messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens)
        if rep.text:
            midpoint = max(1, len(rep.text) // 2)
            yield rep.text[:midpoint]
            if midpoint < len(rep.text):
                yield rep.text[midpoint:]


def create(model: str = "fake-v1") -> FakeProvider:
    return FakeProvider(model=model or "fake-v1")
