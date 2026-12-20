from __future__ import annotations

import io
import json

from core.agent import NotchAgent
from core.config import ConfigStore
from core.secrets import InMemorySecretBackend, SecretVault
from providers.catalog import (
    ModelOption,
    curated_models_for,
    fetch_provider_models,
    filter_models,
    live_pair_for,
)
from tests.fakes import FakeDriver
from ui.ui import Notch


class _FakeHttpResp:
    def __init__(self, payload: dict):
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_curated_catalog_matches_opensky_suggested_live_and_custom():
    oa = curated_models_for("openai", "gpt-6.1-terra")
    assert [m.id for m in oa] == ["gpt-6.1-terra", "gpt-6.2-sol"]
    assert oa[0].badge == "Suggested"
    assert oa[1].badge == ""

    # Selecting a live model reveals it and suppresses "Suggested"
    oa_live = curated_models_for("openai", "gpt-realtime-2.1")
    assert any(m.id == "gpt-realtime-2.1" and m.live for m in oa_live)
    assert all(m.badge == "" for m in oa_live)

    # Custom user model appears with "The one you chose"
    custom = curated_models_for("openrouter", "vendor/custom-vision-9b")
    assert custom[-1].id == "vendor/custom-vision-9b"
    assert custom[-1].detail == "The one you chose"

    pair = live_pair_for("gemini")
    assert pair is not None
    assert pair[0].id == "gemini-4-neon"
    assert pair[1].id == "gemini-4-live"


def test_live_model_fetching_filters_non_vision_and_ollama_cloud():
    or_payload = {
        "data": [
            {"id": "openai/gpt-6.1-terra", "architecture": {"input_modalities": ["text", "image"]}},
            {"id": "text-only/llama-8b", "architecture": {"input_modalities": ["text"]}},
            {"id": "openai/whisper-large", "architecture": {"input_modalities": ["text", "image"]}},
        ]
    }
    or_models = fetch_provider_models("openrouter", opener=lambda _r, _t: _FakeHttpResp(or_payload))
    assert [m.id for m in or_models] == ["openai/gpt-6.1-terra"]

    ollama_payload = {
        "data": [
            {"id": "qwen3-vl:2b-instruct"},
            {"id": "qwen3-vl:cloud"},
            {"id": "nomic-embed-text"},
        ]
    }
    local_models = fetch_provider_models(
        "custom",
        custom_base_url="http://127.0.0.1:11434/v1",
        opener=lambda _r, _t: _FakeHttpResp(ollama_payload),
    )
    assert [m.id for m in local_models] == ["qwen3-vl:2b-instruct"]

    # Search filter caps at 60
    many = [ModelOption(connection="openrouter", id=f"org/model-{i}", name=f"Model {i}", detail="") for i in range(100)]
    assert len(filter_models(many, "")) == 60
    assert [m.id for m in filter_models(many, "model-42")] == ["org/model-42"]


def test_gemini_more_models_fetches_with_header_and_blocks_live_over_http(tmp_path):
    from core.secrets import InMemorySecretBackend, SecretVault
    from providers.base import ProviderError
    from providers.catalog import BROWSABLE_PROVIDERS
    from providers.factory import build_provider
    import pytest

    assert "gemini" in BROWSABLE_PROVIDERS

    seen_headers: list[dict] = []
    gemini_payload = {
        "models": [
            {
                "name": "models/gemini-2.5-flash",
                "displayName": "Gemini 2.5 Flash",
                "supportedGenerationMethods": ["generateContent", "countTokens"],
            },
            {
                "name": "models/text-embedding-004",
                "displayName": "Text Embedding 004",
                "supportedGenerationMethods": ["embedContent"],
            },
            {
                "name": "models/imagen-3.0-generate",
                "displayName": "Imagen 3",
                "supportedGenerationMethods": ["generateContent"],
            },
        ]
    }

    def fake_open(req, _t):
        seen_headers.append(dict(req.headers))
        return _FakeHttpResp(gemini_payload)

    models = fetch_provider_models("gemini", api_key="gk-secret", opener=fake_open)
    assert [m.id for m in models] == ["gemini-2.5-flash"]
    assert models[0].name == "Gemini 2.5 Flash"
    assert seen_headers[0].get("X-goog-api-key") == "gk-secret"

    vault = SecretVault(InMemorySecretBackend())
    vault.save_key("gemini", "gk-secret")
    with pytest.raises(ProviderError, match="Live cloud audio"):
        build_provider({"provider": "gemini", "model": "gemini-4-live"}, vault, data_dir=tmp_path)


def test_settings_model_selector_more_models_speed_and_live_pair_ui(qapp, tmp_path):
    store = ConfigStore(tmp_path)
    vault = SecretVault(InMemorySecretBackend())
    notch = Notch(config_store=store, secret_vault=vault)
    fetched = [
        ModelOption(connection="openrouter", id="anthropic/claude-haiku-5.5", name="Claude Haiku 5.5", detail=""),
        ModelOption(connection="openrouter", id="qwen/qwen3-vl-72b", name="Qwen3-VL 72B", detail=""),
    ]
    agent = NotchAgent(
        notch,
        FakeDriver(),
        vault=vault,
        model_fetcher=lambda _pid, _k, _u: fetched,
        async_turns=False,
    )
    try:
        sp = notch.settings_page
        notch.switch_view("settings")

        # Switch to OpenAI -> Suggested badge on GPT-6.1 Terra & Live toggle visible
        sp.provider_combo.setCurrentIndex(sp.provider_combo.findData("openai"))
        assert sp.model_list.current_value == "gpt-6.1-terra"
        assert sp.live_pair_row.isHidden() is False
        assert sp.speed_container.isHidden() is True

        # Toggle Live conversation ON -> switches to live model & updates Who hears you copy
        sp.live_pair_toggle.setChecked(True, emit=True)
        assert sp.model_list.current_value == "gpt-realtime-2.1"
        assert "OpenAI" in sp.who_hears_label.text()

        # Switch to ChatGPT Plan -> Speed toggle (Normal / Fast) visible
        sp.provider_combo.setCurrentIndex(sp.provider_combo.findData("chatgpt"))
        assert sp.speed_container.isHidden() is False
        sp.speed_fast_btn.click()
        assert notch.preferences["speed"] == "priority"

        # Switch to OpenRouter -> More models browser opens, searches, selects, returns
        sp.provider_combo.setCurrentIndex(sp.provider_combo.findData("openrouter"))
        assert sp.more_models_btn.isHidden() is False
        sp.more_models_btn.click()
        assert sp.models_browser_open is True
        sp.model_search_input.setText("qwen3-vl")
        assert sp.browsed_model_list._layout.count() == 1

        # Empty search state matches Opensky copy
        sp.model_search_input.setText("zzzz-nonexistent")
        assert "Nothing found. Only models that can see are listed." in sp.models_status_label.text()

        # Selecting model updates preference and closes browser back to Your AI
        sp.model_search_input.setText("qwen3-vl")
        sp.browsed_model_list._on_chosen("qwen/qwen3-vl-72b")
        assert sp.models_browser_open is False
        assert notch.preferences["model"] == "qwen/qwen3-vl-72b"
        assert "qwen/qwen3-vl-72b" in sp.model_list._cards
    finally:
        agent.shutdown()
        notch.close()
