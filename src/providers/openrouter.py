"""OpenRouter HTTP adapter."""

from __future__ import annotations

from providers.custom import CustomGatewayProvider

DEFAULT_OPENROUTER_MODEL = "openai/gpt-6.1-terra"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterProvider(CustomGatewayProvider):
    """OpenRouter OpenAI-compatible HTTP adapter."""

    provider_id = "openrouter"
    display_name = "OpenRouter"
    supports_live_audio = False

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_OPENROUTER_MODEL,
        opener=None,
    ) -> None:
        super().__init__(OPENROUTER_BASE_URL, model or DEFAULT_OPENROUTER_MODEL, api_key=api_key, opener=opener)
