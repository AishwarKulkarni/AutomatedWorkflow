"""Capability: Inspect UI Automation controls and drive mouse/keyboard input."""

from __future__ import annotations

from typing import Any

from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_list_ui_elements(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Inspecting UI elements...", "Reading")


def _status_click(args: dict[str, Any]) -> tuple[str, str]:
    target = str(args.get("target") or "").strip()
    return (f"Clicking {target}..." if target else "Clicking on screen...", "Clicking")


def _status_type_text(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Typing text...", "Typing")


def _status_press_keys(args: dict[str, Any]) -> tuple[str, str]:
    keys = str(args.get("keys") or "keys").strip()
    return (f"Pressing {keys}...", "Pressing")


def _handle_list_ui_elements(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.list_ui_elements(
        window=args.get("window"),
        max_elements=int(args.get("max_elements", 60)),
    )


def _handle_click(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.click(
        target=args.get("target"),
        x=args.get("x"),
        y=args.get("y"),
        button=str(args.get("button") or "left"),
        double=bool(args.get("double", False)),
        window=args.get("window"),
    )


def _handle_type_text(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.type_text(
        text=str(args.get("text") or ""),
        window=args.get("window"),
        clear_first=bool(args.get("clear_first", False)),
        press_enter=bool(args.get("press_enter", False)),
    )


def _handle_press_keys(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.press_keys(
        keys=str(args.get("keys") or ""),
        window=args.get("window"),
    )


CAPABILITY = Capability(
    name="ui_interaction",
    description="Inspect visible UI Automation controls and perform mouse clicks, typing, and keyboard shortcuts.",
    tools=(
        CapabilityTool(
            name="list_ui_elements",
            description="Inspect visible Windows UI Automation controls (buttons, inputs, tabs, links, text) and their center coordinates.",
            parameters={
                "type": "object",
                "properties": {
                    "window": {
                        "type": "string",
                        "description": "Optional window target (defaults to active foreground window).",
                    },
                    "max_elements": {
                        "type": "integer",
                        "description": "Maximum number of elements to return (default 60).",
                    },
                },
            },
            handler=_handle_list_ui_elements,
            status_formatter=_status_list_ui_elements,
        ),
        CapabilityTool(
            name="click",
            description="Click a UI control by label or click at screen coordinates (x, y).",
            parameters={
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Visible control name/label to click (via UI Automation).",
                    },
                    "x": {"type": "integer", "description": "Screen X coordinate (optional if target is given)."},
                    "y": {"type": "integer", "description": "Screen Y coordinate (optional if target is given)."},
                    "button": {
                        "type": "string",
                        "enum": ["left", "right", "middle"],
                        "description": "Mouse button (default 'left').",
                    },
                    "double": {"type": "boolean", "description": "Whether to double-click (default false)."},
                    "window": {"type": "string", "description": "Optional window to focus before clicking."},
                },
            },
            handler=_handle_click,
            status_formatter=_status_click,
        ),
        CapabilityTool(
            name="type_text",
            description="Type text into the focused window (or a specified window).",
            parameters={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to enter."},
                    "window": {"type": "string", "description": "Optional window to focus before typing."},
                    "clear_first": {"type": "boolean", "description": "Select all and clear before typing."},
                    "press_enter": {"type": "boolean", "description": "Press Enter after typing."},
                },
                "required": ["text"],
            },
            handler=_handle_type_text,
            status_formatter=_status_type_text,
        ),
        CapabilityTool(
            name="press_keys",
            description="Send a keyboard shortcut or key press using readable names (e.g. 'ctrl+s', 'ctrl+l', 'alt+tab', 'enter', 'esc').",
            parameters={
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "string",
                        "description": "Key combination like 'ctrl+c', 'ctrl+shift+t', 'enter', 'f5'.",
                    },
                    "window": {"type": "string", "description": "Optional window to focus first."},
                },
                "required": ["keys"],
            },
            handler=_handle_press_keys,
            status_formatter=_status_press_keys,
        ),
    ),
)
