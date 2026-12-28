# Project Context: Notch Desktop Automation Assistant

## Overview

**Notch** is a Python-based Jarvis-style desktop AI assistant featuring a floating, dynamic-island-style borderless UI built with PyQt6. It runs continuously in the background and can be summoned using global hotkeys (`Ctrl+Space` to toggle the UI, and `` ` `` to toggle continuous hands-free voice listening ON/OFF).

Notch combines natural voice interaction (Speech-to-Text via `faster-whisper` with Silero VAD and WebRTC AEC3 speaker echo cancellation via `pywebrtc-audio`, and Text-to-Speech via `edge-tts` decoded via `PyAV` and played through `sounddevice`) with a single-model ReAct conversational agent powered by Groq, OpenRouter, or the Gemini API. For desktop, browser, and OS tasks, Notch uses a pure-Python Windows automation layer (`uiautomation`, Win32 `ctypes`/`SendInput`, `Pillow` screenshots, and guarded PowerShell/file tools) with no static app catalog or AutoHotkey dependency.

---

## Architecture and Data Flow

```
┌────────────────────────────────────────────────────────┐
│                      Notch UI                          │
│   (PyQt6 Dynamic Island / Collapsible Floating Notch)  │
│   • Global Hotkeys: Ctrl+Space (Toggle), ` (Mic On/Off)  │
│   • Collapsed pill: expressive PixelEyesWidget states   │
│   • Expanded view: chat, textfield status, approvals   │
└──────────────┬──────────────────────────┬──────────────┘
               │                          │
        User Voice/Audio            Text & Turns
               │                          │
        ┌──────▼──────┐            ┌──────▼───────────────────┐
        │ Voice Layer │            │      AgentManager        │
        │ • STT:      │            │       (QThread)          │
        │   Whisper   │            │  • Direct ReAct loop     │
        │   + Silero  │            │  • Guarded Action pause  │
        │   + AEC3    │            └──────┬──────────┬────────┘
        │ • TTS:      │                   │          │
        │   edge-tts  │        ┌──────────▼──┐   ┌───▼────────────────┐
        └─────────────┘        │  LLMClient  │   │ Pure-Python Tools  │
                               │ (Groq / OR  │   │ • Desktop/UIA      │
                               │  / Gemini)  │   │ • Real browser URL │
                               └─────────────┘   │ • Screen capture   │
                                                 │ • Files & PS shell │
                                                 └────────────────────┘
```

1. **User Input:**
   - **Keyboard:** Toggle the UI with `Ctrl+Space` and type into the input box (`Escape` collapses).
   - **Voice:** Press `` ` `` (or click `🎙`) to toggle continuous hands-free **Mic ON / Mic OFF** mode (`VOICE_INACTIVITY_TIMEOUT`, default `120s`). `VoiceTranscriber` captures 16kHz audio via `sounddevice`, cancels Notch's own TTS via WebRTC AEC3 (`pywebrtc-audio`), segments speech with Silero VAD (`VOICE_SILENCE_TIMEOUT`, default `1.2s`), supports TTS barge-in (`VOICE_BARGE_IN_MS`, default `300ms`) and local stop phrases (`"stop"`, `"cancel"`, etc.), and transcribes via `faster-whisper`.
2. **Sliding-Window Context & Session Memory:**
   - `AgentManager` retains up to `MAX_CONTEXT_TURNS = 6` recent turns, compacting prior-turn tool outputs and stripping earlier screenshots (`[Earlier screenshot omitted]`) so token usage stays bounded.
   - `MemoryManager` loads `conversations/Memory.md` (`Session Memory`) into the system prompt when populated and distills durable facts on New Chat or app exit.
3. **Direct ReAct Tool Loop & Guarded Actions:**
   - `LLMClient` streams OpenAI-compatible `/chat/completions` responses from Groq, OpenRouter, or Gemini (preserving Gemini thought signatures and OpenRouter reasoning details, handling bounded HTTP 429 retries and timeouts).
   - The agent runs up to `MAX_TOOL_CALLS_PER_TURN = 16` tool calls per `Turn`.
   - `run_command` and `write_file` are **`Guarded Action`** tools: the runtime pauses the `Turn`, displays inline **Approve / Cancel** buttons, speaks/displays the confirmation question, and waits for approval (click or spoken/typed `"yes"`/`"no"`).
   - `capture_screen` runs on demand and attaches a compressed JPEG (`1280px` max dimension) as an ephemeral multimodal user message for the active `Turn`.
   - Web searches use `open_url` (e.g. `https://www.google.com/search?q=...`) in the user's real browser, followed by GUI/vision inspection when needed.

---

## Directory Structure and Key Files

### Root
- `.env`: API keys (`GROQ_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`), initial models (`GROQ_MODEL`, `OPENROUTER_MODEL`, `GEMINI_MODEL`), optional `GEMINI_REASONING_EFFORT`, `NOTCH_DISABLED_CAPABILITIES`, `NOTCH_LOG_LEVEL`, `NOTCH_TIMING`.
- `requirements.txt`: `PyQt6`, `requests`, `python-dotenv`, `keyboard`, `pytest`, `faster-whisper`, `sounddevice`, `numpy`, `scipy`, `edge-tts`, `Pillow`, `pywebrtc-audio`, `uiautomation`.
- `README.md`, `PRODUCT.md`, `DESIGN.md`, `CONTRIBUTING.md`, `SECURITY.md`, `ROADMAP.md`, `GOVERNANCE.md`, `CLAUDE.md`, `GEMINI.md`: Project, product, design, contributor, security, roadmap, and governance docs (plus agent instruction shims).
- `design/`: Atomic Design documentation (`COMPONENTS.md`, `FLOWS.md`, `SCREENS.md`, `tokens.json`).
- `docs/`: Guides (`commands.md`, `providers.md`, `local.md`, `cli.md`) and Architecture Decision Records in `docs/adr/` (`0001-open-react-jarvis-over-gated-planner.md`, `0002-pure-python-desktop-and-real-browser-automation.md`).
- `.github/`: Copilot instructions, PR template, and issue templates (`bug.yml`, `proposal.yml`, `config.yml`).
- `GLOSSARY.md`: Core domain vocabulary (`Turn`, `Guarded Action`, `Session Memory`).
- `conversations/`: Auto-saved chat transcripts (`chat_*.md`) and `Memory.md`.

### `src/`
- `config.py`: Central paths (`PROJECT_ROOT`, `CONVERSATIONS_DIR`, `DEFAULT_MEMORY_PATH`) and region crop helpers (`normalize_region`, `parse_region_crop`).
- `main.py`: Loads `.env`, configures logging, starts `QApplication` and `Notch`.
- `ui/` (**Atomic Design Hierarchy**):
  - `tokens.py`: Design tokens (`BG`, `BORDER`, `TEXT`, `MUTED`, `ACCENT`, `ERROR_COLOR`, `FONT`, dimensions), QSS style builders, and UI text utilities (`strip_emojis`, `is_stop_phrase`).
  - `atoms/`: Smallest indivisible widgets (`PixelEyesWidget`, `WaveWidget`, `IconButton`, `ActionButton`, `MicButton`, `BrandLabel`, `StatusLabel`, `ErrorLabel`, `SectionTitleLabel`, `HintLabel`, `ChatLineEdit`, `EditableModelComboBox`).
  - `molecules/`: Functional widget groups (`NotchHeader`, `ApprovalBar`, `ChatInputBar`, `ChatTranscript` + `render_transcript_html`).
  - `organisms/`: Complete feature panels (`ChatPanel`, `SettingsPanel`).
  - `templates/`: Floating Dynamic Island window shell (`NotchShell` — frameless geometry, animations, focus, `QStackedWidget` navigation).
  - `ui.py` (`Notch`): Coordinator subclassing `NotchShell` and wiring UI signals to `AgentManager`, `VoiceTranscriber`, `TTSManager`, `HotkeyThread`, and `QSettings`.
- `capabilities/` (**Plug-and-Play Capabilities**):
  - `base.py` (`Capability`, `CapabilityTool`, `CapabilityContext`, `ToolResult`): Core capability and tool abstractions.
  - `registry.py` (`CapabilityRegistry`, `get_default_registry`, `reset_default_registry`): Auto-discovers capability modules in `src/capabilities/`, exports OpenAI schemas, formats tool status, checks `Guarded Action` metadata, and dispatches execution. Supports disabling via `enabled=False` or `NOTCH_DISABLED_CAPABILITIES`.
  - Built-in capability modules: `app_launcher.py` (`open_app`), `web_browser.py` (`open_url`), `window_management.py` (`list_windows`, `focus_window`), `ui_interaction.py` (`list_ui_elements`, `click`, `type_text`, `press_keys`), `screen_vision.py` (`capture_screen`), `clipboard.py` (`clipboard`), `filesystem.py` (`read_file`, `write_file`), `shell.py` (`run_command`).
  - `README.md`: Guide for adding, removing, or disabling capabilities.
- `agent/`:
  - `agent.py` (`AgentManager`): `QThread` running the ReAct tool loop, `Guarded Action` pause/resume, and ephemeral multimodal screenshot attachment via `CapabilityRegistry`.
  - `context.py` (`build_context_messages`, `compact_tool_message`): Sliding-window turn retention and prior-turn tool/image compaction.
  - `transcript.py` (`save_transcript`): Markdown conversation persistence.
  - `tools.py`: Compatibility facade backed by `get_default_registry()`.
  - `prompts.py` (`NOTCH_PERSONA_PROMPT`, `JARVIS_AUTOMATION_PROMPT`, `BASE_SYSTEM_PROMPT`, `build_system_prompt`): Spoken plain-text Jarvis persona, desktop/browser automation rules, and active capability/memory composition.
  - `llm_client.py` (`LLMClient`): Streaming and synchronous OpenAI-compatible API client with 429 retry and error boundaries.
  - `providers.py`: Provider configs for Groq, OpenRouter, and Gemini API.
  - `memory_manager.py`: Persistent `Session Memory` (`Memory.md`) loader and distiller.
- `automation/`:
  - `desktop.py` (`DesktopAutomation`): Pure-Python Win32 `SendInput` + `uiautomation` driver (`list_windows`, `focus_window`, `open_app`, `open_url`, `list_ui_elements`, `click`, `type_text`, `press_keys`, `clipboard`).
  - `app_locator.py` (`AppLocator`): Dynamic executable, UWP, and Start Menu (`Get-StartApps`) app resolution.
  - `perception.py` (`DesktopPerception`, `capture_screen`): On-demand window/region/full-screen compressed JPEG capture.
  - `system_tools.py`: `read_file`, `write_file` (guarded), and `run_command` (guarded PowerShell).
- `voice/`: `audio_utils.py`, `transcriber.py`, `tts.py`.
- `utils/utils.py`: `HotkeyThread` and Win32 focus helper.

---

## LLM Tools Reference (13 Tools)

| Tool | Purpose | Guarded |
|---|---|---|
| `open_app` | Launch or focus any Windows app by name or executable | No |
| `open_url` | Open an `http://`/`https://` URL or web search in the default browser | No |
| `list_windows` | List visible open windows (`hwnd`, `title`, `process`, `active`) | No |
| `focus_window` | Focus a window by title, process, app name, or `hwnd` | No |
| `list_ui_elements` | Inspect visible UIA controls and center coordinates | No |
| `click` | Click a UI control by label or `(x, y)` coordinates | No |
| `type_text` | Type text (or paste long/multiline text) into a window | No |
| `press_keys` | Send readable shortcuts (`ctrl+s`, `ctrl+l`, `alt+tab`, `enter`) | No |
| `capture_screen` | Capture an on-demand JPEG screenshot for vision inspection | No |
| `clipboard` | Get or set plain text on the Windows clipboard | No |
| `read_file` | Read line-numbered text from a local file | No |
| `write_file` | Write or append text to a local file | **Yes** |
| `run_command` | Execute a PowerShell command | **Yes** |
