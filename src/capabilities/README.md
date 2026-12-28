# Notch Capabilities

Each module in `src/capabilities/` represents an independent, plug-and-play capability that Notch can use during its ReAct loop.

## Built-in Capabilities

| Module | Capability | Tools | Guarded |
|---|---|---|---|
| `app_launcher.py` | Launch or focus Windows apps | `open_app` | No |
| `app_notes.py` | Freefall-style per-app notes (`conversations/app-notes.json`) | `app_notes` | No |
| `web_browser.py` | Open URLs & browser searches | `open_url` | No |
| `window_management.py` | List & focus desktop windows (`pid`, `start_time`, Store attribution) | `list_windows`, `focus_window` | No |
| `ui_interaction.py` | Numbered UIA `#N` elements, pattern-first act, background/paced Drive input | `list_ui_elements`, `act_element`, `click`, `scroll`, `drag`, `type_text`, `press_keys` | No |
| `screen_vision.py` | On-demand JPEG screenshots with vault blackout & `ChangeGate` | `capture_screen` | No |
| `clipboard.py` | Windows clipboard get/set | `clipboard` | No |
| `filesystem.py` | Read & write local files | `read_file`, `write_file` | `write_file` |
| `shell.py` | Run PowerShell commands | `run_command` | `run_command` |

## Adding a Capability

Create a new `.py` file in `src/capabilities/` (for example `src/capabilities/media_control.py`) exporting `CAPABILITY = Capability(...)` (or `CAPABILITIES = (...)`). `CapabilityRegistry.discover()` picks it up automatically on startup—no edits to `agent.py` or `tools.py` are needed.

```python
from capabilities.base import Capability, CapabilityContext, CapabilityTool

def _handle_my_tool(args: dict, ctx: CapabilityContext) -> dict:
    return {"success": True, "echo": args.get("text", "")}

CAPABILITY = Capability(
    name="my_capability",
    description="Short description of what this capability does.",
    tools=(
        CapabilityTool(
            name="my_tool",
            description="What the tool does for the LLM.",
            parameters={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            handler=_handle_my_tool,
            guarded=False,
            status_formatter=lambda args: ("Doing my thing...", "Working"),
        ),
    ),
)
```

## Removing or Disabling a Capability

1. **Remove permanently:** Delete its `.py` file from `src/capabilities/`.
2. **Disable temporarily in code:** Set `enabled=False` on `CAPABILITY`.
3. **Disable via environment:** Set `NOTCH_DISABLED_CAPABILITIES=shell,filesystem` in `.env`.
