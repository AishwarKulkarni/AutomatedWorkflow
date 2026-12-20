"""Common AI provider contract, 20-round cap, screenshot stripping, and desktopAsText guard."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

MAX_TOOL_ROUNDS = 20
DEFAULT_REQUEST_TIMEOUT_S = 90.0

_LEAKED_TOOL_RE = re.compile(
    r"(?:<tool_call>|\"action\"\s*:\s*\"(?:click|type|press|scroll|open|record)\")",
    re.IGNORECASE,
)


def desktop_as_text(content: str) -> bool:
    """Detect raw JSON or <tool_call> leaked into assistant prose without executing it."""
    if not content:
        return False
    return bool(_LEAKED_TOOL_RE.search(content))


def strip_old_screenshots(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only the most recent screenshot image block in multi-round tool-loop history."""
    last_img_idx = -1
    for idx, msg in enumerate(messages):
        content = msg.get("content")
        if isinstance(content, list) and any(
            isinstance(part, dict) and part.get("type") in ("image_url", "input_image")
            for part in content
        ):
            last_img_idx = idx

    if last_img_idx <= 0:
        return list(messages)

    trimmed: list[dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        content = msg.get("content")
        if idx < last_img_idx and isinstance(content, list):
            new_parts = [
                part for part in content
                if not (isinstance(part, dict) and part.get("type") in ("image_url", "input_image"))
            ]
            trimmed.append({**msg, "content": new_parts or "[previous screenshot omitted]"})
        else:
            trimmed.append(msg)
    return trimmed


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ProviderResponse:
    text: str = ""
    tool_call: ToolCall | None = None
    finish_reason: str = "stop"
    leaked_tool_markup: bool = False
    raw_meta: dict[str, Any] = field(default_factory=dict)


class ProviderError(RuntimeError):
    """Scrubbed, user-safe provider error."""


class AIProvider(ABC):
    """Common interface implemented by every Notch AI provider adapter."""

    provider_id: str = ""
    display_name: str = ""
    supports_live_audio: bool = False
    tools_enabled: bool = True
    custom_instructions: str = ""
    on_preview = staticmethod(lambda text: None)

    @abstractmethod
    def ask(
        self,
        messages: list[dict[str, Any]],
        *,
        screenshot_b64: str | None = None,
        controls_text: str = "",
    ) -> ProviderResponse: ...

    def cancel(self) -> None:
        """Cancel any in-flight HTTP or WebSocket request."""
        return None


def parse_tool_arguments(raw_args: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    try:
        parsed = json.loads(raw_args or "{}")
    except json.JSONDecodeError as exc:
        raise ProviderError(f"Malformed tool call JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ProviderError("Tool call arguments must be a JSON object.")
    return parsed
