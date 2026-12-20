# Notch Roadmap

Build dependable everyday control first. A missed click is annoying; a click or keystroke in the wrong window can do harm. Every phase includes automated regression tests before moving on.

---

## Phase 0 — Foundation & Docs (Done)
- Clean Atomic Design PyQt6 Dynamic Island shell (`src/ui/`) with animated Eyes (`PixelEyesWidget`).
- Full reference analysis of Opensky v0.9.2 ([OPENSKY_ANALYSIS.md](OPENSKY_ANALYSIS.md)).
- Shared domain vocabulary ([GLOSSARY.md](GLOSSARY.md)), architecture ([CONTEXT.md](CONTEXT.md)), ADRs (`docs/adr/`), and customized specs (`PRODUCT.md`, `DESIGN.md`, `SECURITY.md`, `AGENTS.md`).

---

## Phase 1 — Design Token Polish & Dynamic Island Shell
- Remove legacy `#00FF7F` mint from `src/ui/tokens.py`; align to obsidian (`#151517`) + OLED cyan (`#36E4FF`) + calm semantic colors + `>= 13 px` typography.
- Add transparent right-side hover zone and external **Stop Circle** to `NotchShell` (visible only on hover during active Tasks).
- Implement Eyes state mapping (idle/sleep/listen/think/scan/approval/done/error).
- Build `ScreenOverlay` (click-through, `WDA_EXCLUDEFROMCAPTURE`) with **Pointer Reply Box** (3-line auto-scroll, cursor-following with edge flip, 4 s auto-dismiss).
- Implement `WH_KEYBOARD_LL` global hotkey hook (bare `` ` `` mic toggle suppressed from text fields, `Ctrl+Space` expand/collapse, `Esc` stop-then-collapse).
- Add atomic `preferences.json` / `chats.json` persistence in `%LOCALAPPDATA%\Notch\` and System Tray icon.

**Done when:** Collapsed pill, Eyes expressions, hover Stop Circle, Pointer Reply Box, `` ` `` suppression, `Ctrl+Space`, and chat persistence all work with zero flickering and pass pytest.

---

## Phase 2 — Safe Windows Control Core & Approval Sheet
- Implement `src/drivers/base.py` and `src/drivers/windows.py` (`ctypes` `SendInput` for clicks, keys, and scroll; `ClipCursor` Virtual Pointer pin; `GetAsyncKeyState` takeover polling; foreground window + full exe path/PID).
- Implement dedicated persistent `src/drivers/uia_worker.py` (`IUIAutomation`, `PER_MONITOR_AWARE_V2`, opaque SHA-256 IDs, password/edit exclusion, two-phase `InvokePattern` press, hard killable timeout).
- Implement `src/drivers/apps.py` allowlisted Windows app/folder & MSIX launcher (`realpath` verified, no shell).
- Implement `src/core/commands.py` (14 actions, strict `validate()` including `step.effect`, `LocalCommands`), `shortcuts.py`, and `numbers.py`.
- Implement `src/core/safety/` (`guard.py`, `cost.py`, `question.py`, `map.py`) fixing Opensky's gaps (runtime `step.effect` check, multi-chunk typed-text quoting, keyboard approval settle).
- Build isolated non-focusable `ApprovalOverlay` (`WindowDoesNotAcceptFocus`, `WDA_EXCLUDEFROMCAPTURE`, scroll-to-end, 400 ms settle, 24 s reject timeout, visible Unicode escapes).
- Build `ScreenOverlay` rendering for `label`, `box`, `line`, Numbered Controls, and Virtual Pointer.

**Done when:** Local Commands (`open downloads`, `scroll down`, `label Hello`, `show numbers` / `click 2`) run cleanly with zero model calls, and synthetic focus-change / takeover / approval-timeout tests all fail closed.

---

## Phase 3 — Local Voice (Whisper) & Fast-Command Path
- Build `src/runtime/downloader.py` (resumable HTTPS `.part` downloads, SHA-256 verification, atomic rename).
- Build `src/runtime/whisper_server.py` (managed `whisper-server.exe` on `127.0.0.1` + secret prefix, `0xc000001d` `-compat` fallback, 1 s silence warm-up).
- Build `src/voice/` (`capture.py` 20 ms PCM, `vad.py` 260 ms local pause, `whisper_client.py`, `early.py` speculative transcription 120 ms into pause, `answer.py` local-only voice approval gate).
- Wire `` ` `` global toggle to Collapsed View listening + local-only voice approval during open Approval Sheets.

**Done when:** Pressing `` ` `` while collapsed and saying `"scroll down"` moves the page with zero screenshot and zero AI call, and saying `"Allow"` works for eligible prompts while failing closed for `pay`/`delete`/`run`/`unknown`.

---

## Phase 4 — Curated AI Providers & Secret Vault
- Build `src/core/secrets.py` (Windows Credential Manager via `keyring`/DPAPI, strict no-plaintext rule, `*_API_KEY` env scrubbing).
- Build `src/providers/base.py` & `stream.py` (1 MiB SSE cap, strict single tool call, fatal UTF-8, `desktopAsText` guard).
- Add adapters in order:
  1. **Custom OpenAI-compatible gateway / Ollama** (URL-bound keys, private-network warning, 64×32 vision probe).
  2. **OpenAI** (Responses API, `store: false`) & **OpenRouter** (HTTP).
  3. **Google Gemini** (`gemini-4-neon` HTTP).
  4. **ChatGPT plan** (`codex app-server --stdio`, optional pinned `@openai/codex` SHA-512 downloader).
  5. **Local on-device Qwen3-VL 2B** (`llama_server.py` + `local_vision.py`, ~1.93 GB on-demand download).
  6. **Opt-in Live cloud voice** (`Gemini Live` WS, `OpenAI Realtime` WS) — strictly off unless explicitly enabled.
- Add `src/drivers/ocr.py` (offline Windows 11 WinRT `Windows.Media.Ocr`, point/label-only, secondary to UIA).

**Done when:** Every provider passes fake-server protocol/error/cancellation tests, credentials never leak to helpers or logs, and live cloud audio never starts without explicit opt-in.

---

## Phase 5 — Expanded View Organisms (`Workflows`, `Settings`, `Setup`)
- Build `ViewSwitcher` (`Chat` · `Workflows` · `Settings`).
- Build `WorkflowsPanel` (browse, create/edit/delete `{{field}}` templates, run with mandatory approval on sensitive steps).
- Build `SettingsPanel` (Your AI, Voice & "Who hears you", Approval Policy, Hotkeys & `` ` `` warning, Pointer mode, Clear chat history, Advanced).
- Build `SetupPanel` (first-run guided flow: Welcome → Mic/Whisper test → Choose AI → Hotkey warning & presets → 3 quick live practice Tasks → Ready).

**Done when:** A brand-new Windows 11 user can install/run Notch, test voice, pick local or cloud AI, rebind `` ` `` if desired, and complete practice Tasks entirely from the Dynamic Island UI.

---

## Windows parity follow-through (Implemented; live acceptance pending)

Execution safeguards, HTTP tool calling/streaming, ChatGPT connector sign-in/tools/streaming, local commands, Workflow checks and failures, UI runtime downloads, microphone diagnostics, practice, bounded conversation history, Live task transports, additional API gateways, privacy/behavior settings, global shortcut recording, local language selection, expanded application launch paths, WebM recording, terminal entry point, update checks and verified installer download, and Windows packaging/CI are implemented.

Native runtime download/startup checks and packaged offscreen/worker health checks have been exercised. Live provider/model, microphone and interactive desktop acceptance are deferred at the user's request. Releases have not been published or code-signed.

## Deferred (Post-v1)

- macOS and Linux drivers implementing the platform seam and native safety protections.
- Optional local AI/MiniCPM provisioning, excluded from this work.
- Broader translated documentation and native-language editorial review beyond the imported reference strings.
