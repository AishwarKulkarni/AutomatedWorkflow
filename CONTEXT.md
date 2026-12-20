# Notch System Context

Notch is a **Windows 11-first Python/PyQt6 AI desktop agent** built as a persistent, always-on-top **Dynamic Island** with expressive OLED **Eyes**. It adapts the capabilities, workflows, and strict safety model of [Opensky](OPENSKY_ANALYSIS.md) (read-only reference folder, currently `Notch/` pending rename to `Opensky/`) into a pure Python runtime with **no Electron dependency**.

For canonical domain vocabulary, see [GLOSSARY.md](GLOSSARY.md). For architectural trade-offs, see `docs/adr/`.

---

## Current State vs Target Architecture

### Current implementation
The HTTP adapters declare the desktop function and preserve call IDs across tool results. The executor serializes input batches, binds AI input to the captured window and screen, checks focus during typing and rechecks click targets after pointer settling. An unchanged screen after model-directed clicking or typing ends the task conservatively. Dynamic screens can require a fresh request.

Settings → Your AI → ChatGPT Plan opens browser sign-in through an installed Codex app-server. Each Task starts an ephemeral thread with the desktop dynamic tool. Tool calls use the shared executor, and the connector returns a fresh screen with the result. Chat and the Pointer Reply Box display deltas in memory until the final reply is saved. The connector requires a compatible installed CLI.

Local Commands include literal typing, validated chords, browser tabs, zoom, selection, formatting, screenshot copy, recording, and pointer clicks. Named clicks resolve unique foreground controls. Workflows validate local steps before save and replay, support named clicks, cancellable four-second wait-for checks and immediate expect checks, and report the failed step number. Typed save/delete/list/run and inline placeholder arguments stay local. Sensitive Workflow steps retain mandatory review. Speculative voice execution is limited to open and scroll actions.

Polite exact open requests such as `can you open file manager?` route to the local allowlisted File Explorer launcher. The shared desktop tool instructions and schema now explicitly require `effect` on every Action, including `navigate` for app and folder opens. Invalid effects remain blocked before input.
The local launcher also resolves the observed `file managegr` typo and `brave browser` alias to verified allowlisted targets. Custom gateway HTTP status errors such as Ollama's 500 are mapped to a recovery message rather than exposing a raw Python HTTP exception.
Natural direct requests to open or launch an allowlisted app or folder are resolved locally, including polite wording and generic `browser` before a specific browser name. The matcher recognizes every current Windows allowlist name, rejects negated or combined requests, and leaves final install/path verification to the Windows launcher.
Ordinary conversation, including greetings, general questions and writing requests, now uses a text-only provider request without screen capture, control hints, or desktop tools. Requests about the current screen or for desktop Actions still receive the guarded Action path.

Settings and Setup expose pinned Whisper v1.9.2 and Codex 0.178.0 Windows x64 downloads, byte progress, cancellation and retry. Archives are verified before extraction to fixed runtime names. Voice readiness uses multipart silence inference with bounded startup polling. Connector readiness checks its version executable. Microphone diagnostics capture at most five seconds and transcribe locally without executing the transcript. Setup practice waits up to 20 seconds for an external foreground window, released input and 400 ms of stable target identity/geometry. It counts only successful local actions; users may explicitly skip practice without claiming success and rerun Setup from Settings. Foreground guards ignore changing captions while retaining handle, PID, executable and bounds checks. The source accessibility worker launches by absolute file path in isolated Python so it works without PYTHONPATH or a project working directory; native hyperlink/tab/radio roles are normalized. Local AI model downloads are excluded from this preparation flow. AI requests include up to 20 recent text messages within a 16,000-character budget. Explicit conversation follow-ups omit screen capture, accessibility hints and desktop tools. New Chat cancels the current Task and clears context. Spoken requests are stored in the transcript. HTTP providers request streams and display text deltas before validating the completed tool response. OpenAI Responses requires a completed response event; Chat Completions requires a committed finish reason. Incomplete streams never execute Actions. Live task sessions now use authenticated WebSockets for Google Gemini Live, OpenAI Realtime and OpenRouter Live. Local Whisper reserves built-in commands before non-local utterance audio is sent. Screen frames update at up to one per second while a task response is pending. Approval audio stays local because the socket receive/send loop pauses while the shared executor requests review. Failed connections end the task. The next user request creates a fresh session without replaying prior Actions. See the [original feature assessment](docs/opensky-notch-feature-gaps.md).
- `src/main.py` — single-instance `QLocalServer` lock, `take_provider_env()` secret scrubbing, wires `WindowsDriver` + `UiaWorkerClient` + `SecretVault` + `Notch` + `NotchAgent`, opens `setup` on first run.
- `src/core/diagnostics.py` — bounded rotating debug log at `%LOCALAPPDATA%\Notch\notch-debug.log` (2 MB plus three backups), mirrored to the terminal by `run_notch.bat`. The app records task routing, Action and approval outcomes, voice state, workflow progress, provider rounds, and UI/settings transitions using metadata only; it excludes prompts, transcripts, typed text, screen contents, URLs, and credentials.
- `src/ui/tokens.py` — matte obsidian (`#151517`) + OLED cyan (`#36E4FF`) palette (no legacy mint `#00FF7F`), `>= 13 px` typography, focus rings, motion helper, and QSS builders.
- `src/ui/atoms/` — `PixelEyesWidget` (20 expressions + 8 agent states + reduced motion), `IconButton`, `MicButton`, `PrimaryButton`, `SecondaryButton`, `DangerButton`, `BrandLabel` (`"Notch"`), `HeadingLabel`, `TitleLabel`, `BodyLabel`, `CaptionLabel`, `ChatLineEdit`, `ToggleSwitch`, `Badge`.
- `src/ui/molecules/` — `NotchHeader`, `ViewSwitcher`, `ChatInputBar`, `ChatTranscript`, `StopButton`, `SettingRow`, `WorkflowRow`.
- `src/ui/organisms/` — `ChatPanel`, `WorkflowsPanel`, `SettingsPanel` (incl. `Test connection` vision probe + Credential Manager status feedback), `SetupPanel`.
- `src/ui/templates/` — `NotchShell` (dead-center collapsed pill + transparent hover Stop Circle zone), `ScreenOverlay` (Pointer Reply Box, `label`/`box`/`line`, Numbered Controls, Virtual Pointer), `ApprovalOverlay` (`WindowDoesNotAcceptFocus`, scroll-to-end, 400 ms mouse+keyboard settle, 24 s auto-reject), `NotchTray`.
- `src/ui/ui.py` — thin `Notch` coordinator wiring shell, overlay, approval sheet, tray, config/workflow stores, secret vault, guard, router, hotkeys, and `{{field}}` workflow prompts.
- `src/core/` — `agent.py` (live background turn-runner, epoch cancel, 20-round AI tool loop, thread-safe Approval Sheet bridge, local-only voice controller), `executor.py` (safe 14-action executor, JPEG encoder, streaming silent WebM recording through PyAV, zero fallback on ambiguous timeout), `config.py`, `options.py`, `secrets.py` (Windows Credential Manager via `ctypes` `advapi32`, zero plaintext fallback), `trouble.py`, `commands.py`, `shortcuts.py`, `numbers.py`, `workflows.py`, `router.py`, and `safety/` (`map.py`, `cost.py`, `question.py`, `guard.py`).
- `src/drivers/` — `base.py`, `windows.py`, `uia_worker.py`, `apps.py`, `pointer.py`, `hotkey.py`, `windowing.py`, `ocr.py` (live Windows 11 `Windows.Media.Ocr` async integration when `winrt-*` bindings are installed; point/label-only).
- `src/voice/` — `capture.py`, `vad.py`, `whisper_client.py`, `early.py`, `answer.py`.
- Voice frame processing now hands local Whisper inference to background workers so a slow transcription cannot fill the capture queue and trigger a false microphone stall. The capture watchdog logs whether a stall came from missing frames, queue overflow, or a frame processor error; it does not log audio or transcripts.
- `src/providers/` — `base.py`, `factory.py`, `stream.py`, `custom.py`, `openai.py`, `openrouter.py`, `gemini.py`, `codex.py`, `local_vision.py`, `live.py`.
- `src/runtime/` — `downloader.py`, `whisper_server.py`, `llama_server.py`, `codex_connector.py`.
- `tests/` — offline regression and integration tests using fake drivers, synthetic captures and provider transports.
- `src/runtime/installer.py` — verified runtime archives install under the user data directory. Local AI model downloads are excluded.

### Target Modular Architecture
```text
src/
├── main.py                      # App entry, single-instance lock, env secret scrubbing
├── ui/                          # Strict Atomic Design (PyQt6 only)
│   ├── tokens.py                # Obsidian + OLED cyan tokens, >=13px scale, QSS builders
│   ├── atoms/                   # PixelEyesWidget, buttons, inputs, labels, ToggleSwitch, Badge
│   ├── molecules/               # NotchHeader, ViewSwitcher, ChatInputBar, ChatTranscript,
│   │                            # StopButton, SettingRow, WorkflowRow
│   ├── organisms/               # ChatPanel, WorkflowsPanel, SettingsPanel, SetupPanel
│   ├── templates/               # NotchShell (Dynamic Island), ScreenOverlay, ApprovalOverlay
│   └── ui.py                    # Thin Notch coordinator wiring state & controller signals
├── core/
│   ├── config.py                # Atomic JSON preferences & chat history (%LOCALAPPDATA%\Notch\)
│   ├── secrets.py               # Windows Credential Manager (keyring/DPAPI), env stripping
│   ├── options.py               # Strict allowlist validator for settings mutations
│   ├── commands.py              # 14-action schema, strict validate() (incl. step.effect), Local Commands
│   ├── shortcuts.py             # Exact phrase -> Action table & follow-up scroll state
│   ├── workflows.py             # Saved Workflow templates ({{field}}), atomic persistence, replay
│   ├── numbers.py               # Temporary Numbered Controls (max 48, 20 s TTL)
│   ├── trouble.py               # Friendly error-to-recovery mapping
│   └── safety/
│       ├── guard.py             # Pre/post Action checks, focus/patch binding, replay prevention
│       ├── cost.py              # Local risk classifier (pay/delete/run/send/record/move/agree/unknown)
│       ├── question.py          # Plain-fact Approval Sheet text, visible Unicode escapes, multi-chunk quotes
│       └── map.py               # Control sanitization, secret redaction, hit-testing
├── providers/
│   ├── base.py                  # Common adapter contract, 20-round cap, strict single tool call
│   ├── stream.py                # 1 MiB SSE reader, fatal UTF-8, strict finish_reason commit
│   ├── openai.py                # OpenAI Responses API (store: false) + OpenAI Realtime (opt-in)
│   ├── gemini.py                # Gemini HTTP + Gemini Live WS (opt-in)
│   ├── openrouter.py            # OpenRouter HTTP (+ optional Live)
│   ├── codex.py                 # ChatGPT plan via pinned `codex app-server --stdio`
│   ├── custom.py                # URL-bound OpenAI-compatible gateway (Ollama/LM Studio/vLLM/Azure)
│   └── local_vision.py          # Local llama-server Qwen3-VL 2B / Ollama vision adapter
├── voice/
│   ├── capture.py               # 20 ms Int16 PCM mic capture (16 kHz / 24 kHz)
│   ├── vad.py                   # Energy VAD, 260 ms local pause / 360 ms remote, 900 ms think cap
│   ├── whisper_client.py        # Loopback HTTP client for whisper-server.exe (secret URL prefix)
│   ├── early.py                 # Speculative transcription 120 ms into pause for fast Local Commands
│   └── answer.py                # Local-only voice approval gate (8 quiet frames, whole-word match)
├── drivers/
│   ├── base.py                  # Abstract OS driver interface (enables future macOS/Linux)
│   ├── windows.py               # ctypes SendInput (incl. scroll), ClipCursor, GetAsyncKeyState, foreground
│   ├── uia_worker.py            # Dedicated persistent Python IUIAutomation worker (MTA, killable)
│   ├── ocr.py                   # Offline Windows 11 WinRT Windows.Media.Ocr (point/label-only)
│   ├── hotkey.py                # WH_KEYBOARD_LL hook (bare ` suppression, Ctrl+Space, Esc)
│   ├── pointer.py               # Virtual Pointer borrow/restore + relative hand-delta
│   └── apps.py                  # Allowlisted Windows app/folder & MSIX launcher (no PATH shell)
└── runtime/
    ├── downloader.py            # Resumable HTTPS .part downloader + SHA-256 verification
    ├── whisper_server.py        # Managed whisper-server.exe (+ compat fallback on 0xc000001d)
    ├── llama_server.py          # Managed llama-server.exe (Qwen3-VL 2B, --offline --no-webui)
    └── codex_connector.py       # Optional pinned @openai/codex download (SHA-512 verified)
```

---

## Key Architectural Boundaries

| Boundary | Rule |
|---|---|
| **3-Window Isolation** | `NotchShell` (Dynamic Island), `ScreenOverlay` (click-through marks, numbers, Virtual Pointer, **Pointer Reply Box**), and `ApprovalOverlay` (non-focusable **Approval Sheet**, `WDA_EXCLUDEFROMCAPTURE`) are separate top-level PyQt6 windows. |
| **UI ↔ Automation** | `src/ui/` never executes Win32 input, reads UIA directly, or holds API keys. It emits intents and renders state. |
| **Platform Driver Seam** | All OS-specific code lives under `src/drivers/`. Core logic (`src/core/`) depends only on `drivers/base.py`. |
| **UIA Worker Process** | `uia_worker.py` runs out-of-process on a dedicated MTA thread so hung third-party apps can be terminated cleanly without freezing the Dynamic Island. Returns opaque SHA-256 IDs only; never returns passwords or editable values. |
| **Local Servers** | `whisper-server.exe` and `llama-server.exe` listen only on `127.0.0.1` with an ephemeral port and random 16-byte hex URL prefix, tied to parent exit. |
| **Secret Boundary** | API keys live exclusively in Windows Credential Manager (`keyring`/DPAPI). `*_API_KEY` env vars are captured in memory at boot and deleted from `os.environ` before spawning helpers/apps. |

---

## Local Data Paths (Windows)

All persistent state lives under `%LOCALAPPDATA%\Notch\` (atomic temp-file + `os.replace` writes):
- `preferences.json` — provider, model, review policy, hotkeys, appearance, setup state (no plaintext API keys).
- `workflows.json` — saved Workflow names and template steps.
- `chats.json` — persisted local Chat transcripts (cleared by user / Clear History).
- `models\` — downloaded Qwen3-VL 2B GGUF + mmproj (~1.93 GB, only if local AI is chosen).
- `vendor\` — downloaded SHA-256-verified `whisper-1.9.2` runtime + `ggml-base-q5_1.bin` (~60 MB) and `llama-server.exe`.
- `connector\` — optional pinned `@openai/codex` binary.
- `%USERPROFILE%\Videos\Notch-*.webm` — silent recordings from `record`.

Screenshots, live audio buffers, and `Control` maps are **strictly ephemeral** in memory and never persisted to disk.

---

## Architectural Decision Records

- [ADR-0001: Pure Python/PyQt6 Dynamic Island Instead of Electron](docs/adr/0001-python-pyqt6-dynamic-island.md)
- [ADR-0002: Windows 11-First with Platform Driver Boundary](docs/adr/0002-windows-first-driver-boundary.md)
- [ADR-0003: Native Python UIAutomation Worker and WinRT OCR](docs/adr/0003-native-uia-and-winrt-ocr.md)

### Remaining Windows features implemented

- Settings persist custom instructions, opt-in control-name sharing, slow action pacing, launch-at-login, listen-on-opening, interface/speech languages and automatic release checks. Switching provider clears Live consent and remote control-hint sharing. All four global shortcuts have recording fields with conflict checks.
- First-run Setup includes provider/key configuration, connector sign-in, connection tests, downloads, microphone diagnostics and practice. Scrollable layouts and native font fallbacks support default and high-DPI rendering.
- DeepSeek, Vercel AI Gateway and TrustedRouter use curated fixed endpoints and the shared HTTP tool protocol. OpenAI and gateway model discovery are available in More models. Provider readiness probes use a valid synthetic image.
- Interface labels support English, Korean, Simplified Chinese and Traditional Chinese with English fallback. Local shortcut phrases cover the reference language catalog. Speech-language selection is passed to local Whisper. Reference translations retain the MIT notice in assets/Opensky-LICENSE.txt and packaged licenses/.
- Verified fixed application paths cover Chrome, Edge, Firefox, Brave, VS Code and Office applications in addition to the system catalog. Screen recordings stream into standard silent WebM files and publish atomically.
- NotchCLI emits NDJSON text updates and uses the isolated native Approval Sheet for risky actions. It opens no Dynamic Island. Ctrl+C cancels the task.
- Windows builds produce Notch.exe, NotchCLI.exe, a portable ZIP and a per-user Inno Setup installer. Package checks reject user data, secrets and unexpected links. The packaged UIA worker runs through the console executable, initializes COM as MTA and supports a non-enumerating health check.
- Updates check the fixed GitHub repository, validate stable versions and exact installer asset URLs, verify the published SHA-256 and optionally a pinned Authenticode identity, and install only after the user chooses Install. Publishing and signing are release operations outside this local build.
- Windows CI runs offline regressions, builds both launchers and the installer, and uploads build artifacts without publishing a release.

Live provider/model acceptance, microphone capture and interactive desktop acceptance remain pending the user's later checks. macOS/Linux drivers remain post-v1. Local AI model downloads remain excluded.

Local helper servers are assigned to Windows kill-on-close jobs. A forced-parent-exit regression verifies that native helper processes are not orphaned. Audio processing uses a bounded worker queue so transcription does not block the native capture callback.

Typed Chat requests dispatch on Return/Enter key release. Holding Enter cannot start or repeat a desktop Task, and the submission key is released before the executor checks for user takeover. Native line-edit commit signals remain available to Settings fields. Takeover and focus guards remain active.
