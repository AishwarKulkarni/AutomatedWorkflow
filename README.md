# Notch

**Notch is a floating, Jarvis-style desktop AI assistant for Windows built with Python and PyQt6.** Talk to it hands-free or type a request. It can open apps, drive your real browser, inspect UI controls, take on-demand screenshots, click, type, manage the clipboard, and run guarded file or PowerShell actions.

[Quick start](#quick-start) · [How it works](#how-it-works) · [Providers](#choose-a-provider) · [Tools](#built-in-tools) · [Docs](#documentation)

[Product guide](PRODUCT.md) · [Design rules](DESIGN.md) · [Contributing](CONTRIBUTING.md) · [Security and privacy](SECURITY.md) · [Roadmap](ROADMAP.md) · [Governance](GOVERNANCE.md)

## Quick start

Notch requires **Windows 10/11** and **Python 3.10+** (tested on Python 3.13).

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Create `src/.env` with at least one LLM provider key:

```env
GROQ_API_KEY=your_groq_key
OPENROUTER_API_KEY=your_openrouter_key
GEMINI_API_KEY=your_gemini_key
```

Launch Notch:

```powershell
.\run_notch.bat
```

Or run it directly from your virtual environment:

```powershell
.\venv\Scripts\python.exe src\main.py
```

### Controls

| Action | Shortcut / Input |
| --- | --- |
| Toggle Notch expanded / collapsed | `Ctrl+Space` |
| Toggle hands-free voice listening ON / OFF | `` ` `` (backtick) or click the mic button |
| Collapse expanded panel | `Escape` |
| Interrupt TTS or cancel current turn | Say `"stop"`, `"cancel"`, `"never mind"`, `"abort"`, or `"notch stop"` |
| Approve / Cancel a `Guarded Action` | Click **Approve** / **Cancel**, or say/type `"yes"` / `"no"` |
| Emergency kill switch (stop automation) | Press `Escape` twice within `1s` (halts turn and releases held keys/buttons) |

## How it works

Notch uses a single-model ReAct loop (`AgentManager`) with pure-Python Windows automation patterns ported from `walidboulanouar/freefall` (`src/automation/`):

1. **Voice or text input:** `VoiceTranscriber` captures 16 kHz audio via `sounddevice`, cancels Notch's own TTS speaker output via WebRTC AEC3 (`pywebrtc-audio`), segments speech with Silero VAD, and transcribes locally via `faster-whisper`.
2. **Direct ReAct loop:** `AgentManager` streams OpenAI-compatible `/chat/completions` responses via `LLMClient` with up to 16 tool calls per `Turn`.
3. **Numbered UIA + Dual-Mode Input:** Inspects controls as numbered `#N` element tables (password fields masked, dialog context included), acts pattern-first via UIA or non-intrusive `PostMessageW` (with delivery readback), and uses tagged (`OUR_TAG`), 15 ms-paced `SendInput` for shortcuts/raw input.
4. **Safety & Privacy:** `write_file` and `run_command` pause as `Guarded Action`s; password-manager windows are blacked out pre/post-grab; `Esc × 2` stops automation immediately.
5. **Spoken replies:** Assistant replies are plain text (no markdown) spoken aloud through `edge-tts` and decoded via `PyAV`.
6. **Session Memory & App Notes:** Durable facts are distilled into `conversations/Memory.md` on New Chat or exit, and short per-app instructions live in `conversations/app-notes.json` (injected only when that app is active).

See [CONTEXT.md](CONTEXT.md) for the full architecture diagram and [PRODUCT.md](PRODUCT.md) for feature rules.

## Choose a provider

Configure keys and optional default models in `src/.env` or switch providers inside Notch's **Settings** panel.

| Provider | Env key | Built-in models | Guide |
| --- | --- | --- | --- |
| **Groq** | `GROQ_API_KEY` | `llama-3.3-70b-versatile`, `llama-3.1-8b-instant` | [Providers](docs/providers.md) |
| **OpenRouter** | `OPENROUTER_API_KEY` | `openai/gpt-4.1-mini`, `google/gemini-3.1-flash-lite` | [Providers](docs/providers.md) |
| **Gemini API** | `GEMINI_API_KEY` | `gemini-3.1-flash-lite`, `gemini-3.5-flash-lite` | [Providers](docs/providers.md) |

## Built-in tools

Notch exposes 17 plug-and-play tools discovered automatically from `src/capabilities/`:

| Capability | Tools | Guarded |
| --- | --- | --- |
| `app_launcher.py` | `open_app` | No |
| `app_notes.py` | `app_notes` | No |
| `web_browser.py` | `open_url` | No |
| `window_management.py` | `list_windows`, `focus_window` | No |
| `ui_interaction.py` | `list_ui_elements`, `act_element`, `click`, `scroll`, `drag`, `type_text`, `press_keys` | No |
| `screen_vision.py` | `capture_screen` | No |
| `clipboard.py` | `clipboard` | No |
| `filesystem.py` | `read_file`, `write_file` | `write_file` |
| `shell.py` | `run_command` | `run_command` |

See [docs/commands.md](docs/commands.md) for parameters, stop phrases, and disabling capabilities via `NOTCH_DISABLED_CAPABILITIES`.

## Build and test

| Command | Purpose |
| --- | --- |
| `pytest` | Run the automated test suite in `tests/` |
| `.\run_notch.bat` | Launch Notch on Windows |
| `python src\main.py` | Run Notch directly from source |

See [docs/cli.md](docs/cli.md) for packaging details (`dist/Notch/Notch.exe`, `dist/Notch/NotchCLI.exe`, `dist/Notch-Setup.exe`).

## Documentation

| Document | Purpose |
| --- | --- |
| [PRODUCT.md](PRODUCT.md) | Every feature, behavioral rule ID, and code/test map |
| [DESIGN.md](DESIGN.md) | Atomic Design UI rules, tokens, typography, and copy guidelines |
| [design/COMPONENTS.md](design/COMPONENTS.md) | Component catalog across atoms, molecules, organisms, and templates |
| [design/FLOWS.md](design/FLOWS.md) | End-to-end user flows and failure/cancel paths |
| [design/SCREENS.md](design/SCREENS.md) | Every UI screen and collapsed/expanded state |
| [docs/commands.md](docs/commands.md) | Hotkeys, stop phrases, and all 17 tool references |
| [docs/providers.md](docs/providers.md) | Groq, OpenRouter, and Gemini API configuration |
| [docs/local.md](docs/local.md) | Local voice (Whisper/VAD/AEC3), Freefall-ported Windows automation, and storage |
| [docs/cli.md](docs/cli.md) | Running, testing, and Windows packaging notes |
| [docs/research/freefall-windows-automation.md](docs/research/freefall-windows-automation.md) | Research notes for Freefall Windows automation patterns |
| [docs/tickets/0001-windows-graphics-capture-backend.md](docs/tickets/0001-windows-graphics-capture-backend.md) | Backlog ticket for optional `Windows.Graphics.Capture` backend |
| [CONTEXT.md](CONTEXT.md) | Architecture breakdown and directory map |
| [GLOSSARY.md](GLOSSARY.md) | Canonical domain terms (`Turn`, `Guarded Action`, `Session Memory`) |
| [AGENTS.md](AGENTS.md) | Developer and AI agent rules |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Local setup, adding capabilities, and PR checklist |
| [SECURITY.md](SECURITY.md) | Privacy table, `Guarded Action` safety, and vulnerability reporting |
| [ROADMAP.md](ROADMAP.md) | Current focus and upcoming improvements |
| [GOVERNANCE.md](GOVERNANCE.md) | Project decision making and review process |
