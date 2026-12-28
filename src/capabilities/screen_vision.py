"""Capability: Capture on-demand window or desktop screenshots for vision inspection."""

from __future__ import annotations

from typing import Any

from capabilities.base import Capability, CapabilityContext, CapabilityTool, ToolResult


def _status_capture_screen(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Taking screenshot...", "Looking")


def _handle_capture_screen(args: dict[str, Any], ctx: CapabilityContext) -> ToolResult | dict[str, Any]:
    res = ctx.capture_screen_fn(target=args.get("target"), region=args.get("region"))
    if res.get("success") and res.get("image_b64"):
        b64 = str(res["image_b64"])
        meta = {
            "success": True,
            "width": res.get("width"),
            "height": res.get("height"),
            "target": res.get("target"),
            "region": res.get("region"),
            "changed": res.get("changed"),
            "changed_rect": res.get("changed_rect"),
            "masked_vaults": res.get("masked_vaults", 0),
            "note": "Screenshot image attached in the next user message.",
        }
        return ToolResult(payload=meta, image_b64=b64)
    return res


CAPABILITY = Capability(
    name="screen_vision",
    description="Capture compressed JPEG screenshots of windows or the desktop for visual inspection.",
    tools=(
        CapabilityTool(
            name="capture_screen",
            description="Capture a compressed screenshot of the active window, a specific window, or the full screen ('screen').",
            parameters={
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Optional window name/process, 'active' (default), or 'screen' for full desktop.",
                    },
                    "region": {
                        "type": "string",
                        "description": "Optional crop region like 'right:35%', 'top:25%', or '[x, y, w, h]'.",
                    },
                },
            },
            handler=_handle_capture_screen,
            status_formatter=_status_capture_screen,
        ),
    ),
)
