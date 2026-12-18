"""OpenAI-compatible Chat Completions adapter (Ollama, LM Studio, vLLM, Groq, OpenRouter, DeepSeek, xAI)."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterator, List, Optional, Sequence
from urllib.parse import urlsplit

from jini.core.redact import redact
from jini.providers._http import is_loopback_host, iter_sse_json, post_json
from jini.providers.base import (
    ChatMessage,
    ImageFrame,
    ProviderError,
    ProviderReply,
    StreamTiming,
    ToolCall,
    ToolSpec,
)

OLLAMA_THINK_OFF = {"reasoning_effort": "none", "think": False}

DEFAULT_ENDPOINTS: Dict[str, tuple[str, str]] = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "xai": ("https://api.x.ai/v1", "XAI_API_KEY"),
    "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
    "ollama": ("http://127.0.0.1:11434/v1", ""),
    "lmstudio": ("http://127.0.0.1:1234/v1", ""),
    "vllm": ("http://127.0.0.1:8000/v1", ""),
    "openai-compatible": ("http://127.0.0.1:11434/v1", "OPENAI_API_KEY"),
}


def _convert_messages(messages: List[ChatMessage], images: Sequence[ImageFrame]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in messages:
        entry: Dict[str, Any] = {"role": m.role, "content": m.content}
        if m.name:
            entry["name"] = m.name
        if m.tool_call_id:
            entry["tool_call_id"] = m.tool_call_id
        out.append(entry)
    if images:
        if not out or out[-1]["role"] != "user":
            out.append({"role": "user", "content": ""})
        txt = out[-1]["content"]
        parts: List[Dict[str, Any]] = [{"type": "image_url", "image_url": {"url": f.data_url()}} for f in images]
        if txt:
            parts.append({"type": "text", "text": str(txt)})
        out[-1]["content"] = parts
    return out


def _convert_tools(tools: Sequence[ToolSpec]) -> List[Dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
            },
        }
        for t in tools
    ]


class OpenAICompatibleProvider:
    supports_images = True
    supports_tools = True

    def __init__(
        self,
        model: str,
        *,
        vendor: str = "openai-compatible",
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        think_off: Optional[bool] = None,
    ) -> None:
        self.vendor = vendor.strip().lower()
        self.model = model
        self.name = f"{self.vendor}:{model}"
        default_url, env_var = DEFAULT_ENDPOINTS.get(self.vendor, ("http://127.0.0.1:11434/v1", "OPENAI_API_KEY"))
        self.base_url = (base_url or default_url).rstrip("/")
        self._api_key = api_key if api_key is not None else (os.environ.get(env_var, "") if env_var else "")
        self._extra_headers = dict(extra_headers or {})
        self.think_off = bool(
            think_off if think_off is not None else (self.vendor == "ollama" or self._looks_like_ollama())
        )
        self.timing = StreamTiming()

    def _looks_like_ollama(self) -> bool:
        try:
            u = urlsplit(self.base_url)
            return u.port == 11434 and is_loopback_host(u.hostname)
        except Exception:
            return False

    def headers(self) -> Dict[str, str]:
        h = {"content-type": "application/json", **self._extra_headers}
        if self._api_key:
            h["authorization"] = f"Bearer {self._api_key}"
        if self.vendor == "openrouter":
            h.setdefault("http-referer", "https://github.com/google/jini-assistant")
            h.setdefault("x-title", "Jini AI Assistant")
        return h

    def _require_key_if_remote(self) -> None:
        try:
            host = urlsplit(self.base_url).hostname
        except Exception:
            host = None
        if not is_loopback_host(host) and not self._api_key:
            raise ProviderError(f"Missing API key for remote provider {self.vendor}")

    def build_payload(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame],
        tools: Sequence[ToolSpec],
        temperature: float,
        max_tokens: int,
        stream: bool,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": _convert_messages(messages, images),
            "temperature": max(0.0, min(2.0, float(temperature))),
            "max_tokens": int(max_tokens),
            "stream": bool(stream),
        }
        if tools:
            payload["tools"] = _convert_tools(tools)
            payload["tool_choice"] = "auto"
        if self.think_off:
            payload.update(OLLAMA_THINK_OFF)
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    def generate(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.5,
        max_tokens: int = 1024,
    ) -> ProviderReply:
        self._require_key_if_remote()
        self.timing = StreamTiming()
        data = post_json(
            f"{self.base_url}/chat/completions",
            headers=self.headers(),
            payload=self.build_payload(
                messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=False
            ),
            base_url=self.base_url,
            timing=self.timing,
        )
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(f"{self.vendor} returned empty choices")
        msg = choices[0].get("message") or {}
        text = str(msg.get("content") or msg.get("reasoning") or "").strip()
        parsed_calls: List[ToolCall] = []
        for idx, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments", {})
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args) if raw_args.strip() else {}
                except ValueError:
                    raw_args = {}
            parsed_calls.append(
                ToolCall(
                    id=str(tc.get("id") or f"call_{idx}"),
                    name=str(fn.get("name") or ""),
                    arguments=raw_args if isinstance(raw_args, dict) else {},
                )
            )
        usage = data.get("usage") or {}
        self.timing.mark_done()
        return ProviderReply(
            text=text,
            tool_calls=parsed_calls,
            model=str(data.get("model") or self.model),
            provider=self.vendor,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            stop_reason=str(choices[0].get("finish_reason") or ""),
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
        self._require_key_if_remote()
        self.timing = StreamTiming()
        payload = self.build_payload(
            messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=True
        )
        for ev in iter_sse_json(
            f"{self.base_url}/chat/completions",
            headers=self.headers(),
            payload=payload,
            base_url=self.base_url,
            timing=self.timing,
        ):
            if "error" in ev:
                err = ev["error"]
                msg = err.get("message", "") if isinstance(err, dict) else str(err)
                raise ProviderError(f"{self.vendor} error: {redact(msg)[:200]}")
            for choice in ev.get("choices") or []:
                delta = (choice.get("delta") or {}).get("content")
                if delta:
                    self.timing.mark_token()
                    yield delta
            usage = ev.get("usage") or {}
            if usage:
                self.timing.input_tokens = int(usage.get("prompt_tokens") or 0)
                self.timing.output_tokens = int(usage.get("completion_tokens") or 0)
        self.timing.mark_done()


def create(model: str, *, vendor: str = "openai-compatible", api_key: Optional[str] = None, base_url: Optional[str] = None) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(model, vendor=vendor, api_key=api_key, base_url=base_url)
