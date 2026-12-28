# Security and privacy

Notch can inspect your screen, control desktop apps via Windows UI Automation and Win32 input, read/write local files, and run PowerShell commands. Keep your API keys private, review every `Guarded Action`, and never commit secrets or personal transcripts.

## Reporting a vulnerability

If you find a `Guarded Action` bypass, unintended data exposure, or credential leak:
- Do **not** post real API keys, personal screenshots, or exploit logs in public issues.
- Report privately to the repository maintainer with steps to reproduce using synthetic data.
- Revoke any exposed provider key immediately at Groq, OpenRouter, or Google AI Studio.

## What leaves your computer?

| Component | What gets sent and where |
| --- | --- |
| **Voice input (STT)** | **Nothing leaves your computer.** `faster-whisper`, Silero VAD, and WebRTC AEC3 run locally on 16 kHz microphone audio. |
| **Stop phrases** | Recognized locally before any LLM call. |
| **LLM requests (Groq / OpenRouter / Gemini API)** | User text/transcript, compacted recent conversation (`MAX_CONTEXT_TURNS = 6`), `Session Memory` (`conversations/Memory.md` if populated), tool results (password fields masked to role + rect with zero name/value), and on-demand `capture_screen` JPEG screenshots (`1280px` max, with known password-manager windows blacked out pre/post-grab) for the active `Turn`. |
| **TTS output (`edge-tts`)** | Assistant reply text is sent to Microsoft Edge's TTS service to synthesize spoken audio. |
| **Desktop & browser tools** | Run locally in pure Python (`uiautomation`, Win32 `PostMessageW`/`SendInput` tagged with `OUR_TAG`, listen-only `WH_KEYBOARD_LL`/`WH_MOUSE_LL` `Esc×2` kill switch, `open_url` in your default browser). |
| **Transcripts & Memory** | Saved locally in `conversations/chat_*.md` and `conversations/Memory.md`. Never uploaded by Notch except when distilled via your configured LLM provider. |

## Guarded Action safety model

Notch pauses execution whenever a `Guarded Action` is proposed:
- `run_command` (PowerShell execution) — **`guarded=True`**
- `write_file` (creating, overwriting, or appending local files) — **`guarded=True`**

Before executing either tool, `AgentManager` pauses the `Turn`, shows inline **Approve / Cancel** buttons in `ApprovalBar`, and waits for explicit user approval (click or spoken/typed `"yes"` / `"no"`).

GUI actions with external or destructive impact (sending messages, deleting files, completing purchases) are instructed to be confirmed conversationally before clicking.

## Credential and key handling

- Provider keys live in `src/.env` (`GROQ_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`).
- Never hardcode keys in source files, tests, docs, or commits.
- Keep `src/.env` and `conversations/` out of version control (listed in `.gitignore`).

## Reviewing contributions

| Area | Check before merging |
| --- | --- |
| Capabilities (`src/capabilities/`) | Mutating/destructive/shell tools set `guarded=True` and provide `guarded_description_formatter`. No hardcoded tool dispatch in `agent.py` or `tools.py`. |
| Agent loop (`src/agent/`) | Context compaction omits old screenshots (`[Earlier screenshot omitted]`). Guarded Action pause cannot be skipped by LLM output. |
| Voice (`src/voice/`) | Raw audio stays local. Stop phrases interrupt immediately. |
| UI (`src/ui/`) | Atomic Design boundaries preserved. Organisms do not import/instantiate services directly. |
| Tests (`tests/`) | Use mocked providers and synthetic inputs; no real keys or destructive shell commands. |
