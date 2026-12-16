# Pure-Python Desktop and Real Browser Automation

Status: accepted

We dropped the AutoHotkey v2 daemon (`agent_runner.ahk`, `OCR.ahk`, `ahk_bridge.py`), `control_resolver.py` image-template matching, `notepad_reader.py`, and headless search (`ddgs`) in favor of direct pure-Python Win32/`uiautomation` desktop tools, on-demand `capture_screen` vision, and `open_url` driving the user's real browser.

## Considered Options

- **Keep AHK v2 IPC + OCR + image templates (rejected):** Split execution across Python and AHK v2 over stdio JSON, required maintaining a 1,819-line `OCR.ahk` wrapper and 1,018-line `control_resolver.py`, and failed on apps lacking static assets.
- **Headless `ddgs` search or Playwright/browser extension (rejected):** Bypassed the user's real logged-in browser or added another daemon/driver lifecycle to maintain.
- **Pure-Python Win32/UIA + `open_url` + on-demand `capture_screen` (chosen):** Runs everything in one Python process using `uiautomation` (already installed) for control discovery, Win32 `SendInput` for mouse/keyboard, `open_url` for real browser searches, and `capture_screen` when visual inspection is needed.

## Consequences

- `src/automation/autohotkey/`, `ahk_bridge.py`, `control_resolver.py`, `notepad_reader.py`, and `ddgs`/`duckduckgo-search` in `requirements.txt` will be removed.
- Visual web-page understanding relies on `capture_screen` with a vision-capable model (Gemini or OpenRouter) when UIA nodes are insufficient, instead of local OCR.
