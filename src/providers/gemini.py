"""Google Gemini HTTP adapter (default gemini-4-neon, overridable)."""

from __future__ import annotations

from providers.custom import CustomGatewayProvider

DEFAULT_GEMINI_MODEL = "gemini-4-neon"
GEMINI_OPENAI_COMPAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


class GeminiProvider(CustomGatewayProvider):
    """Google Gemini HTTP adapter via the OpenAI-compatible v1beta endpoint."""

    provider_id = "gemini"
    display_name = "Google Gemini"
    supports_live_audio = False

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_GEMINI_MODEL,
        opener=None,
    ) -> None:
        super().__init__(GEMINI_OPENAI_COMPAT_URL, model or DEFAULT_GEMINI_MODEL, api_key=api_key, opener=opener)

    def _chat_endpoint(self) -> str:
        return self.base_url + "/chat/completions"
