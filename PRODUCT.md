# Notch Product Guide

Notch is a Windows 11-first AI desktop agent that stays always on top as a compact **Dynamic Island** with expressive OLED **Eyes**. This guide specifies every feature and rule ID (`ASK-*`, `VOICE-*`, `EYES-*`, `PTR-*`, `ACT-*`, `WF-*`, `UI-*`). Keep rule IDs true and update this guide whenever behavior changes.

---

## 1. Surfaces & Views

### Collapsed View
- **EYES-1:** Sits always on top at the top center of the primary monitor (`170×64` pill). Displays **only** the animated `PixelEyesWidget` — no status dots, waveforms, or text strips.
- **EYES-2:** Eye expressions and subtle tint convey state:
  - *Idle / Sleeping:* Cyan `#36E4FF`, blinking + cursor gaze (`SLEEPY` after 45 s).
  - *Listening:* Bright ice-cyan pulse (`listen`).
  - *Thinking / Working:* Cyan sweep (`think` / `scan`).
  - *Waiting for Approval:* Amber tint (`focused`).
  - *Done:* Brief `happy` flash (1.2 s) → neutral.
  - *Paused / Error:* Red-amber tint (`confused` / `worried`, 2 s).
- **EYES-3:** Single-click pokes the Eyes; double-click expands to Expanded View.
- **EYES-4:** During an active Task, hovering over the pill reveals an external **Stop Circle** to the right of the pill (inside transparent right-side shell padding so the pill never shifts or jitters). Clicking the Stop Circle cancels immediately.

### Pointer Reply Box
- **PTR-1:** When a text reply arrives while in Collapsed View, render a compact, click-through **3-line auto-scrolling caption box** on the **Screen Overlay** next to the user's cursor.
- **PTR-2:** Smoothly follow the cursor offset to the right; flip to the left near the right monitor edge and clamp inside monitor work area.
- **PTR-3:** When a reply exceeds 3 wrapped lines, auto-scroll to keep the newest sentences visible.
- **PTR-4:** Fade out **4 seconds** after the reply completes. Full text is always saved into `Chat`.
- **PTR-5:** Suppress the Pointer Reply Box while Expanded View is open. Exclude it from all screenshots (`WDA_EXCLUDEFROMCAPTURE`).

### Expanded View
- **UI-1:** Toggle with `Ctrl+Space` or double-clicking the pill.
- **UI-2:** Header includes `ViewSwitcher` (`Chat` · `Workflows` · `Settings`), brand label (`Notch`), and `+` (New Chat) when in `Chat`.
- **UI-3:** **Chat** persists locally in `%LOCALAPPDATA%\Notch\chats.json` (clearable via `+` / Settings). Action screenshots and audio buffers are never persisted.
- **UI-4:** **Setup** replaces the body inside the Expanded View on first run (and can be re-run from Settings).

### Screen Overlay & Virtual Pointer
- **OVL-1:** Separate transparent, click-through, `focusable: false`, `WDA_EXCLUDEFROMCAPTURE` window over the primary display.
- **OVL-2:** Renders `label`, `box`, `line`, **Numbered Controls**, **Pointer Reply Box**, and Notch's **Virtual Pointer**.
- **OVL-3:** Because Notch renders its own **Virtual Pointer**, moving the physical mouse does **not** cancel a Task on Windows. Typing, clicking `Stop`, pressing `Esc`, or clicking the Dynamic Island does.

---

## 2. Voice & Hotkeys

- **VOICE-1:** Bare `` ` `` (backtick) is the default global microphone toggle and works in **both Collapsed and Expanded Views**. Backtick input is suppressed globally (`WH_KEYBOARD_LL`) so text fields never receive `` ` `` while Notch runs. Rebindable in Settings (with one-click `Ctrl+` `` ` ``, `Alt+` `` ` ``, `Ctrl+Space` presets).
- **VOICE-2:** `Ctrl+Space` expands/collapses the Dynamic Island.
- **VOICE-3:** `Esc` stops any active Task or listening immediately; a second `Esc` within 1 s collapses the Expanded View (when idle, first `Esc` collapses).
- **VOICE-4:** Voice input defaults to **local Whisper** (`whisper-server.exe`, 20 ms Int16 PCM, 260 ms pause cutoff, 900 ms max thinking pause).
- **VOICE-5:** Speculative early transcription starts 120 ms into a pause. Complete **Local Commands** (e.g. `"scroll down"`) execute immediately with zero screenshot and zero AI call.
- **VOICE-6:** If local Whisper fails, voice stops cleanly — **never** silently fall back to cloud audio.
- **VOICE-7:** Live cloud audio (`Gemini Live`, `OpenAI Realtime`) is **strictly opt-in** in Settings and clearly names the receiving provider.
- **VOICE-8:** Inside `ChatInputBar`, the mic button acts as a click toggle for the same Open-to-Listen pipeline (no separate wake word or push-to-talk mode).
- **VOICE-9:** While Collapsed, **Local Commands** and pure desktop **Actions** keep the Dynamic Island collapsed (Eyes reaction only); text replies appear in the **Pointer Reply Box**.

---

## 3. Request Routing & The 14 Actions

Every spoken or typed request routes in strict order:
1. **Numbered Control** command (`show numbers`, `click N`, `hide numbers`)
2. **Local Command** (exact shortcut table + 15 s scroll follow-up `"a little more"`)
3. **Workflow** (`save`/`list`/`run`/`delete workflow`)
4. **Local pointing** (`point to <label>` via UIA first, then offline WinRT OCR)
5. **Active AI provider**

Direct requests to open or launch a named allowlisted app or folder can include polite wording. If both `browser` and a specific browser such as `Brave` are named, the specific browser wins. Negated, combined, and ambiguous requests are not reduced to one local launch.
Ordinary conversation uses the selected AI provider without screen capture or desktop tools. Current-screen questions and direct desktop requests enable screen observation and the guarded Action tool.

### Action Schema (`desktop` tool, 1–8 steps, normalized `0..1000 × 0..1000`)
- **Pointer/keyboard:** `move`, `click`, `double_click`, `right_click`, `scroll` (`|dy| <= 3000`), `press` (canonical chords, ≤4 modifiers), `type` (1–5000 chars)
- **OS/media:** `open` (allowlisted Windows apps & folders only, no shell), `copy_region`, `record` (1–15 s silent WebM), `wait`
- **Overlay marks:** `label`, `box`, `line`

- **ACT-1:** Validate the **entire** batch (including `step.effect`) before executing step 1.
- **ACT-2:** Re-verify cancellation, focus window/field, target identity, and pixel patch before every input.
- **ACT-3:** Never automatically retry clicks or typing after an ambiguous timeout.
- **ACT-4:** Refuse repeating a failed or no-effect Action (`Guard.retry`).
- **ACT-5:** Never send model output or screen text to a shell.

---

## 4. Numbered Controls & Workflows

- **NUM-1:** `show numbers` assigns temporary local badges (max 48, 20 s TTL) to foreground UIA controls.
- **NUM-2:** `click N` consumes the list before review and **always** opens the **Approval Sheet**, regardless of **Approval Policy**.
- **WF-1:** Workflows store named command templates with `{{field}}` placeholders (`[a-z][a-z0-9_]{0,31}`) atomically in `workflows.json`.
- **WF-2:** Voice can only `run` Workflows — never `save` or `delete`.
- **WF-3:** Sensitive steps inside a Workflow always require approval, even under `Never`.
- **WF-4:** Named clicks require one foreground accessibility control. Expect checks immediately. Wait for polls for up to four seconds and stops on cancellation, takeover, or focus changes.
- **WF-5:** Validate local steps before save and replay. Stop at the first failure and report its step number and reason. Report completion only after every step succeeds.

---

## 5. Approval Policy & Safety (`ASK-*`)

- **ASK-1:** Three modes in Settings: **`Only when it matters`** (default), **`Every click and keystroke`**, and **`Never`**.
- **ASK-2:** Local cost priority: `pay > delete > run > send > record > move > agree > unknown`. Checks button labels, foreground exe/app category (terminals, messengers, mail, file managers), and key semantics (`Enter` in terminal = `run`, in chat = `send`). Model `step.effect` can **only add** risk.
- **ASK-3:** The **Approval Sheet** is a separate non-focusable, content-protected window. It never displays model prose — only local facts and exact text with invisible/bidi characters rendered visibly (`[U+200B]`, `[U+202E]`, `↵`, `⇥`).
- **ASK-4:** Track **all** typed chunks during a Task (not just the first call) so `Send`/`Run` prompts accurately quote multi-chunk text.
- **ASK-5:** Long text requires scrolling to the bottom before `Allow` enables.
- **ASK-6:** **400 ms** settle ignore applies to **both** mouse clicks on `Allow` and `Ctrl+Shift+Enter`. No response within **24 seconds** means **No**.
- **ASK-7:** Voice approval (`"Allow"` / `"No"` / `"Cancel"` / `"Stop"`) runs strictly locally via Whisper (8 quiet frames required first; live AI never hears audio during review). **`pay`, `delete`, `run`, `unknown`, and unnamed clicks require a click or key.**
- **ASK-8:** Switching AI providers or custom gateway URL automatically resets `Never` back to `Only when it matters`.

---

## 6. Curated AI Providers & Local Runtimes

- **ChatGPT Plan** (`codex app-server --stdio`, read-only ephemeral thread, optional pinned `@openai/codex` download)
- **Local On-Device** (`llama-server.exe` + Qwen3-VL 2B ~1.93 GB + Whisper, nothing leaves PC)
- **OpenAI** (Responses API, `store: false`; optional opt-in Realtime WS)
- **Google Gemini** (`gemini-4-neon` HTTP; optional opt-in Gemini Live WS)
- **OpenRouter** (HTTP; optional opt-in Live WS)
- **Ollama / Custom OpenAI-compatible Server** (HTTPS required except loopback/private LAN with warning; keys bound to normalized URL; 64×32 vision probe)

*Deferred post-v1:* `DeepSeek`, `Vercel AI Gateway`, `TrustedRouter`, `MiniCPM`, auto-updater, multi-language UI, headless CLI.

## Windows release and Live session behavior

- Live sessions require explicit opt-in for the selected provider. Local command recognition runs first. Only non-local requests send audio to the selected Live provider. Current screen frames can follow while a task response is pending. Approval audio is handled exclusively by local Whisper.
- Interruption and connection failure halt a Live task. A new user request can reconnect. Clicks and typing are never replayed as part of reconnecting.
- Remote accessibility-hint sharing is opt-in and independent from local control discovery. Changing providers clears sharing and Live consent.
- Screen recording exports a silent WebM file. Cancellation discards the incomplete recording.
- Interface language changes apply after restart, with English fallback for untranslated messages. Speech language changes apply to future local transcriptions.
- NotchCLI produces NDJSON replies and previews. Risky actions use the native isolated Approval Sheet.
- Update checks use the Notch GitHub repository. Downloads are verified before the user explicitly starts the installer. Automatic checks are optional and do not force a restart.

- Setup practice waits for a stable target outside Notch and released input. Failed exercises remain incomplete; Skip practice allows setup to finish honestly, with practice available again from Settings.
