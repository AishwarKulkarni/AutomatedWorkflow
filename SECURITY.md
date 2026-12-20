# Notch Security & Privacy

Notch can see your screen and send real mouse and keyboard input on Windows 11. Security and user control are foundational design constraints, adapted from Opensky's safety model and hardened for Windows.

---

## 1. Threat Model & Core Defenses

| Risk | Mitigation |
|---|---|
| **Prompt injection / misleading screen text** | Control names are regex-sanitized, capped at 48 hints, and framed as untrusted data. Approval Sheet never displays model prose — only local facts. |
| **Click/typing in the wrong window** | Every Action batch binds to foreground window PID/exe + control `RuntimeId` (UIA) + pixel patch crop. Focus change, user input, or pixel mismatch halts execution immediately. |
| **Accidental approval (clickjacking, buffered keys, audio spoofing)** | Approval Sheet is a separate non-focusable, content-protected window. 400 ms settle applies to **both** mouse and `Ctrl+Shift+Enter`. Long text requires scroll-to-end. `pay`, `delete`, `run`, `unknown`, and unnamed clicks **cannot** be approved by voice. 24 s silence = No. |
| **Duplicate/replayed actions** | Zero automatic retries of clicks or typing after ambiguous timeout. `Guard.retry` blocks repeating unchanged failed/no-effect actions. |
| **Credential leakage** | API keys stored exclusively in Windows Credential Manager (`keyring`/DPAPI) — **no plaintext fallback**. `*_API_KEY` env vars are scrubbed from `os.environ` before spawning helpers/apps. Logs/errors never echo raw auth headers or WS URLs. |
| **Shell injection** | Zero shell execution for model output, screen text, or app launching. Windows app launches use a fixed allowlist + `realpath` verification (`shell=False`). |
| **Local server abuse** | `whisper-server.exe` and `llama-server.exe` listen only on `127.0.0.1` with an ephemeral port and random 16-byte hex URL prefix, owned by a Windows kill-on-close job so a parent crash also terminates the server. |
| **Compromised downloads** | On-demand Whisper, Qwen3-VL 2B, and Codex binaries verify exact pinned SHA-256 / SHA-512 digests before atomic rename; mismatched `.part` files are deleted. |

---

## 2. What Leaves Your PC

| Connection | Data Sent & Recipient |
|---|---|
| **Local Commands** | Nothing. Zero screenshot, zero AI call. `copy_region` replaces clipboard; `record` writes silent `.webm` locally. |
| **Local On-Device (`llama-server` + Whisper)** | Nothing after the one-time SHA-256-verified downloads from Hugging Face / release host. |
| **Ollama / Custom Server** | Prompt/transcript, custom instructions, recent chat, tool results, and current screenshots sent **only** to your configured URL. Whisper stays local. Private LAN HTTP shows a warning first; remote URLs require HTTPS. |
| **ChatGPT Plan (`codex app-server`)** | Prompts/transcripts and selected screenshots via local Codex (`ephemeral: true`, `sandbox: "read-only"`, shell/web tools disabled). Voice stays on-PC with Whisper. |
| **OpenAI API** | Text + screenshots via Responses API (`store: false`). Whisper stays local. |
| **OpenAI Realtime (opt-in)** | After local command recognition, non-local utterance audio and selected screen frames are sent to OpenAI during the task. |
| **Google Gemini HTTP** | Text + screenshots via Gemini API. Whisper stays local. |
| **Google Gemini Live (opt-in)** | After local command recognition, non-local utterance audio and up to one primary-screen update per second are sent to Google while the task response is pending. |
| **OpenRouter HTTP / Live (opt-in)** | Text + screenshots (and audio+screen only if Live is explicitly enabled) routed to OpenRouter and the chosen upstream model provider. |

- **No silent cloud fallback:** If local Whisper or local `llama-server` fails, Notch stops and notifies you. It never sends audio or screenshots to a cloud provider instead.
- **Settings → Voice → "Who hears you"** always names the exact recipient of your microphone audio.

---

## 3. Global Backtick (`\``) Keyboard Hook

- Notch installs a Windows low-level keyboard hook (`WH_KEYBOARD_LL`) solely to:
  1. Intercept the configured voice toggle (default bare `` ` ``) globally — including in **Collapsed View** — and suppress it so text fields never receive `` ` ``.
  2. Intercept `Ctrl+Space` (expand/collapse) and `Esc` (stop/collapse).
- Synthetic events sent by Notch itself (`LLKHF_INJECTED`) are ignored so the hook never loops or triggers takeover.
- The hook **never** logs, records, or transmits keystrokes. It pauses interception while recording a custom shortcut in Settings.

---

## 4. Approval Policy Details

- **`Only when it matters` (default):** Prompts before `pay`, `delete`, `run`, `send`, `record`, `move`, `agree`, and `unknown`. Local classifier uses button name, foreground exe path/category, and key chord (`Enter` in terminals = `run`; `Enter` in chat apps = `send`). Model `step.effect` is validated at runtime and can **only add** risk.
- **`Every click and keystroke`:** Prompts before every click, typing, recording, region capture, and non-navigation shortcut.
- **`Never`:** Skips model Action prompts, **except** Numbered Controls and sensitive Workflow steps, which always ask. Switching AI providers or gateway URL resets `Never` back to `Only when it matters`.
- **Multi-chunk typing safety:** Notch records **all** `type` chunks within a Task so subsequent `Send`/`Run` prompts display the exact full text being submitted (escaping hidden/bidi Unicode).
- **Local-only voice approval:** During an open Approval Sheet, audio routes exclusively to local Whisper (never to a live cloud model) and requires 8 quiet PCM frames after the sheet appears. Only whole-word matches count, and high-risk categories (`pay`, `delete`, `run`, `unknown`, unnamed clicks) require a click or `Ctrl+Shift+Enter`.

---

## 5. UIA Worker, OCR & Ephemeral Data

- **Persistent Python `IUIAutomation` worker (`uia_worker.py`):** Runs out-of-process with scrubbed env and `PER_MONITOR_AWARE_V2`. Excludes `Edit`, `ComboBox`, `Spinner`, `IsPassword`, and `IsOffscreen`. Returns only opaque SHA-256 element IDs, whitelisted roles, sanitized names, and bounding rects — never passwords or editable values.
- **Offline WinRT OCR (`ocr.py`):** Runs strictly on Windows 11 locally. Point/label-only — OCR matches can never trigger a click without Guard verification.
- **Capture exclusion:** `ScreenOverlay`, **Pointer Reply Box**, and `ApprovalOverlay` apply `WDA_EXCLUDEFROMCAPTURE` so screenshots never include Notch's own overlays or approval dialogs.
- **At-rest storage (`%LOCALAPPDATA%\Notch\`):**
  - `preferences.json`, `workflows.json`, `chats.json` (atomic temp-file + `os.replace`, **no API keys**).
  - API keys live exclusively in Windows Credential Manager (`keyring`/DPAPI). Custom gateway keys are bound to normalized `base_url + "\n"`.
  - Screenshots, audio clips, and UIA control maps are **never** written to disk.

---

## 6. Reviewing Changes

Before merging any change touching:
- **Control/Input:** Verify batch validation (incl. `step.effect`), cancellation during waits, focus loss, target swap, and zero retries on ambiguous timeout.
- **Approval/UI:** Verify `ApprovalOverlay` stays non-focusable and `WDA_EXCLUDEFROMCAPTURE`, both mouse and keyboard honor the 400 ms settle, and `tokens.py` remains the sole styling source.
- **Providers/Secrets:** Verify env scrubbing, URL-bound gateway keys, redirect rejection, no silent cloud fallback, and clean error scrubbing.
- **Downloads/Servers:** Verify pinned SHA-256/SHA-512 checks, `127.0.0.1` + random secret prefix, and parent-exit cleanup.
