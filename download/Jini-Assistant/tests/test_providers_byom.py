"""Tests for secret redaction, universal jini/providers BYOM adapters, ModelManager, and Brain tool calling."""

import json
import os
import sys
from types import SimpleNamespace

import httpx
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_secret_redactor_scrubs_keys_headers_and_proxy_urls(monkeypatch):
    from jini.core.redact import MARK, redact
    from jini.providers.base import ProviderError

    monkeypatch.setenv("CUSTOM_TEST_API_KEY", "supersecretvalue12345")
    raw = (
        "Authorization: Bearer tok_abcdef123456 failed calling "
        "https://user:myproxypass@proxy.local:8080/v1?key=AIzaSyDummyKey123456789012345 "
        "with key supersecretvalue12345 and sk-proj-9999888877776666"
    )
    cleaned = redact(raw)
    assert "tok_abcdef123456" not in cleaned
    assert "myproxypass" not in cleaned
    assert "AIzaSyDummyKey" not in cleaned
    assert "supersecretvalue12345" not in cleaned
    assert "sk-proj-9999888877776666" not in cleaned
    assert MARK in cleaned

    err = ProviderError("HTTP 401 with Bearer gsk_1234567890abcdef", status=401)
    assert "gsk_1234567890abcdef" not in str(err)
    assert err.status == 401


def test_provider_registry_and_httpx_adapters(monkeypatch):
    from jini.providers import ChatMessage, ImageFrame, ToolSpec, _http, get_provider, split_spec
    from jini.providers.openai_compat import OLLAMA_THINK_OFF

    assert split_spec("gemini-2.0-flash") == ("gemini", "gemini-2.0-flash")
    assert split_spec("ollama:qwen2.5vl:7b") == ("ollama", "qwen2.5vl:7b")
    with pytest.raises(ValueError):
        get_provider("unknown_vendor:x")

    # Test OpenAI-compatible (Ollama & Groq) over MockTransport without live HTTP
    seen_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((str(request.url), dict(request.headers), json.loads(request.content.decode("utf-8"))))
        if "generativelanguage.googleapis.com" in str(request.url):
            if "streamGenerateContent" in str(request.url):
                sse = 'data: {"candidates":[{"content":{"parts":[{"text":"আকা, সব ঠিক!"}]}}]}\n\ndata: [DONE]\n\n'
                return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"functionCall": {"name": "ping", "args": {"n": 1}}}]}}
                    ],
                    "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 4},
                },
            )
        if "/v1/messages" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "tool_use", "id": "tu_1", "name": "ping", "input": {"x": 2}}],
                    "usage": {"input_tokens": 5, "output_tokens": 3},
                },
            )
        if "/v1/responses" in str(request.url):
            return httpx.Response(
                200,
                json={"output": [{"type": "message", "content": [{"type": "output_text", "text": "OpenAI OK"}]}]},
            )
        # OpenAI-compatible chat completions
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5vl:7b",
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {"id": "tc1", "function": {"name": "get_weather", "arguments": '{"city":"Dhaka"}'}}
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 6},
            },
        )

    mock_client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(_http, "get_client", lambda *_a, **_k: mock_client)

    ol = get_provider("ollama:qwen2.5vl:7b")
    rep_ol = ol.generate(
        [ChatMessage("user", "What is this?")],
        images=[ImageFrame(b"FAKEJPEG")],
        tools=[ToolSpec("get_weather", "Weather lookup", {"type": "object", "properties": {"city": {"type": "string"}}})],
    )
    assert rep_ol.tool_calls[0].name == "get_weather"
    assert rep_ol.tool_calls[0].arguments == {"city": "Dhaka"}
    sent_ol_body = seen_requests[-1][2]
    assert sent_ol_body["think"] == OLLAMA_THINK_OFF["think"]

    # Gemini must pass x-goog-api-key header and NEVER ?key= in URL, and upgrade retired model name
    gem = get_provider("gemini:gemini-2.0-flash", api_key="AIzaSyFakeHeaderTestKey1234567890")
    assert gem.model == "gemini-3.5-flash-lite"
    rep_gem = gem.generate([ChatMessage("user", "ping")])
    assert rep_gem.tool_calls[0].name == "ping"
    assert "?key=" not in seen_requests[-1][0]
    assert seen_requests[-1][1].get("x-goog-api-key") == "AIzaSyFakeHeaderTestKey1234567890"
    assert "".join(gem.stream([ChatMessage("user", "hi")])) == "আকা, সব ঠিক!"

    # Anthropic & OpenAI Responses
    ant = get_provider("anthropic:claude-sonnet-4-20250514", api_key="sk-ant-test-12345678")
    assert ant.generate([ChatMessage("user", "hi")]).tool_calls[0].name == "ping"
    oa = get_provider("openai:gpt-4.1-mini", api_key="sk-openai-test-12345678")
    assert oa.generate([ChatMessage("user", "hi")]).text == "OpenAI OK"


def test_gemini_computer_use_grid_and_chatgpt_codex_sandbox():
    from jini.providers.chatgpt_codex import ChatGPTCodexProvider
    from jini.providers.gemini_computer_use import action_to_commands, denormalize_coord

    assert denormalize_coord(500, 1000) == 500
    assert denormalize_coord(999, 1920) == 1918

    cmds_click = action_to_commands("click_at", {"x": 500, "y": 500})
    assert cmds_click[0].verb == "click"
    assert cmds_click[0].args["target"]["norm"][0] == pytest.approx(500 / 999.0, rel=1e-3)

    cmds_hotkey = action_to_commands("key_combination", {"keys": "Control_L+a"})
    assert cmds_hotkey[0].verb == "press" and cmds_hotkey[0].args["keys"] == ["ctrl", "a"]

    cmds_blocked = action_to_commands("click_at", {"x": 100, "y": 100, "safety_decision": {"decision": "require_confirmation", "explanation": "Confirm transfer"}})
    assert cmds_blocked[0].verb == "say"

    seen_exec = {}

    def fake_runner(args, **_kwargs):
        seen_exec["args"] = args
        seen_exec["env"] = _kwargs.get("env", {})
        return SimpleNamespace(returncode=0, stdout='{"msg":"Codex planned cleanly"}\n', stderr="")

    codex = ChatGPTCodexProvider(model="o3", codex_bin=__file__, runner=fake_runner)
    rep = codex.generate([__import__("jini.providers.base", fromlist=["ChatMessage"]).ChatMessage("user", "Say hi")])
    assert rep.text == "Codex planned cleanly"
    assert "--disable" in seen_exec["args"] and "shell_tool" in seen_exec["args"]
    assert "OPENAI_API_KEY" not in seen_exec["env"]


def test_brain_byom_tool_calling_and_streaming_without_gemini(monkeypatch):
    from jini.brain import engine as engine_mod
    from jini.core.config import CONFIG
    from jini.providers.base import ToolCall
    from jini.providers.fake import FakeProvider
    from tools.model_manager import ModelManager

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setitem(CONFIG, "model", "fake:local-tool-test")

    fake_prov = FakeProvider(
        reply_text="টুল চালিয়ে সব ঠিক পেলাম আকা! এখন বিশ্রাম নাও।",
        tool_calls=[ToolCall(id="call_1", name="echo_tool", arguments={"msg": "ok"})],
    )
    mm = ModelManager()
    monkeypatch.setattr("jini.providers.get_provider", lambda _spec, **_kw: fake_prov)
    # Re-bind reference inside tools.model_manager module namespace
    import tools.model_manager as mm_mod

    monkeypatch.setattr(mm_mod, "get_provider", lambda _spec, **_kw: fake_prov)
    monkeypatch.setattr(engine_mod, "model_manager", mm)
    monkeypatch.setattr(engine_mod, "parse_offline_intent", lambda _t: None)

    tool_log = []

    def echo_tool(msg: str) -> dict:
        tool_log.append(msg)
        return {"done": True, "echo": msg}

    brain = engine_mod.Brain(tools={"echo_tool": echo_tool}, tool_functions=[echo_tool])
    # Prompt with tool hint triggers BYOM tool-calling path through FakeProvider
    reply = brain.ask("স্ক্রিনে echo_tool রুটিন চালাও", speak=lambda _t: None, listen_once=None)
    assert tool_log == ["ok"]
    assert "টুল চালিয়ে" in reply

    # Casual streaming with BYOM FakeProvider works cleanly without Gemini key
    fake_stream = FakeProvider(reply_text="হুকুম করো আকা! চল শুরু করি।")
    monkeypatch.setattr(mm_mod, "get_provider", lambda _spec, **_kw: fake_stream)
    spoken = []
    streamed_reply = brain.ask(
        "সাধারণ একটা গল্প বলো",
        speak=lambda txt, end_state="idle": spoken.append(txt),
        listen_once=None,
        stream_speak=True,
    )
    assert brain.last_turn_spoken is True
    assert len(spoken) >= 1 and "হুকুম করো আকা!" in spoken[0]
    assert "চল শুরু করি" in streamed_reply
