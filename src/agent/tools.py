"""Canonical tool specifications and UI/status metadata for Notch."""

TOOL_READ_WORKFLOW = "read_workflow"
TOOL_EXECUTE_ACTIONS = "execute_actions"
TOOL_READ_SCREEN_OCR = "read_screen_ocr"
TOOL_CAPTURE_SCREEN = "capture_screen"

ACTION_STATUS_MAP: dict[str, str] = {
    "FocusApp": "Focusing app",
    "SendShortcut": "Sending shortcut",
    "TypeText": "Typing text",
    "CopyToClipboard": "Copying to clipboard",
    "Paste": "Pasting",
    "ClickAt": "Clicking",
    "ShowMessage": "Showing message",
    "ClearMessage": "Clearing message",
    "ClearTextField": "Clearing text field",
    "ToggleVoiceTyping": "Toggling voice typing",
    "ReadWindowText": "Reading screen text",
    "WaitForText": "Waiting for text",
    "read_screen_ocr": "Reading screen OCR",
    "capture_screen": "Capturing screen",
}

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": TOOL_READ_WORKFLOW,
            "description": (
                "Read the full instructions and steps of a specific workflow from the workflow catalog. "
                "Call this tool when the user's request matches an available workflow so you can see "
                "the exact sequence of steps to execute."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_name": {
                        "type": "string",
                        "description": "The name of the workflow to read (e.g. 'write_letter').",
                    },
                },
                "required": ["workflow_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_EXECUTE_ACTIONS,
            "description": (
                "Execute an array of desktop automation actions sequentially in a single batch. "
                "Actions will run in order, and execution halts immediately if any action fails. "
                "Use this tool to execute the compiled workflow steps."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "actions": {
                        "type": "array",
                        "description": "An array of actions to execute sequentially.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "action_name": {
                                    "type": "string",
                                    "description": "Name of the AHK action to execute (e.g. 'FocusApp', 'SendShortcut', 'Paste', 'TypeText', 'CopyToClipboard', 'ReadWindowText', 'WaitForText').",
                                },
                                "args": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Positional arguments for the action.",
                                },
                                "target_app": {
                                    "type": "string",
                                    "description": "Optional app variable name (e.g. 'App_Notepad', 'App_Brave').",
                                },
                            },
                            "required": ["action_name", "args"],
                        },
                    },
                },
                "required": ["actions"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_READ_SCREEN_OCR,
            "description": (
                "Extract visible text from the target application window or specified region using native Windows OCR. "
                "Use this to see what text or dialogue is currently on screen without guessing."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_app": {
                        "type": "string",
                        "description": "Optional target app variable name (e.g. 'App_Notepad', 'App_Brave') or 'active' for foreground window.",
                    },
                    "region": {
                        "type": "string",
                        "description": "Optional region to crop before OCR: directional percentage like 'right:35%', 'left:30%', 'top:25%', 'bottom:50%', 'chat_panel', or '[x, y, w, h]'.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": TOOL_CAPTURE_SCREEN,
            "description": (
                "Capture a compressed screenshot image of the target window or screen region. "
                "Returns image dimensions and base64 encoded JPEG data to inspect non-text UI elements."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_app": {
                        "type": "string",
                        "description": "Optional target app variable name (e.g. 'App_Notepad', 'App_Brave') or 'active' for foreground window.",
                    },
                    "region": {
                        "type": "string",
                        "description": "Optional region: directional percent (e.g. 'right:35%', 'chat_panel') or rect '[x, y, w, h]'.",
                    },
                },
            },
        },
    },
]
