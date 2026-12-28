# Local components

Even though LLM reasoning uses your configured cloud provider (Groq, OpenRouter, or Gemini API), Notch runs voice recognition, echo cancellation, stop-phrase detection, and desktop automation locally on your Windows PC.

## Local voice pipeline (`src/voice/`)

| Component | Library | Role |
| --- | --- | --- |
| Audio capture | `sounddevice` | Captures 16 kHz microphone audio |
| Echo cancellation | `pywebrtc-audio` (WebRTC AEC3) | Cancels Notch's own TTS speaker playback so it does not trigger itself |
| Voice activity detection | Silero VAD | Segments speech boundaries (`VOICE_SILENCE_TIMEOUT`, default `1.2s`) |
| Speech-to-text (STT) | `faster-whisper` | Transcribes audio locally with zero cloud audio upload |
| Barge-in | `VoiceTranscriber` | Interrupts TTS playback after `VOICE_BARGE_IN_MS` (default `300ms`) |

## Pure-Python Windows automation (`src/automation/`)

No AutoHotkey daemon is required. Everything executes in-process under Per-Monitor V2 DPI awareness:

- `desktop.py` (`DesktopAutomation`) — UI Automation (`uiautomation`) control discovery and Win32 `ctypes` / `SendInput` mouse, keyboard, and window operations.
- `app_locator.py` (`AppLocator`) — Resolves executables, UWP apps, and Start Menu entries (`Get-StartApps`).
- `perception.py` (`DesktopPerception`) — On-demand compressed JPEG screenshots (`1280px` max) via `Pillow`.
- `system_tools.py` — Local `read_file`, guarded `write_file`, and guarded PowerShell `run_command`.

## Local storage

- `conversations/chat_*.md` — Auto-saved Markdown transcripts.
- `conversations/Memory.md` — `Session Memory` distilled across conversations.
- `QSettings` — Persisted UI/provider preferences.
