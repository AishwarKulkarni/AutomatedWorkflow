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

Everything executes in-process under Per-Monitor V2 DPI awareness using patterns ported from `walidboulanouar/freefall` (see [research/freefall-windows-automation.md](research/freefall-windows-automation.md)):

- `engine.py` (`DesktopEngine`) — Unified facade combining all Freefall-ported Windows drivers.
- `win32.py` — `(pid, creation_FILETIME)` process identity, Store/UWP `CoreWindow` attribution, Explorer shell filtering, DWM bounds, display enumeration, `OUR_TAG`, and password-manager occlusion math.
- `safety.py` — `KillSwitch` (`Esc` × 2 within 1.0 s), `InputArbiter` user takeover, listen-only `WH_KEYBOARD_LL`/`WH_MOUSE_LL` `InputMonitor`, and `acting_lock` (`msvcrt.locking`).
- `elements.py` — Numbered `#N` `ElementTable`, bounded walk (`3000`/`60000`/`40`), offscreen view narrowing, dialog context, `Cf` normalization, password masking, `±1 px` `stale_target` re-location, and pattern-first `plan_uia_act`.
- `uia_driver.py` (`WinUiaDriver`) — `IUIAutomation2` 2 s timeouts, single `TreeScope_Subtree` cache request, pattern execution (`Invoke`/`Toggle`/`Select`/`Expand`/`Value`/`LegacyIAccessible`/`Focus`).
- `input_bg.py` (`BackgroundInput`) — Non-intrusive `PostMessageW` mouse/wheel/keys/chars, child-editor lookup (`RealGetWindowClassW`, `RichEditD2DPT`), `ES_PASSWORD`/UIA fail-closed checks, and `verify_typed` delivery readback.
- `input_drive.py` (`DriveInput`) — Tagged `SendInput` (`OUR_TAG`), 1-char / 15 ms paced Unicode typing, `VkKeyScanExW` layout lookup, modifier guard, held key/button cleanup, `TypingWatch`, `scroll`, and `drag`.
- `capture.py` (`ScreenCapture`) — Pre/post-grab password-manager blackout, long-edge fit, and 3-stage `ChangeGate` (byte diff → 96×60 thumbnail → 4×4 cell ignoring caret blink).
- `clipboard.py` — Standalone Windows clipboard get/set helpers.
- `app_locator.py` (`AppLocator`) — Resolves executables, UWP apps, and Start Menu entries (`Get-StartApps`).
- `system_tools.py` — Local `read_file`, guarded `write_file`, and guarded PowerShell `run_command`.

## Local storage

- `conversations/chat_*.md` — Auto-saved Markdown transcripts.
- `conversations/Memory.md` — `Session Memory` distilled across conversations.
- `conversations/app-notes.json` — Per-app notes (`AppNotes`, locked with `msvcrt.locking`).
- `QSettings` — Persisted UI/provider preferences.
