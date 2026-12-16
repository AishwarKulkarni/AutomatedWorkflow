"""Canonical OpenAI-compatible tool specifications and UI status metadata for Notch."""

from __future__ import annotations

from typing import Any

TOOL_OPEN_APP = "open_app"
TOOL_OPEN_URL = "open_url"
TOOL_LIST_WINDOWS = "list_windows"
TOOL_FOCUS_WINDOW = "focus_window"
TOOL_LIST_UI_ELEMENTS = "list_ui_elements"
TOOL_CLICK = "click"
TOOL_TYPE_TEXT = "type_text"
TOOL_PRESS_KEYS = "press_keys"
TOOL_CAPTURE_SCREEN = "capture_screen"
TOOL_CLIPBOARD = "clipboard"
TOOL_READ_FILE = "read_file"
TOOL_WRITE_FILE = "write_file"
TOOL_RUN_COMMAND = "run_command"

GUARDED_TOOLS = frozenset({TOOL_RUN_COMMAND, TOOL_WRITE_FILE})

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": TOOL_OPEN_APP,
            "description": "Open a Windows application by name or executable, or focus it if already running.",
            "parameters": {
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
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_OPEN_URL,
            "description": (
                "Open a URL in the user's default web browser. Use this for web searches "
                "(e.g. 'https://www.google.com/search?q=...') or navigating directly to a website."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The http:// or https:// URL to open.",
                    },
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_LIST_WINDOWS,
            "description": "List visible open application windows with their window handle (hwnd), title, process name, and active state.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_FOCUS_WINDOW,
            "description": "Bring an open window to the foreground by title substring, process name, app name, or hwnd.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Window title, process name (e.g. 'brave.exe'), app name, or numeric hwnd.",
                    },
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_LIST_UI_ELEMENTS,
            "description": "Inspect visible Windows UI Automation controls (buttons, inputs, tabs, links, text) and their center coordinates.",
            "parameters": {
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
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_CLICK,
            "description": "Click a UI control by label or click at screen coordinates (x, y).",
            "parameters": {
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
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_TYPE_TEXT,
            "description": "Type text into the focused window (or a specified window).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to enter."},
                    "window": {"type": "string", "description": "Optional window to focus before typing."},
                    "clear_first": {"type": "boolean", "description": "Select all and clear before typing."},
                    "press_enter": {"type": "boolean", "description": "Press Enter after typing."},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_PRESS_KEYS,
            "description": "Send a keyboard shortcut or key press using readable names (e.g. 'ctrl+s', 'ctrl+l', 'alt+tab', 'enter', 'esc').",
            "parameters": {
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
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_CAPTURE_SCREEN,
            "description": "Capture a compressed screenshot of the active window, a specific window, or the full screen ('screen').",
            "parameters": {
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
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_CLIPBOARD,
            "description": "Read or write plain text on the Windows clipboard.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["get", "set"]},
                    "text": {"type": "string", "description": "Text to copy when action is 'set'."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_READ_FILE,
            "description": "Read lines from a local text file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to read."},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                    "max_lines": {"type": "integer", "description": "Max lines to read (default 200)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_WRITE_FILE,
            "description": "Write or append text to a local file. Guarded Action: pauses for user approval before executing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to write."},
                    "content": {"type": "string", "description": "Text content to write."},
                    "append": {"type": "boolean", "description": "Append instead of overwriting (default false)."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_RUN_COMMAND,
            "description": "Run a PowerShell command on Windows. Guarded Action: pauses for user approval before executing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "PowerShell command to execute."},
                    "cwd": {"type": "string", "description": "Optional working directory."},
                    "timeout": {"type": "integer", "description": "Timeout in seconds (default 30, max 120)."},
                },
                "required": ["command"],
            },
        },
    },
]


def format_tool_status(tool_name: str, args: dict[str, Any] | None = None) -> tuple[str, str]:
    """Return (expanded_textfield_status, collapsed_one_word_status) for a tool call."""
    args = args or {}
    if tool_name == TOOL_OPEN_APP:
        app = str(args.get("app_name") or "app").strip()
        return (f"Opening {app}...", "Opening")
    if tool_name == TOOL_OPEN_URL:
        url = str(args.get("url") or "").lower()
        if any(token in url for token in ("search?", "duckduckgo.com/?q=", "youtube.com/results")):
            return ("Searching in browser...", "Searching")
        return ("Opening webpage...", "Opening")
    if tool_name == TOOL_LIST_WINDOWS:
        return ("Checking open windows...", "Checking")
    if tool_name == TOOL_FOCUS_WINDOW:
        target = str(args.get("target") or "window").strip()
        return (f"Focusing {target}...", "Focusing")
    if tool_name == TOOL_LIST_UI_ELEMENTS:
        return ("Inspecting UI elements...", "Reading")
    if tool_name == TOOL_CLICK:
        target = str(args.get("target") or "").strip()
        return (f"Clicking {target}..." if target else "Clicking on screen...", "Clicking")
    if tool_name == TOOL_TYPE_TEXT:
        return ("Typing text...", "Typing")
    if tool_name == TOOL_PRESS_KEYS:
        keys = str(args.get("keys") or "keys").strip()
        return (f"Pressing {keys}...", "Pressing")
    if tool_name == TOOL_CAPTURE_SCREEN:
        return ("Taking screenshot...", "Looking")
    if tool_name == TOOL_CLIPBOARD:
        return ("Accessing clipboard...", "Copying")
    if tool_name == TOOL_READ_FILE:
        return ("Reading file...", "Reading")
    if tool_name == TOOL_WRITE_FILE:
        return ("Writing file...", "Writing")
    if tool_name == TOOL_RUN_COMMAND:
        return ("Running command...", "Running")
    return ("Working...", "Working")


def describe_guarded_action(tool_name: str, args: dict[str, Any]) -> str:
    """Build a plain-text description of a pending Guarded Action for spoken/UI approval."""
    if tool_name == TOOL_RUN_COMMAND:
        cmd = str(args.get("command") or "").strip()
        preview = cmd if len(cmd) <= 120 else cmd[:117] + "..."
        return f"run PowerShell command: {preview}"
    if tool_name == TOOL_WRITE_FILE:
        path = str(args.get("path") or "").strip()
        verb = "append to" if args.get("append") else "write to"
        return f"{verb} file {path}"
    return f"run {tool_name}"
