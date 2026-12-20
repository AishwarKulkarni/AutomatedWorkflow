from __future__ import annotations

import io
import json
import urllib.error

import pytest

from providers.base import ProviderError
from providers.custom import CustomGatewayProvider, is_ollama_cloud_model, validate_gateway_url
from providers.gemini import DEFAULT_GEMINI_MODEL, GeminiProvider
from providers.live import LiveVoiceClient
from providers.local_vision import LocalVisionProvider
from providers.openai import OpenAIProvider
from providers.openrouter import OpenRouterProvider


class _FakeHttpResp:
    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode("utf-8")
        self._buf = io.BytesIO(self._data)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_custom_gateway_url_rules_ollama_cloud_block_and_probe():
    url, warns = validate_gateway_url("http://127.0.0.1:11434/v1/")
    assert url == "http://127.0.0.1:11434/v1"
    assert warns is False

    _, lan_warn = validate_gateway_url("http://192.168.1.50:8080/v1")
    assert lan_warn is True

    with pytest.raises(ProviderError, match="HTTPS"):
        validate_gateway_url("http://api.public.example.com/v1")
    with pytest.raises(ProviderError, match="usernames"):
        validate_gateway_url("https://user:pass@api.example.com/v1")

    assert is_ollama_cloud_model({"name": "qwen3-vl:cloud"}) is True
    assert is_ollama_cloud_model({"name": "qwen3-vl:2b", "remote_host": "https://ollama.com"}) is True
    assert is_ollama_cloud_model({"name": "qwen3-vl:2b-instruct"}) is False

    gw = CustomGatewayProvider(
        "http://127.0.0.1:11434/v1",
        "qwen3-vl:2b",
        opener=lambda _req, _t: _FakeHttpResp({"choices": [{"message": {"content": "ok"}}]}),
    )
    assert gw.probe_vision() is True


def test_custom_gateway_reports_server_failure_without_raw_http_error():
    def failing(_request, _timeout):
        raise urllib.error.HTTPError("http://127.0.0.1:11434/v1/chat/completions", 500,
                                     "Internal Server Error", {}, None)

    gateway = CustomGatewayProvider("http://127.0.0.1:11434/v1", "qwen3-vl:2b-instruct", opener=failing)
    with pytest.raises(ProviderError, match="having trouble right now"):
        gateway.ask([{"role": "user", "content": "Search for YouTube"}])


def test_openai_store_false_gemini_openrouter_and_local_vision_guard():
    seen_bodies: list[dict] = []

    def fake_open(req, _t):
        seen_bodies.append(json.loads(req.data.decode("utf-8")))
        return _FakeHttpResp({"output": [{"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}]})

    oa = OpenAIProvider("sk-test", opener=fake_open)
    resp = oa.ask([{"role": "user", "content": "Hello"}])
    assert resp.text == "Hi"
    assert seen_bodies[0]["store"] is False
    assert seen_bodies[0]["tools"][0]["name"] == "desktop"

    def fake_chat(_req, _t):
        return _FakeHttpResp({
            "choices": [{"finish_reason": "tool_calls", "message": {"content": "Answer", "tool_calls": [{"id": "1", "function": {"name": "desktop", "arguments": "{}"}}]}}]
        })

    # LocalVision question guard strips tool_call on questions
    lv = LocalVisionProvider("http://127.0.0.1:9999/abc/v1", opener=fake_chat)
    lv_resp = lv.ask([{"role": "user", "content": "What is on my screen?"}])
    assert lv_resp.tool_call is None
    assert lv_resp.text == "Answer"

    # Gemini & OpenRouter construct cleanly
    gem = GeminiProvider("gk-test", opener=fake_chat)
    assert gem.model == DEFAULT_GEMINI_MODEL
    or_p = OpenRouterProvider("rk-test", opener=fake_chat)
    assert or_p.provider_id == "openrouter"


def test_live_cloud_voice_strictly_opt_in():
    off = LiveVoiceClient("gemini_live", opt_in=False)
    with pytest.raises(ProviderError, match="turned off"):
        off.connect()
    assert off.connected is False

    on = LiveVoiceClient("openai_realtime", opt_in=True)
    cfg = on.connect()
    assert cfg.opt_in_confirmed is True
    assert on.connected is True
    on.disconnect()
    assert on.connected is False
