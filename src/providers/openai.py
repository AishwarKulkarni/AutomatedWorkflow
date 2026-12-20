"""OpenAI Responses API adapter (store: false) and default model constants."""

from __future__ import annotations

import json
import urllib.request
from typing import Any, Callable

from providers.desktop_tool import desktop_function, request_instructions, responses_input
from core.secrets import scrub_text
from core.trouble import friendly_error
from providers.base import (
    AIProvider,
    DEFAULT_REQUEST_TIMEOUT_S,
    ProviderError,
    ProviderResponse,
    ToolCall,
    desktop_as_text,
    parse_tool_arguments,
    strip_old_screenshots,
)
from providers.stream import open_no_redirect, read_streaming_response

DEFAULT_OPENAI_MODEL = "gpt-6.1-terra"
OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"


class OpenAIProvider(AIProvider):
    """OpenAI Responses API client with store=False enforced on every request."""

    provider_id = "openai"
    display_name = "OpenAI"
    supports_live_audio = False

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_OPENAI_MODEL,
        endpoint: str = OPENAI_RESPONSES_URL,
        timeout_s: float = DEFAULT_REQUEST_TIMEOUT_S,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        if not api_key:
            raise ProviderError("Add an OpenAI API key in Settings > Your AI.")
        self._api_key = api_key
        self.model = model or DEFAULT_OPENAI_MODEL
        self.endpoint = endpoint
        self._timeout_s = timeout_s
        self._opener = opener
        self._cancelled = False

    def probe_vision(self):
        import base64
        import io
        from PIL import Image
        from providers.custom import encode_test_png_b64
        image = Image.open(io.BytesIO(base64.b64decode(encode_test_png_b64())))
        output = io.BytesIO()
        image.save(output, format="JPEG")
        previous = self.tools_enabled
        self.tools_enabled = False
        try:
            response = self.ask([{"role": "user", "content": "Reply briefly if this image is visible."}],
                                screenshot_b64=base64.b64encode(output.getvalue()).decode())
            return bool(response.text.strip()) and response.tool_call is None
        except ProviderError:
            return False
        finally:
            self.tools_enabled = previous

    def cancel(self) -> None:
        self._cancelled = True

    def ask(
        self,
        messages: list[dict[str, Any]],
        *,
        screenshot_b64: str | None = None,
        controls_text: str = "",
    ) -> ProviderResponse:
        if self._cancelled:
            raise ProviderError("Request cancelled.")
        trimmed = strip_old_screenshots(messages)
        if screenshot_b64 or controls_text:
            parts: list[dict[str, Any]] = []
            if controls_text:
                parts.append({"type": "input_text", "text": controls_text})
            if screenshot_b64:
                parts.append({"type": "input_image", "image_url": f"data:image/jpeg;base64,{screenshot_b64}"})
            trimmed.append({"role": "user", "content": parts})

        payload = {"model": self.model, "store": False, "input": responses_input(trimmed),
                   "instructions": request_instructions(self.tools_enabled, self.custom_instructions), "parallel_tool_calls": False,
                   "tools": [{"type": "function", **desktop_function(), "strict": False}] if self.tools_enabled else [],
                   "stream": True}
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
        )
        open_fn = self._opener or (lambda r, timeout: open_no_redirect(r, timeout_s=timeout))
        try:
            with open_fn(req, self._timeout_s) as resp:
                raw = read_streaming_response(resp, on_preview=self.on_preview,
                                              is_cancelled=lambda: self._cancelled, responses=True)
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(friendly_error(self.display_name, scrub_text(str(exc)))) from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"Malformed JSON from OpenAI: {exc}") from exc

        text_parts: list[str] = []
        tool_call: ToolCall | None = None
        for item in data.get("output") or []:
            kind = item.get("type")
            if kind == "function_call":
                if data.get("status") != "completed" or item.get("status", "completed") != "completed":
                    raise ProviderError("Incomplete desktop tool call.")
                if tool_call is not None:
                    raise ProviderError("Refusing multiple tool calls per turn.")
                tool_call = ToolCall(
                    id=str(item.get("call_id") or ""),
                    name=str(item.get("name") or ""),
                    arguments=parse_tool_arguments(item.get("arguments") or "{}"),
                )
            elif kind == "message":
                for c in item.get("content") or []:
                    if c.get("type") == "output_text" and isinstance(c.get("text"), str):
                        text_parts.append(c["text"])
        full_text = "".join(text_parts) or str(data.get("output_text") or "")
        return ProviderResponse(
            text=full_text,
            tool_call=tool_call,
            finish_reason="tool_calls" if tool_call is not None else "stop",
            leaked_tool_markup=False if tool_call is not None else desktop_as_text(full_text),
            raw_meta={"store": False},
        )

