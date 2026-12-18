"""Zero-key ChatGPT / Codex CLI provider (`chatgpt:` / `codex:`) running local Codex safely."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any, Dict, Iterator, List, Optional, Sequence

from jini.core.redact import redact
from jini.providers.base import (
    ChatMessage,
    ImageFrame,
    ProviderError,
    ProviderReply,
    StreamTiming,
    ToolSpec,
)

DISABLE_FEATURES = (
    "shell_tool",
    "unified_exec",
    "apps",
    "plugins",
    "browser_use",
    "computer_use",
    "multi_agent",
    "memories",
    "hooks",
    "web_search_request",
    "web_search_cached",
)
_STRIPPED_ENV_KEYS = ("OPENAI_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY")


def find_codex_binary(explicit: Optional[str] = None) -> Optional[str]:
    """Locate user-installed `codex` binary without relative or CWD PATH lookups."""
    cand = explicit or os.environ.get("JINNI_CODEX_BIN", "").strip()
    if cand and os.path.isabs(cand) and os.path.isfile(cand):
        return cand
    safe_dirs = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and os.path.isabs(p)]
    if safe_dirs:
        return shutil.which("codex", path=os.pathsep.join(safe_dirs))
    return None


def _trimmed_env() -> Dict[str, str]:
    env = dict(os.environ)
    for k in _STRIPPED_ENV_KEYS:
        env.pop(k, None)
    return env


def parse_codex_jsonl(output_text: str) -> str:
    """Extract clean assistant message lines from Codex CLI JSONL/text output."""
    texts: List[str] = []
    for raw_line in str(output_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("{"):
            try:
                ev = json.loads(line)
                if isinstance(ev, dict):
                    msg = ev.get("msg") or ev.get("text") or ev.get("delta")
                    if isinstance(msg, str) and msg.strip():
                        texts.append(msg.strip())
                    elif isinstance(ev.get("item"), dict) and ev["item"].get("text"):
                        texts.append(str(ev["item"]["text"]).strip())
                    continue
            except ValueError:
                pass
        texts.append(line)
    return "\n".join(texts).strip()


class ChatGPTCodexProvider:
    vendor = "chatgpt"
    supports_images = False
    supports_tools = False

    def __init__(self, model: str = "", *, codex_bin: Optional[str] = None, runner=subprocess.run) -> None:
        self.model = model.strip()
        self.name = f"chatgpt:{self.model}" if self.model else "chatgpt:default"
        self.codex_bin = codex_bin
        self._runner = runner
        self.timing = StreamTiming()

    def _binary(self) -> str:
        found = find_codex_binary(self.codex_bin)
        if not found:
            raise ProviderError(
                "Codex CLI (`codex`) not found on PATH; install OpenAI Codex CLI and run `codex login` to use `chatgpt:`."
            )
        return found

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
        binary = self._binary()
        prompt = "\n".join(f"{m.role.upper()}: {m.content}" for m in messages if m.content)
        args = [binary, "exec", "--sandbox", "read-only"]
        if self.model:
            args.extend(["--model", self.model])
        for feat in DISABLE_FEATURES:
            args.extend(["--disable", feat])
        args.extend(["--json", prompt])

        proc = self._runner(
            args,
            capture_output=True,
            text=True,
            timeout=60,
            shell=False,
            env=_trimmed_env(),
        )
        self.timing.mark_headers()
        if proc.returncode != 0:
            detail = redact((proc.stderr or proc.stdout or "")[:300])
            raise ProviderError(f"Codex CLI failed (exit {proc.returncode}): {detail}")
        text = parse_codex_jsonl(proc.stdout)
        self.timing.mark_done()
        return ProviderReply(text=text, model=self.model or "codex-default", provider="chatgpt")

    def stream(
        self,
        messages: List[ChatMessage],
        *,
        images: Sequence[ImageFrame] = (),
        tools: Sequence[ToolSpec] = (),
        temperature: float = 0.5,
        max_tokens: int = 1024,
    ) -> Iterator[str]:
        reply = self.generate(
            messages, images=images, tools=tools, temperature=temperature, max_tokens=max_tokens
        )
        if reply.text:
            self.timing.mark_token()
            yield reply.text


def create(model: str = "", *, codex_bin: Optional[str] = None) -> ChatGPTCodexProvider:
    return ChatGPTCodexProvider(model=model, codex_bin=codex_bin)
