# Commands, hotkeys, and tools

Reference for Notch's global hotkeys, local voice stop phrases, and all 17 built-in LLM-callable tools discovered from `src/capabilities/`.

## Global hotkeys

| Shortcut | Action |
| --- | --- |
| `Ctrl+Space` | Toggle Notch between collapsed pill and expanded panel |
| `` ` `` (backtick) | Toggle continuous hands-free voice listening ON / OFF |
| `Escape` | Collapse the expanded panel |
| `Escape` × 2 (within 1 s) | Emergency kill switch: halts active automation and releases held keys/buttons |

## Local voice stop phrases

Defined in `STOP_PHRASES` inside [src/ui/tokens.py](../src/ui/tokens.py). These are matched locally before any LLM request:

- `stop`, `cancel`, `never mind`, `nevermind`
- `shut up`, `be quiet`, `quiet`, `stop talking`
- `abort`, `halt`, `notch stop`, `stop notch`

## Guarded Action responses

When Notch pauses for a `Guarded Action` (`write_file` or `run_command`), you can respond by:
- Clicking **Approve** or **Cancel** in the inline `ApprovalBar`
- Saying or typing `"yes"` (approve) or `"no"` (cancel)

## Built-in LLM tools (17 tools)

Tools are auto-discovered by `CapabilityRegistry.discover()` from `src/capabilities/`. See [src/capabilities/README.md](../src/capabilities/README.md) to add, remove, or disable capabilities.

| Tool | Capability module | Purpose | Guarded |
| --- | --- | --- | --- |
| `open_app` | `app_launcher.py` | Launch or focus any Windows app by name or executable | No |
| `app_notes` | `app_notes.py` | Manage Freefall-style per-app notes (`conversations/app-notes.json`) scoped to the active app | No |
| `open_url` | `web_browser.py` | Open an `http://` or `https://` URL or web search in the default browser | No |
| `list_windows` | `window_management.py` | List visible open windows (`hwnd`, `title`, `process`, `pid`, `start_time`, `active`) | No |
| `focus_window` | `window_management.py` | Focus a window by title, process, app name, or `hwnd` | No |
| `list_ui_elements` | `ui_interaction.py` | Inspect numbered UIA controls (`#id role "name" @cx,cy`, masked passwords, dialog context) | No |
| `act_element` | `ui_interaction.py` | Act on `#id` via UIA patterns (`Invoke`, `Toggle`, `Select`, `Expand`, `Value`, `LegacyIAccessible`) with `stale_target` check | No |
| `click` | `ui_interaction.py` | Click a UI control by `element_id`, label (pattern-first), or `(x, y)` coordinates | No |
| `scroll` | `ui_interaction.py` | Scroll vertically/horizontally (`background` `PostMessageW` or `drive` `SendInput`) | No |
| `drag` | `ui_interaction.py` | Drag smoothly from `(x1, y1)` to `(x2, y2)` with held-button cleanup | No |
| `type_text` | `ui_interaction.py` | Type via Background `PostMessageW` (with UIA readback) or paced Drive `SendInput` (1 char / 15 ms) | No |
| `press_keys` | `ui_interaction.py` | Send shortcuts (`ctrl+s`, `ctrl+l`, `alt+tab`, `enter`); modifier shortcuts require Drive mode | No |
| `capture_screen` | `screen_vision.py` | Capture JPEG screenshot (`1280px` max) with password-manager blackout and `ChangeGate` metadata | No |
| `clipboard` | `clipboard.py` | Get or set plain text on the Windows clipboard | No |
| `read_file` | `filesystem.py` | Read line-numbered text from a local file | No |
| `write_file` | `filesystem.py` | Write or append text to a local file | **Yes** |
| `run_command` | `shell.py` | Execute a PowerShell command | **Yes** |

## Disabling capabilities

Disable individual capabilities via `NOTCH_DISABLED_CAPABILITIES` in `src/.env`:

```env
NOTCH_DISABLED_CAPABILITIES=shell,filesystem
```
