"""Google GenAI client lifecycle and configuration utilities."""

import os
import threading

try:
    from google import genai
    from google.genai import types as gtypes
except Exception:
    genai = None
    gtypes = None

_client = None
_client_lock = threading.Lock()
_client_cached_key = None


def genai_client():
    """Thread-safe Google GenAI client with API key cache invalidation."""
    global _client, _client_cached_key
    with _client_lock:
        current_key = os.environ.get("GEMINI_API_KEY")
        if not current_key:
            return None
        if _client is None or _client_cached_key != current_key:
            if genai is None:
                return None
            try:
                _client = genai.Client(
                    api_key=current_key,
                    http_options=gtypes.HttpOptions(timeout=30000)
                )
            except Exception:
                _client = genai.Client(api_key=current_key)
            _client_cached_key = current_key
        return _client


def brain_available():
    """Check if any cloud AI provider key is configured."""
    gemini_ready = genai is not None and bool(os.environ.get("GEMINI_API_KEY"))
    multi_ready = bool(os.environ.get("GROQ_API_KEY") or os.environ.get("OPENROUTER_API_KEY"))
    return gemini_ready or multi_ready


def disable_afc():
    """Disable SDK-side automatic function calling (works across SDK versions).

    google-genai runs Python tools ITSELF by default and hides the function
    calls from us — which silently bypassed the spoken confirmation gate for
    shutdown / restart / sleep / lock / shell. Disabling it makes the model
    return the calls so Brain.ask's loop (with confirmation) runs them.
    """
    try:
        return gtypes.AutomaticFunctionCallingConfig(disable=True)
    except Exception:
        return {"disable": True}   # accepted dict form on older SDK versions
