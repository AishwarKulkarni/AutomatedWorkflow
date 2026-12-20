"""Builds the active AIProvider from Notch preferences and SecretVault."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.config import default_data_dir
from core.secrets import SecretVault
from providers.base import AIProvider, ProviderError
from providers.codex import CodexProvider
from providers.custom import CustomGatewayProvider
from providers.gemini import DEFAULT_GEMINI_MODEL, GeminiProvider
from providers.local_vision import LocalVisionProvider
from providers.openai import DEFAULT_OPENAI_MODEL, OpenAIProvider
from providers.openrouter import DEFAULT_OPENROUTER_MODEL, OpenRouterProvider
from runtime.llama_server import LlamaServer


def _find_codex_binary(data_dir: Path) -> str | None:
    import shutil

    connector = data_dir / "connector" / "codex.exe"
    if connector.is_file():
        return str(connector)
    return shutil.which("codex")


def build_provider(
    prefs: dict[str, Any],
    vault: SecretVault,
    *,
    data_dir: Path | None = None,
    llama_server: LlamaServer | None = None,
) -> AIProvider:
    """Instantiate the configured AIProvider or raise a friendly ProviderError."""
    provider_id = str(prefs.get("provider") or "custom").strip().lower()
    model_override = str(prefs.get("model") or "").strip()
    root_dir = Path(data_dir) if data_dir is not None else default_data_dir()

    from providers.catalog import is_live_model
    if is_live_model(provider_id, model_override) or (
        provider_id in ("openai", "gemini", "openrouter") and prefs.get("live_audio_opt_in")
    ):
        from providers.live import LiveVoiceProvider
        key = vault.get_key(provider_id)
        if not key:
            raise ProviderError("Add an API key for the selected Live provider in Settings.")
        if not model_override:
            from providers.catalog import live_pair_for
            pair = live_pair_for(provider_id)
            model_override = pair[1].id if pair else ""
        return LiveVoiceProvider(provider_id, key, model_override, opt_in=bool(prefs.get("live_audio_opt_in")))

    from providers.gateways import GATEWAYS, GatewayProvider
    if provider_id in GATEWAYS:
        key = vault.get_key(provider_id)
        if not key:
            raise ProviderError("Add an API key for the selected gateway in Settings.")
        return GatewayProvider(provider_id, key, model=model_override)

    if provider_id == "custom":
        base_url = str(prefs.get("custom_base_url") or "http://127.0.0.1:11434/v1").strip()
        model = model_override or "qwen3-vl:2b-instruct"
        api_key = vault.get_key("custom", base_url=base_url)
        return CustomGatewayProvider(base_url, model, api_key=api_key)

    if provider_id == "openai":
        key = vault.get_key("openai")
        if not key:
            raise ProviderError("Add an OpenAI API key in Settings > Your AI.")
        return OpenAIProvider(key, model=model_override or DEFAULT_OPENAI_MODEL)

    if provider_id == "openrouter":
        key = vault.get_key("openrouter")
        if not key:
            raise ProviderError("Add an OpenRouter API key in Settings > Your AI.")
        return OpenRouterProvider(key, model=model_override or DEFAULT_OPENROUTER_MODEL)

    if provider_id == "gemini":
        key = vault.get_key("gemini")
        if not key:
            raise ProviderError("Add a Google Gemini API key in Settings > Your AI.")
        chosen = model_override or DEFAULT_GEMINI_MODEL
        if "live" in chosen.lower():
            raise ProviderError(
                f"{chosen} is a live audio model and isn't supported over HTTP chat. "
                "Turn off Live conversation or pick a model in Settings > Your AI > More models."
            )
        return GeminiProvider(key, model=chosen)

    if provider_id == "chatgpt":
        binary = _find_codex_binary(root_dir)
        if not binary:
            raise ProviderError("Codex connector is not installed yet. Install @openai/codex or choose another provider in Settings > Your AI.")
        return CodexProvider(binary, model=model_override, speed=prefs.get("speed", ""))

    if provider_id == "here":
        srv = llama_server or LlamaServer(root_dir / "vendor", root_dir / "models")
        if not srv.base_url():
            if not srv.available():
                raise ProviderError("Local Qwen3-VL 2B model isn't downloaded yet. Choose Ollama / Custom Server or download it in Settings > Your AI.")
            if not srv.start():
                raise ProviderError("Local llama-server could not start. Check Settings > Your AI.")
        return LocalVisionProvider(srv.base_url(), model=model_override or "qwen3-vl-2b")

    raise ProviderError(f"Unsupported provider: {provider_id!r}.")
