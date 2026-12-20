"""Local on-device Qwen3-VL 2B vision adapter with question-vs-task guard."""

from __future__ import annotations

import re
from typing import Any

from providers.base import ProviderError, ProviderResponse
from providers.custom import CustomGatewayProvider

_QUESTION_PREFIX_RE = re.compile(
    r"^(?:what|who|when|where|why|how|is|are|can you explain|tell me|describe|read|summarize)\b",
    re.IGNORECASE,
)


def classify_local_intent(prompt: str) -> str:
    """Text-only pre-classifier: 'question' responses are never allowed to emit desktop clicks."""
    cleaned = (prompt or "").strip()
    if cleaned.endswith("?") or _QUESTION_PREFIX_RE.match(cleaned):
        return "question"
    return "task"


class LocalVisionProvider(CustomGatewayProvider):
    """Runs against loopback llama-server Qwen3-VL 2B (zero cloud fallback)."""

    provider_id = "here"
    display_name = "Local On-Device"
    supports_live_audio = False

    def __init__(self, loopback_base_url: str, *, model: str = "qwen3-vl-2b", opener=None) -> None:
        if not loopback_base_url.startswith("http://127.0.0.1:"):
            raise ProviderError("Local vision server must listen strictly on 127.0.0.1.")
        super().__init__(loopback_base_url, model, opener=opener)

    def ask(
        self,
        messages: list[dict[str, Any]],
        *,
        screenshot_b64: str | None = None,
        controls_text: str = "",
    ) -> ProviderResponse:
        last_user = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                last_user = str(msg.get("content") or "")
                break
        intent = classify_local_intent(last_user)
        resp = super().ask(messages, screenshot_b64=screenshot_b64, controls_text=controls_text)
        # Questions cannot execute click/type tool calls.
        if intent == "question" and resp.tool_call is not None:
            return ProviderResponse(text=resp.text, tool_call=None, finish_reason="stop")
        return resp
