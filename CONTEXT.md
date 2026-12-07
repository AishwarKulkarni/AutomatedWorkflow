# Project Context: Notch Desktop Automation Assistant

## Overview

**Notch** is a Python-based desktop AI assistant featuring a floating, dynamic-island-style borderless UI built with PyQt6. It runs continuously in the background and can be summoned using global hotkeys (`Ctrl+Space` to toggle the UI, and `` ` `` to toggle continuous hands-free voice listening ON/OFF).

Notch combines natural voice interaction (Speech-to-Text via `faster-whisper` with Silero VAD and WebRTC AEC3 speaker echo cancellation via `pywebrtc-audio`, and Text-to-Speech via `edge-tts` decoded via `PyAV` and played through `sounddevice`) with a streaming conversational agent powered by the Groq API. For desktop actions, Notch interacts with Windows through a persistent AutoHotkey v2 (AHK) subprocess that executes structured, batch automation sequences.

Desktop automation uses a strict catalog and manifest gate: Notch only performs actions supported by the current app instruction catalog in `instructions/` and allowed by `.agents/context/ahk_manifest.md`.

---

## Architecture and Data Flow

```
┌────────────────────────────────────────────────────────┐
│                      Notch UI                          │
│   (PyQt6 Dynamic Island / Collapsible Floating Notch)  │
│   • Global Hotkeys: Ctrl+Space (Toggle), ` (Mic On/Off)  │
│   • Smooth Apple-like fluid WaveWidget (60 FPS)        │
└──────────────┬──────────────────────────┬──────────────┘
               │                          │
        User Voice/Audio            Text & Actions
               │                          │
        ┌──────▼──────┐            ┌──────▼───────────────────┐
        │ Voice Layer │            │      AgentManager        │
        │ • STT:      │            │       (QThread)          │
        │   Whisper   │            └──────────┬───────────────┘
        │   + Silero  │                       │
        │   + AEC3    │                       ├────────────────────────────┐
        │ • TTS:      │                       ▼                            ▼
        │   edge-tts  │            ┌──────────────────┐          ┌─────────────────┐
        │   (PCM)     │            │    LLMClient     │          │ActionController │
        └─────────────┘            │(Groq Cloud API)  │          │ (Workflow Gate) │
                                   └──────────────────┘          └────────┬────────┘
                                                                          │ stdin / stdout (JSON)
                                                                 ┌────────▼────────┐
                                                                 │ agent_runner.ahk│
                                                                 │  (AutoHotkey v2)│
                                                                 │ • FocusApp      │
                                                                 │ • Copy/Paste    │
                                                                 │ • SendShortcut  │
                                                                 │ • OCR           │
                                                                 └─────────────────┘
```

1. **User Input:**
   - **Keyboard:** The user toggles the UI with `Ctrl+Space` and types into the notch search box (`Escape` collapses the expanded panel).
   - **Voice:** The user presses `` ` `` (or clicks `🎙`) to toggle continuous hands-free **Mic ON / Mic OFF** mode (auto-turns off after 2 minutes of inactivity). `VoiceTranscriber` captures 16kHz audio via `sounddevice`, cancels Notch's own speaker TTS output via bundled WebRTC AEC3 (`pywebrtc-audio`), segments speech with Silero VAD (`1.2s` silence pause), supports two-stage TTS barge-in (`~300ms` sustained speech) and local stop phrases (`"stop"`, `"cancel"`, etc.), and transcribes locally using `faster-whisper`.
2. **Catalog, Sliding-Window Context & Prompt Assembly:**
   - `AgentManager` maintains a bounded sliding window of recent conversational turns in active LLM context (default `MAX_CONTEXT_TURNS = 6`, configurable via `MAX_CONTEXT_TURNS` env var) so follow-ups like `"just open it"` resolve naturally without exceeding token limits. Prior turns' heavy `tool` payloads (`read_workflow` guides, OCR text, screenshots, action batches) are compacted into one-line summaries while the active turn keeps full tool results. Each turn reinjects `BASE_SYSTEM_PROMPT`, dynamically scans `instructions/` via `workflow_manager.py` to build the catalog, and attaches available target apps from `ActionController`. Complete multi-turn transcripts are preserved in `session_history` for UI rendering and disk archiving, and `start_new_chat()` (`clear_history()`) resets both.
3. **LLM Invocation & Streaming:**
   - `LLMClient` opens a streaming SSE connection to Groq API (`/chat/completions`) offering tools: `read_workflow`, `execute_actions`, `read_screen_ocr`, and `capture_screen`. HTTP 429 rate limits are retried up to three times with `Retry-After` or exponential backoff, and pending retries stop when the user cancels. API failures show the response message and available rate-limit headers in the expanded UI.
   - Text chunks are streamed directly to the UI chat browser and spoken aloud via `TTSManager` (`edge-tts`).
4. **Two-Step Workflow Execution & Perception:**
   - If a request matches the app instruction catalog, the LLM first calls `read_workflow` with the guide name to retrieve app usage details.
   - The LLM uses the guide as reference while compiling a structured `execute_actions` batch call, and can inspect active UI state via `read_screen_ocr` or `capture_screen`.
   - If no catalog entry applies, the LLM declines unsupported desktop actions conversationally.
5. **Action Validation & Dispatch:**
   - `ActionController` validates both action names and `target_app` targets (fail-closed) against `.agents/context/ahk_manifest.md` (the Single Source of Truth for allowed apps and actions).
   - Valid actions are resolved via `AppLocator` (`window_title` and `target_exec`) and dispatched to `AHKBridge`.
6. **Persistent AHK Bridge:**
   - `AHKBridge` sends a JSON command line to `src/automation/autohotkey/agent_runner.ahk` via `stdin` and waits with a bounded timeout for JSON results from `stdout`.
   - The persistent AHK process activates target apps (`FocusApp`), verifies target window focus before simulating input, sends shortcuts, uses clipboard injection (`CopyToClipboard` + `Paste`), or performs native Windows OCR (`ReadWindowText`, `WaitForText`).
   - AHK writes JSON execution results back to `stdout`. Execution halts immediately if any action in the batch fails (including `FocusApp`).

---

## Directory Structure and Key Files

### Root
- `.env`: API credentials (`GROQ_API_KEY`, `GROQ_MODEL`).
- `requirements.txt`: Python dependencies (`PyQt6`, `requests`, `python-dotenv`, `keyboard`, `faster-whisper`, `sounddevice`, `numpy`, `scipy`, `edge-tts`, `Pillow`, `pywebrtc-audio`, `pytest`).
- `run_notch.bat`: Quick launcher activating `venv` and starting `src/main.py`.
- `CONTEXT.md`: This architecture context file.
- `AGENTS.md`: Guidelines and context for AI coding assistants working on this repo.
- `instructions/`: Markdown files with detailed app usage guides and researched shortcuts with YAML frontmatter (for example, `brave_browser.md`).
- `conversations/`: Auto-saved user chat transcripts with timestamps and `Memory.md` (persistent cross-session memory updated automatically at session end).
- `.agents/context/ahk_manifest.md`: Single source of truth defining available AHK apps, actions, and AI automation guidelines.

### `src/` (Python Source)

- **`config.py`**: Central CWD-independent project path constants (`PROJECT_ROOT`, `CONVERSATIONS_DIR`, `DEFAULT_MEMORY_PATH`, `INSTRUCTIONS_DIR`, `MANIFEST_PATH`, `AHK_RUNNER_PATH`), shared speaker/message constants, `action_result` factory, and canonical region normalization/cropping helpers.
- **`main.py`**: Entry point. Loads `.env`, creates `QApplication`, and displays the `Notch` window.
- **`ui/ui.py`**:
  - `Notch`: Frameless, always-on-top floating pill widget. Smoothly animates between collapsed state (170×60) and expanded state (460×520). Collapsed pill shows `"Idle"` when Mic ON is waiting, `"Listening"` when hearing speech, `WaveWidget` while AI speaks TTS, and blank when Mic OFF; expanded view's `🎙` button toggles red while Mic ON is active. `Ctrl+Space` expands/collapses without cancelling active turns or changing mic state. Displays concise plain-text execution status in the header `status_label` and input placeholder during workflow, perception, and action execution.
  - `WaveWidget`: 60 FPS custom-painted audio wave animation for AI speech output.
  - Integrates `VoiceTranscriber`, `TTSManager`, `EchoReferenceBuffer`, and `AgentManager`.
- **`agent/`**:
  - `agent.py` (`AgentManager`): `QThread` running the conversational loop with thread-safe state locking, a bounded sliding-window context across recent turns (compacting prior-turn `tool` payloads while keeping active-turn tool outputs intact), persistent memory injection from `conversations/Memory.md`, tool-call parsing and validation, completion fallbacks when desktop actions succeed cleanly, concise non-emoji `status_updated` signals, transcript archiving, and execution coordination.
  - `memory_manager.py`: Reads `conversations/Memory.md` into the system prompt when populated and distills durable facts from completed sessions on `start_new_chat()` or app close.
  - `llm_client.py` (`LLMClient`): Streams chat completions (plus synchronous `complete_chat` for session-end memory extraction) from Groq's API with cancellation support, bounded 429 retry handling, and useful HTTP error details.
  - `tools.py` (`AGENT_TOOLS`, `ACTION_STATUS_MAP`): Canonical OpenAI-compatible tool specifications for `read_workflow`, `execute_actions`, `read_screen_ocr`, and `capture_screen`, plus tool/action status mappings.
  - `prompts.py` (`BASE_SYSTEM_PROMPT`): Persona instructions (plain text speech, Boss styling, workflow and perception principles).
  - `workflow_manager.py`: Parses YAML frontmatter and steps from `instructions/*.md` and generates catalog prompts.
- **`voice/`**:
  - `audio_utils.py`: Shared 16kHz audio constants, `compute_rms`, `create_input_stream` / `create_output_stream`, `EchoReferenceBuffer` (10ms frame sync), `AudioEchoProcessor` (WebRTC AEC3 + NS + HPF via `pywebrtc-audio`), and `StreamingSileroVAD` (stateful Silero VAD v6).
  - `transcriber.py` (`VoiceTranscriber`): Continuous hands-free microphone pipeline via `sounddevice`, WebRTC AEC, streaming Silero VAD, configurable silence pause (`VOICE_SILENCE_TIMEOUT`, default `1.2s`), 2-minute inactivity auto-off (`VOICE_INACTIVITY_TIMEOUT`, default `120s`), two-stage TTS barge-in (`VOICE_BARGE_IN_MS`, default `300ms`), and local transcription via `faster-whisper` (`base` model, `int8` CPU, `vad_filter=True`).
  - `tts.py` (`TTSManager`, `TTSWorker`, `TTSConfig`): Generates speech using `edge-tts` (default voice `en-US-ChristopherNeural` with `+0Hz` pitch, `+0%` rate, `+0%` volume, configurable via `TTS_VOICE`, `TTS_PITCH`, `TTS_RATE`, and `TTS_VOLUME`), decodes MP3 in memory to 16kHz mono float32 PCM via `PyAV`, and plays via `sounddevice` while pushing 10ms reference frames into `EchoReferenceBuffer`.
- **`automation/`**:
  - `app_locator.py` (`AppLocator`): Dynamically discovers application executables using Windows `where.exe` and environment directory fallbacks (`LOCALAPPDATA`, `PROGRAMFILES`, `PROGRAMFILES(X86)`, `WINDIR`), including AutoHotkey discovery for `AHKBridge`.
  - `action_controller.py` (`ActionController`): Fail-closed validation of both action names and `target_app` against `.agents/context/ahk_manifest.md`, resolves target window titles and executables via `AppLocator`, and provides system prompt additions.
  - `ahk_bridge.py` (`AHKBridge`): Manages the persistent AHK subprocess with `/ErrorStdOut=UTF-8`, thread-safe restart watchdog, bounded call timeouts via stdout reader queue, and JSON IPC over `stdin`/`stdout`.
  - `perception.py` (`DesktopPerception`, `read_screen_ocr`, `capture_screen`): Dual-perception module providing Windows OCR via `ActionController` and multi-monitor-safe compressed JPEG window/region capture via `Pillow` using `AppLocator` process matching.
- **`utils/utils.py`**:
  - `HotkeyThread`: Global hotkey listener for `Ctrl+Space` (toggle UI) and `` ` `` (toggle Mic ON/OFF) with clean stop/unhook support.
  - `_steal_windows_focus`: Win32 `keybd_event` sequence ensuring Notch takes foreground focus upon activation.

### `src/automation/autohotkey/` (AHK Scripts)
- **`agent_runner.ahk`**: Persistent daemon script reading JSON commands on `stdin` and returning JSON results on `stdout`, enforcing an explicit action allowlist, propagating `FocusApp` failures, and accepting `target_win`/`target_exec` overrides from Python.
- **`apps.ahk`**: Application target titles (`WinTitle`) and dynamically resolved executable paths (`App_<Name>_Exec`) using environment variables, including separate `App_Antigravity` (IDE) and `App_AntigravityApp` (standalone agent app) targets.
- **`controls.ahk`**: Core implementation of automation actions (`FocusApp`, `SendShortcut`, `TypeText`, `CopyToClipboard`, `Paste`, `ClickAt`, `ShowMessage`, `ClearMessage`, `ClearTextField`, `ToggleVoiceTyping`, `ReadWindowText`, `WaitForText`) with `_EnsureTargetActive()` focus verification before input simulation and shared OCR window/desktop handling.
- **`libraries/JSON.ahk`**: AHK v2 JSON parsing and stringifying library.
- **`libraries/OCR.ahk`**: AHK v2 UWP `Windows.Media.Ocr` wrapper library.

---

## Technology Stack

- **Languages:** Python 3.13, AutoHotkey v2
- **UI Framework:** PyQt6 (6.8.1)
- **Speech & Audio:** `faster-whisper`, `sounddevice`, `pywebrtc-audio`, `av` (PyAV), `numpy`, `scipy`, `edge-tts`
- **Image / Vision:** `Pillow`
- **LLM Engine:** Groq API (e.g., Llama 3 models) via `requests` streaming
- **OS Automation:** AutoHotkey v2 over persistent standard I/O pipes
- **Global Hotkeys:** `keyboard`

---

## LLM Tools Reference

| Tool | Purpose | Schema |
|---|---|---|
| `read_workflow` | Reads a specific app usage guide from `instructions/` (legacy tool name). | `{ workflow_name: string }` |
| `execute_actions` | Executes an array of desktop automation actions sequentially as a single batch. | `{ actions: [{ action_name, args[], target_app? }] }` |
| `read_screen_ocr` | Extracts visible text from a target window or region using Windows OCR. | `{ target_app?, region? }` |
| `capture_screen` | Captures a compressed base64 JPEG screenshot of a target window or region. | `{ target_app?, region? }` |

---

## Key Design Patterns & Invariants

1. **Strict Workflow & Manifest Gate:** The LLM must never execute uncataloged actions. `ActionController` fails closed if `.agents/context/ahk_manifest.md` is missing and restricts `target_app` to manifest-declared apps.
2. **Two-Phase Action Execution:** When a workflow matches, the agent reads the workflow definition first (`read_workflow`), then compiles the actions into a single `execute_actions` batch call.
3. **Fail-Fast Safety:** If any action within an `execute_actions` batch fails (including `FocusApp`), execution terminates immediately and input actions verify target window focus before sending keystrokes or clicks.
4. **Persistent IPC Daemon:** Rather than launching a new AHK process per command, `AHKBridge` maintains a long-lived subprocess with thread-safe request serialization and bounded timeouts.
5. **No Markdown in Agent Responses:** Responses are delivered conversationally in plain text as if spoken aloud (suitable for direct TTS consumption).
