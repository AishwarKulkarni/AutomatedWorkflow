"""Capability: Inspect numbered UIA elements and drive pattern-first, background, or paced input."""

from __future__ import annotations

from typing import Any

from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_list_ui_elements(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Inspecting UI elements...", "Reading")


def _status_act_element(args: dict[str, Any]) -> tuple[str, str]:
    eid = args.get("element_id", "")
    action = str(args.get("action") or "press").strip().lower()
    if action in ("type", "insert"):
        return (f"Typing into #{eid}...", "Typing")
    return (f"Acting on #{eid}...", "Clicking")


def _status_click(args: dict[str, Any]) -> tuple[str, str]:
    if args.get("element_id") is not None:
        return (f"Clicking #{args['element_id']}...", "Clicking")
    target = str(args.get("target") or "").strip()
    return (f"Clicking {target}..." if target else "Clicking on screen...", "Clicking")


def _status_scroll(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Scrolling...", "Scrolling")


def _status_drag(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Dragging...", "Dragging")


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


def _handle_act_element(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.act_element(
        element_id=int(args["element_id"]),
        action=str(args.get("action") or "press"),
        text=str(args.get("text") or ""),
        mode=str(args.get("mode") or "auto"),
    )


def _handle_click(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.click(
        target=args.get("target"),
        element_id=args.get("element_id"),
        x=args.get("x"),
        y=args.get("y"),
        button=str(args.get("button") or "left"),
        double=bool(args.get("double", False)),
        window=args.get("window"),
        mode=str(args.get("mode") or "auto"),
    )


def _handle_scroll(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.scroll(
        x=args.get("x"),
        y=args.get("y"),
        dx=int(args.get("dx", 0)),
        dy=int(args.get("dy", 0)),
        window=args.get("window"),
        mode=str(args.get("mode") or "auto"),
    )


def _handle_drag(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.drag(
        x1=int(args["x1"]),
        y1=int(args["y1"]),
        x2=int(args["x2"]),
        y2=int(args["y2"]),
        button=str(args.get("button") or "left"),
        steps=int(args.get("steps", 8)),
        window=args.get("window"),
    )


def _handle_type_text(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.type_text(
        text=str(args.get("text") or ""),
        window=args.get("window"),
        clear_first=bool(args.get("clear_first", False)),
        press_enter=bool(args.get("press_enter", False)),
        mode=str(args.get("mode") or "auto"),
    )


def _handle_press_keys(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return ctx.desktop.press_keys(
        keys=str(args.get("keys") or ""),
        window=args.get("window"),
        mode=str(args.get("mode") or "auto"),
    )


CAPABILITY = Capability(
    name="ui_interaction",
    description="Inspect numbered UI Automation controls and perform pattern-first, background, or paced Drive input.",
    prompt_hint=(
        "Prefer list_ui_elements followed by act_element(element_id=N, action='press'|'type'|'focus') "
        "to act without hijacking the mouse. Password fields are masked and never read. "
        "If act_element returns stale_target, re-run list_ui_elements. "
        "Use mode='background' for non-intrusive PostMessageW actions or mode='drive' for shortcuts/raw coordinates."
    ),
    tools=(
        CapabilityTool(
            name="list_ui_elements",
            description=(
                "Inspect visible Windows UI Automation controls as a numbered element table "
                "(#id role \"name\" @cx,cy) with dialog context. Password fields are masked by role and rect only."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "window": {
                        "type": "string",
                        "description": "Optional window target (defaults to active foreground window).",
                    },
                    "max_elements": {
                        "type": "integer",
                        "description": "Maximum number of elements to return (default 60, max 150).",
                    },
                },
            },
            handler=_handle_list_ui_elements,
            status_formatter=_status_list_ui_elements,
        ),
        CapabilityTool(
            name="act_element",
            description=(
                "Act on a numbered element from the latest list_ui_elements table using UIA patterns "
                "(Invoke, Toggle, Select, Expand, ValuePattern, LegacyIAccessible) without moving the cursor."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "element_id": {"type": "integer", "description": "Element number from list_ui_elements."},
                    "action": {
                        "type": "string",
                        "enum": ["press", "type", "focus"],
                        "description": "Action to perform (default 'press').",
                    },
                    "text": {"type": "string", "description": "Text to append when action='type'."},
                    "mode": {
                        "type": "string",
                        "enum": ["auto", "background", "drive"],
                        "description": "Execution mode ('auto'/'background' refuse focus steals; 'drive' allows focus).",
                    },
                },
                "required": ["element_id"],
            },
            handler=_handle_act_element,
            status_formatter=_status_act_element,
        ),
        CapabilityTool(
            name="click",
            description="Click a UI control by element_id, label, or screen coordinates (x, y).",
            parameters={
                "type": "object",
                "properties": {
                    "element_id": {"type": "integer", "description": "Optional numbered element ID from list_ui_elements."},
                    "target": {"type": "string", "description": "Visible control name/label (uses UIA pattern first)."},
                    "x": {"type": "integer", "description": "Screen X coordinate (optional if target/element_id is given)."},
                    "y": {"type": "integer", "description": "Screen Y coordinate (optional if target/element_id is given)."},
                    "button": {"type": "string", "enum": ["left", "right", "middle"], "description": "Mouse button (default 'left')."},
                    "double": {"type": "boolean", "description": "Whether to double-click (default false)."},
                    "window": {"type": "string", "description": "Optional window target."},
                    "mode": {"type": "string", "enum": ["auto", "background", "drive"], "description": "auto, background, or drive."},
                },
            },
            handler=_handle_click,
            status_formatter=_status_click,
        ),
        CapabilityTool(
            name="scroll",
            description="Scroll vertically or horizontally at (x, y) or the center of a target window.",
            parameters={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "Optional screen X coordinate."},
                    "y": {"type": "integer", "description": "Optional screen Y coordinate."},
                    "dx": {"type": "integer", "description": "Horizontal scroll lines (positive left, negative right)."},
                    "dy": {"type": "integer", "description": "Vertical scroll lines (positive up, negative down)."},
                    "window": {"type": "string", "description": "Optional target window."},
                    "mode": {"type": "string", "enum": ["auto", "background", "drive"]},
                },
            },
            handler=_handle_scroll,
            status_formatter=_status_scroll,
        ),
        CapabilityTool(
            name="drag",
            description="Drag the mouse smoothly from (x1, y1) to (x2, y2) with automatic held-button cleanup.",
            parameters={
                "type": "object",
                "properties": {
                    "x1": {"type": "integer"},
                    "y1": {"type": "integer"},
                    "x2": {"type": "integer"},
                    "y2": {"type": "integer"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "steps": {"type": "integer", "description": "Intermediate move steps (default 8)."},
                    "window": {"type": "string", "description": "Optional window to focus first."},
                },
                "required": ["x1", "y1", "x2", "y2"],
            },
            handler=_handle_drag,
            status_formatter=_status_drag,
        ),
        CapabilityTool(
            name="type_text",
            description=(
                "Type text using Background PostMessageW (with UIA delivery readback) or paced Drive SendInput "
                "(1 char / 15 ms, max 1000 chars)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to enter."},
                    "window": {"type": "string", "description": "Optional target window."},
                    "clear_first": {"type": "boolean", "description": "Select all and clear before typing (Drive mode)."},
                    "press_enter": {"type": "boolean", "description": "Press Enter after typing."},
                    "mode": {"type": "string", "enum": ["auto", "background", "drive"]},
                },
                "required": ["text"],
            },
            handler=_handle_type_text,
            status_formatter=_status_type_text,
        ),
        CapabilityTool(
            name="press_keys",
            description=(
                "Send a keyboard shortcut or key press using readable names (e.g. 'ctrl+s', 'ctrl+l', 'alt+tab', 'enter', 'esc'). "
                "Modifier shortcuts require Drive mode ('auto' or 'drive')."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "keys": {"type": "string", "description": "Key combination like 'ctrl+c', 'ctrl+shift+t', 'enter', 'f5'."},
                    "window": {"type": "string", "description": "Optional window to focus first."},
                    "mode": {"type": "string", "enum": ["auto", "background", "drive"]},
                },
                "required": ["keys"],
            },
            handler=_handle_press_keys,
            status_formatter=_status_press_keys,
        ),
    ),
)
