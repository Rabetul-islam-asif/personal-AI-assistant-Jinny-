"""Google Gemini REST adapter (`gemini:<model>`) using pooled httpx & x-goog-api-key header."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterator, List, Optional, Sequence

from jini.core.config import _RETIRED_GEMINI_MODELS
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

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def _build_payload(
    messages: List[ChatMessage],
    *,
    images: Sequence[ImageFrame],
    tools: Sequence[ToolSpec],
    temperature: float,
    max_tokens: int,
) -> Dict[str, Any]:
    system_parts = [{"text": m.content} for m in messages if m.role == "system" and m.content]
    contents: List[Dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "tool":
            contents.append(
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": m.name or "tool", "response": {"result": m.content}}}],
                }
            )
            continue
        role = "model" if m.role in ("assistant", "model") else "user"
        contents.append({"role": role, "parts": [{"text": m.content}]})
    if images:
        if not contents or contents[-1]["role"] != "user":
            contents.append({"role": "user", "parts": []})
        img_parts = [{"inlineData": {"mimeType": f.mime, "data": f.b64()}} for f in images]
        contents[-1]["parts"] = img_parts + contents[-1]["parts"]

    payload: Dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": max(0.0, min(2.0, float(temperature))),
            "maxOutputTokens": int(max_tokens),
        },
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": system_parts}
    if tools:
        payload["tools"] = [
            {
                "functionDeclarations": [
                    {"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools
                ]
            }
        ]
    return payload


class GeminiProvider:
    vendor = "gemini"
    supports_images = True
    supports_tools = True

    def __init__(
        self,
        model: str = "gemini-3.5-flash-lite",
        *,
        api_key: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        raw_m = (model or "gemini-3.5-flash-lite").strip()
        self.model = _RETIRED_GEMINI_MODELS.get(raw_m, raw_m)
        self.name = f"gemini:{self.model}"
        self._api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        self.timing = StreamTiming()

    def _headers(self) -> Dict[str, str]:
        if not self._api_key:
            raise ProviderError("No Gemini API key configured (GEMINI_API_KEY)")
        return {"x-goog-api-key": self._api_key, "content-type": "application/json"}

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
        url = f"{self.base_url}/models/{self.model}:generateContent"
        data = post_json(
            url,
            headers=self._headers(),
            payload=_build_payload(
                messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens
            ),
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
                args = fc.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                calls.append(
                    ToolCall(
                        id=f"gem_call_{idx}",
                        name=str(fc.get("name") or ""),
                        arguments=args if isinstance(args, dict) else {},
                    )
                )
        usage = data.get("usageMetadata") or {}
        self.timing.mark_done()
        return ProviderReply(
            text="".join(texts).strip(),
            tool_calls=calls,
            model=self.model,
            provider="gemini",
            input_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0),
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
        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse"
        for ev in iter_sse_json(
            url,
            headers=self._headers(),
            payload=_build_payload(
                messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens
            ),
            base_url=self.base_url,
            timing=self.timing,
        ):
            for cand in ev.get("candidates") or []:
                for p in ((cand.get("content") or {}).get("parts") or []):
                    if isinstance(p.get("text"), str) and p["text"] and not p.get("thought", False):
                        self.timing.mark_token()
                        yield p["text"]
            usage = ev.get("usageMetadata") or {}
            if usage:
                self.timing.input_tokens = int(usage.get("promptTokenCount") or 0)
                self.timing.output_tokens = int(usage.get("candidatesTokenCount") or 0)
        self.timing.mark_done()


def create(model: str, *, api_key: Optional[str] = None, base_url: str = DEFAULT_BASE_URL) -> GeminiProvider:
    return GeminiProvider(model or "gemini-3.5-flash-lite", api_key=api_key, base_url=base_url)
