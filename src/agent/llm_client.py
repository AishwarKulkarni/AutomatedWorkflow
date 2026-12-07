import json
import os
import time
from typing import Iterator, Tuple

import requests

from config import MISSING_API_KEY_ERROR, MISSING_MODEL_ERROR


class LLMClient:
    """Client for communicating with the Groq API."""

    MAX_RATE_LIMIT_RETRIES = 3
    RATE_LIMIT_RETRY_SECONDS = 2
    MAX_RETRY_DELAY_SECONDS = 30

    def __init__(self):
        self.api_key = os.getenv("GROQ_API_KEY")
        self.model = os.getenv("GROQ_MODEL", "").strip()
        self.api_url = "https://api.groq.com/openai/v1/chat/completions"

    def is_configured(self) -> bool:
        return bool(self.api_key and self.model)

    def configuration_error(self) -> str:
        if not self.api_key:
            return MISSING_API_KEY_ERROR
        if not self.model:
            return MISSING_MODEL_ERROR
        return ""

    def _build_headers(self) -> dict[str, str]:
        err = self.configuration_error()
        if err:
            raise ValueError(err)
        return {"Authorization": f"Bearer {self.api_key}"}

    def _post_request(
        self,
        messages: list[dict],
        stream: bool,
        timeout: int,
        tools: list[dict] | None = None,
    ) -> requests.Response:
        headers = self._build_headers()
        payload: dict = {"model": self.model, "messages": messages, "stream": stream}
        if tools is not None:
            payload["tools"] = tools
        return requests.post(self.api_url, headers=headers, json=payload, stream=stream, timeout=timeout)

    @staticmethod
    def _response_error(response: requests.Response) -> str:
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
        message = str(message)[:1000]

        details = [f"Groq API request failed (HTTP {response.status_code})."]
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

    def stream_chat(self, messages: list[dict], tools: list[dict], is_cancelled_func) -> Iterator[Tuple[str, dict]]:
        """
        Streams chat responses.
        Yields (chunk_text, tool_calls_dict) where tool_calls_dict is populated if any occur.
        """
        tool_calls: dict[int, dict] = {}

        for attempt in range(self.MAX_RATE_LIMIT_RETRIES + 1):
            if is_cancelled_func():
                return

            response = self._post_request(messages, stream=True, timeout=60, tools=tools)
            if response.status_code == 429 and attempt < self.MAX_RATE_LIMIT_RETRIES:
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after is not None else self.RATE_LIMIT_RETRY_SECONDS * (2 ** attempt)
                except (TypeError, ValueError):
                    delay = self.RATE_LIMIT_RETRY_SECONDS * (2 ** attempt)
                response.close()

                # Wait in short intervals so stopping Notch cancels a pending retry promptly.
                deadline = time.monotonic() + min(max(delay, 0), self.MAX_RETRY_DELAY_SECONDS)
                while not is_cancelled_func() and time.monotonic() < deadline:
                    time.sleep(min(0.2, deadline - time.monotonic()))
                if is_cancelled_func():
                    return
                continue

            try:
                if not response.ok:
                    raise RuntimeError(self._response_error(response))
                with response as r:
                    for line in r.iter_lines():
                        if is_cancelled_func():
                            break
                        if not line:
                            continue
                        line_str = line.decode("utf-8", errors="replace")
                        if not line_str.startswith("data: "):
                            continue
                        payload_str = line_str[6:]
                        if payload_str == "[DONE]":
                            break

                        try:
                            chunk_obj = json.loads(payload_str)
                            choices = chunk_obj.get("choices") or []
                            if not choices:
                                continue
                            delta = choices[0].get("delta") or {}

                            content_chunk = delta.get("content") or ""

                            raw_tool_calls = delta.get("tool_calls") or []
                            if isinstance(raw_tool_calls, list):
                                for tc in raw_tool_calls:
                                    if not isinstance(tc, dict):
                                        continue
                                    idx = tc.get("index", 0)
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

                            yield content_chunk, tool_calls
                        except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError):
                            pass
            finally:
                response.close()
            return

    def complete_chat(self, messages: list[dict], timeout: int = 10) -> str:
        """Executes a synchronous non-streaming chat completion for lightweight background tasks."""
        response = self._post_request(messages, stream=False, timeout=timeout)
        try:
            if not response.ok:
                raise RuntimeError(self._response_error(response))
            data = response.json()
            return data["choices"][0]["message"].get("content") or ""
        finally:
            response.close()
