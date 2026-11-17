# Project Context: Notch Desktop Automation Assistant

## Overview

**Notch** is a Python-based desktop AI assistant featuring a floating, dynamic-island-style borderless UI built with PyQt6. It runs continuously in the background and can be summoned using global hotkeys (`Ctrl+Space` to toggle the UI, and `` ` `` for push-to-talk voice interaction).

Notch combines natural voice interaction (Speech-to-Text via `faster-whisper` and Text-to-Speech via `edge-tts`) with a streaming conversational agent powered by the Groq API. For desktop actions, Notch interacts with Windows through a pure Python-native automation layer (`PythonDriver`) that executes structured, batch automation sequences with strict foreground focus verification and fail-fast safety guarantees (with AutoHotkey v2 available as an optional fallback).

Desktop automation uses a strict catalog gate: Notch only performs actions supported by the current app instruction catalog in `instructions/` and the action manifest.

---

## Architecture and Data Flow

```
┌────────────────────────────────────────────────────────┐
│                      Notch UI                          │
│   (PyQt6 Dynamic Island / Collapsible Floating Notch)  │
│   • Global Hotkeys: Ctrl+Space (Toggle), ` (Voice)     │
│   • Smooth Apple-like fluid WaveWidget (60 FPS)        │
└──────────────┬──────────────────────────┬──────────────┘
               │                          │
        User Voice/Audio            Text & Actions
               │                          │
        ┌──────▼──────┐            ┌──────▼───────────────────┐
        │ Voice Layer │            │      AgentManager        │
        │ • STT:      │            │       (QThread)          │
        │   Whisper   │            └──────────┬───────────────┘
        │ • TTS:      │                       │
        │   edge-tts  │                       ├────────────────────────────┐
        └─────────────┘                       ▼                            ▼
                                    ┌──────────────────┐          ┌─────────────────┐
                                    │    LLMClient     │          │ActionController │
                                    │(Groq Cloud API)  │          │ (Workflow Gate) │
                                    └──────────────────┘          └────────┬────────┘
                                                                           │ (Native Python / AHK fallback)
                                                                  ┌────────▼────────┐
                                                                  │  PythonDriver   │
                                                                  │ (Native Win32)  │
                                                                  │ • FocusApp      │
                                                                  │ • Focus Verify  │
                                                                  │ • SendShortcut  │
                                                                  │ • Type / Paste  │
                                                                  └─────────────────┘
```

1. **User Input:**
   - **Keyboard:** The user toggles the UI with `Ctrl+Space` and types into the notch search box.
   - **Voice:** The user presses or toggles `` ` `` (backtick). `VoiceTranscriber` records 16kHz audio via `sounddevice` and transcribes it locally using `faster-whisper`.
2. **Catalog & Prompt Assembly:**
   - `AgentManager` runs statelessly per prompt turn: previous turns are cleared from the active LLM context (`self.history`) to eliminate stale context and token accumulation. It reinjects `BASE_SYSTEM_PROMPT` (Notch persona: plain-text conversational, no markdown formatting, addresses user as "Boss"), dynamically scans `instructions/` via `workflow_manager.py` to build the catalog, and attaches available target apps from `ActionController`. Multi-turn conversation transcripts are preserved separately in `session_history` for UI rendering and disk archiving.
3. **LLM Invocation & Streaming:**
   - `LLMClient` opens a streaming SSE connection to Groq API (`/chat/completions`) offering tools: `read_workflow` and `execute_actions`. HTTP 429 rate limits are retried up to three times with `Retry-After` or exponential backoff, and pending retries stop when the user cancels. API failures show the response message and available rate-limit headers in the expanded UI.
   - Text chunks are streamed directly to the UI chat browser and spoken aloud via `TTSManager` (`edge-tts`).
4. **Two-Step Workflow Execution:**
   - If a request matches the app instruction catalog, the LLM first calls `read_workflow` with the guide name to retrieve app usage details.
   - The LLM uses the guide as reference while compiling a structured `execute_actions` batch call.
   - If no catalog entry applies, the LLM declines unsupported desktop actions and explains the available app guides.
5. **Action Validation & Dispatch:**
   - `ActionController` validates action names against `.agents/context/ahk_manifest.md` (the Single Source of Truth for allowed actions), resolves executable targets dynamically with `AppLocator`, and delegates execution to `PythonDriver` (with `AHKBridge` available as an optional fallback).
6. **Python-Native Automation Engine & Safety Gate:**
   - `PythonDriver` executes desktop interactions using 64-bit safe Windows APIs (`user32`, `kernel32`) and `SendInput`:
     - **Window Management & Strict Focus Verification:** Searches for existing application windows, restores minimized windows, brings them to the foreground, launches missing apps dynamically via `AppLocator`, and enforces strict foreground window focus verification before and during execution.
     - **Fail-Fast Safety Gate:** Any step failure or focus mismatch immediately halts batch execution to prevent stray or unintended keystrokes.
     - **Input Simulation & Clipboard:** Simulates keyboard shortcuts (AHK syntax and human-readable), sends literal unicode text directly, executes mouse clicks, and manages clipboard operations with retry loops.
   - For environments configuring AutoHotkey, `AHKBridge` provides optional subprocess execution over `stdin`/`stdout`.

---

## Directory Structure and Key Files

### Root
- `.env`: API credentials (`GROQ_API_KEY`, `GROQ_MODEL`).
- `requirements.txt`: Python dependencies (`PyQt6`, `requests`, `python-dotenv`, `keyboard`, `faster-whisper`, `sounddevice`, `numpy`, `scipy`, `edge-tts`, `pytest`).
- `run_notch.bat`: Quick launcher activating `venv` and starting `src/main.py`.
- `CONTEXT.md`: This architecture context file.
- `AGENTS.md`: Guidelines and context for AI coding assistants working on this repo.
- `instructions/`: Markdown files with detailed app usage guides and researched shortcuts with YAML frontmatter (for example, `brave_web_navigation.md`).
- `conversations/`: Auto-saved user chat transcripts with timestamps.
- `.agents/context/ahk_manifest.md`: Single source of truth defining available AHK actions, app mappings, and AI automation guidelines.

### `src/` (Python Source)

- **`main.py`**: Entry point. Loads `.env`, creates `QApplication`, and displays the `Notch` window.
- **`ui/ui.py`**:
  - `Notch`: Frameless, always-on-top, draggable floating pill widget. Smoothly animates between collapsed state (170×60) and expanded state (460×520). Voice and speech activity waves appear only while collapsed; the expanded view's microphone button turns red while recording. Displays lightweight visual status pills in the header bar during workflow and action execution (such as `Reading guide`, `Focusing app`, `Executing actions`) with strictly zero emojis and auto-dismisses upon completion.
  - `WaveWidget`: 60 FPS custom-painted audio wave animation for listening/processing states.
  - Integrates `VoiceTranscriber`, `TTSManager`, and `AgentManager`.
- **`agent/`**:
  - `agent.py` (`AgentManager`): `QThread` running the conversational loop statelessly per prompt turn, parsing tool calls, emitting concise non-emoji `status_updated` signals during tool execution phases, archiving transcripts without context contamination, and coordinating execution.
  - `llm_client.py` (`LLMClient`): Streams chat completions from Groq's API with cancellation support, bounded 429 retry handling, and useful HTTP error details.
  - `tools.py` (`AGENT_TOOLS`): OpenAI-compatible tool specifications for `read_workflow` and `execute_actions`.
  - `prompts.py` (`BASE_SYSTEM_PROMPT`): Persona instructions (plain text speech, Boss styling, workflow rules).
  - `workflow_manager.py`: Parses frontmatter and steps from `instructions/*.md` and generates catalog prompts.
- **`voice/`**:
  - `wake_word.py` (`WakeWordListener`, `WakeWordConfig`, `AcousticWakeWordEngine`, `OpenWakeWordEngine`): Background audio listener providing hands-free detection for "Notch" with low idle CPU/memory overhead via RMS energy gating, sliding spectral phoneme/affricate recognition, openWakeWord model support with graceful fallback, and toggle controls (`ENABLE_WAKE_WORD`).
  - `transcriber.py` (`VoiceTranscriber`): Streams microphone input via `sounddevice`, features automatic speech silence auto-stopping, and transcribes using `faster-whisper` (`base` model, `int8` CPU).
  - `tts.py` (`TTSManager`, `TTSWorker`): Generates speech using `edge-tts` (`en-US-AriaNeural`) and plays back via Qt Multimedia (`QMediaPlayer`).
- **`automation/`**:
  - `python_driver.py` (`PythonDriver`): Native pure-Python UI automation driver and safety gate implementing `FocusApp`, `SendShortcut`, `TypeText`, `CopyToClipboard`, `Paste`, `ClickAt`, `ClearTextField`, and `ToggleVoiceTyping` with strict foreground focus verification and `SendInput` simulation.
  - `app_locator.py` (`AppLocator`): Dynamically discovers application executables using Windows `where.exe` and environment directory fallbacks (`LOCALAPPDATA`, `PROGRAMFILES`, `PROGRAMFILES(X86)`, `WINDIR`), with clean error reporting when applications are missing.
  - `action_controller.py` (`ActionController`): Validates actions against `ahk_manifest.md`, coordinates `PythonDriver` (default) or `AHKBridge` (fallback), and provides fail-fast sequential batch execution.
  - `ahk_bridge.py` (`AHKBridge`): Manages the optional persistent AHK subprocess with auto-restart watchdog, mutex locking, and JSON IPC over `stdin`/`stdout`.
- **`utils/utils.py`**:
  - `HotkeyThread`: Global hotkey listener for `Ctrl+Space` (toggle UI) and `` ` `` (voice).
  - `_steal_windows_focus`: Win32 `keybd_event` sequence ensuring Notch takes foreground focus upon activation.

### `src/automation/autohotkey/` (AHK Scripts)
- **`agent_runner.ahk`**: Persistent daemon script reading JSON commands on `stdin` and returning JSON results on `stdout`, accepting dynamic `target_exec` overrides.
- **`apps.ahk`**: Application target titles (`WinTitle`) and dynamically resolved executable paths (`App_<Name>_Exec`) using environment variables, including separate `App_Antigravity` (IDE) and `App_AntigravityApp` (standalone agent app) targets.
- **`controls.ahk`**: Core implementation of automation actions (`FocusApp`, `SendShortcut`, `TypeText`, `CopyToClipboard`, `Paste`, `ClickAt`, `ToggleVoiceTyping`).
- **`libraries/JSON.ahk`**: AHK v2 JSON parsing and stringifying library.

---

## Technology Stack

- **Languages:** Python 3.13, AutoHotkey v2
- **UI Framework:** PyQt6 (6.8.1)
- **Speech & Audio:** `faster-whisper`, `sounddevice`, `numpy`, `scipy`, `edge-tts`
- **LLM Engine:** Groq API (e.g., Llama 3 models) via `requests` streaming
- **OS Automation:** AutoHotkey v2 over persistent standard I/O pipes
- **Global Hotkeys:** `keyboard`

---

## LLM Tools Reference

| Tool | Purpose | Schema |
|---|---|---|
| `read_workflow` | Reads a specific app usage guide from `instructions/` (legacy tool name). | `{ workflow_name: string }` |
| `execute_actions` | Executes an array of desktop automation actions sequentially as a single batch. | `{ actions: [{ action_name, args[], target_app? }] }` |

---

## Key Design Patterns & Invariants

1. **Strict Workflow Gate:** The LLM must never execute uncataloged actions. If no workflow matches, it must respond conversationally and explain what it can do.
2. **Two-Phase Action Execution:** When a workflow matches, the agent reads the workflow definition first (`read_workflow`), then compiles the actions into a single `execute_actions` batch call.
3. **Fail-Fast Safety:** If any action within an `execute_actions` batch fails, execution terminates immediately to avoid typing into unintended windows.
4. **Persistent IPC Daemon:** Rather than launching a new AHK process per command, `AHKBridge` maintains a long-lived subprocess with thread-safe request serialization.
5. **No Markdown in Agent Responses:** Responses are delivered conversationally in plain text as if spoken aloud (suitable for direct TTS consumption).


