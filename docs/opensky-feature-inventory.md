# Opensky reference feature inventory

Source audit of the local `Opensky/` snapshot (package version 0.9.2). No reference application was run. Entries describe source implementation, not verified release behavior. Paths and line numbers are primary evidence. This is an inventory for comparison, not a claim that Notch lacks every item.

## AI connections and conversation

- Cloud connection IDs include OpenAI Responses, OpenAI Realtime, Google compatible chat, Gemini Live, OpenRouter chat/audio and live, Vercel AI Gateway, DeepSeek, TrustedRouter, and custom OpenAI-compatible servers. Local/subscription IDs include ChatGPT, Ollama, Studio, packaged on-device (`here`), and MiniCPM. See `Opensky/app/providers.js:18–92`, `app/ai.js:143–192`, and `app/main.js:1751` for dispatch. Model strings are snapshot configuration, not independently verified current offerings.
- API-key checking before replacing an existing connection (`app/connections.js:40`); custom-server listing and real tiny-image vision tests, manually entered model names and network-address disclosure (`connections.js:168–286`).
- Model discovery/filtering including Codex model capabilities and router audio (`providers.js:272–308`), model/speed selection in settings (`settings.js:207–265`).
- Persistent conversational history across requests, nonvisual dialogue bypass, and incremental reply updates (`chat-completions.js:66,124–128,184–200`; `conversation.js`). History here is session continuity, not proof of persistent disk chat history.
- Repeated observe/tool/result loops, screenshot refresh after actions, bounded tool rounds (`chat-completions.js:139–228`; `gemini.js:436` onwards).
- ChatGPT subscription connector uses a persistent Codex thread and desktop tool protocol, not just plain text prompting (`codex.js:237–258,335,356–440`). Partial reply text arrives on `item/agentMessage/delta` (`codex.js:439`).
- Live cloud audio streams and changing-screen sharing (`realtime.js:150,217`; `gemini.js:43,267–282`). Interruptions abort active work as a new voice turn starts (`gemini.js:280–287`).
- **Do not infer TTS parity:** OpenAI live explicitly requests text output (`realtime.js:79`). Gemini requests AUDIO upstream but its wire adapter reads output transcription and tools, not audio samples (`gemini-wire.js:23,76–99`). No user-facing audio playback pipeline was established in this audit.

## Install, connection onboarding, and local services

- Guided onboarding for welcome, microphone, voice trial, AI choice, ChatGPT, local AI, API keys, custom server, access, hotkey, practice and ready (`setup.js:25–55` and step implementations). Windows skips macOS permission steps.
- ChatGPT browser sign-in and completion notification (`main.js:144–160`); connector download with progress and disk/integrity/network recovery messages (`main.js:711–729`, `connector.js:107–123`, `setup.js:362–442`).
- Packaged llama-server and one-time pinned Qwen vision-model/mmproj download with progress, ready state, and server management (`on-device.js:12–33,60–169`).
- Resumable `.part` downloads, size/headroom checks, integrity checking before final rename (`download.js`).
- Packaged local Whisper service with warmup and Windows compatibility binary fallback (`whisper.js`; package.json Windows extraResources). Explicit local-server readiness and local model checks (`local-services.js`; `local-vision.js:153–231,321–335`).
- Live three-task practice coach rather than explanatory setup text alone (`setup.js:1245`; `coach.js`; `main.js` setup/coach handlers).

## Desktop command breadth

- Tool actions: open, move, click, double_click, right_click, scroll, press, type, label, box, line, copy_region, record, wait (`commands.js:324–340`). Up to eight ordered steps; coordinates normalized 0–1000 (`commands.js:344` onwards).
- Local parsing accepts app/folder launch and aliases, explicit typing, key aliases/chords, labels, unnamed click, recording and multilingual quick commands (`commands.js:1–52,182–250`). Safe navigation bypass for certain AI routes (`commands.js:254`).
- Follow-up “a little more” after a successful local scroll, expiring after 15 seconds (`commands.js:270–320`).
- Numbered controls: show/hide numbers, choose a numbered action, render badge layout and validate target (`controls/numbers.js:25,56,108`).
- Point-to/highlight named controls using accessibility map and OCR (`controls/map.js:112–132`; `controls/guard.js`; `pointing.js:8,66,237–249`).
- Region screenshots copied to clipboard and silent 1–15-second WebM recordings saved to Videos (`commands.js` validation; `main.js:1574–1605`; `bar.js:464` onwards).
- Labels, boxes, lines and virtual pointer overlay (`overlay.js`; `main.js:1281–1315`).
- Own virtual pointer on Windows/macOS borrows real cursor briefly for input, then restores hand position; waits for manual dragging to finish (`pointer.js:1–61`; `main.js:1626–1645`). Linux uses takeover sensitivity settings instead.

## Workflow semantics

- Typed save/list/delete/run workflow management; voice can run but cannot change stored workflows (`workflows.js:15–19,190–252`).
- One to eight local command strings; named click, wait-for control, expect control, fixed wait and separately bound `{{field}}` inputs (`workflows.js:29–89`).
- Atomic save (`workflows.js:95–106`), strict declared input matching and control-name limits.
- Replay re-resolves names against current accessibility map, checks target identity and expected window, waits up to four seconds for controls, checks cancellation throughout waits, and pauses on unverified outcomes (`workflows.js:110–187`).
- This is a deterministic local workflow engine; it does not establish arbitrary AI-authored long workflows, scheduling, or branching.

## Preferences and desktop lifecycle

- Voice on/off, continuous listening, local Whisper option for ChatGPT, language choice (`settings.js:113–157,339–357`).
- Approval policy controls (`settings.js` ask page); isolated nonfocusable protected review window (`controls/review.js`), semantic cost classification (`controls/cost.js`), focus/patch/target checks and replay handling (`controls/guard.js`).
- Slower mouse option; sharing control/button names with disclosure that names may contain private text; Linux pointer sensitivity Easily/Normal/Less (`settings.js:480–525`; `input-guard.js:1–42`). Pointer sensitivity is not exposed as a Windows pointer-mode setting.
- User custom instructions up to 3000 characters, sent with requests (`settings.js:555–580`; `realtime.js:84`; `local-vision.js`).
- Physical-key shortcut recorder and recovery, permission status/help, rerun setup (`settings.js:35–88,625–709,527`).
- Launch-at-login, quiet login startup, system tray and Windows Jump List entry points (`login.js`; `presence.js`; `settings.js:195,817–826`).
- Update check/download/install affordances, optional automatic checks, validated manifests and explicit restart rather than forced restart (`updates.js:10–112` onwards; `main.js` news queue).
- Friendly recovery categories for mic, permissions, protected screen, account/key/limit, network/server/missing model and local-device errors (`trouble.js`).
- Four UI locales and broader speech/local-command language catalog (`i18n.js`; `languages.js`; `phrases.json`). README translations are documentation coverage, not 74 translated app interfaces.

## CLI and distribution

- Headless CLI: one request or stdin lines, explicit provider/model, NDJSON events, slower pointer flag, Ctrl+C cancellation (`headless/cli.js:16–69,138,388`). Limited to five provider adapters. Windows approval/focus limitations mean CLI presence is not evidence of full Windows parity.
- Native platform implementations for Windows/macOS/Linux, including Linux desktop portal paths (`native.js`; `linux.js`; `controls/windows.js`, `controls/mac.js`, `controls/linux.js`, `gnome-portal.py`). These are wider-platform scope, not automatically a requirement for Windows-first Notch.
- Installer/portable packages, bundled local service binaries, macOS entitlements, Linux bundles and CI verification (`package.json` build; `scripts/verify-package.js`, `scripts/verify-windows.ps1`, `.github/workflows/`).

## Reference caveats

Do not turn Opensky roadmap proposals into missing implemented Notch features. `Opensky/ROADMAP.md` marks Linux bundled speech and parts of the design as still in progress; longer plans and larger platform/provider expansion are later work. Existing `OPENSKY_ANALYSIS.md` has old `Notch/` reference paths and should not be used as sole proof. Native code and safety checks here were inspected, not executed or certified.

Additional comparison anchors: Windows app launch catalog includes Edge, Word, Excel, VS Code, WhatsApp and Teams, including per-user VS Code path and packaged app identities (`Opensky/app/windows-apps.js:10–29`); general app aliases and user folders are in `commands.js:1–52`. No-visible-effect feedback and repeat prevention are implemented in `controls/guard.js:6–12,47,332–374,556–707`: unverified input is reported back to the model, repeat attempts are blocked, changed screen requires inspection, and workflow completion can pause on unverified outcomes. This is stronger evidence than merely having screenshot capture before an action.
