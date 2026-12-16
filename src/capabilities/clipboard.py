"""Capability: Read and write plain text on the Windows clipboard."""

from __future__ import annotations

from typing import Any

from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_clipboard(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Accessing clipboard...", "Copying")


def _handle_clipboard(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.clipboard(
        action=str(args.get("action") or "get"),
        text=args.get("text"),
    )


CAPABILITY = Capability(
    name="clipboard",
    description="Get or set plain text on the Windows clipboard.",
    tools=(
        CapabilityTool(
            name="clipboard",
            description="Read or write plain text on the Windows clipboard.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["get", "set"]},
                    "text": {"type": "string", "description": "Text to copy when action is 'set'."},
                },
                "required": ["action"],
            },
            handler=_handle_clipboard,
            status_formatter=_status_clipboard,
        ),
    ),
)
