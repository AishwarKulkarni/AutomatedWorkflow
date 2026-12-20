"""Custom OpenAI-compatible gateway / Ollama adapter with URL checks and 64x32 vision probe."""

from __future__ import annotations

import base64
import ipaddress
import json
import urllib.parse
import urllib.error
import urllib.request
from typing import Any, Callable

from providers.desktop_tool import desktop_function, request_instructions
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
from providers.stream import open_no_redirect, parse_sse_chat_completions, read_streaming_response

# Minimal valid 64x32 red/blue PNG encoded once for vision capability probes
_PROBE_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAAAgCAIAAAAt/+nTAAAAT0lEQVR4nNXOAQ0AIBCAQJ7+nTWE"
    "+zmuAMxh17BbkDiJkziJkziJkziJkziJkziJkziJkziJkziJkziJkziJkziJkziJkziJkziJkzi"
    "JkziJkziJ8/fAqwvi8QI/9d5r1gAAAABJRU5ErkJggg=="
)


def is_private_or_loopback_host(hostname: str) -> bool:
    low = (hostname or "").lower().rstrip(".")
    if low in ("localhost", "127.0.0.1", "::1") or low.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(low)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def validate_gateway_url(base_url: str) -> tuple[str, bool]:
    """Validate custom gateway URL. Returns (normalized_url, warns_private_http)."""
    cleaned = (base_url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ProviderError("Gateway URL must start with https:// (or http:// on loopback/LAN).")
    if not parsed.hostname:
        raise ProviderError("Gateway URL is missing a hostname.")
    if parsed.username or parsed.password:
        raise ProviderError("Do not put usernames or passwords in the gateway URL.")
    if parsed.query or parsed.fragment:
        raise ProviderError("Gateway URL cannot contain query strings or fragments.")

    warns_private_http = False
    if parsed.scheme == "http":
        if not is_private_or_loopback_host(parsed.hostname):
            raise ProviderError("Remote gateway URLs must use HTTPS.")
        warns_private_http = parsed.hostname.lower() not in ("localhost", "127.0.0.1", "::1")
    return cleaned, warns_private_http


def is_ollama_cloud_model(model_info: dict[str, Any]) -> bool:
    """Reject Ollama models that silently proxy to a remote cloud host."""
    if model_info.get("remote_host") or model_info.get("remote_model"):
        return True
    name = str(model_info.get("name") or model_info.get("id") or "").lower()
    return name.endswith(":cloud") or "-cloud" in name


class CustomGatewayProvider(AIProvider):
    """OpenAI-compatible HTTP adapter for Ollama, LM Studio, vLLM, Azure, or custom servers."""

    provider_id = "custom"
    display_name = "Custom Server"
    supports_live_audio = False

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str | None = None,
        timeout_s: float = DEFAULT_REQUEST_TIMEOUT_S,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.base_url, self.warns_private_http = validate_gateway_url(base_url)
        self.model = model
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._opener = opener
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def _chat_endpoint(self) -> str:
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/chat/completions"
        return f"{self.base_url}/v1/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _send_json(self, url: str, body: dict[str, Any]) -> str:
        if self._cancelled:
            raise ProviderError("Request cancelled.")
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST", headers=self._headers())
        open_fn = self._opener or (lambda r, timeout: open_no_redirect(r, timeout_s=timeout))
        try:
            with open_fn(req, self._timeout_s) as resp:
                raw = read_streaming_response(resp, on_preview=self.on_preview,
                                              is_cancelled=lambda: self._cancelled)
                return raw
        except ProviderError:
            raise
        except urllib.error.HTTPError as exc:
            raise ProviderError(friendly_error(self.display_name, exc.code)) from None
        except Exception as exc:
            raise ProviderError(friendly_error(self.display_name, scrub_text(str(exc)))) from exc

    def probe_vision(self) -> bool:
        """Send a tiny 64x32 PNG probe to verify the configured server accepts image inputs."""
        body = {
            "model": self.model,
            "max_tokens": 16,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Reply ok if you can see this image."},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_PROBE_PNG_B64}"}},
                    ],
                }
            ],
        }
        try:
            raw = self._send_json(self._chat_endpoint(), body)
            data = json.loads(raw)
            choices = data.get("choices") or []
            message = choices[0].get("message") or {} if len(choices) == 1 else {}
            return bool(message.get("content")) and not message.get("tool_calls")
        except (ProviderError, ValueError, AttributeError, TypeError):
            return False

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
                parts.append({"type": "text", "text": controls_text})
            if screenshot_b64:
                parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{screenshot_b64}"}})
            trimmed.append({"role": "user", "content": parts})

        raw = self._send_json(
            self._chat_endpoint(),
            {"model": self.model, "messages": [{"role": "system", "content": request_instructions(self.tools_enabled, self.custom_instructions)}, *trimmed],
             "tools": [{"type": "function", "function": desktop_function()}] if self.tools_enabled else [],
             "stream": True},
        )
        if not raw.lstrip().startswith(("{", "[")):
            return parse_sse_chat_completions(raw)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"Malformed JSON from {self.display_name}: {exc}") from exc

        choices = data.get("choices") or []
        if len(choices) != 1:
            raise ProviderError(f"Expected exactly 1 choice from {self.display_name}.")
        msg = choices[0].get("message") or {}
        text = str(msg.get("content") or "")
        tcs = msg.get("tool_calls") or []
        if tcs:
            if choices[0].get("finish_reason") != "tool_calls":
                raise ProviderError("Incomplete desktop tool call.")
            if len(tcs) > 1:
                raise ProviderError("Refusing multiple tool calls per turn.")
            fn = tcs[0].get("function") or {}
            tc = ToolCall(
                id=str(tcs[0].get("id") or ""),
                name=str(fn.get("name") or ""),
                arguments=parse_tool_arguments(fn.get("arguments") or "{}"),
            )
            return ProviderResponse(text=text, tool_call=tc, finish_reason="tool_calls")
        return ProviderResponse(text=text, finish_reason="stop", leaked_tool_markup=desktop_as_text(text))


def encode_test_png_b64() -> str:
    return base64.b64encode(base64.b64decode(_PROBE_PNG_B64)).decode("ascii")

