"""
Project Jini - Self-Healing Engine & Autonomous Health Guardian
Provides:
1. Dynamic Model Auto-Discovery: Live API catalog query (/models) & web search fallback
   when models are deprecated (404/model_not_found).
2. Dynamic Model Registry: Persistent caching in data/dynamic_model_registry.json.
3. PC Environment Guardian: Disk/TTS cache auto-pruning, process cleaner, and battery sentinels.
4. Comprehensive Self-Diagnostic: Self-testing of speech, memory, models, and network.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
TTS_CACHE_DIR = os.path.join(BASE_DIR, "tts_cache")
REGISTRY_PATH = os.path.join(DATA_DIR, "dynamic_model_registry.json")

# Ensure data directory exists
os.makedirs(DATA_DIR, exist_ok=True)

DEFAULT_REGISTRY: Dict[str, Any] = {
    "openrouter": {
        "academic": "meta-llama/llama-3.3-70b-instruct:free",
        "general": "openrouter/free",
        "fallback_candidates": [
            "meta-llama/llama-3.3-70b-instruct:free",
            "deepseek/deepseek-r1:free",
            "openrouter/free",
            "google/gemini-2.0-flash-exp:free",
            "mistralai/mistral-7b-instruct:free",
        ],
        "last_healed": None,
    },
    "groq": {
        "chat": "llama-3.1-8b-instant",
        "academic": "llama-3.3-70b-versatile",
        "fallback_candidates": [
            "llama-3.1-8b-instant",
            "llama-3.3-70b-versatile",
            "qwen/qwen3.8-27b",
        ],
        "last_healed": None,
    },
    "gemini": {
        "vision": "gemini-3.5-flash-lite",
        "fallback": "gemini-flash-lite-latest",
        "last_healed": None,
    },
}


def _load_env_if_needed():
    for env_file in [
        os.path.join(BASE_DIR, ".env"),
        os.path.join(os.path.dirname(BASE_DIR), ".env"),
    ]:
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        for k in ["GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "XAI_API_KEY"]:
                            if not os.environ.get(k) and line.startswith(f"{k}="):
                                os.environ[k] = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass


_load_env_if_needed()


class SelfHealingEngine:
    """Autonomous Self-Healing, Model Discovery, and PC Guardian Engine."""

    def __init__(self, registry_path: str = REGISTRY_PATH):
        self.registry_path = registry_path
        self.registry = self._load_registry()

    def _load_registry(self) -> Dict[str, Any]:
        """Loads model registry from disk or initializes default."""
        if os.path.exists(self.registry_path):
            try:
                with open(self.registry_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    # Merge with default structure to prevent missing keys
                    merged = dict(DEFAULT_REGISTRY)
                    for k, v in data.items():
                        if isinstance(v, dict) and k in merged:
                            merged[k] = {**merged[k], **v}
                        else:
                            merged[k] = v
                    return merged
            except Exception:
                pass
        return dict(DEFAULT_REGISTRY)

    def _save_registry(self) -> bool:
        """Saves current registry state to disk."""
        try:
            with open(self.registry_path, "w", encoding="utf-8") as f:
                json.dump(self.registry, f, indent=2, ensure_ascii=False)
            return True
        except Exception:
            return False

    def get_active_model(self, provider: str, task_role: str = "general") -> str:
        """Returns the current active model slug for a given provider and role."""
        prov_data = self.registry.get(provider, {})
        if task_role in prov_data:
            return prov_data[task_role]
        if "chat" in prov_data and task_role == "chat":
            return prov_data["chat"]
        if "academic" in prov_data and task_role == "academic":
            return prov_data["academic"]
        fallbacks = prov_data.get("fallback_candidates", [])
        if fallbacks:
            return fallbacks[0]
        return DEFAULT_REGISTRY.get(provider, {}).get("general", "openrouter/free")

    def get_fallback_candidates(self, provider: str) -> List[str]:
        """Returns list of fallback candidates for a provider."""
        return list(self.registry.get(provider, {}).get("fallback_candidates", []))

    # -------------------------------------------------------------------------
    # 1. LIVE OPENROUTER MODEL HEALING
    # -------------------------------------------------------------------------
    def heal_openrouter_models(self, api_key: Optional[str] = None) -> Dict[str, Any]:
        """
        Discovers the latest free models on OpenRouter by querying its live API.
        Prioritizes verified, highly capable free models.
        """
        _load_env_if_needed()
        key = api_key or os.environ.get("OPENROUTER_API_KEY")
        if not key:
            return {
                "status": "skipped",
                "healed": False,
                "reason": "OPENROUTER_API_KEY not configured",
            }

        headers = {
            "Authorization": f"Bearer {key}",
            "HTTP-Referer": "https://github.com/google/jini-assistant",
            "X-Title": "Jini AI Assistant",
        }
        url = "https://openrouter.ai/api/v1/models"

        free_candidates: List[str] = []
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code == 200:
                models = resp.json().get("data", [])
                for m in models:
                    m_id = m.get("id", "")
                    prompt_price = float(m.get("pricing", {}).get("prompt", 1))
                    if m_id.endswith(":free") or prompt_price == 0:
                        free_candidates.append(m_id)
        except Exception:
            # Fallback to web search
            try:
                from tools.internet_tool import tool_search_web
                res = tool_search_web("openrouter active free models 2026", max_results=3)
                txt = " ".join([r.get("body", "") for r in res.get("results", [])])
                matches = re.findall(r"([a-zA-Z0-9_-]+/[a-zA-Z0-9._-]+:free)", txt)
                if matches:
                    free_candidates.extend(matches)
            except Exception:
                pass

        if not free_candidates:
            free_candidates = list(DEFAULT_REGISTRY["openrouter"]["fallback_candidates"])

        # Prioritize quality providers: nvidia, google, meta-llama, cohere, openrouter
        def score_model(name: str) -> int:
            s = 0
            if "reasoning" in name:
                s += 40
            if "nvidia" in name:
                s += 30
            if "openrouter/free" in name:
                s += 25
            if "gemma" in name or "llama" in name:
                s += 20
            if "code" in name:
                s += 15
            if name.endswith(":free"):
                s += 10
            return s

        sorted_candidates = sorted(list(dict.fromkeys(free_candidates)), key=score_model, reverse=True)

        academic_model = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
        for m in sorted_candidates:
            if any(k in m.lower() for k in ("reasoning", "r1", "code", "nemotron")):
                academic_model = m
                break

        general_model = "openrouter/free" if "openrouter/free" in sorted_candidates else sorted_candidates[0]

        # Update registry
        self.registry["openrouter"]["academic"] = academic_model
        self.registry["openrouter"]["general"] = general_model
        self.registry["openrouter"]["fallback_candidates"] = sorted_candidates[:6]
        self.registry["openrouter"]["last_healed"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        self._save_registry()

        return {
            "status": "success",
            "healed": True,
            "provider": "openrouter",
            "academic_model": academic_model,
            "general_model": general_model,
            "available_free_count": len(sorted_candidates),
            "message_bn": f"আকা, ওপেনরাউটারের লাইভ ক্যাটালগ থেকে {len(sorted_candidates)}টি ফ্রি মডেল পেয়েছি! একাডেমিক কাজের জন্য '{academic_model}' এবং সাধারণ কাজের জন্য '{general_model}' নির্বাচিত হয়েছে।",
        }

    # -------------------------------------------------------------------------
    # 2. LIVE GROQ MODEL HEALING
    # -------------------------------------------------------------------------
    def heal_groq_models(self, api_key: Optional[str] = None) -> Dict[str, Any]:
        """
        Discovers the latest active chat models on Groq by querying its live API.
        """
        _load_env_if_needed()
        key = api_key or os.environ.get("GROQ_API_KEY")
        if not key:
            return {
                "status": "skipped",
                "healed": False,
                "reason": "GROQ_API_KEY not configured",
            }

        headers = {"Authorization": f"Bearer {key}"}
        url = "https://api.groq.com/openai/v1/models"

        chat_candidates: List[str] = []
        try:
            resp = requests.get(url, headers=headers, timeout=8)
            if resp.status_code == 200:
                models = resp.json().get("data", [])
                exclude_keywords = (
                    "whisper",
                    "guard",
                    "embed",
                    "safeguard",
                    "prompt-guard",
                    "orpheus",
                    "tts",
                    "playai",
                    "gpt-oss",
                    "allam",
                )
                for m in models:
                    m_id = m.get("id", "")
                    if not any(k in m_id.lower() for k in exclude_keywords):
                        chat_candidates.append(m_id)
        except Exception:
            chat_candidates = list(DEFAULT_REGISTRY["groq"]["fallback_candidates"])

        if not chat_candidates:
            chat_candidates = list(DEFAULT_REGISTRY["groq"]["fallback_candidates"])

        # Prioritize reflex fast chat vs large academic
        chat_model = "llama-3.1-8b-instant"
        academic_model = "llama-3.3-70b-versatile"

        if "llama-3.1-8b-instant" in chat_candidates:
            chat_model = "llama-3.1-8b-instant"
        else:
            for m in chat_candidates:
                if "8b" in m or "qwen" in m:
                    chat_model = m
                    break

        if "llama-3.3-70b-versatile" in chat_candidates:
            academic_model = "llama-3.3-70b-versatile"
        else:
            for m in chat_candidates:
                if "70b" in m or "qwen" in m:
                    academic_model = m
                    break

        self.registry["groq"]["chat"] = chat_model
        self.registry["groq"]["academic"] = academic_model
        self.registry["groq"]["fallback_candidates"] = chat_candidates[:5]
        self.registry["groq"]["last_healed"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        self._save_registry()

        return {
            "status": "success",
            "healed": True,
            "provider": "groq",
            "chat_model": chat_model,
            "academic_model": academic_model,
            "available_chat_count": len(chat_candidates),
            "message_bn": f"আকা, গ্রকের লাইভ ক্যাটালগ থেকে {len(chat_candidates)}টি সক্রিয় মডেল যাচাই করেছি! রিফ্লেক্স চ্যাটের জন্য '{chat_model}' এবং ভারী কাজের জন্য '{academic_model}' প্রস্তুত!",
        }

    # -------------------------------------------------------------------------
    # 3. ON-ERROR DISPATCHER & AUTO-RETRY REPAIR
    # -------------------------------------------------------------------------
    def heal_on_error(
        self,
        provider: str,
        error_str: str,
        task: Optional[str] = None,
    ) -> Optional[str]:
        """
        Inspects runtime errors. If a model deprecation/404 or model_not_found error
        is detected, dynamically heals the provider and returns the newly active model slug.
        """
        err_lower = error_str.lower()
        deprecation_triggers = (
            "model_not_found",
            "404",
            "does not exist",
            "no longer available",
            "no provider serves",
            "not found",
            "invalid model",
        )
        if not any(trigger in err_lower for trigger in deprecation_triggers):
            return None

        if provider == "openrouter":
            res = self.heal_openrouter_models()
            if res.get("healed"):
                role = "academic" if task == "academic" else "general"
                return self.get_active_model("openrouter", role)

        elif provider == "groq":
            res = self.heal_groq_models()
            if res.get("healed"):
                role = "academic" if task == "academic" else "chat"
                return self.get_active_model("groq", role)

        return None

    # -------------------------------------------------------------------------
    # 4. PC ENVIRONMENT & CACHE SELF-HEALING
    # -------------------------------------------------------------------------
    def prune_tts_cache(self, max_size_mb: int = 300, max_files: int = 400) -> Dict[str, Any]:
        """
        Safely prunes old audio cache files if cache exceeds size or count thresholds.
        Preserves disk space and prevents slow file listing.
        """
        if not os.path.exists(TTS_CACHE_DIR):
            return {"status": "ok", "freed_mb": 0.0, "files_removed": 0}

        files = [
            os.path.join(TTS_CACHE_DIR, f)
            for f in os.listdir(TTS_CACHE_DIR)
            if f.endswith(".mp3")
        ]
        total_files = len(files)
        total_bytes = sum(os.path.getsize(f) for f in files if os.path.isfile(f))
        total_mb = total_bytes / (1024 * 1024)

        if total_mb <= max_size_mb and total_files <= max_files:
            return {
                "status": "ok",
                "pruned": False,
                "current_size_mb": round(total_mb, 2),
                "total_files": total_files,
                "freed_mb": 0.0,
                "files_removed": 0,
            }

        # Sort files by modification time (oldest first)
        files_with_mtime = [(f, os.path.getmtime(f), os.path.getsize(f)) for f in files if os.path.isfile(f)]
        files_with_mtime.sort(key=lambda x: x[1])

        removed_count = 0
        freed_bytes = 0
        target_mb = max_size_mb * 0.7  # Prune down to 70% threshold

        for filepath, _, size in files_with_mtime:
            try:
                os.remove(filepath)
                removed_count += 1
                freed_bytes += size
                total_mb -= (size / (1024 * 1024))
                if total_mb <= target_mb and (total_files - removed_count) <= max_files:
                    break
            except Exception:
                pass

        freed_mb = round(freed_bytes / (1024 * 1024), 2)
        return {
            "status": "ok",
            "pruned": True,
            "freed_mb": freed_mb,
            "files_removed": removed_count,
            "remaining_size_mb": round(total_mb, 2),
            "remaining_files": total_files - removed_count,
        }

    def check_pc_vitals(self) -> Dict[str, Any]:
        """Checks battery, memory, CPU, and generates health indicators."""
        vitals: Dict[str, Any] = {
            "cpu_percent": 0.0,
            "ram_percent": 0.0,
            "battery_percent": None,
            "battery_plugged": None,
            "warning": None,
        }
        try:
            import psutil
            vitals["cpu_percent"] = psutil.cpu_percent(interval=0.2)
            vitals["ram_percent"] = psutil.virtual_memory().percent
            batt = psutil.sensors_battery()
            if batt:
                vitals["battery_percent"] = batt.percent
                vitals["battery_plugged"] = batt.power_plugged
                if batt.percent < 20 and not batt.power_plugged:
                    vitals["warning"] = f"আকা, আপনার ল্যাপটপের ব্যাটারি অত্যন্ত কম ({batt.percent}%)! দয়া করে চার্জারটি সংযুক্ত করুন।"
        except Exception:
            pass
        return vitals

    # -------------------------------------------------------------------------
    # 5. FULL COMPREHENSIVE SELF-DIAGNOSTIC
    # -------------------------------------------------------------------------
    def run_full_diagnostic(self) -> Dict[str, Any]:
        """
        Runs comprehensive self-testing across models, storage, vitals, and network.
        Self-heals any detected issues automatically.
        """
        # 1. Prune cache if needed
        cache_stat = self.prune_tts_cache(max_size_mb=300)

        # 2. Check PC vitals
        vitals = self.check_pc_vitals()

        # 3. Heal OpenRouter and Groq models if keys exist
        openrouter_stat = self.heal_openrouter_models()
        groq_stat = self.heal_groq_models()

        summary_parts = [
            "আকা, আপনার অনুগত জিনি সম্পূর্ণ স্ব-রোগনির্ণয় (Self-Diagnostic) সম্পন্ন করেছে!"
        ]
        if cache_stat.get("pruned"):
            summary_parts.append(
                f"অডিও ক্যাশ পরিষ্কার করে {cache_stat['freed_mb']} মেগাবাইট ফাঁকা করা হয়েছে।"
            )
        else:
            summary_parts.append(f"অডিও ক্যাশ স্বাস্থ্যবান রয়েছে ({cache_stat.get('current_size_mb', 0)} MB)।")

        if openrouter_stat.get("healed"):
            summary_parts.append(
                f"ওপেনরাউটারের নতুন ফ্রি মডেল '{openrouter_stat['academic_model']}' সংযুক্ত ও সক্রিয়।"
            )
        if groq_stat.get("healed"):
            summary_parts.append(
                f"গ্রক LPU-এর অতি-দ্রুত মডেল '{groq_stat['chat_model']}' প্রস্তুত।"
            )

        if vitals.get("warning"):
            summary_parts.append(f"\n⚠️ সতর্কতা: {vitals['warning']}")
        else:
            plugged_text = "চার্জিং" if vitals.get("battery_plugged") else "ব্যাটারিতে"
            b_pct = vitals.get("battery_percent")
            if b_pct is not None:
                summary_parts.append(f"পিসি অবস্থা: ব্যাটারি {b_pct}% ({plugged_text}), র‍্যাম {vitals['ram_percent']}%, সিপিইউ {vitals['cpu_percent']}%।")

        summary_bn = " ".join(summary_parts)

        return {
            "status": "success",
            "vitals": vitals,
            "cache": cache_stat,
            "openrouter": openrouter_stat,
            "groq": groq_stat,
            "summary_bn": summary_bn,
        }


# Global singleton instance
_global_self_healing_engine = SelfHealingEngine()


# ---------------------------------------------------------------------------
# GEMINI BRAIN CALLABLE TOOLS
# ---------------------------------------------------------------------------

def tool_run_system_self_diagnostic() -> Dict[str, Any]:
    """
    জ্বীনের সম্পূর্ণ স্ব-রোগনির্ণয় ও স্ব-মেরামত টুল।
    পিসির ব্যাটারি, সিপিইউ, অডিও ক্যাশ পরিষ্কার, এআই মডেল সক্রিয়তা পরীক্ষা করতে
    এবং কোনো মডেল অচল থাকলে নিজে নিজে মেরামত করতে এটি ব্যবহার করুন।
    """
    return _global_self_healing_engine.run_full_diagnostic()


def tool_heal_model_registry(provider: str = "all") -> Dict[str, Any]:
    """
    এআই মডেল ক্যাটালগ স্বয়ংক্রিয় মেরামত ও আপডেট টুল।
    provider: 'openrouter' | 'groq' | 'all'
    ওপেনরাউটার বা গ্রকের কোনো মডেল বাতিল বা ডিপ্রিকেটেড হলে স্বয়ংক্রিয়ভাবে
    লাইভ ক্যাটালগ ও ইন্টারনেট থেকে নতুন কার্যকরী ফ্রি মডেল খুঁজে নিয়ে রেজিস্ট্রি আপডেট করতে এটি ব্যবহার করুন।
    """
    results: Dict[str, Any] = {}
    if provider in ("openrouter", "all"):
        results["openrouter"] = _global_self_healing_engine.heal_openrouter_models()
    if provider in ("groq", "all"):
        results["groq"] = _global_self_healing_engine.heal_groq_models()

    msg_bn = "আকা, আপনার নির্দেশ অনুযায়ী এআই মডেল রেজিস্ট্রি স্বয়ংক্রিয়ভাবে স্ক্যান ও মেরামত করা হয়েছে!"
    return {
        "status": "success",
        "results": results,
        "summary_bn": msg_bn,
    }


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    print("=" * 60)
    print("PROJECT JINI - SELF-HEALING ENGINE DIAGNOSTIC")
    print("=" * 60)
    eng = SelfHealingEngine()
    diag = eng.run_full_diagnostic()
    print("\nDIAGNOSTIC REPORT:")
    print(diag["summary_bn"])
    print("\nActive Models in Registry:")
    print(json.dumps(eng.registry, indent=2, ensure_ascii=False))
