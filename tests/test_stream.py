from __future__ import annotations

import pytest

from providers.base import ProviderError, desktop_as_text, strip_old_screenshots
from providers.stream import MAX_RESPONSE_BYTES, parse_sse_chat_completions, read_capped_utf8


def test_read_capped_utf8_enforces_1mib_and_fatal_utf8():
    with pytest.raises(ProviderError, match="1 MiB"):
        read_capped_utf8([b"x" * (MAX_RESPONSE_BYTES + 1)])

    with pytest.raises(ProviderError, match="UTF-8"):
        read_capped_utf8([b"\xff\xfe"])

    assert read_capped_utf8([b"hello ", b"world"]) == "hello world"


def test_sse_parser_enforces_single_tool_call_and_finish_reason():
    sse_ok = "\n".join([
        'data: {"choices":[{"index":0,"delta":{"content":"Working..."}}]}',
        'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"desktop","arguments":"{\\"actions\\":[]}"}}]}}]}',
        'data: {"choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}',
        "data: [DONE]",
    ])
    resp = parse_sse_chat_completions(sse_ok)
    assert resp.finish_reason == "tool_calls"
    assert resp.tool_call is not None and resp.tool_call.name == "desktop"

    # Missing finish_reason must fail closed
    with pytest.raises(ProviderError, match="finish_reason"):
        parse_sse_chat_completions('data: {"choices":[{"index":0,"delta":{"content":"half"}}]}')

    # Multiple choices rejected
    with pytest.raises(ProviderError, match="multiple choices"):
        parse_sse_chat_completions('data: {"choices":[{"index":0,"delta":{}},{"index":1,"delta":{}}]}')


def test_desktop_as_text_and_screenshot_stripping():
    assert desktop_as_text('<tool_call>{"action":"click"}</tool_call>') is True
    assert desktop_as_text("I scrolled down for you.") is False

    msgs = [
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "old"}}]},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "new"}}]},
    ]
    trimmed = strip_old_screenshots(msgs)
    assert trimmed[0]["content"] == "[previous screenshot omitted]"
    assert trimmed[2]["content"][0]["image_url"]["url"] == "new"
