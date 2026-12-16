"""Capability: Open URLs and perform web searches in the user's real browser."""

from __future__ import annotations

from typing import Any

from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_open_url(args: dict[str, Any]) -> tuple[str, str]:
    url = str(args.get("url") or "").lower()
    if any(token in url for token in ("search?", "duckduckgo.com/?q=", "youtube.com/results")):
        return ("Searching in browser...", "Searching")
    return ("Opening webpage...", "Opening")


def _handle_open_url(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.open_url(url=str(args.get("url") or ""))


CAPABILITY = Capability(
    name="web_browser",
    description="Open URLs and run searches in the user's default web browser.",
    tools=(
        CapabilityTool(
            name="open_url",
            description=(
                "Open a URL in the user's default web browser. Use this for web searches "
                "(e.g. 'https://www.google.com/search?q=...') or navigating directly to a website."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The http:// or https:// URL to open.",
                    },
                },
                "required": ["url"],
            },
            handler=_handle_open_url,
            status_formatter=_status_open_url,
        ),
    ),
)
