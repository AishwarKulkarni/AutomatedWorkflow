"""Capability: Discover and focus open desktop windows."""

from __future__ import annotations

from typing import Any

from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_list_windows(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Checking open windows...", "Checking")


def _status_focus_window(args: dict[str, Any]) -> tuple[str, str]:
    target = str(args.get("target") or "window").strip()
    return (f"Focusing {target}...", "Focusing")


def _handle_list_windows(_args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.list_windows()


def _handle_focus_window(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.focus_window(target=args.get("target", ""))


CAPABILITY = Capability(
    name="window_management",
    description="List visible desktop windows and bring a target window to the foreground.",
    tools=(
        CapabilityTool(
            name="list_windows",
            description=(
                "List visible open application windows with hwnd, title, process name, PID, "
                "process start_time (for safe identity pinning), and active state."
            ),
            parameters={
                "type": "object",
                "properties": {},
            },
            handler=_handle_list_windows,
            status_formatter=_status_list_windows,
        ),
        CapabilityTool(
            name="focus_window",
            description="Bring an open window to the foreground by title substring, process name, app name, or hwnd.",
            parameters={
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Window title, process name (e.g. 'brave.exe'), app name, or numeric hwnd.",
                    },
                },
                "required": ["target"],
            },
            handler=_handle_focus_window,
            status_formatter=_status_focus_window,
        ),
    ),
)
