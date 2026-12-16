import json
import logging
import math
import os
import re
import time
from contextlib import contextmanager
from typing import Iterator, Tuple

import requests

from .providers import PROVIDERS


logger = logging.getLogger(__name__)
timing = logging.getLogger("notch.timing")


class ProviderRateLimitError(RuntimeError):
    def __init__(self, details: str, delay: float, provider_name: str = "Groq"):
        super().__init__(details)
        self.delay = delay
        self.provider_name = provider_name


class ProviderRequestError(RuntimeError):
    def __init__(self, details: str, provider_name: str = "Groq"):
        super().__init__(details)
        self.provider_name = provider_name


class ProviderTimeoutError(ProviderRequestError):
    pass


GroqRateLimitError = ProviderRateLimitError


def _gemini_tool_schema(value):
    """Convert nullable Notch parameters to Gemini's OpenAPI schema format."""
    if isinstance(value, list):
        return [_gemini_tool_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: _gemini_tool_schema(item) for key, item in value.items()}
    if result.get("type") == ["string", "null"]:
        result.update(type="string", nullable=True)
    return result


class LLMClient:
    """Streams OpenAI-compatible chat completions from the selected provider."""

    CONNECT_TIMEOUT_SECONDS = 15
    STREAM_READ_TIMEOUT_SECONDS = 180
    MAX_RATE_LIMIT_RETRIES = 3
    RATE_LIMIT_RETRY_SECONDS = 2
    RATE_LIMIT_WAIT_BUDGET_SECONDS = 5


    def __init__(self, provider_id: str = "groq", model: str | None = None):
        self.provider_id = provider_id
        self.provider = PROVIDERS[provider_id]
        self.api_key = self.provider.api_key()
        self.model = self.provider.configured_model() if model is None else model.strip()
        self.api_url = self.provider.api_url

    def is_configured(self) -> bool:
        return bool(self.api_key and self.model)

    def configuration_error(self) -> str:
        if not self.api_key:
            return f"No {self.provider.key_variable} set in .env"
        if not self.model:
            return f"Select a model in Settings or set {self.provider.model_variable} in .env"
        return ""

    def _build_headers(self) -> dict[str, str]:
        err = self.configuration_error()
        if err:
            raise ValueError(err)
        return {"Authorization": f"Bearer {self.api_key}"}

    def _gemini_reasoning_effort(self) -> str | None:
        """Select a bounded reasoning effort for Gemini models that default to high thinking."""
        configured = os.getenv("GEMINI_REASONING_EFFORT", "").strip().lower()
        if configured:
            return None if configured == "default" else configured
        if self.model.lower().startswith("gemini-4"):
            return "low"
        return None

    @contextmanager
    def _request_error_boundary(self, phase: str):
        try:
            yield
        except requests.exceptions.Timeout as exc:
            logger.warning("%s %s timed out (%s): %s", self.provider.name, phase, self.model, exc)
            raise ProviderTimeoutError(
                f"{self.provider.name} timed out {phase}.",
                self.provider.name,
            ) from exc
        except requests.exceptions.RequestException as exc:
            logger.warning("%s %s failed (%s): %s", self.provider.name, phase, self.model, self._redact(exc))
            raise ProviderRequestError(
                f"{self.provider.name} lost the connection {phase}.",
                self.provider.name,
            ) from exc

    def _post_request(
        self,
        messages: list[dict],
        stream: bool,
        timeout: int | float | tuple[int | float, int | float],
        tools: list[dict] | None = None,
    ) -> requests.Response:
        headers = self._build_headers()
        payload: dict = {"model": self.model, "messages": messages, "stream": stream}
        if self.provider_id == "gemini":
            if effort := self._gemini_reasoning_effort():
                payload["reasoning_effort"] = effort
        if tools:
            payload["tools"] = _gemini_tool_schema(tools) if self.provider_id == "gemini" else tools
            if self.provider_id == "openrouter":
                payload["provider"] = {"require_parameters": True}
        logger.debug(
            "POST %s (provider=%s model=%s stream=%s messages=%d tools=%d)",
            self.api_url,
            self.provider_id,
            self.model,
            stream,
            len(messages),
            len(tools) if tools else 0,
        )
        started = time.perf_counter()
        try:
            resp = requests.post(self.api_url, headers=headers, json=payload, stream=stream, timeout=timeout)
            logger.debug("HTTP %s from %s (%s)", resp.status_code, self.provider.name, self.model)
            return resp
        finally:
            timing.info(
                "%s %s HTTP request took %.0f ms",
                self.provider.name,
                "streaming" if stream else "non-streaming",
                (time.perf_counter() - started) * 1000,
            )

    def _response_error(self, response: requests.Response) -> str:
        """Build a useful, credential-safe error from an API response."""
        message = ""
        try:
            error_body = response.json().get("error", {})
            if isinstance(error_body, dict):
                message = error_body.get("message", "")
            elif error_body:
                message = str(error_body)
        except (ValueError, AttributeError):
            message = response.text.strip()
        message = self._redact(message)

        details = [f"{self.provider.name} API request failed (HTTP {response.status_code})."]
        if message:
            details.append(str(message))

        header_names = (
            "retry-after",
            "x-ratelimit-limit-requests",
            "x-ratelimit-remaining-requests",
            "x-ratelimit-reset-requests",
            "x-ratelimit-limit-tokens",
            "x-ratelimit-remaining-tokens",
            "x-ratelimit-reset-tokens",
        )
        rate_details = [f"{name}: {response.headers[name]}" for name in header_names if name in response.headers]
        if rate_details:
            details.append("Rate-limit details: " + "; ".join(rate_details))
        return "\n".join(details)

    def _redact(self, message: object) -> str:
        text = str(message)
        return (text.replace(self.api_key, "[redacted]") if self.api_key else text)[:1000]

    def stream_chat(self, messages: list[dict], tools: list[dict], is_cancelled_func) -> Iterator[Tuple[str, dict]]:
        """
        Streams chat responses.
        Yields (chunk_text, tool_calls_dict) where tool_calls_dict is populated if any occur.
        """
        tool_calls: dict[int, dict] = {}
        reasoning_details: dict[int, dict] = {}
        retry_wait_remaining = self.RATE_LIMIT_WAIT_BUDGET_SECONDS

        for attempt in range(self.MAX_RATE_LIMIT_RETRIES + 1):
            if is_cancelled_func():
                return

            with self._request_error_boundary("before responding"):
                response = self._post_request(
                    messages,
                    stream=True,
                    timeout=(self.CONNECT_TIMEOUT_SECONDS, self.STREAM_READ_TIMEOUT_SECONDS),
                    tools=tools,
                )
            if response.status_code == 429:
                with response:
                    details = self._response_error(response)
                    try:
                        delay = float(response.headers.get("Retry-After", "nan"))
                    except (TypeError, ValueError):
                        delay = math.nan

                # Groq's error message can give a more precise quota reset than the header.
                wait = re.search(r"try again in ((?:\d+(?:\.\d+)?[hms]\s*)+)", details, re.IGNORECASE)
                if wait:
                    unit_seconds = {"h": 3600, "m": 60, "s": 1}
                    reported_delay = sum(
                        float(value) * unit_seconds[unit]
                        for value, unit in re.findall(r"(\d+(?:\.\d+)?)([hms])", wait[1].lower())
                    )
                    delay = max(reported_delay, delay) if math.isfinite(delay) else reported_delay
                if not math.isfinite(delay) or delay < 0:
                    delay = self.RATE_LIMIT_RETRY_SECONDS * (2 ** attempt)

                retry = attempt < self.MAX_RATE_LIMIT_RETRIES and delay <= retry_wait_remaining
                timing.info("%s HTTP 429 on attempt %d, retry delay %.1f s, retrying=%s",
                            self.provider.name, attempt + 1, delay, retry)
                if is_cancelled_func():
                    return
                if not retry:
                    raise ProviderRateLimitError(details, delay, self.provider.name)

                # Wait in short intervals so stopping Notch cancels a pending retry promptly.
                retry_wait_remaining -= delay
                deadline = time.monotonic() + delay
                while not is_cancelled_func() and (remaining := deadline - time.monotonic()) > 0:
                    time.sleep(min(0.2, remaining))
                if is_cancelled_func():
                    return
                continue

            try:
                if not response.ok:
                    err_msg = self._response_error(response)
                    logger.error("LLM stream HTTP error: %s", err_msg)
                    raise RuntimeError(err_msg)
                with response as r:
                    with self._request_error_boundary("while streaming"):
                        for line in r.iter_lines():
                            if is_cancelled_func():
                                break
                            if not line:
                                continue
                            line_str = line.decode("utf-8", errors="replace")
                            if not line_str.startswith("data:"):
                                continue
                            payload_str = line_str[5:].lstrip()
                            if payload_str == "[DONE]":
                                break

                            try:
                                chunk_obj = json.loads(payload_str)
                                if error := chunk_obj.get("error"):
                                    message = error.get("message", "") if isinstance(error, dict) else error
                                    raise RuntimeError(f"{self.provider.name} stream failed. {self._redact(message)}")
                                choices = chunk_obj.get("choices") or []
                                if not choices:
                                    continue
                                delta = choices[0].get("delta") or {}

                                content_chunk = delta.get("content") or ""
                                if self.provider_id == "openrouter":
                                    self._collect_reasoning(reasoning_details, delta.get("reasoning_details") or [])
                                raw_tool_calls = delta.get("tool_calls") or []
                                if isinstance(raw_tool_calls, list):
                                    for position, tc in enumerate(raw_tool_calls):
                                        if not isinstance(tc, dict):
                                            continue
                                        idx = tc.get("index")
                                        if idx is None:
                                            idx = position
                                            if self.provider_id == "gemini" and (call_id := tc.get("id")):
                                                # Gemini can emit full calls in separate chunks without indexes.
                                                idx = next(
                                                    (key for key, call in tool_calls.items() if call["id"] == call_id),
                                                    max(tool_calls, default=-1) + 1,
                                                )
                                        fn_info = tc.get("function") or {}
                                        if idx not in tool_calls:
                                            tool_calls[idx] = {
                                                "id": tc.get("id"),
                                                "name": fn_info.get("name") or "",
                                                "arguments": "",
                                            }
                                        else:
                                            if tc.get("id"):
                                                tool_calls[idx]["id"] = tc["id"]
                                            if fn_info.get("name"):
                                                tool_calls[idx]["name"] = fn_info["name"]

                                        arg_chunk = fn_info.get("arguments")
                                        if isinstance(arg_chunk, str) and arg_chunk:
                                            tool_calls[idx]["arguments"] += arg_chunk
                                        if self.provider_id == "gemini" and tc.get("extra_content"):
                                            tool_calls[idx]["extra_content"] = tc["extra_content"]

                                yield content_chunk, tool_calls
                            except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError):
                                pass
                    if tool_calls and reasoning_details and not is_cancelled_func():
                        # These fragments belong to the whole assistant message.
                        tool_calls[min(tool_calls)]["reasoning_details"] = [
                            detail for _, detail in sorted(reasoning_details.items())
                        ]
                        yield "", tool_calls
            finally:
                response.close()
            return

    @staticmethod
    def _collect_reasoning(details: dict[int, dict], fragments: list[dict]) -> None:
        for position, fragment in enumerate(fragments):
            index = fragment.get("index")
            detail = details.setdefault(position if index is None else index, {})
            for field, value in fragment.items():
                if field in ("text", "summary", "data") and isinstance(value, str):
                    detail[field] = detail.get(field, "") + value
                elif value is not None:
                    detail[field] = value

    def complete_chat(self, messages: list[dict], timeout: int | tuple[int | float, int | float] = 15) -> str:
        """Executes a synchronous non-streaming chat completion for lightweight background tasks."""
        with self._request_error_boundary("before responding"):
            response = self._post_request(messages, stream=False, timeout=timeout)
        try:
            with self._request_error_boundary("while reading the response"):
                if not response.ok:
                    err_msg = self._response_error(response)
                    logger.error("LLM complete_chat HTTP error: %s", err_msg)
                    raise RuntimeError(err_msg)
                data = response.json()
                return data["choices"][0]["message"].get("content") or ""
        finally:
            response.close()
