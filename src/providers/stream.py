"""Hardened 1 MiB-capped SSE & JSON response reader with strict single tool-call commit."""

from __future__ import annotations

import json
import urllib.request
from typing import Iterable

from providers.base import ProviderError, ProviderResponse, ToolCall, desktop_as_text, parse_tool_arguments

MAX_RESPONSE_BYTES = 1024 * 1024  # 1 MiB hard cap


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderError("Refusing unexpected redirect from AI provider.")


def open_no_redirect(req: urllib.request.Request, *, timeout_s: float = 90.0):
    opener = urllib.request.build_opener(_RejectRedirects())
    return opener.open(req, timeout=timeout_s)


def read_capped_utf8(chunks: Iterable[bytes], *, max_bytes: int = MAX_RESPONSE_BYTES) -> str:
    """Read byte chunks up to 1 MiB and decode strictly as UTF-8."""
    total = 0
    buf = bytearray()
    for chunk in chunks:
        total += len(chunk)
        if total > max_bytes:
            raise ProviderError("Provider response exceeded the 1 MiB safety limit.")
        buf.extend(chunk)
    try:
        return buf.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ProviderError("Provider returned invalid UTF-8 data.") from exc


def parse_sse_chat_completions(raw_text: str) -> ProviderResponse:
    """Parse SSE chat-completions stream enforcing single choice, single tool call, and finish_reason."""
    text_parts: list[str] = []
    tool_id = ""
    tool_name = ""
    tool_args_parts: list[str] = []
    finish_reason: str | None = None

    for line in raw_text.splitlines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            event = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"Invalid SSE JSON frame: {exc}") from exc

        choices = event.get("choices")
        if not isinstance(choices, list) or len(choices) == 0:
            continue
        if len(choices) > 1:
            raise ProviderError("Refusing multiple choices from AI provider.")
        choice = choices[0]
        if choice.get("index", 0) != 0:
            raise ProviderError("Unexpected non-zero choice index.")

        fr = choice.get("finish_reason")
        if fr is not None:
            finish_reason = str(fr)

        delta = choice.get("delta") or {}
        content = delta.get("content")
        if isinstance(content, str):
            text_parts.append(content)

        tool_calls = delta.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            if len(tool_calls) > 1:
                raise ProviderError("Refusing more than one tool call per turn.")
            tc = tool_calls[0]
            if tc.get("index", 0) != 0:
                raise ProviderError("Refusing non-zero tool call index.")
            if tc.get("id"):
                tool_id = str(tc["id"])
            fn = tc.get("function") or {}
            if fn.get("name"):
                tool_name = str(fn["name"])
            if fn.get("arguments"):
                tool_args_parts.append(str(fn["arguments"]))

    if finish_reason not in ("stop", "tool_calls"):
        raise ProviderError(f"Stream did not commit cleanly (finish_reason={finish_reason!r}).")

    full_text = "".join(text_parts)
    if finish_reason == "tool_calls":
        if not tool_name:
            raise ProviderError("Tool call finish_reason received without a tool name.")
        tc_obj = ToolCall(
            id=tool_id or "",
            name=tool_name,
            arguments=parse_tool_arguments("".join(tool_args_parts)),
        )
        return ProviderResponse(text=full_text, tool_call=tc_obj, finish_reason="tool_calls")

    return ProviderResponse(
        text=full_text,
        finish_reason="stop",
        leaked_tool_markup=desktop_as_text(full_text),
    )

def read_streaming_response(response, *, on_preview, is_cancelled, responses=False):
    """Display bounded text deltas while retaining the complete response for validation."""
    import codecs
    from core.secrets import scrub_text

    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    fragments = []
    pending = ""
    event_lines = []
    text = ""
    completed = None
    streaming = None
    total = 0
    read = getattr(response, "read1", response.read)

    def event(lines):
        nonlocal text, completed
        payload = "\n".join(line[5:].lstrip() for line in lines if line.startswith("data:"))
        if not payload or payload == "[DONE]":
            return
        try:
            data = json.loads(payload)
        except ValueError:
            raise ProviderError("Invalid stream event.") from None
        if responses:
            kind = data.get("type")
            if kind in ("error", "response.failed", "response.incomplete"):
                raise ProviderError("The provider did not complete the reply.")
            if kind == "response.output_text.delta":
                text += data.get("delta", "")
            if kind == "response.completed":
                completed = data.get("response")
                if not isinstance(completed, dict) or completed.get("status") != "completed":
                    raise ProviderError("The provider did not complete the reply.")
        else:
            choices = data.get("choices") or []
            if len(choices) > 1 or (choices and choices[0].get("index", 0) != 0):
                raise ProviderError("Unexpected stream choice.")
            if choices:
                text += choices[0].get("delta", {}).get("content") or ""
        if text and not desktop_as_text(text):
            on_preview(scrub_text(text))

    try:
        while True:
            if is_cancelled():
                raise ProviderError("Request cancelled.")
            chunk = read(4096)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                raise ProviderError("Provider response exceeded the 1 MiB safety limit.")
            value = decoder.decode(chunk)
            fragments.append(value)
            pending += value
            if streaming is None and pending.strip():
                streaming = not pending.lstrip().startswith(("{", "["))
            if streaming:
                while "\n" in pending:
                    line, pending = pending.split("\n", 1)
                    line = line.rstrip("\r")
                    if line:
                        event_lines.append(line)
                    else:
                        event(event_lines)
                        event_lines = []
        decoder.decode(b"", final=True)
    except UnicodeError:
        raise ProviderError("Provider returned invalid UTF-8 data.") from None
    if is_cancelled():
        raise ProviderError("Request cancelled.")
    if streaming:
        if pending.strip() or event_lines:
            raise ProviderError("Stream ended during an event.")
        if responses:
            if completed is None:
                raise ProviderError("Stream ended before completion.")
            return json.dumps(completed)
    return "".join(fragments)
