# Detailed Technical Analysis: `Notch/` (Opensky v0.9.2)

> **Scope:** Read-only architectural, security, build, and code analysis of `C:\Flutter Drive\Personal Workspace\AutomatedWorkflow\Notch`.  
> **Repository Identity:** Clone of **[Opensky](Notch/README.md)** (`v0.9.2`, commit `4c1b65e`, MIT license, author Saad Kamal) — a free, cross-platform Electron AI desktop agent for macOS, Windows, and Linux.  
> **Note:** Separate from the Python/PyQt6 app at the root of `AutomatedWorkflow`. The repo also contains [Notch/ANNOUNCEMENT.md](Notch/ANNOUNCEMENT.md), asking contributors to focus on bug fixes until 31 December 2026.

---

## Table of Contents

1. [Repository Overview & Scale](#1-repository-overview--scale)
2. [Architecture & Window Lifecycle](#2-architecture--window-lifecycle)
3. [IPC Surface & Preload Bridges](#3-ipc-surface--preload-bridges)
4. [UI, Design System & Localization](#4-ui-design-system--localization)
5. [Voice, Audio & Fast-Command Pipeline](#5-voice-audio--fast-command-pipeline)
6. [AI Providers, Streaming & Local Runtimes](#6-ai-providers-streaming--local-runtimes)
7. [Vision, Coordinate Pointing & Offline OCR](#7-vision-coordinate-pointing--offline-ocr)
8. [Headless CLI](#8-headless-cli)
9. [Desktop Control, Safety Guards & Approval Flow](#9-desktop-control-safety-guards--approval-flow)
10. [Platform Backends & Isolation Boundaries](#10-platform-backends--isolation-boundaries)
11. [Build, Packaging, CI/CD & Quality Gates](#11-build-packaging-cicd--quality-gates)
12. [Tests, Demos, Costs & Benchmarks](#12-tests-demos-costs--benchmarks)
13. [Data Storage Paths & Schemas](#13-data-storage-paths--schemas)
14. [Notable Gaps, Quirks & Risks](#14-notable-gaps-quirks--risks)

---

## 1. Repository Overview & Scale

- **Total files:** **571** (excluding `.git/`)
- **Runtime:** CommonJS, Node `>=22.13.0`, Electron `^45.7.0`, no JS bundler
- **App ID:** `app.opensky.desktop` (dev packs use `app.opensky.desktop.dev` / `"Opensky Dev"` so macOS TCC permissions stay separated)

| Folder | File Count | Responsibility |
|---|---:|---|
| `app/` | 105 | Core Electron main process, renderer windows, AI adapters, local runtime wrappers, OCR, desktop drivers, safety guards, headless CLI |
| `bin/` | 1 | [opensky-cli.js](Notch/bin/opensky-cli.js) CLI entrypoint |
| `test/` | 80 | 73 `node:test` suites, 6 image/string fixtures, `gnome-pointer.py`, `verify-windows.ps1` |
| `scripts/` | 38 | Build/native C++ compilation, supply-chain checks, packaging verifiers, smoke tests, design compiler, benchmarks, asset generators |
| `packaging/` | 4 | macOS hardened-runtime entitlements, Hyprland/Omarchy Lua snippet, CMake/C++ stdin-EOF watchdog for native servers |
| `.github/` | 13 | 3 workflows, `CODEOWNERS`, `dependabot.yml`, `copilot-instructions.md`, PR template, 6 issue templates |
| `design/` | 112 | `tokens.json`, `COMPONENTS.md`, `FLOWS.md`, `SCREENS.md`, `prototype.html`, `legacy.json`, 106 reference `.jpg` screens |
| `docs/` | 167 | User/developer guides, 21 benchmark `.jsonl` files, 74 translated READMEs, static GitHub Pages site, demo media, wallpapers |
| `demo/` | 29 | Synthetic Kokoro-82M recipe runner, Debian/Xfce VM timing run, Blender 3D pipeline, C++17 procedural wallpaper generator |
| `assets/` | 3 | `icon.svg`, `icon.png`, `tray.png` |

### Dependencies ([package.json](Notch/package.json))
- **Runtime (5):** `koffi` (`^3.5.0`), `ws` (`^8.23.2`), `electron-updater` (`6.8.11`), `tesseract-wasm` (`0.11.0`), `@tesseract.js-data/eng` (`1.0.0`, excluding `4.0.0/**` — uses `4.0.0_best_int`).
- **Dev (6):** `electron` (`^45.7.0`), `electron-builder` (`^26.18.0`), `@electron/asar` (`4.3.4`), `@resvg/resvg-js` (`^2.6.2`), `marked` (`18.4.1`), `prettier` (`^3.10.3`).
- **Security overrides:** `@electron/asar`, `tar: 8.1.8`, `minimatch@>=7: 11.0.13`, `semver@7: 7.8.6`.

### Largest Source Files (`app/`)
`main.js` (2,472 lines) · `i18n.js` (2,409 lines) · `setup.js` (1,325 lines) · `settings.js` (831 lines) · `controls/guard.js` (706 lines) · `setup.css` (664 lines) · `bar.js` (653 lines) · `phrases.json` (629 lines) · `gnome-portal.py` (584 lines) · `gemini.js` (581 lines) · `ui.css` (555 lines) · `controls/windows.js` (544 lines) · `local-vision.js` (487 lines) · `codex.js` (482 lines) · `headless/cli.js` (467 lines).

---

## 2. Architecture & Window Lifecycle

```mermaid
flowchart LR
  subgraph Renderers ["Sandboxed Renderers (contextIsolation: true)"]
    Bar["bar.html / bar.js\n(240x42 floating bar)"]
    Overlay["overlay.html / overlay.js\n(marks, numbers, virtual pointer)"]
    Setup["setup.html / setup.js\n(12-step wizard + sky.js)"]
    Menu["menu.html / menu.js\n(250px tray menu)"]
    Review["controls/review.html\n(non-focusable approval sheet)"]
  end

  Main["app/main.js (2,472 lines)\nCoordinator, IPC, Action Loop, Epoch Cancel"]
  Providers["AI Providers\n(15 connection IDs)"]
  Local["Local Servers\nwhisper-server / llama-server\n(127.0.0.1 + secret path)"]
  Guard["controls/guard.js\n(Focus, Patch Diff, Cost, Approval)"]
  OS["Platform Drivers\nnative.js (koffi) / linux.js\n+ Isolated Helpers"]

  Bar <-->|"preload.js (window.sky)"| Main
  Overlay <-->|"preload.js"| Main
  Setup <-->|"setup-preload.js"| Main
  Menu <-->|"menu-preload.js"| Main
  Review <-->|"review-preload.js"| Main
  Main --> Providers
  Main --> Local
  Main --> Guard
  Guard --> OS
```

### Boot & Orchestration ([main.js](Notch/app/main.js))
- **Driver selection:** `linux ? require("./linux").linux() : require("./native")`.
- **Single-instance lock:** `app.requestSingleInstanceLock({ waylandOnly })`; supports `--stop`, `--settings`, and `--login`.
- **Wayland local-only mode (`OPENSKY_WAYLAND_LOCAL=1`):** Verified by [wayland.js](Notch/app/wayland.js); exits `1` before loading preferences or providers if session detection fails. Restricts app to `scroll`, full-screen `copy_region`, `open`, and `label`.
- **Compositor relaunch:** On Hyprland/GNOME, forces `--ozone-platform=x11`; GNOME relaunches once via `app.relaunch` (defers `takeProviderEnvironment` until post-relaunch so env vars survive relaunch).
- **Provider dispatch (`connect()`):** Instantiates the client for the active connection ID with a 90 s `idleTimer`. Pre-warms ChatGPT Codex CLI on the first typed character (`warm` IPC) without opening mic or frames.
- **Request routing priority (`run()`):**
  1. Numbered control commands (`Numbers`)
  2. Built-in local shortcuts (`LocalCommands` / `shortcuts.match`)
  3. Saved local workflows (`isWorkflow`)
  4. On-device pointing (`guard.point`)
  5. Active AI client (`ask(input)`)
- **Cancellation:** `epoch` counter cancels in-flight async work; `executing` token prevents concurrent batches. Global `Escape` stops on first press and hides the bar on second press within 1 s.
- **Update news queue (`tellNews()`):** Presents one notice at a time: `asksLess` migration notice → `automaticUpdates` GitHub opt-out disclosure → ready update offer.

### Window Graph
All renderer windows enforce `sandbox: true`, `contextIsolation: true`, `will-navigate` denied, and `setWindowOpenHandler` denied.

| Window | Files | Key Properties & Behavior |
|---|---|---|
| **Bar** | [bar.js](Notch/app/bar.js), `bar.html`, `bar.css`, [bar-bounds.js](Notch/app/bar-bounds.js) | Frameless, transparent, `alwaysOnTop`, `skipTaskbar`, `backgroundThrottling: false`, `type: "panel"` (macOS) / `"toolbar"` (GNOME). State machine: `idle`, `listening`, `working`, `recording`, `paused`, `done`, `waiting`. Grows immediately on `ResizeObserver`, shrinks after **430 ms**. Safe reply renderer diffs nodes in place (`**bold**`, `<ul>`/`<ol>`, `https://` links only). Owns `getDisplayMedia` capture (max 1440 px JPEG 0.78, PNG crop, WebM record). |
| **Overlay** | [overlay.js](Notch/app/overlay.js), `overlay.html`, [label.js](Notch/app/label.js), `label.css` | Primary-display transparent click-through (`setIgnoreMouseEvents(true)`, `focusable: false`). Renders `label`, `box` (10 px outward pad), `line`, `numbers` badges, and Opensky's virtual pointer (`setContentProtection(true)`). |
| **Setup Wizard** | [setup.js](Notch/app/setup.js), [setup-window.js](Notch/app/setup-window.js), `setup.html`, `setup.css`, [sky.js](Notch/app/sky.js) | 720×596 (scales down to 0.8×). 12 steps: `welcome`, `mic`, `voice`, `ai`, `chatgpt`, `local`, `key`, `server`, `access`, `shortcut`, `practice`, `ready` (skips `access` on Windows). Owns local voice trial (`Speech` @ 16 kHz, never sent to AI). Procedural night-to-day mountain sky canvas (`30 fps`, respects `prefers-reduced-motion`). |
| **Access Helper** | [helper.js](Notch/app/helper.js), `helper.html` | 500×112 macOS floating drag-tile (`startDrag` of `.app` bundle into System Settings Accessibility/ScreenCapture); polls permissions every 500 ms. |
| **Practice Coach** | [coach.js](Notch/app/coach.js), `coach.html` | Floating panel (≤660 px wide) guiding 3 live practice tasks on the real desktop. |
| **Tray Menu** | [menu.js](Notch/app/menu.js), `menu.html`, `menu.css`, [presence.js](Notch/app/presence.js) | 250 px popup (`pop-up-menu` level) with native fallback on `did-fail-load`. On Windows, maintains an invisible 1×1 minimized anchor window for taskbar presence and registers Jump List tasks (`--show`, `--settings`, `--stop`). |
| **Approval Sheet** | [review.js](Notch/app/controls/review.js), `review.html`, `review.css` | Singleton `focusable: false` window (`showInactive()`), `setContentProtection(true)`, strict CSP (`default-src 'none'; img-src 'self' data:; style-src 'self'; script-src 'self'`). Isolated from the bar. |

### Supporting Lifecycle Modules
- **[settings.js](Notch/app/settings.js):** 13-page in-bar SPA (`main`, `ai`, `models`, `switch`, `voice`, `language`, `ask`, `access`, `shortcut`, `more`, `commands`, `instructions`, `updates`). Preserves scroll per parent page; layout-independent physical `event.code` shortcut recorder.
- **[options.js](Notch/app/options.js):** Allowlist validator `setOption(config, name, value)` for prefs (`voice`, `autoListen`, `localVoice`, `slow`, `shareControls`, `automaticUpdates`, `reviewMode`, `speed`, `pointerMode`, `language`, `preferences` ≤3000 chars, `show`, `setupStep`).
- **[hotkey.js](Notch/app/hotkey.js):** Default fallback chain `Control+Space` → `Alt+Space` → `Control+Alt+Space`. Detects macOS `com.apple.symbolichotkeys` conflicts via `defaults export | plutil -convert json`.
- **[permissions.js](Notch/app/permissions.js):** Platform permission matrix + macOS `OldAccess` helper calling `/usr/bin/tccutil reset <service> <id>` at most once per run to fix stale dev signatures.
- **[login.js](Notch/app/login.js):** Linux XDG autostart (`X-Opensky-Managed=true`, refuses foreign files/symlinks) and macOS/Windows `setLoginItemSettings` (`--login`, packaged only).
- **[updates.js](Notch/app/updates.js):** Hardcoded to `saadkamal/opensky` GitHub Releases (`24 h` daily check, `30 s` initial delay, `redirect: "error"`). Uses `electron-updater` with `autoDownload: false`, `disableDifferentialDownload: true`, strict semver + filename + base64 SHA-512 manifest checks. Never restarts automatically.
- **[visibility.js](Notch/app/visibility.js):** Parks/restores bar without overriding user hide, sets `visibleOnAllWorkspaces` + `skipTransformProcessType: true`, buffers IPC until `did-finish-load`.
- **[trouble.js](Notch/app/trouble.js):** Classifies errors into 11 user-friendly recovery categories (`microphone`, `access`, `protected`, `signedOut`, `limit`, `key`, `offline`, `server`, `missing`, `onDevice`, `other`).
- **[share.js](Notch/app/share.js):** Strict primary display matching (`display_id` / Windows `screen:<num>:0`) and versioned `createShare()` request cancellation.
- **[download.js](Notch/app/download.js):** Resumable HTTPS-only downloader (`.part`, `Range`, 200 MB headroom check, 30 s stall timeout, streaming digest verification before atomic rename).

---

## 3. IPC Surface & Preload Bridges

Three isolated `contextBridge` APIs:

| Preload Bridge | Exposed Global | Main → Renderer (`on`) | Renderer → Main (`send`) | Request/Response (`invoke`) |
|---|---|---|---|---|
| [preload.js](Notch/app/preload.js) | `window.sky` | `ui` (`prefs`, `open`, `focus`, `opened`, `draft`, `listen`, `review`, `status`, `listening`, `answering`, `partial`, `record`, `end`, `busy`, `offer`, `update`, `reset`, `release`, `cancel`, `media`), `mark`, `clear` | `resize`, `stop`, `hide`, `result`, `audio`, `command`, `next`, `warm` | `voice`, `settings`, `set`, `connect`, `models`, `permissions`, `testAccess`, `shortcut`, `startAtLogin`, `checkUpdates`, `openLink`, `openSetup` |
| [setup-preload.js](Notch/app/setup-preload.js) | `window.sky` | `setup` (`prefs`, `go`, `heard`, `pressed`, `connector`, `onDevice`, `coach`, `ended`, `granted`, `access`, `guide`) | `setup:step`, `setup:close`, `setup:minimize`, `setup:coach`, `setup:guide`, `setup:height`, `setup:drag`, `setup:reveal`, `setup:later` | `settings`, `set`, `connect`, `account`, `connector`, `onDevice`, `permissions`, `inspectServer`, `getKey`, `startAtLogin`, `setup` |
| [menu-preload.js](Notch/app/menu-preload.js) | `window.menuBridge` | `menu:items` | `menu:size`, `menu:choose` | — |
| [review-preload.js](Notch/app/controls/review-preload.js) | (approval API) | `proposal`, `level` | `opensky:review`, `opensky:painted`, `opensky:read` | — |

- `handle()` validates `ours(event)` (sender + `mainFrame`); `setup:*` validates `this.owns(event)`; `review.js` validates `trusted(event)` + `event.isTrusted`.
- **Orphaned handlers:** `forgetKey` (`main.js:802`) and `quit` (`main.js:1903`) are registered in `main.js` but not allowlisted in any preload script.
- **Sender-check gap:** `result`, `hide`, `audio`, `warm`, and `settings` handlers do not check `event.sender` (see [Section 14](#14-notable-gaps-quirks--risks)).

---

## 4. UI, Design System & Localization

- **Token Pipeline:** [design/tokens.json](Notch/design/tokens.json) → compiled by [scripts/design.js](Notch/scripts/design.js) into [app/tokens.css](Notch/app/tokens.css) (plus `.win` overrides for Windows/Linux sharper radii) and injected into `design/prototype.html` and `design/SCREENS.md`.
- **DOM Builder ([ui.js](Notch/app/ui.js)):** Safe `h(tag.classes, props, ...children)` helper — never sets untrusted `innerHTML`. Reusable accessible switches, radiogroups, focus outlines (2 px white, 3 px offset), `prefers-reduced-transparency` and `prefers-contrast` fallbacks.
- **Design Specs:**
  - **106 screens** across 12 groups in [design/SCREENS.md](Notch/design/SCREENS.md)
  - **25 components** in [design/COMPONENTS.md](Notch/design/COMPONENTS.md)
  - End-to-end Mermaid diagrams & error flows in [design/FLOWS.md](Notch/design/FLOWS.md)
  - **14 WCAG contrast pairs** tested over both pure black `[0,0,0]` and pure white `[255,255,255]` (minimum 13 px caption size)
  - Raw-style ratchet [design/legacy.json](Notch/design/legacy.json): **all 5 tracked legacy files are now at `0`** hardcoded colors/font-sizes/radii.
- **Internationalization:**
  - UI translations ([i18n.js](Notch/app/i18n.js)): **4 locales** (`en`, `ko`, `zh-Hans`, `zh-Hant`), `Object.create(null)` lookup tables, DOM walker at startup.
  - Language catalog ([languages.js](Notch/app/languages.js)): closed allowlist mapping Whisper codes (`fil→tl`, `jv→jw`, `nb→no`, `zh-Hans/Hant→zh`).
  - Quick-command phrasebook ([phrases.json](Notch/app/phrases.json)): **67 locales** covering `up`, `down`, `calculator`, `browser`, plus status strings; throws at module load on normalized collision.
  - README documentation ([docs/languages/README.md](Notch/docs/languages/README.md)): **74 translated READMEs**.

---

## 5. Voice, Audio & Fast-Command Pipeline

1. **Capture ([audio.js](Notch/app/audio.js)):** AudioWorklet `"pcm"` (mono, echo cancellation + noise suppression) emitting **20 ms Int16 PCM** blocks (`640 B` @ 16 kHz, `960 B` @ 24 kHz). `bar.js` enforces a 5 s silence/stall watchdog.
2. **Visualization ([wave.js](Notch/app/wave.js)):** 6-octave ridge-noise mountain waveform (`-52` to `-16 dB`), smoothed at `0.22`/frame.
3. **Local VAD & Turn-Taking ([speech.js](Notch/app/speech.js)):**
   - Loudness threshold: `RMS² > 380²`. Onset: **4 consecutive loud blocks** (80 ms) with up to 14-block (280 ms) pre-roll.
   - Pause cutoff: **360 ms** (18 blocks) for remote providers; **260 ms** (13 blocks) with local Whisper (`900 ms` thinking max; `30 s` hard cap).
   - **Speculative early transcription:** Runs Whisper every 15 loud blocks (up to 150) and starts a speculative final transcript at `pauseBlocks - 7` (120 ms into pause, 140 ms head start, max 2 attempts on clips ≤3 s). If [complete.js](Notch/app/complete.js) matches a complete built-in command (`scroll`, `open`, `copy_region`, numbers `show`/`hide`, nav `press`), it runs immediately (~**266 ms** median) with zero screenshot and zero LLM call.
4. **Packaged Whisper Server ([whisper.js](Notch/app/whisper.js)):**
   - `PackagedServer` base binds ephemeral `127.0.0.1` port + random 16-byte hex secret path prefix.
   - Model: `ggml-base-q5_1.bin` (SHA-256 pinned, ~60 MB). Relative model path with `cwd = server folder` for Windows code-page safety.
   - `warm()` posts 1 s of silence WAV on boot to pre-compile shaders and detect unsupported instructions.
   - Up to 3 launch attempts; on Windows exit `0xc000001d` (illegal instruction / no AVX), switches permanently to `whisper-server-compat.exe`.
   - Pipe-tied stdin watchdog (`parent.cpp`) kills server on parent exit or `SIGKILL`.
5. **Conversation Bypass ([conversation.js](Notch/app/conversation.js)):** Regex detector routing explicit non-visual follow-ups ("what did I just say?", "no, I meant...") to history without attaching a screenshot.

---

## 6. AI Providers, Streaming & Local Runtimes

### Complete Provider Matrix (15 Connection IDs)

| Connection ID | Default Model | Env Var | Config Secret Slot | Endpoint / Transport | Adapter | Live Audio |
|---|---|---|---|---|---|---|
| `openai` | `gpt-6.1-terra` | `OPENAI_API_KEY` | `secret` | `https://api.openai.com/v1/responses` | `OpenAI` ([openai.js](Notch/app/openai.js)) SSE Responses API (`store: false`) | No (Whisper) |
| `api` | `gpt-realtime-2.1` (or `OPENSKY_MODEL`) | `OPENAI_API_KEY` | `secret` | `wss://api.openai.com/v1/realtime?model=...` | `Live` ([realtime.js](Notch/app/realtime.js)) WS | Yes (24 kHz) |
| `google` | `gemini-4-neon` | `GEMINI_API_KEY` | `geminiSecret` | `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions` | `Google` ([openai.js](Notch/app/openai.js)) SSE | No (Whisper) |
| `gemini` | `gemini-4-live` (also `gemini-3.8-live`) | `GEMINI_API_KEY` | `geminiSecret` | `wss://generativelanguage.googleapis.com/.../BidiGenerateContent` | `Gemini` + `google()` ([gemini.js](Notch/app/gemini.js), [gemini-wire.js](Notch/app/gemini-wire.js)) WS | Yes (16 kHz) |
| `openrouter` | `openai/gpt-6.1-terra` | `OPENROUTER_API_KEY` | `routerSecret` | `https://openrouter.ai/api/v1/chat/completions` | `OpenRouter` / `OpenRouterText` ([openrouter.js](Notch/app/openrouter.js)) SSE | Optional |
| `routerlive` | `google/gemini-3.8-live` | `OPENROUTER_API_KEY` | `routerSecret` | `wss://openrouter.ai/api/alpha/realtime?model=...` | `Gemini` + `router()` ([gemini.js](Notch/app/gemini.js)) WS | Yes (24 kHz) |
| `vercel` | `openai/gpt-6.1-terra` | `AI_GATEWAY_API_KEY` | `gatewaySecret` | `https://ai-gateway.vercel.sh/v1/chat/completions` | `Vercel` ([vercel.js](Notch/app/vercel.js)) SSE | No (Whisper) |
| `deepseek` | `deepseek-flash` | `DEEPSEEK_API_KEY` | `deepseekSecret` | `https://api.deepseek.com/chat/completions` | `DeepSeek` ([deepseek.js](Notch/app/deepseek.js)) SSE (`thinking: disabled`) | No (Whisper) |
| `trustedrouter` | `anthropic/claude-haiku-5.5` | `TRUSTEDROUTER_API_KEY` | `trustedRouterSecret` | `https://api.trustedrouter.com/v1/chat/completions` | `TrustedRouter` ([trustedrouter.js](Notch/app/trustedrouter.js)) SSE | No (Whisper) |
| `custom` | User-specified | `OPENSKY_CUSTOM_API_KEY` + `OPENSKY_CUSTOM_BASE_URL` | `customSecret` | `<root>/chat/completions` (Azure: `/openai/v1/chat/completions`) | `CustomGateway` ([vercel.js](Notch/app/vercel.js)) **non-streaming JSON** | No (Whisper) |
| `here` | `qwen3-vl-2b` | — | — | `http://127.0.0.1:<rand>/<hex>/v1/chat/completions` | `LocalVision` + `ModelServer` ([local-vision.js](Notch/app/local-vision.js), [on-device.js](Notch/app/on-device.js)) | No (Whisper) |
| `ollama` | `qwen3-vl:2b-instruct` | — | — | `http://127.0.0.1:11434/api/chat` (`OPENSKY_OLLAMA_PORT`) | `LocalVision` ([local-vision.js](Notch/app/local-vision.js)) | No (Whisper) |
| `studio` | User-selected | — | — | `http://127.0.0.1:8080/v1/chat/completions` (`OPENSKY_STUDIO_PORT`) | `LocalVision` ([local-vision.js](Notch/app/local-vision.js)) | No (Whisper) |
| `minicpm` | `MiniCPM-o 4.5` | — | — | `ws://127.0.0.1:9060/backend` (`OPENSKY_MINICPM_PORT`) | `MiniCPM` ([minicpm.js](Notch/app/minicpm.js)) WS (captions only) | Yes (16 kHz f32) |
| `chatgpt` | First from `model/list` (`gpt-6.1-terra`, `gpt-6.2-sol`, `gpt-6.3-astra`) | Codex auth | — | `codex app-server --stdio` JSON-RPC | `Subscription` / `Server` ([codex.js](Notch/app/codex.js)) | Optional |

### Key Provider & Security Details
- **Secret isolation ([providers.js](Notch/app/providers.js)):** `takeProviderEnvironment(env)` copies known provider vars into a null-prototype object and **deletes** them plus all `/_API_KEY$/i` vars from `process.env`. Saved keys use Electron `safeStorage` (refuses Linux `basic_text`). Prefix cross-check rejects mismatched keys in `saveConfig()`.
- **Custom gateway protection ([gateway-url.js](Notch/app/gateway-url.js), [connections.js](Notch/app/connections.js)):** Rejects URL credentials, query strings, fragments, redirects, and HTTP outside loopback/private RFC1918/`.local`. Secret is prefixed with `config.customBaseUrl + "\n"` to prevent host-swap leakage. Changing host/port/scheme/path clears key, `shareControls`, and `autoListen`. Probes up to 4 models with a 64×32 red/blue PNG (`testPicture`).
- **Approval downgrade guard:** Switching providers or `customBaseUrl` resets `reviewMode: "never"` back to `"matters"`.
- **SSE & streaming hygiene ([chat-stream.js](Notch/app/chat-stream.js), [chat-completions.js](Notch/app/chat-completions.js)):** Hard **1 MiB** response cap, fatal UTF-8 decoder, strict single choice / single tool call (`index === 0`), commits only on matching `finish_reason` (`"tool_calls"` or `"stop"`), strips old screenshots from tool-loop history, max **20 rounds**, 90 s timeout, `redirect: "error"`. `desktopAsText()` flags raw JSON/`<tool_call>` leaked into `content` without executing it.
- **OpenAI Realtime ([realtime.js](Notch/app/realtime.js)):** `output_modalities: ["text"]`, `server_vad` (270 ms), 350 ms screenshot prefetch (at most opening + final frame uploaded per utterance), generation counter against stale turns, scrubbed WS errors.
- **Gemini Live ([gemini.js](Notch/app/gemini.js)):** `ScreenStream` 1000 ms frame interval, session resumption on `goAway`, 1 MiB backpressure cutoff, 30 s turn deadline, constrained `expect()` turns with parallel OCR override for `point at`/`highlight`.
- **ChatGPT via Codex ([codex.js](Notch/app/codex.js), [connector.js](Notch/app/connector.js)):** Downloads pinned `@openai/codex@0.178.0` (exact size + SHA-512, safe single-file tar extract). Runs `codex app-server --stdio` with `web_search="disabled"`, `features.shell_tool=false`, `features.apps=false`, `ephemeral: true`, `sandbox: "read-only"`, `cwd: tmpdir()`, SHA-256 frame deduplication.
- **On-device Qwen3-VL 2B ([on-device.js](Notch/app/on-device.js)):** Pinned HF commit `52d6c8ff...` (`Q4_K_M` 1.11 GB + `F16` mmproj 819 MB = ~1.93 GB, SHA-256 verified). `llama-server` runs with `--offline --no-webui --jinja --ctx-size 8192 --parallel 1` and secret URL prefix.
- **Local Vision ([local-vision.js](Notch/app/local-vision.js)):** 120 s timeout, `temperature: 0`, thinking disabled. `here` uses strict JSON schema + text-only pre-classifier (`question` vs `task`; questions cannot click). `local-services.js` blocks Ollama cloud models (`remote_host`/`remote_model`/cloud tag). `MiniCPM` is strictly caption-only (never parses output as actions).

---

## 7. Vision, Coordinate Pointing & Offline OCR

- **Coordinate system:** Uniform normalized **`0..1000 × 0..1000`** grid across prompts, tool calls, accessibility maps, OCR, and CLI.
- **Control map ([controls/map.js](Notch/app/controls/map.js)):** Scans up to 128 controls (whitelisted roles: `button`, `link`, `tab`, `radio`, `checkbox`, `menuitem`, `switch`; never editable fields/passwords). Regex-redacts emails, URLs, secret prefixes (`sk-`, `gh*_`, `xox*-`, `bearer`, `otp`), keywords (`password`, `token`, `api key`, etc.), 26+ char tokens, and 6+ digit sequences. Sends at most 48 rows framed as untrusted data.
- **Offline OCR ([pointing.js](Notch/app/pointing.js), [label-worker.js](Notch/app/label-worker.js)):**
  - Single long-lived `worker_threads` worker (`env: {}`), FIFO queue, **700 ms** timeout, **2 min** idle shutdown, **4M pixel** cap. Cancelling an active read terminates and respawns the worker cleanly.
  - Pre-masking uses a summed-area table (`radius = 16`) keeping ink iff `gray > 194 && gray > localMean + 33 && localMean < 165` (specifically tuned for **white text on colored surfaces**).
  - Lazy-loads bundled `tesseract-wasm` + `@tesseract.js-data/eng/4.0.0_best_int/eng.traineddata.gz` (`tessedit_pageseg_mode = "11"`).
  - `matchLabel()` matches ASCII-only targets (≥2 chars) requiring exact normalized line match with **every word confidence ≥ 0.78** and **exactly 1 unique match**.

---

## 8. Headless CLI

- **Entrypoint:** [bin/opensky-cli.js](Notch/bin/opensky-cli.js) → [app/headless/cli.js](Notch/app/headless/cli.js) (`--provider`, `--model`, `--json` NDJSON, `--slow`).
- **Supported providers (5):** `openrouter`, `vercel`, `custom`, `ollama`, `chatgpt` (env-only keys; exits `0` ok / `1` request error / `2` usage / `130` `SIGINT`).
- **Approval ([headless/approve.js](Notch/app/headless/approve.js)):** Opens **`/dev/tty`** directly (never `stdin`) with a fresh **4-digit random challenge code** per prompt so pipes or buffered input cannot approve actions.
- **Target binding ([headless/target.js](Notch/app/headless/target.js)):** Binds pointer targets to lossless PNG crops and keyboard steps to focused window ID (refuses typing into the CLI's own terminal); polls up to **15 s** for exact match after leaving terminal. Throws `{ retarget: step }` if focus/crop changes mid-batch.
- **Runner & Capture ([headless/runner.js](Notch/app/headless/runner.js), [headless/capture.js](Notch/app/headless/capture.js), [headless/open.js](Notch/app/headless/open.js)):** Blocks `copy_region` and `record`. Captures via `screencapture`/`sips` (macOS), PowerShell `CopyFromScreen` (Windows), `grim`/`hyprctl` (Hyprland), or `ffmpeg`/`xdotool` (X11). Shell-free allowlisted app launcher.

---

## 9. Desktop Control, Safety Guards & Approval Flow

### Tool Schema & Local Commands ([commands.js](Notch/app/commands.js), [shortcuts.js](Notch/app/shortcuts.js), [workflows.js](Notch/app/workflows.js))
- **Tool name:** `"desktop"`, **1–8 ordered steps** per call, **14 actions:**
  - Input: `move`, `click`, `double_click`, `right_click`, `scroll` (`|dy| ≤ 3000`), `press` (canonical chords, up to 4 mods), `type` (1–5000 chars)
  - OS/media: `open` (allowlisted apps/folders + Windows-only apps), `copy_region`, `record` (1–15 s WebM), `wait`
  - Visual overlays: `label`, `box`, `line`
- **Numbered navigation ([controls/numbers.js](Notch/app/controls/numbers.js)):** Holds up to 48 control refs locally for 20 s (`show numbers`, `click N`, `hide numbers`). Consumes list before review; **always** requires approval even in `"never"` mode.
- **Workflows ([workflows.js](Notch/app/workflows.js)):** Prefix-reserved (`save/delete/list/run workflow`), `{{field}}` placeholders (`[a-z][a-z0-9_]{0,31}`), steps support `wait`, `click <label>`, `wait for <label>`, `expect <label>`. Voice can only `run`. Atomic `0o600` persistence.

### Guard Lifecycle & Cost Classifier ([guard.js](Notch/app/controls/guard.js), [cost.js](Notch/app/controls/cost.js), [question.js](Notch/app/controls/question.js))
- **Review modes:** `"matters"` (default), `"all"`, `"never"` (legacy `"clicks"` → `"matters"`).
- **Local cost priority:** `pay > delete > run > send > record > move > agree > unknown`. Uses word-bounded regexes across 15 languages, app categories (terminals, messengers, mail, file managers), and key semantics (`Enter` in terminal = `run`, in chat = `send`). Model's `effect` can **only add** risk, never suppress it.
- **Hand-only gate (`needsHand()`):** Disables voice approval for `pay`, `delete`, `run`, `unknown`, or unnamed clicks.
- **Approval UX ([review.js](Notch/app/controls/review.js), [answer.js](Notch/app/controls/answer.js)):**
  - Never displays model prose — only local facts + exact text with invisible/bidi chars visualized (`[U+200B]`, `[U+202E]`, `↵`, `⇥`).
  - Scroll-to-end required before `#allow` enables; **400 ms** click-settle ignore; **24 s** timeout = reject; `CommandOrControl+Shift+Enter` global shortcut.
  - Voice approval routes audio exclusively to local Whisper while open (never to live AI); requires **8 quiet PCM frames** after prompt appears.
- **Visual diffing (`patchMatches()`):** 240×108 crop (or focused field / full frame); pixel diff threshold `|ΔR| + |ΔG| + |ΔB| > 84`; max tolerated changed pixels `min(320, max(area ? 78 : 0, ceil(pixels * 0.003)))`.
- **Virtual pointer & takeover ([pointer.js](Notch/app/pointer.js), [input-guard.js](Notch/app/input-guard.js)):**
  - `ownPointer = !linux`: moving user's mouse doesn't pause Opensky on macOS/Windows. `Pointer.borrow()` waits up to 5 s for mouse release, moves, pins (`ClipCursor` on Windows), waits 15 ms, rechecks, clicks, restores cursor with relative hand-delta (discarding jumps >200 px).
  - Windows tracks `GetAsyncKeyState` every 10 ms (mouse buttons + non-modifier strokes), retries transient taskbar focus up to 400 ms, types 1 char / 15 ms (`typeWindowsText`). macOS batches grapheme clusters (`macText`).
  - Replay prevention: macOS marks `saved.used = true` before `AXPress`; Windows/Linux never send fallback click after ambiguous timeout; `Guard.retry` blocks repeating unchanged actions.

---

## 10. Platform Backends & Isolation Boundaries

| OS / Session | Input Driver | Accessibility / Focus | Isolation & Limits |
|---|---|---|---|
| **macOS** | `koffi` → `ApplicationServices` (`CGEvent*`; `type` uses tap `1` to avoid self-takeover) | [controls/mac.js](Notch/app/controls/mac.js) (`AXUIElement*`, excludes `AXSecureTextField`, never reads `AXValue`/titles) | 2 `worker_threads` ([worker.js](Notch/app/controls/worker.js)), `env: {}`, `SharedArrayBuffer` abort, opaque UUIDs, 310/520/600 ms limits |
| **Windows** | `koffi` → `user32.dll` (`SendInput`, `ClipCursor`, legacy `mouse_event` scroll) | [controls/windows.js](Notch/app/controls/windows.js) (PowerShell 5.1 + C# `UIAutomationClient` + persistent `createKeys()` focus helper, 10 min idle TTL) + [windows-apps.js](Notch/app/windows-apps.js) (`realpathSync.native` / MSIX check) | Sanitized env, constant script, 64-hex SHA-256 IDs, two-phase `"invoke\n"` stdin handshake, 1850/2000 ms limits |
| **Linux X11** | `xdotool` (text via `--file -` stdin) | [controls/linux.js](Notch/app/controls/linux.js) (`python3-dbus` AT-SPI + `python3-xlib`) | `/usr/bin/python3 -I -B`, minimal env, 1 s `SIGKILL`, 256 KB cap, 32-hex SHA-256 IDs |
| **GNOME Wayland** | [gnome.js](Notch/app/gnome.js) + [gnome-portal.py](Notch/app/gnome-portal.py) (RemoteDesktop + ScreenCast + PipeWire/GStreamer + Mutter IdleMonitor) | XKB layout typing + UUID-marked clipboard paste ([paste.js](Notch/app/paste.js)) | `/usr/bin/python3 -I`, allowlisted env, 256 MiB frame check, 90 s idle disconnect, `0o600` restore token |
| **Hyprland / Omarchy** | `hyprctl`, `grim`, `wlrctl`, `wtype` + [opensky.lua](Notch/packaging/omarchy/opensky.lua) | Disabled on Wayland | `shell: false`, safe-integer args, single monitor required |
| **niri / Sway** | [wayland.js](Notch/app/wayland.js) (`OPENSKY_WAYLAND_LOCAL=1`) | Disabled | Only `scroll`, `copy_region`, `open`, `label` |

---

## 11. Build, Packaging, CI/CD & Quality Gates

- **Supply chain:**
  - [scripts/check-lockfile.js](Notch/scripts/check-lockfile.js): Zero-dep pre-install gate enforcing `lockfileVersion === 3`, exact `https://registry.npmjs.org/...tgz` URLs, 86-char base64 `sha512`, no shrinkwrap, and zero `hasInstallScript` except `koffi` (skipped via `--ignore-scripts` in CI).
  - [scripts/check-dependencies.js](Notch/scripts/check-dependencies.js): Fails on any `npm ls --all` issue except the intentional missing `Squirrel.Windows` peer (`.npmrc`: `legacy-peer-deps=true`).
- **Native C++ servers ([scripts/native-build.js](Notch/scripts/native-build.js)):**
  - [scripts/whisper.js](Notch/scripts/whisper.js): Pinned `whisper.cpp` v1.9.6 (`96ec4d98...`) + pinned HF `ggml-base-q5_1.bin` (`5359861c...`, SHA-256). Builds AVX2 + no-AVX `-compat` binaries on Windows.
  - [scripts/llama.js](Notch/scripts/llama.js): Pinned `llama.cpp` v1.2.0 (`7b923e60...`), `LLAMA_OPENSSL=OFF`, `LLAMA_SUBPROCESS=OFF`. Weights downloaded on demand, not bundled.
  - Injects [packaging/servers/parent.cpp](Notch/packaging/servers/parent.cpp) via `cmake_language(DEFER)` (`while (std::getchar() != EOF) {} std::_Exit(0);`) without patching upstream repos.
  - Windows builds link `/MT` statically and byte-scan binaries for stray `msvcp|vcruntime|vcomp|libomp` DLL references.
- **Packaging verification:**
  - [scripts/verify-package.js](Notch/scripts/verify-package.js) (`afterPack`), [verify-sources.js](Notch/scripts/verify-sources.js), [verify-programs.js](Notch/scripts/verify-programs.js): Bidirectional byte-for-byte `app/`+`assets/` ↔ `app.asar` check, blocks symlinks/secrets/dev tools (`glob`, `electron-builder`), verifies 21 required files and model SHA-256.
  - [scripts/verify-mac.sh](Notch/scripts/verify-mac.sh): `codesign --deep --strict`, hardened runtime, `audio-input` entitlement on helpers, `xcrun stapler validate`, `spctl --assess`.
  - [scripts/verify-windows.ps1](Notch/scripts/verify-windows.ps1) & [test-windows-launch.ps1](Notch/scripts/test-windows-launch.ps1): Rejects reparse points, verifies timestamped Authenticode (`Monstar Lab Pte Ltd`), checks embedded MS signature on `d3dcompiler_47.dll` via `signtool`, checks Code Integrity Event ID `3077`, verifies `koffi.node` loads from the exact package path.
- **GitHub Actions (`.github/workflows/`):**
  - `ci.yml`: SHA-pinned actions, `persist-credentials: false`, `contents: read`, Ubuntu/macOS/Windows matrix running lockfile check → `npm ci --ignore-scripts` → `audit:deps` → `npm run check` → `smoke` → `pack` → `test:whisper`/`test:llama`.
  - `linux-downloads.yml`: Manual `workflow_dispatch` building Linux `AppImage`/`tar.gz` and Windows `whisper`/`llama` binaries.
  - `verify-downloads.yml`: Strict regex checks on `tag`/`draft_id`; isolated `staged` job fetches drafts without running repo code or binaries; macOS checks notarization; Windows verifies portable-vs-installed byte-for-byte SHA-256 parity and silent uninstall; Linux launches both extracted archives under `xvfb-run`.

---

## 12. Tests, Demos, Costs & Benchmarks

### Test Suite (73 `*.test.js` files, `node:test`)
- **Security, safety & approvals (9):** `approval`, `control-guard`, `input-guard`, `keyboard-approval`, `target-check`, `preload`, `share`, `custom-gateway`, `lockfile`.
- **Packaging integrity (2+1):** `verify-programs`, `verify-sources`, `verify-windows.ps1`.
- **Platform drivers & windowing (12+1):** `linux`, `linux-controls`, `gnome`, `wayland` (+ `gnome-pointer.py`), `mac-controls`, `mac-typing`, `windows-apps`, `windows-controls`, `windows-extended-keys`, `windows-handover`, `login`, `window-lifecycle`.
- **AI providers & protocols (14):** `chat-completions`, `chat-stream`, `codex-environment`, `codex-protocol`, `connections`, `deepseek`, `gemini`, `ollama`, `openai`, `provider-environment`, `realtime`, `subscription`, `trustedrouter`, `vercel`.
- **Local voice & vision (6):** `early-transcription`, `local`, `local-services`, `local-vision`, `minicpm`, `whisper`.
- **UI, UX, bar & setup (11):** `bar-bounds`, `bar-preview`, `design`, `front`, `onboarding`, `presence`, `setup`, `setup-window`, `shortcuts`, `updates`, `paste`.
- **Headless CLI (4):** `headless-approve`, `headless-capture`, `headless-cli`, `headless-runner`.
- **Core logic & workflows (7):** `conversation`, `core`, `numbers`, `pointer`, `pointing-pool`, `typed-command`, `workflows`.
- **I18n, costs, benchmarks, demo & site (7):** `benchmarks`, `costs`, `demo`, `desktop-demo`, `i18n`, `languages`, `website`.
- **Smoke tests (5 scripts):** [smoke.js](Notch/scripts/smoke.js) (1,394 lines), `smoke-setup.js`, `smoke-controls.js`, `smoke-wayland.js`, `smoke-workflows.js`.

### Key Published Benchmarks & Cost Estimates (`docs/`)
- **Fast local voice scroll** ([docs/fast-voice.md](Notch/docs/fast-voice.md)): **266 ms** median (262–271 ms warm, 20/20 correct, M3 Max) with Whisper + ChatGPT; **267 ms** Whisper alone. Zero screenshots, zero LLM calls.
- **Gemini Live changing-screen test** ([docs/latency.md](Notch/docs/latency.md)): **8/8** detected mid-speech blue→red switch; Gemini 4 Live **1.31 s** (0.83 s connect), Gemini 3.8 Live OpenRouter **1.16 s** (3.47 s connect).
- **Local pointing benchmark (7 controls):** Qwen3-VL 2B **1.14 s** (7/7), Studio Qwen4 35B-A3B **1.77 s** (7/7), Qwen3-VL 4B **2.33 s** (7/7), Qwen3-VL 8B **4.94 s** (7/7), Gemma 3 4B **1.58 s** (1/7).
- **Overlay update:** **7.7 ms** median (p95 10.1 ms) DOM update warm.
- **Regular hourly API cost** (30×6 s commands/hr, [docs/costs.md](Notch/docs/costs.md)): DeepSeek V4.1 Flash off-peak `$0.02/hr` · OpenAI Realtime mini `$0.22/hr` · OpenRouter Gemini 4 Neon `$0.55/hr` · Gemini Live (10 min share) `$0.63/hr` · Vercel Gemini 4 Neon Fast `$0.92/hr` · OpenAI Realtime `$1.33/hr` · Gemini Live (60 min share) `$3.08/hr`.

---

## 13. Data Storage Paths & Schemas

| Path | Mode / Write Strategy | Contents |
|---|---|---|
| `<userData>/preferences.json` | `0o600`, direct `writeFileSync` (non-atomic) | `provider`, encrypted key slots (`safeStorage`), `customBaseUrl`, `language`, `preferences`, `reviewMode`, `asksLess`, `automaticUpdates`, `voice`, `autoListen`, `localVoice`, `routerAudio`, `shareControls`, `pointerMode`, `slow`, `speed`, `shortcut`, `show`, `onboarded`, `setupStep` |
| `<userData>/workflows.json` | `0o600`, atomic temp `.uuid` + `renameSync` | `{ [slugName]: string[] }` (1–8 steps per workflow) |
| `<userData>/gnome-session` | `0o600`, `writeFileSync` | GNOME XDG Desktop Portal restore token |
| `<userData>/connector/` | dir | Pinned `@openai/codex@0.178.0` binary |
| `<userData>/models/` | dir | Downloaded Qwen3-VL 2B GGUF + mmproj |
| `<videos>/Opensky-<ts>.webm` | file | Silent screen recordings (`record` action) |
| `~/.config/autostart/opensky.desktop` | `0o644` | Linux autostart entry with `X-Opensky-Managed=true` |

---

## 14. Notable Gaps, Quirks & Risks

| # | Area | File / Location | Details |
|---|---|---|---|
| 1 | **CI supply-chain gap** | [.github/workflows/linux-downloads.yml](Notch/.github/workflows/linux-downloads.yml) | The `linux` job runs bare `npm ci` without `node scripts/check-lockfile.js`, without `--ignore-scripts`, and without `npm run audit:deps` (inconsistent with `ci.yml` and its own `windows-servers` job). |
| 2 | **Missing IPC sender guards** | [app/main.js](Notch/app/main.js) (`result`, `hide`, `audio`, `warm`, `settings`) | These handlers do not check `event.sender` (unlike `command`, `stop`, `resize`, and `handle()`). Additionally, `forgetKey` (`:802`) and `quit` (`:1903`) are orphaned (not exposed in any preload). |
| 3 | **Non-atomic prefs write** | `app/main.js:549` | `preferences.json` is written directly via `fs.writeFileSync`; a crash mid-write could corrupt saved settings/encrypted keys (`workflows.js:95` uses atomic temp + rename). |
| 4 | **Runtime `effect` validation** | [app/commands.js](Notch/app/commands.js) (`validate()`) | Tool schema marks `effect` as required enum, but runtime `validate()` ignores it (`cost.js` still fails safe to `"unknown"` for unnamed clicks and `enter`/`space`). |
| 5 | **Approval settle asymmetry** | [app/controls/review.js](Notch/app/controls/review.js) (`:211-225`) | 400 ms click-settle applies to mouse clicks on Allow, not to `CommandOrControl+Shift+Enter` or voice (voice relies on `Answer`'s 8-frame quiet gate). |
| 6 | **Headless CLI gaps** | [app/headless/cli.js](Notch/app/headless/cli.js), `approve.js`, `capture.js` | Supports only 5 of 15 providers; wires `openrouter` to audio class `OpenRouter` instead of `OpenRouterText`; hardcodes `/dev/tty` (blocks Windows CLI approvals); lacks `screen.focus()` on macOS/Windows (blocks model keyboard steps). |
| 7 | **Multi-chunk typing quote** | `app/controls/guard.js:186-198` | `wrote()` records only the *first* `type` call per request; multi-call text entry falls back to generic `"press Return"` prompts without quoting the typed text. |
| 8 | **Custom gateway & TrustedRouter** | [app/vercel.js](Notch/app/vercel.js), [app/connections.js](Notch/app/connections.js) | `CustomGateway` does not set `static stream = true` (always non-streaming). `TrustedRouter` key validation sends a live 1-token completion (`"Hi"`), which can incur a tiny fee. |
| 9 | **OCR constraints** | [app/label-worker.js](Notch/app/label-worker.js), [app/pointing.js](Notch/app/pointing.js) | Binarization mask targets only bright white text on darker colored backgrounds (`gray > 194`, `localMean < 165`), `matchLabel()` is ASCII-only, and default `decodeFrame` depends on Electron `nativeImage`. |
| 10 | **Linux / Windows edge cases** | `app/linux.js`, `controls/linux.js`, `gnome-portal.py`, `controls/front.js`, `app/native.js` | Linux X11 cannot detect user clicks/typing (`typing()` returns `false`); Hyprland lacks `keyboardTarget`; `controls/linux.js` BFS has no `seen` set (capped at 400 iters / 0.4 s); `gnome-portal.py:652` has unwrapped `json.loads` and `gnome.js:229` doesn't cap outbound `requests`; Windows `frontApp()` returns exe basename only (no PID), scroll uses legacy `mouse_event`, and slow PowerShell startup degrades control-identity check to window+patch match. |
| 11 | **Model IDs & upstream branding** | [app/ai.js](Notch/app/ai.js), [app/providers.js](Notch/app/providers.js), [app/updates.js](Notch/app/updates.js) | Default model strings (`gpt-6.1-terra`, `gpt-6.3-astra`, `gemini-4-live`, `gemini-4-neon`, `anthropic/claude-haiku-5.5`, `deepseek-flash`) and update/repo URLs (`saadkamal/opensky`) are hardcoded. |
| 12 | **`open` / `safeKey` review exemption** | `app/controls/guard.js:26-31` | Even in `"all"` review mode (`Every click and keystroke`), `needsReview()` returns `false` for `open`, `scroll`, `move`, and `safeKey` chords (documented behavior in `SECURITY.md`). |
