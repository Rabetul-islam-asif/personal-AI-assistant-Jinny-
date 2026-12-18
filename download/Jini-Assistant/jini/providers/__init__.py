"""Universal BYOM provider registry (`vendor:model`) for Jinni."""

from __future__ import annotations

import importlib
from typing import Any, Dict, Optional, Tuple

from jini.providers.base import (
    ChatMessage,
    ImageFrame,
    Provider,
    ProviderError,
    ProviderReply,
    StreamTiming,
    ToolCall,
    ToolSpec,
    callable_to_tool_spec,
)

VENDORS: Dict[str, str] = {
    "openai": "openai_responses",
    "openai-responses": "openai_responses",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "gemini": "gemini",
    "google": "gemini",
    "gemini-computer-use": "gemini_computer_use",
    "groq": "openai_compat",
    "openrouter": "openai_compat",
    "xai": "openai_compat",
    "deepseek": "openai_compat",
    "ollama": "openai_compat",
    "lmstudio": "openai_compat",
    "vllm": "openai_compat",
    "openai-compatible": "openai_compat",
    "chatgpt": "chatgpt_codex",
    "codex": "chatgpt_codex",
    "fake": "fake",
}

DEFAULT_MODELS: Dict[str, str] = {
    "groq": "llama-3.1-8b-instant",
    "openrouter": "openrouter/free",
    "xai": "grok-2-latest",
    "deepseek": "deepseek-chat",
    "openai": "gpt-4.1-mini",
    "openai-responses": "gpt-4.1-mini",
    "anthropic": "claude-sonnet-4-20250514",
    "claude": "claude-sonnet-4-20250514",
    "gemini": "gemini-3.5-flash-lite",
    "google": "gemini-3.5-flash-lite",
    "gemini-computer-use": "gemini-2.5-computer-use-preview-10-2025",
    "ollama": "qwen2.5vl:7b",
    "lmstudio": "local-model",
    "vllm": "local-model",
    "openai-compatible": "local-model",
    "chatgpt": "",
    "codex": "",
    "fake": "fake-v1",
}


def split_spec(spec: str) -> Tuple[str, str]:
    """Split a `vendor:model` string; bare `gemini-*` names map cleanly to `('gemini', spec)`."""
    raw = str(spec or "").strip()
    if not raw:
        raise ValueError("Provider spec cannot be empty")
    if ":" not in raw:
        low = raw.lower()
        if low.startswith("gemini-"):
            return "gemini", raw
        if low in VENDORS:
            return low, DEFAULT_MODELS.get(low, "")
        raise ValueError(f"Provider spec {spec!r} must use 'vendor:model' format")
    vendor, model = raw.split(":", 1)
    return vendor.strip().lower(), model.strip()


def get_provider(
    spec: str,
    *,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Provider:
    """Instantiate a pooled BYOM provider adapter from a `vendor:model` spec."""
    vendor, model = split_spec(spec)
    mod_name = VENDORS.get(vendor)
    if mod_name is None:
        raise ValueError(f"Unknown provider vendor {vendor!r}; supported: {', '.join(sorted(VENDORS))}")
    if not model:
        model = DEFAULT_MODELS.get(vendor, "")
    if not model and vendor not in ("chatgpt", "codex", "fake"):
        raise ValueError(f"Provider spec {spec!r} requires a model (e.g. {vendor}:<model>)")
    module = importlib.import_module(f"jini.providers.{mod_name}")
    kwargs: Dict[str, Any] = {}
    if mod_name == "openai_compat":
        kwargs["vendor"] = vendor
    if api_key is not None and mod_name != "chatgpt_codex":
        kwargs["api_key"] = api_key
    if base_url is not None and mod_name != "chatgpt_codex":
        kwargs["base_url"] = base_url
    return module.create(model, **kwargs)


__all__ = [
    "ChatMessage",
    "DEFAULT_MODELS",
    "ImageFrame",
    "Provider",
    "ProviderError",
    "ProviderReply",
    "StreamTiming",
    "ToolCall",
    "ToolSpec",
    "VENDORS",
    "callable_to_tool_spec",
    "get_provider",
    "split_spec",
]
