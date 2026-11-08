"""
Unit tests for Autonomous Self-Healing & PC Health Guardian
"""
import os
import json
import pytest
from unittest.mock import patch, MagicMock

from tools.self_healing_engine import (
    SelfHealingEngine,
    tool_run_system_self_diagnostic,
    tool_heal_model_registry,
    DEFAULT_REGISTRY,
)
from tools.model_manager import ModelManager


def test_self_healing_engine_init(tmp_path):
    reg_file = str(tmp_path / "test_reg.json")
    engine = SelfHealingEngine(registry_path=reg_file)

    active_openrouter = engine.get_active_model("openrouter", "academic")
    assert active_openrouter is not None
    assert "llama" in active_openrouter or "nvidia" in active_openrouter or "openrouter" in active_openrouter

    active_groq = engine.get_active_model("groq", "chat")
    assert active_groq is not None
    assert "llama" in active_groq or "8b" in active_groq or "gpt-oss-20b" in active_groq or "groq" in active_groq

    fallbacks = engine.get_fallback_candidates("openrouter")
    assert len(fallbacks) > 0


def test_check_pc_vitals():
    engine = SelfHealingEngine()
    vitals = engine.check_pc_vitals()
    assert "cpu_percent" in vitals
    assert "ram_percent" in vitals
    assert isinstance(vitals["cpu_percent"], (int, float))
    assert isinstance(vitals["ram_percent"], (int, float))


def test_prune_tts_cache(tmp_path):
    engine = SelfHealingEngine()
    # Test on empty or normal directory
    res = engine.prune_tts_cache(max_size_mb=500, max_files=1000)
    assert res.get("status") == "ok"
    assert "freed_mb" in res


def test_heal_on_error_deprecation_trigger():
    engine = SelfHealingEngine()
    # Non-deprecation error should return None
    assert engine.heal_on_error("openrouter", "Timeout occurred") is None

    # Deprecation trigger error
    with patch.object(engine, "heal_openrouter_models") as mock_heal:
        mock_heal.return_value = {
            "status": "success",
            "healed": True,
            "academic_model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        }
        res = engine.heal_on_error("openrouter", "404: The model deepseek/deepseek-r1:free is no longer available", task="academic")
        assert mock_heal.called


def test_in_flight_groq_self_healing():
    mm = ModelManager()
    # Mock groq request: 1st returns 404 model_not_found, then self-healing retries with new model and returns 200
    with patch("tools.model_manager.requests.post") as mock_post:
        resp_404 = MagicMock()
        resp_404.status_code = 404
        resp_404.text = '{"error": {"code": "model_not_found", "message": "The model llama-3.1-8b-instant does not exist"}}'

        resp_200 = MagicMock()
        resp_200.status_code = 200
        resp_200.json.return_value = {
            "choices": [{"message": {"content": "হুকুম তামিল করেছি আকা!"}}]
        }

        # First call fails with 404, second call (after healing) succeeds with 200
        mock_post.side_effect = [resp_404, resp_200]

        with patch("tools.model_manager.self_healing_engine") as mock_engine:
            mock_engine.heal_on_error.return_value = "openai/gpt-oss-20b"
            reply = mm.query_groq([{"role": "user", "content": "hi"}], model="llama-3.1-8b-instant")
            assert "আকা" in reply
            assert mock_engine.heal_on_error.called


def test_self_diagnostic_tools():
    diag = tool_run_system_self_diagnostic()
    assert diag.get("status") == "success"
    assert "summary_bn" in diag
    assert "আকা" in diag["summary_bn"]

    heal_res = tool_heal_model_registry(provider="openrouter")
    assert heal_res.get("status") == "success"
    assert "summary_bn" in heal_res
