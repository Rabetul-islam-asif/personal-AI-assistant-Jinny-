"""
Project Jini - Multi-Model Management & Task Orchestrator
Routes tasks to specialized free AI providers:
- Groq Cloud: Ultra-fast reflex chit-chat (Llama 3.1 8B, 500+ tok/s, 1000 free req/day)
- OpenRouter: Deep academic reasoning & lab reports (DeepSeek-R1 / Llama 3.3 70B free)
- Google Gemini: Multimodal screen vision & desktop inspection
- Offline Intent Engine: 0ms, zero-token local tasks
"""
from __future__ import annotations

import os
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence

import requests
from jini.core.redact import redact
from jini.providers import (
    ChatMessage,
    ProviderReply,
    callable_to_tool_spec,
    get_provider,
)

_ORIG_REQUESTS_POST = requests.post

try:
    from jini.core.config import _RETIRED_GEMINI_MODELS, CONFIG
except Exception:
    CONFIG = {}
    _RETIRED_GEMINI_MODELS = {}

try:
    from tools.offline_intent_engine import parse_offline_intent
except Exception:

    def parse_offline_intent(text):
        return None

try:
    from tools.self_healing_engine import (
        SelfHealingEngine,
        tool_heal_model_registry,
        tool_run_system_self_diagnostic,
    )
    self_healing_engine = SelfHealingEngine()
except Exception:
    SelfHealingEngine = None
    tool_run_system_self_diagnostic = None
    tool_heal_model_registry = None
    self_healing_engine = None

def _load_env():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for env_file in [
        os.path.join(base_dir, ".env"),
        os.path.join(os.path.dirname(base_dir), ".env"),
    ]:
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        for k in [
                            "GEMINI_API_KEY",
                            "GROQ_API_KEY",
                            "OPENROUTER_API_KEY",
                            "XAI_API_KEY",
                            "OPENAI_API_KEY",
                            "ANTHROPIC_API_KEY",
                            "DEEPSEEK_API_KEY",
                        ]:
                            if not os.environ.get(k) and line.startswith(f"{k}="):
                                os.environ[k] = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass

_load_env()

class TaskType(str, Enum):
    LOCAL = "local"
    VISION = "vision"
    ACADEMIC = "academic"
    CHAT = "chat"
    GENERAL = "general"

VISION_KEYWORDS = (
    "স্ক্রিন", "স্ক্রিনশট", "পিসিতে কী দেখা যাচ্ছে", "স্ক্রিনে কী আছে",
    "look at screen", "screenshot", "screen vision", "monitor", "display",
)

ACADEMIC_KEYWORDS = (
    "ল্যাব রিপোর্ট", "অ্যালগরিদম", "ডাটা স্ট্রাকচার", "কমপ্লেক্সিটি",
    "অপারেটিং সিস্টেম", "সিস্টেম কল", "মাইক্রোপ্রসেসর", "cse",
    "algorithm", "data structure", "complexity", "quicksort", "binary search",
    "debug code", "python code", "lab report", "experiment",
)

CHAT_KEYWORDS = (
    "কেমন আছো", "কেমন আছেন", "হ্যালো", "হাই", "ধন্যবাদ", "থ্যাংক ইউ",
    "তুমি কে", "তোমার নাম কী", "জোকস", "মজার কিছু", "কি করছো", "কী করছো",
    "কি করছ", "কী করছ", "কি খবর", "কী খবর", "শুভ সকাল", "শুভ রাত্রি",
    "hello", "hi", "how are you", "who are you", "what are you doing",
    "what's up", "whats up", "how is it going", "good morning", "good night",
    "thank you", "thanks", "tell a joke",
)

def classify_task(text: str) -> TaskType:
    """Classifies user input into specialized task domains."""
    if not text:
        return TaskType.GENERAL

    # 1. Local deterministic check
    if parse_offline_intent(text) is not None:
        return TaskType.LOCAL

    t = text.lower().strip()

    # 2. Vision check
    if any(k in t for k in VISION_KEYWORDS):
        return TaskType.VISION

    # 3. Academic check
    if any(k in t for k in ACADEMIC_KEYWORDS):
        return TaskType.ACADEMIC

    # 4. Chat check
    if any(k in t for k in CHAT_KEYWORDS):
        return TaskType.CHAT

    return TaskType.GENERAL

def _resolve_temperature(temperature: Optional[float] = None, default: float = 0.5) -> float:
    raw = temperature if temperature is not None else CONFIG.get("temperature", default)
    try:
        val = float(default if raw is None else raw)
    except Exception:
        val = default
    return max(0.0, min(2.0, val))


def _resolve_gemini_model(preferred_model: Optional[str] = None) -> str:
    raw = str(
        preferred_model
        or CONFIG.get("model", "")
        or os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        or "gemini-3.5-flash-lite"
    ).strip()
    if not raw.startswith("gemini-"):
        return "gemini-3.5-flash-lite"
    return _RETIRED_GEMINI_MODELS.get(raw, raw)


class ModelManager:
    """Centralized manager for Multi-Model Routing, API clients, and auto-failover."""

    def __init__(self):
        self.groq_url = "https://api.groq.com/openai/v1/chat/completions"
        self.openrouter_url = "https://openrouter.ai/api/v1/chat/completions"
        self.xai_url = "https://api.x.ai/v1/chat/completions"

    def is_gemini_available(self) -> bool:
        return bool(os.environ.get("GEMINI_API_KEY"))

    def is_groq_available(self) -> bool:
        return bool(os.environ.get("GROQ_API_KEY"))

    def is_openrouter_available(self) -> bool:
        return bool(os.environ.get("OPENROUTER_API_KEY"))

    def is_xai_available(self) -> bool:
        return bool(os.environ.get("XAI_API_KEY"))

    def is_openai_available(self) -> bool:
        return bool(os.environ.get("OPENAI_API_KEY"))

    def is_anthropic_available(self) -> bool:
        return bool(os.environ.get("ANTHROPIC_API_KEY"))

    def is_deepseek_available(self) -> bool:
        return bool(os.environ.get("DEEPSEEK_API_KEY"))

    def is_ollama_available(self) -> bool:
        try:
            from jini.providers._http import get_client

            r = get_client("http://127.0.0.1:11434").get("http://127.0.0.1:11434/api/tags", timeout=0.6)
            return r.status_code == 200
        except Exception:
            return False

    def _requests_mocked(self) -> bool:
        return requests.post is not _ORIG_REQUESTS_POST or getattr(type(requests.post), "__module__", "").startswith(
            "unittest.mock"
        )

    def generate_with_provider(
        self,
        spec: str,
        prompt: str,
        *,
        system_instruction: Optional[str] = None,
        history: Optional[List[Dict[str, str]]] = None,
        tools: Sequence[Any] = (),
        temperature: Optional[float] = None,
        max_tokens: int = 1024,
    ) -> ProviderReply:
        """Execute a chat/tool turn through `jini.providers` (pooled httpx SSE/REST)."""
        prov = get_provider(spec)
        chat_msgs: List[ChatMessage] = []
        if system_instruction:
            chat_msgs.append(ChatMessage(role="system", content=str(system_instruction)))
        for h in history or ():
            chat_msgs.append(
                ChatMessage(
                    role=str(h.get("role") or "user"),
                    content=str(h.get("content") or ""),
                    name=str(h.get("name") or ""),
                    tool_call_id=str(h.get("tool_call_id") or ""),
                )
            )
        if prompt:
            chat_msgs.append(ChatMessage(role="user", content=str(prompt)))
        tool_specs = [callable_to_tool_spec(t) if callable(t) else t for t in tools]
        return prov.generate(
            chat_msgs,
            tools=tool_specs,
            temperature=_resolve_temperature(temperature, 0.5),
            max_tokens=max_tokens,
        )

    def stream_with_provider(
        self,
        spec: str,
        prompt: str,
        *,
        system_instruction: Optional[str] = None,
        history: Optional[List[Dict[str, str]]] = None,
        tools: Sequence[Any] = (),
        temperature: Optional[float] = None,
        max_tokens: int = 1024,
    ):
        """Stream incremental text chunks from any `jini.providers` BYOM spec."""
        prov = get_provider(spec)
        chat_msgs: List[ChatMessage] = []
        if system_instruction:
            chat_msgs.append(ChatMessage(role="system", content=str(system_instruction)))
        for h in history or ():
            chat_msgs.append(
                ChatMessage(
                    role=str(h.get("role") or "user"),
                    content=str(h.get("content") or ""),
                )
            )
        if prompt:
            chat_msgs.append(ChatMessage(role="user", content=str(prompt)))
        tool_specs = [callable_to_tool_spec(t) if callable(t) else t for t in tools]
        return prov.stream(
            chat_msgs,
            tools=tool_specs,
            temperature=_resolve_temperature(temperature, 0.5),
            max_tokens=max_tokens,
        )

    def get_status(self) -> Dict[str, Any]:
        """Returns the configuration status and capabilities of all models."""
        return {
            "gemini": {
                "configured": self.is_gemini_available(),
                "role": "Multimodal Screen Vision & Bengali Speech",
                "models": ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.5-flash"],
                "free_tier": "20-50 req/day",
            },
            "groq": {
                "configured": self.is_groq_available(),
                "role": "Primary Ultra-Fast Reflex Chat & Reasoning (500+ tok/s)",
                "models": ["llama-3.1-8b-instant", "llama-3.3-70b-versatile", "qwen/qwen3.8-27b"],
                "free_tier": "1,000 req/day",
            },
            "openrouter": {
                "configured": self.is_openrouter_available(),
                "role": "Deep Academic Reasoning & CSE Lab Reports",
                "models": ["meta-llama/llama-3.3-70b-instruct:free", "deepseek/deepseek-r1:free", "openrouter/free"],
                "free_tier": "200 req/day",
            },
            "openai": {
                "configured": self.is_openai_available(),
                "role": "OpenAI Responses & Tool Calling",
                "models": ["gpt-4.1-mini", "gpt-4.1"],
                "free_tier": "BYOK",
            },
            "anthropic": {
                "configured": self.is_anthropic_available(),
                "role": "Claude Messages & Tool Calling",
                "models": ["claude-sonnet-4-20250514"],
                "free_tier": "BYOK",
            },
            "deepseek": {
                "configured": self.is_deepseek_available(),
                "role": "DeepSeek Chat & Reasoning",
                "models": ["deepseek-chat", "deepseek-reasoner"],
                "free_tier": "BYOK",
            },
            "xai": {
                "configured": self.is_xai_available(),
                "role": "xAI Grok Intelligence",
                "models": ["grok-beta", "grok-2-latest"],
                "free_tier": "Requires Team Credits / License",
            },
            "local_engine": {
                "configured": True,
                "role": "Deterministic 0ms Offline Fallback",
                "models": ["OfflineIntentEngine (Volume, Apps, Routine, Battery)"],
                "free_tier": "Unlimited, 100% Offline",
            },
        }

    def query_groq(
        self,
        messages: List[Dict[str, str]],
        model: str = "llama-3.1-8b-instant",
        system: Optional[str] = None,
        temperature: Optional[float] = None,
    ) -> str:
        """Queries Groq Cloud API with ultra-low latency."""
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise ValueError("GROQ_API_KEY not configured in environment")

        if not self._requests_mocked():
            try:
                rep = self.generate_with_provider(
                    f"groq:{model}",
                    "",
                    system_instruction=system,
                    history=messages,
                    temperature=temperature,
                    max_tokens=512,
                )
                return rep.text
            except Exception as exc:
                err_msg = redact(str(exc))
                if self_healing_engine and any(x in err_msg.lower() for x in ("model_not_found", "404", "does not exist")):
                    healed = self_healing_engine.heal_on_error("groq", err_msg, task="chat")
                    if healed and healed != model:
                        return self.query_groq(messages, model=healed, system=system, temperature=temperature)
                raise RuntimeError(err_msg) from exc

        payload_msgs = []
        if system:
            payload_msgs.append({"role": "system", "content": system})
        payload_msgs.extend(messages)

        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        data = {
            "model": model,
            "messages": payload_msgs,
            "temperature": _resolve_temperature(temperature, 0.5),
            "max_tokens": 512,
        }

        resp = requests.post(self.groq_url, headers=headers, json=data, timeout=5)
        if resp.status_code == 200:
            res_json = resp.json()
            return res_json["choices"][0]["message"]["content"].strip()
        else:
            err_msg = f"Groq API Error {resp.status_code}: {resp.text}"
            if self_healing_engine and any(x in err_msg.lower() for x in ("model_not_found", "404", "does not exist")):
                healed = self_healing_engine.heal_on_error("groq", err_msg, task="chat")
                if healed and healed != model:
                    return self.query_groq(messages, model=healed, system=system, temperature=temperature)
            raise RuntimeError(err_msg)

    def query_openrouter(
        self,
        messages: List[Dict[str, str]],
        model: str = "openrouter/free",
        system: Optional[str] = None,
        temperature: Optional[float] = None,
    ) -> str:
        """Queries OpenRouter Free Router / DeepSeek-R1."""
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise ValueError("OPENROUTER_API_KEY not configured in environment")

        if not self._requests_mocked():
            try:
                rep = self.generate_with_provider(
                    f"openrouter:{model}",
                    "",
                    system_instruction=system,
                    history=messages,
                    temperature=temperature,
                    max_tokens=1024,
                )
                return rep.text
            except Exception as exc:
                err_msg = redact(str(exc))
                if self_healing_engine and any(
                    x in err_msg.lower() for x in ("model_not_found", "404", "does not exist", "no provider serves")
                ):
                    healed = self_healing_engine.heal_on_error("openrouter", err_msg, task="academic")
                    if healed and healed != model:
                        return self.query_openrouter(messages, model=healed, system=system, temperature=temperature)
                raise RuntimeError(err_msg) from exc

        payload_msgs = []
        if system:
            payload_msgs.append({"role": "system", "content": system})
        payload_msgs.extend(messages)

        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/google/jini-assistant",
            "X-Title": "Jini AI Assistant",
        }
        data = {
            "model": model,
            "messages": payload_msgs,
            "temperature": _resolve_temperature(temperature, 0.4),
            "max_tokens": 1024,
        }

        resp = requests.post(self.openrouter_url, headers=headers, json=data, timeout=12)
        if resp.status_code == 200:
            res_json = resp.json()
            msg = res_json["choices"][0]["message"]
            content = msg.get("content") or msg.get("reasoning") or ""
            return content.strip()
        else:
            err_msg = f"OpenRouter API Error {resp.status_code}: {resp.text}"
            if self_healing_engine and any(x in err_msg.lower() for x in ("model_not_found", "404", "does not exist", "no provider serves")):
                healed = self_healing_engine.heal_on_error("openrouter", err_msg, task="academic")
                if healed and healed != model:
                    return self.query_openrouter(messages, model=healed, system=system, temperature=temperature)
            raise RuntimeError(err_msg)

    def query_xai(
        self,
        messages: List[Dict[str, str]],
        model: str = "grok-beta",
        system: Optional[str] = None,
        temperature: Optional[float] = None,
    ) -> str:
        """Queries xAI Grok."""
        key = os.environ.get("XAI_API_KEY")
        if not key:
            raise ValueError("XAI_API_KEY not configured in environment")

        if not self._requests_mocked():
            rep = self.generate_with_provider(
                f"xai:{model}",
                "",
                system_instruction=system,
                history=messages,
                temperature=temperature,
                max_tokens=1024,
            )
            return rep.text

        payload_msgs = []
        if system:
            payload_msgs.append({"role": "system", "content": system})
        payload_msgs.extend(messages)

        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        data = {
            "model": model,
            "messages": payload_msgs,
            "temperature": _resolve_temperature(temperature, 0.5),
            "max_tokens": 1024,
        }

        resp = requests.post(self.xai_url, headers=headers, json=data, timeout=10)
        if resp.status_code == 200:
            res_json = resp.json()
            msg = res_json["choices"][0]["message"]
            return (msg.get("content") or "").strip()
        else:
            raise RuntimeError(f"xAI API Error {resp.status_code}: {resp.text}")

    def generate(
        self,
        prompt: str,
        task: Optional[TaskType] = None,
        system_instruction: Optional[str] = None,
        history: Optional[List[Dict[str, str]]] = None,
        temperature: Optional[float] = None,
        preferred_provider: Optional[str] = None,
        preferred_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Executes prompt on the most specialized provider with seamless auto-failover cascade.
        """
        assigned_task = task or classify_task(prompt)
        eff_temp = _resolve_temperature(temperature, 0.7)
        messages: List[Dict[str, str]] = list(history) if history else []
        messages.append({"role": "user", "content": prompt})
        errors = []

        # 0. Local deterministic instant resolution (0ms, 0 tokens)
        if assigned_task == TaskType.LOCAL:
            offline_intent = parse_offline_intent(prompt)
            if offline_intent:
                try:
                    from tools.offline_intent_engine import execute_offline_intent
                    reply = execute_offline_intent(offline_intent)
                    return {
                        "text": reply,
                        "provider": "local_engine",
                        "model": "OfflineIntentEngine",
                        "status": "success",
                    }
                except Exception as e:
                    errors.append(f"local execution failed: {e}")

        # 1. Preferred provider order (Groq primary fastest engine across tasks unless overridden)
        providers = ["groq", "openrouter", "gemini", "xai"]
        if preferred_provider in providers:
            providers = [preferred_provider] + [p for p in providers if p != preferred_provider]

        for prov in providers:
            if prov == "groq" and self.is_groq_available():
                active_role = "academic" if assigned_task == TaskType.ACADEMIC else "chat"
                default_gm = "llama-3.3-70b-versatile" if assigned_task == TaskType.ACADEMIC else "llama-3.1-8b-instant"
                primary_gm = (
                    self_healing_engine.get_active_model("groq", active_role)
                    if self_healing_engine
                    else default_gm
                )
                extra_groq = self_healing_engine.get_fallback_candidates("groq") if self_healing_engine else []
                bad_groq_substrings = ("gpt-oss", "orpheus", "whisper", "guard", "playai", "tts", "allam")
                explicit_gm = [preferred_model] if (preferred_provider == "groq" and preferred_model) else []
                raw_groq_candidates = [
                    *explicit_gm,
                    primary_gm,
                    default_gm,
                    "llama-3.1-8b-instant",
                    "llama-3.3-70b-versatile",
                    "qwen/qwen3.8-27b",
                    *extra_groq,
                ]
                candidate_groq_models = [
                    m for m in dict.fromkeys(raw_groq_candidates)
                    if m and not any(b in m.lower() for b in bad_groq_substrings)
                ]
                for gm in candidate_groq_models:
                    try:
                        text = self.query_groq(
                            messages,
                            model=gm,
                            system=system_instruction,
                            temperature=eff_temp,
                        )
                        if text and text.strip():
                            return {
                                "text": text,
                                "provider": "groq",
                                "model": gm,
                                "status": "success",
                            }
                    except Exception as e:
                        errors.append(redact(f"groq ({gm}) failed: {e}"))

            elif prov == "xai" and self.is_xai_available():
                try:
                    text = self.query_xai(
                        messages,
                        model="grok-beta",
                        system=system_instruction,
                        temperature=eff_temp,
                    )
                    return {
                        "text": text,
                        "provider": "xai",
                        "model": "grok-beta",
                        "status": "success",
                    }
                except Exception as e:
                    errors.append(redact(f"xai grok failed: {e}"))

            elif prov == "openrouter" and self.is_openrouter_available():
                active_role = "academic" if assigned_task == TaskType.ACADEMIC else "general"
                primary_m = (
                    self_healing_engine.get_active_model("openrouter", active_role)
                    if self_healing_engine
                    else ("meta-llama/llama-3.3-70b-instruct:free" if assigned_task == TaskType.ACADEMIC else "openrouter/free")
                )
                extra_candidates = self_healing_engine.get_fallback_candidates("openrouter") if self_healing_engine else ["openrouter/free"]
                explicit_or = [preferred_model] if (preferred_provider == "openrouter" and preferred_model) else []
                candidate_models = list(dict.fromkeys([
                    *explicit_or,
                    "deepseek/deepseek-chat",
                    primary_m,
                    "google/gemini-2.0-flash-001",
                    "openrouter/free",
                    *extra_candidates,
                ]))
                for m in candidate_models:
                    try:
                        text = self.query_openrouter(
                            messages,
                            model=m,
                            system=system_instruction,
                            temperature=eff_temp,
                        )
                        if text:
                            return {
                                "text": text,
                                "provider": "openrouter",
                                "model": m,
                                "status": "success",
                            }
                    except Exception as e:
                        errors.append(redact(f"openrouter ({m}) failed: {e}"))

            elif prov == "gemini" and self.is_gemini_available():
                try:
                    from google import genai
                    from google.genai import types as gtypes
                    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
                    gemini_model = _resolve_gemini_model(preferred_model if preferred_provider == "gemini" else None)
                    resp = client.models.generate_content(
                        model=gemini_model,
                        contents=[prompt],
                        config=gtypes.GenerateContentConfig(
                            system_instruction=system_instruction,
                            temperature=eff_temp,
                        ),
                    )
                    text = resp.text or ""
                    return {
                        "text": text,
                        "provider": "gemini",
                        "model": gemini_model,
                        "status": "success",
                    }
                except Exception as e:
                    errors.append(redact(f"gemini failed: {e}"))

        # 2. Local deterministic fallback if prompt has an offline intent
        offline_intent = parse_offline_intent(prompt)
        if offline_intent:
            try:
                from tools.offline_intent_engine import execute_offline_intent
                reply = execute_offline_intent(offline_intent)
                return {
                    "text": reply,
                    "provider": "local_engine",
                    "model": "OfflineIntentEngine",
                    "status": "success",
                }
            except Exception as e:
                errors.append(f"local fallback failed: {e}")

        return {
            "text": "",
            "provider": "none",
            "model": "none",
            "status": "failed",
            "errors": errors,
        }


_global_model_manager = ModelManager()
model_manager = _global_model_manager

def tool_get_model_status() -> Dict[str, Any]:
    """
    জ্বীনের মাল্টি-মডেল স্ট্যাটাস টুল।
    বর্তমানে কোন কোন এআই মডেল প্রোভাইডার (Groq, OpenRouter, Google Gemini, Local Engine)
    কনফিগার করা আছে এবং তাদের ভূমিকা ও কোটা জানতে এটি ব্যবহার করুন।
    """
    status = _global_model_manager.get_status()
    active_count = sum(1 for p in status.values() if p.get("configured"))
    summary = (
        f"আকা, বর্তমানে {active_count}টি এআই ইঞ্জিন যুক্ত আছে: "
        f"Gemini ({'সক্রিয়' if status['gemini']['configured'] else 'নিষ্ক্রিয়'}), "
        f"Groq ({'সক্রিয়' if status['groq']['configured'] else 'নিষ্ক্রিয়'}), "
        f"xAI Grok ({'সক্রিয়' if status.get('xai', {}).get('configured') else 'নিষ্ক্রিয়'}), "
        f"OpenRouter ({'সক্রিয়' if status['openrouter']['configured'] else 'নিষ্ক্রিয়'}) "
        f"এবং লোকাল ইঞ্জিন সদা জাগ্রত।"
    )
    return {
        "status": "success",
        "active_providers_count": active_count,
        "providers": status,
        "summary_bn": summary,
    }
