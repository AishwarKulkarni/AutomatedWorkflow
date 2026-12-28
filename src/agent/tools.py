"""Compatibility facade over the plug-and-play CapabilityRegistry."""

from __future__ import annotations

from typing import Any

from capabilities.registry import get_default_registry

TOOL_OPEN_APP = "open_app"
TOOL_OPEN_URL = "open_url"
TOOL_LIST_WINDOWS = "list_windows"
TOOL_FOCUS_WINDOW = "focus_window"
TOOL_LIST_UI_ELEMENTS = "list_ui_elements"
TOOL_ACT_ELEMENT = "act_element"
TOOL_CLICK = "click"
TOOL_SCROLL = "scroll"
TOOL_DRAG = "drag"
TOOL_TYPE_TEXT = "type_text"
TOOL_PRESS_KEYS = "press_keys"
TOOL_CAPTURE_SCREEN = "capture_screen"
TOOL_CLIPBOARD = "clipboard"
TOOL_READ_FILE = "read_file"
TOOL_WRITE_FILE = "write_file"
TOOL_RUN_COMMAND = "run_command"


def get_agent_tools() -> list[dict[str, Any]]:
    """Return active OpenAI-compatible tool schemas from the default registry."""
    return get_default_registry().get_tool_schemas()


def get_guarded_tools() -> frozenset[str]:
    """Return active guarded tool names from the default registry."""
    return get_default_registry().guarded_tool_names()


AGENT_TOOLS = get_agent_tools()
GUARDED_TOOLS = get_guarded_tools()


def format_tool_status(tool_name: str, args: dict[str, Any] | None = None) -> tuple[str, str]:
    """Return (expanded_textfield_status, collapsed_one_word_status) for a tool call."""
    return get_default_registry().format_status(tool_name, args)


def describe_guarded_action(tool_name: str, args: dict[str, Any]) -> str:
    """Build a plain-text description of a pending Guarded Action for spoken/UI approval."""
    return get_default_registry().describe_guarded_action(tool_name, args)
