# Notch

**A persistent, always-on-top Dynamic Island for Windows 11 that controls your desktop by voice or text — built in pure Python and PyQt6, with no Electron.**

Notch stays tucked at the top of your screen as a matte obsidian pill with expressive OLED cyan Eyes. Press `` ` `` to talk anywhere (even while collapsed), press `Ctrl+Space` to expand into Chat, Workflows, and Settings, and stay in charge of every risky click, send, delete, or command with local approval checks.

> **Status:** Architecture and specification complete; the current codebase provides the Atomic Design PyQt6 Dynamic Island shell (`src/ui/`). Desktop control, voice, and AI provider modules are tracked in [ROADMAP.md](ROADMAP.md).

[Product Guide](PRODUCT.md) · [Design System](DESIGN.md) · [Security & Privacy](SECURITY.md) · [Roadmap](ROADMAP.md) · [System Context](CONTEXT.md) · [Glossary](GLOSSARY.md)

---

## Core Experience

- **Collapsed View (Eyes only):** Sits always on top at center screen (`170×64`). No clutter, dots, or waveforms. Eye expressions and subtle color shifts show idle, sleeping, listening, thinking, working, waiting for approval, done, and error states.
- **Hover Stop Circle:** During an active Task, hovering over the collapsed pill reveals a clean **Stop Circle** just outside its right edge for instant one-click cancellation.
- **Pointer Reply Box:** When a text answer arrives while collapsed, a click-through **3-line auto-scrolling caption box** follows your mouse cursor (flipping left near the screen edge, excluded from screenshots) and fades out 4 seconds after completion. Full replies are always kept in Chat.
- **Expanded View:** Press `Ctrl+Space` (or double-click the pill) to morph smoothly into `Chat`, `Workflows`, and `Settings`, plus first-run `Setup`.
- **Local-First Voice:** Press `` ` `` (backtick) anywhere to toggle the microphone **even in Collapsed View**. Backtick input is suppressed globally so it never types into text fields. By default, speech is transcribed locally with Whisper; simple commands like `"scroll down"` or `"open downloads"` run instantly with zero screenshots and zero AI calls.

---

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `` ` `` (Backtick) | Toggle microphone on/off globally (works collapsed; suppressed from text fields; rebindable in Settings) |
| `Ctrl + Space` | Expand / collapse the Dynamic Island |
| `Esc` | Stop active Task or listening; press again within 1 s to collapse |
| `Ctrl + Shift + Enter` | Approve the visible **Approval Sheet** by keyboard |

> **Using code editors or terminals?** Bare `` ` `` blocks typing backticks while Notch runs. Rebind it to `Ctrl+` `` ` ``, `Alt+` `` ` ``, or any custom combo in **Settings → Shortcut**.

---

## Supported AI Connections

| Connection | How It Works | Auth / Requirements |
|---|---|---|
| **ChatGPT Plan** | Uses `codex app-server --stdio` (read-only sandbox, ephemeral thread) | ChatGPT account |
| **Keep it local (On-device)** | Bundled-on-demand `llama-server.exe` + Qwen3-VL 2B (~1.93 GB) + Whisper | Nothing leaves your PC |
| **OpenAI API** | Responses API (`store: false`); optional **OpenAI Realtime** live voice (opt-in) | `OPENAI_API_KEY` (Credential Manager or env) |
| **Google Gemini** | Gemini HTTP API; optional **Gemini Live** voice+screen (opt-in) | `GEMINI_API_KEY` |
| **OpenRouter** | HTTP models (+ optional Live voice, opt-in) | `OPENROUTER_API_KEY` |
| **Ollama / Custom Server** | Any OpenAI-compatible server (Ollama, LM Studio, vLLM, Azure OpenAI) | Server URL (+ optional key bound to URL) |

---

## Running Locally (Current Shell)

Requires **Windows 11** and **Python 3.13** (with `venv`).

```powershell
.\run_notch.bat
```

Or manually:

```powershell
.\venv\Scripts\activate
pytest
python src/main.py
```

---

## Docs Index

- [GLOSSARY.md](GLOSSARY.md) — canonical domain terminology
- [CONTEXT.md](CONTEXT.md) — architecture, module map, boundaries, and local data paths
- [PRODUCT.md](PRODUCT.md) — feature-by-feature specification and rule IDs
- [DESIGN.md](DESIGN.md) — obsidian + OLED cyan design tokens, motion, accessibility, and copy rules
- [SECURITY.md](SECURITY.md) — threat model, Approval Policy, data sharing, DPAPI secrets, and hook isolation
- [ROADMAP.md](ROADMAP.md) — phased build plan
- [AGENTS.md](AGENTS.md) — engineering, Atomic Design, and safety rules for contributors and agents
- [OPENSKY_ANALYSIS.md](OPENSKY_ANALYSIS.md) — full technical reference analysis of Opensky v0.9.2
- `docs/adr/` — [ADR-0001](docs/adr/0001-python-pyqt6-dynamic-island.md), [ADR-0002](docs/adr/0002-windows-first-driver-boundary.md), [ADR-0003](docs/adr/0003-native-uia-and-winrt-ocr.md)

## Windows builds and terminal usage

Install development dependencies with the workspace interpreter:

`venv\Scripts\python.exe -m pip install -r requirements-dev.txt`

Build the folder distribution and per-user installer:

`powershell -File scripts\build_windows.ps1`

The build runs offline tests, builds the desktop and terminal launchers, checks package contents, runs an offscreen launch check and an accessibility-worker initialization check, then compiles the installer. The Inno Setup compiler is downloaded from its pinned official release and checksum-verified.

Artifacts appear under `dist/`:

- `Notch-Windows-x64.zip` contains the portable folder.
- `Notch-Setup.exe` installs for the current Windows user.
- `Notch/NotchCLI.exe "scroll down"` runs a terminal request and emits NDJSON. Risky actions use the native Approval Sheet.

Configure the AI and API keys through Settings or Setup. API keys remain in Windows Credential Manager. Voice and Codex assets download separately through the app. Local AI model downloads are excluded.

Optional update checks query `AishwarKulkarni/AutomatedWorkflow` releases. Publish an installer asset named `Notch-Setup.exe` under a stable version tag to make it discoverable. Publisher certificate verification can be enabled by setting the pinned thumbprint in `src/runtime/updates.py`. This build does not publish releases or sign binaries.

## Languages and voice

Interface labels support English, Korean, Simplified Chinese and Traditional Chinese with English fallback. Restart after changing the interface language. Local Whisper speech-language selection is independent. The imported reference translations and command phrases retain their MIT notice in `assets/Opensky-LICENSE.txt`.

Live voice requires explicit provider opt-in. Built-in commands are recognized locally first. Non-local requests use the selected provider's WebSocket session, with current screen updates while waiting for its response. A disconnected task stops. Speak or type a new request to establish a fresh session.
