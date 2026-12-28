# The Notch product guide

Everything Notch does, in one place: what each feature is for, how it behaves, the rules it must follow, where it works, and which files and tests make it happen.

**On this page**

- [What Notch is](#what-notch-is)
- [How to use this guide](#how-to-use-this-guide)
- [Feature matrix](#feature-matrix)
- [What happens during a Turn](#what-happens-during-a-turn)
- [Voice pipeline](#voice-pipeline)
- [Floating notch UI](#floating-notch-ui)
- [Guarded Actions](#guarded-actions)
- [Desktop and browser automation](#desktop-and-browser-automation)
- [Plug-and-play capabilities](#plug-and-play-capabilities)
- [Session Memory and transcripts](#session-memory-and-transcripts)
- [Providers and LLM client](#providers-and-llm-client)
- [Words we use](#words-we-use)

## What Notch is

Notch is a floating, dynamic-island-style desktop AI assistant for Windows built with Python and PyQt6. You speak hands-free or type a request, and a single-model ReAct loop executes desktop, browser, file, and PowerShell tools on your behalf while replying aloud in plain spoken text.

**Core promises**

1. **You stay in charge.** `run_command` and `write_file` always pause as a `Guarded Action` until you explicitly approve them. Stop phrases cancel speech or work locally.
2. **Simple, direct architecture.** One ReAct loop with pure-Python Freefall-ported Win32/UIA tools and single-process execution.
3. **Voice-first and non-intrusive.** Speech-to-Text runs locally via `faster-whisper` with echo cancellation, and replies stay concise and TTS-friendly.
4. **Plug-and-play extensibility.** Tools are auto-discovered from `src/capabilities/` without editing the agent loop.

## How to use this guide

Each feature lists:
- What it does in plain language
- **Rules** with stable IDs (e.g., `GUARD-1`) for PR reviews and bug reports
- **Code and tests** showing where the implementation lives

Related documents:
- UI design tokens and rules: [DESIGN.md](DESIGN.md) and [design/COMPONENTS.md](design/COMPONENTS.md)
- Step-by-step flows: [design/FLOWS.md](design/FLOWS.md)
- Privacy and safety: [SECURITY.md](SECURITY.md)
- Priorities: [ROADMAP.md](ROADMAP.md)
- Automation research: [docs/research/freefall-windows-automation.md](docs/research/freefall-windows-automation.md)

## Feature matrix

| Feature | Status | Notes |
| --- | --- | --- |
| Floating dynamic-island UI (PyQt6) | ✅ | Collapsed pill (`170–180×60`) and expanded panel (`460×520`) |
| Global hotkeys (`Ctrl+Space`, `` ` ``) | ✅ | Windows global hook via `keyboard` / `HotkeyThread` |
| Local STT (`faster-whisper` + Silero VAD + AEC3) | ✅ | 16 kHz capture, speaker echo cancellation, barge-in |
| Spoken TTS replies (`edge-tts` + `PyAV`) | ✅ | Plain-text spoken output, no markdown |
| Single-model ReAct loop | ✅ | Up to `16` tool calls per `Turn`, `6`-turn sliding window |
| `Guarded Action` approvals | ✅ | Inline Approve/Cancel buttons or spoken/typed yes/no |
| Pure-Python Windows automation | ✅ | Freefall-ported `DesktopEngine` (`win32`, `safety`, `elements`, `uia_driver`, `input_bg`, `input_drive`, `capture`, `clipboard`) |
| Emergency kill switch (`Esc` × 2) | ✅ | Listen-only `WH_KEYBOARD_LL`/`WH_MOUSE_LL` hook ignoring `OUR_TAG` |
| On-demand screen vision (`capture_screen`) | ✅ | Compressed JPEG (`1280px` max) with password-manager blackout & `ChangeGate` |
| Real browser navigation (`open_url`) | ✅ | Opens URLs/searches in the user's default browser |
| Plug-and-play capabilities | ✅ | 17 tools auto-discovered from `src/capabilities/` |
| `Session Memory` (`conversations/Memory.md`) | ✅ | Distilled on New Chat or exit |
| `App Notes` (`conversations/app-notes.json`) | ✅ | Bounded, Windows-safe per-app instructions injected only when app is active |
| Multi-provider LLM streaming | ✅ | Groq, OpenRouter, Gemini API |

## What happens during a Turn

```mermaid
flowchart TD
  A["User speaks or types a request"] --> V{"Spoken?"}
  V -- "yes" --> S["AEC3 + Silero VAD + faster-whisper<br/>(local STT)"]
  S --> ST{"Stop phrase?"}
  ST -- "yes" --> X["Cancel TTS / active Turn locally"]
  ST -- "no" --> L
  V -- "no" --> L["Build sliding-window context<br/>(up to 6 Turns + Session Memory)"]
  L --> M["LLMClient streams /chat/completions"]
  M --> R{"Tool call returned?"}
  R -- "no" --> T["Display reply in chat + speak via edge-tts"]
  R -- "yes" --> G{"Guarded Action?"}
  G -- "yes" --> P["Pause Turn, show inline Approve / Cancel,<br/>ask confirmation"]
  P -- "Approved" --> E["Dispatch tool via CapabilityRegistry"]
  P -- "Cancelled" --> C["Return cancellation to model / stop"]
  G -- "no" --> E
  E --> M
```

### Rules

| Rule | What must stay true |
| --- | --- |
| **RUN-1** | Every `Turn` runs inside a single ReAct loop (`AgentManager`) with at most `MAX_TOOL_CALLS_PER_TURN = 16`. |
| **RUN-2** | Context retains up to `MAX_CONTEXT_TURNS = 6` recent `Turn`s; prior-turn tool outputs are compacted and earlier screenshots are replaced with `[Earlier screenshot omitted]`. |
| **RUN-3** | `capture_screen` images are attached as ephemeral multimodal user messages for the active `Turn` only. |
| **RUN-4** | Replies from the LLM must be plain spoken text with no markdown (no asterisks, bullets, tables, or code fences) for clean `edge-tts` playback. |

**Code and tests.** [agent.py](src/agent/agent.py), [context.py](src/agent/context.py), [prompts.py](src/agent/prompts.py), [llm_client.py](src/agent/llm_client.py). Tests: [test_agent.py](tests/test_agent.py).

## Voice pipeline

Hands-free continuous listening toggles ON/OFF with `` ` `` or the mic button. It captures 16 kHz audio via `sounddevice`, removes Notch's own TTS echo with WebRTC AEC3 (`pywebrtc-audio`), detects speech boundaries with Silero VAD (`VOICE_SILENCE_TIMEOUT`, default `1.2s`), supports TTS barge-in (`VOICE_BARGE_IN_MS`, default `300ms`), and transcribes locally with `faster-whisper`.

### Rules

| Rule | What must stay true |
| --- | --- |
| **VOICE-1** | STT transcription runs locally on the user's machine; raw microphone audio is never sent to an LLM provider. |
| **VOICE-2** | Local stop phrases (`stop`, `cancel`, `never mind`, `abort`, `halt`, `notch stop`, etc.) interrupt speech or work immediately without calling the LLM. |
| **VOICE-3** | Continuous listening respects `VOICE_INACTIVITY_TIMEOUT` (default `120s`). |
| **VOICE-4** | Blocking STT/TTS work runs off the Qt UI thread (`QThread`). |

**Code and tests.** [transcriber.py](src/voice/transcriber.py), [tts.py](src/voice/tts.py), [audio_utils.py](src/voice/audio_utils.py). Tests: [test_voice_pipeline.py](tests/test_voice_pipeline.py).

## Floating notch UI

The UI strictly follows Atomic Design (`tokens.py`, `atoms/`, `molecules/`, `organisms/`, `templates/`, `ui.py`). In collapsed mode it renders as a compact pill with a single-word status or audio `WaveWidget`. In expanded mode it displays the chat transcript, input bar (whose placeholder carries live status), inline approval buttons during pauses, and a stacked settings page.

### Rules

| Rule | What must stay true |
| --- | --- |
| **UI-1** | In expanded mode, live status appears only inside the input textfield placeholder (with inline Approve/Cancel buttons during a `Guarded Action` pause). |
| **UI-2** | In collapsed mode, `status_label` shows only a single activity word (`Thinking`, `Clicking`, `Looking`, `Waiting`, etc.). |
| **UI-3** | Organisms must not directly instantiate or couple to `AgentManager`, `VoiceTranscriber`, `TTSManager`, or `HotkeyThread`. |
| **UI-4** | Atoms import only from `PyQt6` and `ui.tokens`. |

**Code and tests.** [src/ui/](src/ui/), [DESIGN.md](DESIGN.md), [design/COMPONENTS.md](design/COMPONENTS.md). Tests: [test_atomic_ui.py](tests/test_atomic_ui.py), [test_ui.py](tests/test_ui.py).

## Guarded Actions

`write_file` and `run_command` are `Guarded Action`s. Before executing, `AgentManager` pauses the `Turn`, displays inline **Approve / Cancel** buttons in `ApprovalBar`, speaks/shows a human-readable confirmation description, and waits for an explicit decision (click or spoken/typed `"yes"` / `"no"`).

### Rules

| Rule | What must stay true |
| --- | --- |
| **GUARD-1** | Any capability tool with destructive, filesystem-mutating, or shell-executing impact must set `guarded=True` and define `guarded_description_formatter`. |
| **GUARD-2** | `write_file` and `run_command` must never execute without explicit user approval. |
| **GUARD-3** | External/destructive GUI actions (sending messages, deleting, purchasing) are confirmed conversationally before clicking. |

**Code and tests.** [base.py](src/capabilities/base.py), [filesystem.py](src/capabilities/filesystem.py), [shell.py](src/capabilities/shell.py), [approval_bar.py](src/ui/molecules/approval_bar.py). Tests: [test_capabilities.py](tests/test_capabilities.py), [test_agent.py](tests/test_agent.py).

## Desktop and browser automation

## Desktop and browser automation

Low-level OS drivers live in `src/automation/` (ported from `walidboulanouar/freefall` patterns into pure Python):
- `engine.py` (`DesktopEngine`) — Unified facade exposing window management, numbered `#N` element inspection/acting, click/scroll/drag, background/paced typing, shortcuts, capture, and clipboard.
- `win32.py` — `OUR_TAG`, Per-Monitor V2 DPI awareness, `(pid, creation_FILETIME)` identity, Store/UWP `CoreWindow` attribution, Explorer shell filtering, DWM bounds, display enumeration, and password-manager occlusion math.
- `safety.py` — `KillSwitch` (`Esc` × 2 in 1.0 s), `InputArbiter`, listen-only `WH_KEYBOARD_LL`/`WH_MOUSE_LL` `InputMonitor`, and `acting_lock`.
- `elements.py` & `uia_driver.py` — Numbered `#N` `ElementTable`, bounded walk (`3000`/`60000`/`40`), dialog context, `Cf` normalization, password masking, `±1 px` `stale_target` re-location, `IUIAutomation2` 2 s timeouts, and pattern-first UIA execution.
- `input_bg.py` — Non-intrusive `PostMessageW` input, child-editor resolution (`RealGetWindowClassW`, `RichEditD2DPT`), password fail-closed checks, and `verify_typed` readback.
- `input_drive.py` — Tagged `SendInput`, 1-char / 15 ms paced typing, `VkKeyScanExW` layout lookup, modifier guard, held key/button cleanup, `TypingWatch`, `scroll`, and `drag`.
- `capture.py` (`ScreenCapture`) — Pre/post-grab password-manager blackout, long-edge fit (`1280px` max), and 3-stage `ChangeGate`.
- `clipboard.py` — Standalone Windows clipboard get/set helpers.
- `app_locator.py` (`AppLocator`) — Resolves executables, UWP apps, and Start Menu entries (`Get-StartApps`).
- `system_tools.py` — Implements `read_file`, guarded `write_file`, and guarded PowerShell `run_command`.

### Rules

| Rule | What must stay true |
| --- | --- |
| **AUTO-1** | All automation stays pure Python in a single process. |
| **AUTO-2** | Web searches and URLs open in the user's real default browser via `open_url`. |
| **AUTO-3** | Errors return structured dictionaries or raise typed errors handled gracefully without crashing Qt. |

**Code and tests.** [src/automation/](src/automation/). Tests: [test_desktop_tools.py](tests/test_desktop_tools.py).

## Plug-and-play capabilities

Every LLM-callable tool is defined inside `src/capabilities/` using `Capability`, `CapabilityTool`, `CapabilityContext`, and `ToolResult`. `CapabilityRegistry.discover()` is the single source of truth for tool schemas, status text, guarded descriptions, and dispatch.

### Rules

| Rule | What must stay true |
| --- | --- |
| **CAP-1** | One capability per module exporting `CAPABILITY = Capability(...)` (or `CAPABILITIES`). |
| **CAP-2** | Never add hardcoded tool schemas, status `if/elif` chains, or `_dispatch_tool` branches to `agent.py` or `tools.py`. |
| **CAP-3** | Capabilities can be disabled via `enabled=False` or `NOTCH_DISABLED_CAPABILITIES`. |

**Code and tests.** [src/capabilities/](src/capabilities/), [src/capabilities/README.md](src/capabilities/README.md). Tests: [test_capabilities.py](tests/test_capabilities.py).

## Session Memory, App Notes, and transcripts

Conversations auto-save as Markdown transcripts in `conversations/chat_*.md`. On New Chat or app exit, `MemoryManager` distills durable user facts and preferences into `conversations/Memory.md` (`Session Memory`), which is injected into `build_system_prompt()` when populated.

Short per-app instructions (`App Notes`) live in `conversations/app-notes.json` (max `10` apps, `5` notes per app, `200` chars per line), managed via the `app_notes` capability with Windows-safe `msvcrt.locking`, atomic writes, UTF-8 BOM handling, and `plain_note()` prompt-marker stripping. Notes are injected only when the matching app is the active foreground window.

**Code and tests.** [transcript.py](src/agent/transcript.py), [memory_manager.py](src/agent/memory_manager.py), [app_notes.py](src/agent/app_notes.py). Tests: [test_memory_manager.py](tests/test_memory_manager.py), [test_app_notes.py](tests/test_app_notes.py).

## Providers and LLM client

`LLMClient` speaks OpenAI-compatible `/chat/completions` streaming to **Groq**, **OpenRouter**, or **Gemini API**, with bounded HTTP 429 retries, timeout handling, and preservation of Gemini thought signatures and OpenRouter reasoning details.

**Code and tests.** [providers.py](src/agent/providers.py), [llm_client.py](src/agent/llm_client.py). See [docs/providers.md](docs/providers.md).

## Words we use

See [GLOSSARY.md](GLOSSARY.md) for canonical definitions of `Turn`, `Guarded Action`, and `Session Memory`.
