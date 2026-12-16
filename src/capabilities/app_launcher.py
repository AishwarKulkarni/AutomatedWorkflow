"""Capability: Launch or focus Windows applications."""

from __future__ import annotations

from typing import Any

from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_open_app(args: dict[str, Any]) -> tuple[str, str]:
    app = str(args.get("app_name") or "app").strip()
    return (f"Opening {app}...", "Opening")


def _handle_open_app(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.open_app(
        app_name=str(args.get("app_name") or ""),
        focus_existing=bool(args.get("focus_existing", True)),
    )


CAPABILITY = Capability(
    name="app_launcher",
    description="Launch or focus any Windows application by name or executable.",
    tools=(
        CapabilityTool(
            name="open_app",
            description="Open a Windows application by name or executable, or focus it if already running.",
            parameters={
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Application name or executable (e.g. 'brave', 'notepad', 'calculator', 'vscode').",
                    },
                    "focus_existing": {
                        "type": "boolean",
                        "description": "If true (default), focuses an already open window instead of launching a duplicate.",
                    },
                },
                "required": ["app_name"],
            },
            handler=_handle_open_app,
            status_formatter=_status_open_app,
        ),
    ),
)
