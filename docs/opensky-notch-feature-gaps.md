# Opensky → Notch feature gap assessment

Assessed against the checked-out `Opensky/app/` reference and current `src/`, including uncommitted workspace changes. This is a source inspection, not a live desktop/provider certification. No reference Node/Electron code was executed. The offline pytest run could not start: Windows reported that `venv/Scripts/python.exe` could not be accessed. Existing tests were inspected, but their current pass status is unverified.

## Main finding

Notch has substantial Windows control, local voice, UI, persistence, and approval infrastructure. It does **not** yet have complete Opensky feature parity. The largest remaining work is finishing end-to-end integrations, especially AI tools, ChatGPT, Live voice, model installation, and reliable Workflow execution. `CONTEXT.md` currently describes Phases 1–5 as end-to-end implemented; that overstates what the source currently wires together. A module, model choice, or passing fake response test does not by itself establish a working user feature.

Statuses below mean: **missing** = no equivalent application path found; **partial** = useful implementation exists but reference behavior is incomplete; **deferred** = explicitly outside the current v1 plan. These are feature groups, not a defensible percentage-complete score.

## 1. AI desktop tool calling — partial, highest priority

**Opensky:** Supplies desktop instructions and the `desktop` function schema to providers, receives structured tool calls, and returns protocol-appropriate tool results. See [commands.js](../Opensky/app/commands.js), [openai.js](../Opensky/app/openai.js), [chat-completions.js](../Opensky/app/chat-completions.js).

**Notch:** Has a validated action schema, response parsers, and a 20-round executor loop. However, OpenAI's request payload at `src/providers/openai.py:73` contains only model, store, and input. Custom's payload at `src/providers/custom.py:166` contains model, messages, and stream. Neither advertises the desktop tool or supplies the reference desktop operating instructions. Gemini, OpenRouter, and local vision inherit the custom implementation. The agent also converts executed calls into ordinary assistant/user prose rather than preserving tool-call IDs and structured tool results (`src/core/agent.py:319`).

**Remaining:** Shared tool declaration and instructions; provider-specific serialization of calls/results; real adapter request-contract tests; synthetic end-to-end tests through actual adapters rather than an already-constructed fake `ToolCall`. The existing fake-agent loop proves the executor can receive a call, not that providers are being asked to generate one.

## 2. ChatGPT plan integration — partial, highest priority

**Opensky:** Has account sign-in, account/model discovery, initialized app-server sessions, persistent threads, turn events, desktop dynamic tools, and text deltas. Sources: [main.js](../Opensky/app/main.js) account handling, [codex.js](../Opensky/app/codex.js), [connector.js](../Opensky/app/connector.js).

**Notch:** Finds a connector executable and starts a subprocess. `_rpc()` reads one line; `ask()` sends `turn/ask` and extracts text only (`src/providers/codex.py:65`). There is no desktop `ToolCall` returned by this adapter, no corresponding initialize/thread/turn event handling, and no in-app account login flow. The current protocol differs from the checked-out Opensky implementation; actual connector compatibility is unverified. Fast/priority is stored by Settings but never passed from the factory to Codex.

**Remaining:** Complete protocol lifecycle, asynchronous notification routing and request matching, structured desktop calls/results, sign-in/status/sign-out, connector installation, timeouts/cleanup, and priority-tier propagation. This is more than adding a login button.

## 3. Live cloud voice and changing-screen sessions — scaffolding only

**Opensky:** Actual OpenAI Realtime, Gemini Live, and OpenRouter Live connections, microphone ingestion, provider events, and screen updates while listening. Sources: [realtime.js](../Opensky/app/realtime.js), [gemini.js](../Opensky/app/gemini.js), [gemini-wire.js](../Opensky/app/gemini-wire.js).

**Notch:** `src/providers/live.py:38` sets `connected = True` and returns configuration; it never opens a socket or sends audio. The class is not used by `NotchAgent`. `start_voice()` always chooses a local Whisper path. Settings can select Live models and display a claim that audio streams, but the runtime does not implement that path; the Gemini factory explicitly rejects Live models over HTTP.

**Remaining:** Authenticated WebSocket transport, PCM and frame pipelines, turn/tool events, interruption/reconnect behavior, accurate session indicators, local-only approval audio routing, and opt-in lifecycle tests. Do not treat the current Settings toggle as functioning Live support.

## 4. Install and manage local AI/voice dependencies — partial

**Opensky:** Bundles local voice/server assets and downloads/prepares local vision weights and the Codex connector, with progress, cancellation, and startup integration. See [on-device.js](../Opensky/app/on-device.js), [local-vision.js](../Opensky/app/local-vision.js), [whisper.js](../Opensky/app/whisper.js), [connector.js](../Opensky/app/connector.js), and installation handlers in [main.js](../Opensky/app/main.js).

**Notch:** Has a verified downloader, pinned model metadata, server launchers, and a Codex archive-download helper. No application call sites connect `download_verified()` or `download_codex_connector()` to Setup/Settings. The connector helper downloads an archive but does not install/extract an executable. `LlamaServer.start()` returns after spawn without a readiness probe. Voice has a local faster-whisper fallback when available, but `faster-whisper` is absent from declared requirements.

**Remaining:** Install buttons, progress/cancel/retry, actual binary/model manifests, safe extraction, readiness checks, useful missing-dependency recovery, and a documented clean-machine path. Local mode should be usable without manually populating runtime directories.

Sources: [downloader.py](../src/runtime/downloader.py), [llama_server.py](../src/runtime/llama_server.py), [whisper_server.py](../src/runtime/whisper_server.py), [codex_connector.py](../src/runtime/codex_connector.py), [agent.py](../src/core/agent.py), [requirements.txt](../requirements.txt).

## 5. Functional first-run onboarding — partial

**Opensky:** Interactive provider/account setup, permission and microphone guidance, dependency preparation, and practice. Sources: [setup.js](../Opensky/app/setup.js), [coach.js](../Opensky/app/coach.js).

**Notch:** Six navigable Setup pages, persisted position, and working hotkey presets. The microphone, AI-choice, and practice pages are instructional text; Next advances without a mic test, provider configuration control, dependency installation, or practice completion evidence (`src/ui/organisms/setup_panel.py:117`).

**Remaining:** Actual microphone/transcription test, provider selection and connection inside Setup, asset preparation, observable practice tasks, and actionable failures. The existing Setup is a guide, not the complete working flow promised by Phase 5.

## 6. Conversation continuity and screen-free replies — missing in the AI path

**Opensky:** Keeps recent conversation and recognizes explicit questions about previous replies; those can be answered without giving the model a current screen or desktop tools. Sources: [conversation.js](../Opensky/app/conversation.js), [chat-completions.js](../Opensky/app/chat-completions.js).

**Notch:** Persists transcript display, but `_run_ai_loop()` starts a new conversation containing only the current prompt and captures a screen on every round. Stored chat is not supplied. Spoken requests go directly to `submit_request()` and do not take the typed `Notch.send()` path that appends user messages.

**Remaining:** Bounded conversational context, consistent typed/voice transcript recording, explicit conversation-only routing, and clearing runtime context when starting a new chat. Example: “summarize your previous answer” currently lacks the prior answer in its model input.

Sources: [agent.py](../src/core/agent.py), [ui.py](../src/ui/ui.py), [config.py](../src/core/config.py).

## 7. Incremental replies — partial infrastructure, missing user experience

**Opensky:** Streams provider text deltas into the UI. Sources: [openai.js](../Opensky/app/openai.js), [chat-stream.js](../Opensky/app/chat-stream.js), [codex.js](../Opensky/app/codex.js).

**Notch:** Has SSE parsing helpers and a reply box that accepts incomplete replies, but custom requests explicitly set `stream: False`; HTTP responses are accumulated before parsing. The agent emits reply text after `ask()` completes, with no delta callback. OpenAI has no incremental Responses event path.

**Remaining:** Streaming adapters, main-thread delta signals, one evolving assistant transcript message, and reply-box updates. Actions must still wait for a complete validated tool call.

## 8. Built-in Local Commands — partial and substantially narrower

**Opensky:** Supports literal `type …`, `press …` chords, current-pointer click/right-click/double-click, `record N`, screenshot copy, tabs, address bar, find, zoom, selection/copy/formatting, word/line navigation, app switching, and numeric scroll amounts. Sources: [commands.js](../Opensky/app/commands.js), [shortcuts.js](../Opensky/app/shortcuts.js).

**Notch:** Locally handles basic scrolling/page navigation, browser back/forward/refresh, allowlisted opening, labels, numbers, and pointing. Many reference phrases fall through to AI instead of staying local. `scroll to top/bottom` maps to Home/End rather than the reference Windows Ctrl+Home/Ctrl+End. `clear labels/overlay/marks` produces a zero-duration wait, and the agent executor does not clear marks on that path.

**Remaining:** Port the missing exact command grammar and platform-correct chords while retaining local validation and required reviews. Add real clear-overlay routing. The presence of a low-level `type`, `record`, or capture Action does not establish a corresponding Local Command.

Source: [shortcuts.py](../src/core/shortcuts.py), [router.py](../src/core/router.py), [executor.py](../src/core/executor.py).

## 9. Workflow semantics and failure reporting — partial, high priority

**Opensky:** Compiles and validates commands before save/replay, supports named-control clicks, `wait`, `wait for`, `expect`, runtime control matching, and inline placeholder arguments. Malformed management requests remain local. Source: [workflows.js](../Opensky/app/workflows.js).

**Notch:** Has useful create/edit/delete/list UI, atomic persistence, and placeholder prompts. It saves arbitrary nonempty strings without checking supported command semantics. Replay executes only `res.steps` or displays `res.message`; a step routed to AI with neither is skipped, yet the run can announce “Finished workflow”. `type {{query}}`, `click Search`, `wait for Results`, and `expect Results` therefore do not have equivalent execution support. Typed save/delete management requests fall through to AI. Run-with-inline-arguments is absent; placeholder workflows require UI entry.

**Remaining:** A Workflow compiler, supported-step validation at save, named-target resolution, waits/assertions, stable window binding, safe field binding, complete local management parsing, and explicit failure instead of successful completion after skipped steps. Keep Workflows local, as specified by Notch's domain model.

Sources: [workflows.py](../src/core/workflows.py), [agent.py](../src/core/agent.py) `_run_workflow_steps` and `_match_workflow_command`, [workflows_panel.py](../src/ui/organisms/workflows_panel.py).

## 10. Desktop safety behavior parity — partial; complete before broadening control

These are integration gaps in existing features, not requests to weaken any protection:

- **Recheck after pointer waits.** Opensky's [pointer.js](../Opensky/app/pointer.js) receives a full check callback and calls it during release waits and immediately before input. Notch verifies the guard before entering `VirtualPointer.execute_at()`, which then waits up to five seconds plus pin settling and rechecks only cancellation. Focus/patch/target changes during that interval are not fully rechecked there.
- **Interrupt long typing.** `WindowsDriver.type_text()` sends every character with delays and has no cancellation/focus callback. The executor checks before the entire string, not between chunks. See [windows.py](../src/drivers/windows.py), [executor.py](../src/core/executor.py).
- **Bind to the observed target.** The agent captures the model screenshot before the network request, but the executor captures its expected focus/patch after the response. A change while the model thinks can become the new baseline. The guard's optional `current_control_id` comparison is also not supplied by the executor. Opensky maintains observation and target rechecks in [controls/guard.js](../Opensky/app/controls/guard.js).
- **Detect no-effect/repeated actions.** Notch records failed prechecks, but has no equivalent post-action observation/no-visible-change lifecycle before reporting Action succeeded. Opensky tracks `unverified`, observes outcomes, and blocks unchanged repetitions. This matters for repeated clicks across model rounds.
- **Input ownership across requests.** Notch uses epochs to invalidate older turns, but no shared executor input lock is visible; an older in-progress typing operation can overlap a new turn. Opensky's Workflow replay explicitly runs under the desktop executor's input lock.

Sources: [pointer.py](../src/drivers/pointer.py), [guard.py](../src/core/safety/guard.py), [executor.py](../src/core/executor.py), [agent.py](../src/core/agent.py). These findings are source-level integration observations; no live input was performed.

## 11. Privacy and behavior settings — several missing controls

Reference source: [settings.js](../Opensky/app/settings.js), [main.js](../Opensky/app/main.js), [pointer.js](../Opensky/app/pointer.js). Notch sources: [config.py](../src/core/config.py), [options.py](../src/core/options.py), [settings_panel.py](../src/ui/organisms/settings_panel.py), [agent.py](../src/core/agent.py).

| Reference capability | Current Notch gap |
|---|---|
| Custom instructions/preferences sent to AI | No stored field, editor, or provider propagation. |
| Opt-in sharing of sanitized accessibility control hints | Agent always sends nonempty control hints; no `shareControls` equivalent switch. Local UIA use and remote hint sharing need separate decisions. |
| Open at login | No startup-registration implementation or Settings control found. |
| Auto-listen when opening the app | No explicit preference/lifecycle equivalent; manual toggle listening does exist. |
| Slow/show-actions behavior | No separate slow-action preference or paced pointer demonstration. |
| Pointer sensitivity choice on Linux | Only `virtual` is allowed in Notch options. Opensky exposes Easily/Normal/Less takeover sensitivity on Linux and uses its own pointer on Windows/macOS. This is a deferred Linux capability, not a missing Windows pointer selector. |
| Language selection | No language picker or selected-language propagation to voice/prompts. |
| Working ChatGPT Fast tier | Buttons/preferences exist; runtime tier propagation is absent. |

## 12. App launching coverage — partial

Opensky has a larger program/Windows-app catalog and alias resolution ([commands.js](../Opensky/app/commands.js), [windows-apps.js](../Opensky/app/windows-apps.js)). Notch's [apps.py](../src/drivers/apps.py) has a smaller fixed allowlist; for example, Chrome and Firefox aliases are absent, although Brave and a default Edge browser path exist. Reference-friendly phrases such as “open the calculator app” are not normalized equivalently.

Remaining work is a deliberately maintained verified Windows catalog and aliases, not arbitrary executable or shell access.

## 13. Screen recording output — reduced implementation

Opensky records silent WebM using its capture pipeline ([main.js](../Opensky/app/main.js)). Notch's `_record_silent_clip()` writes animated WebP at 4 fps, capped to 1280×720, collecting frames in memory. Capture exists, but standard video export parity does not. Some Notch docs still promise `.webm`.

Remaining: decide/document the intended media format; implement actual video export if WebM is required; expose the local recording command; verify cancellation and resource limits. Source: [executor.py](../src/core/executor.py).

## 14. Additional provider integrations — deferred/missing dedicated adapters

Notch permits six provider IDs: custom, OpenAI, OpenRouter, Gemini, ChatGPT, and on-device local vision. Opensky additionally has dedicated DeepSeek, Vercel AI Gateway, TrustedRouter, MiniCPM, and distinct local connection paths. Some remote services may be reachable through a compatible Custom Server, but that is not equivalent to dedicated credential recognition, model discovery, request shaping, and setup.

Sources: [factory.py](../src/providers/factory.py), [options.py](../src/core/options.py), [Opensky providers.js](../Opensky/app/providers.js), [Opensky ai.js](../Opensky/app/ai.js). Additional providers are explicitly deferred in [ROADMAP.md](../ROADMAP.md).

## 15. Distribution, updates, CLI, and platform coverage — missing/deferred

| Area | Opensky reference | Remaining in Notch |
|---|---|---|
| Installable desktop release | Platform packaging and verification scripts | A Python/batch source launcher exists; no comparable Notch installer/release pipeline found. |
| Automatic updates | `app/updates.js` plus user preference | No updater/check/download/install flow. Explicitly deferred. |
| Headless CLI | `app/headless/` CLI/capture/approval/runner | No equivalent. Explicitly deferred. Reference CLI itself has platform limitations. |
| macOS/Linux | Native/accessibility backends, X11 and Wayland paths | Windows driver only; explicitly post-v1. |
| Localization | `i18n.js`, language catalog, locales and translated material | English UI; explicitly post-v1. |
| Release confidence | CI, packaged launch checks, signing/source/native verification | Existing Python regression tests, but no comparable checked-in release validation pipeline found. |

Sources: [Opensky package.json](../Opensky/package.json), [Opensky scripts](../Opensky/scripts), [Opensky workflows](../Opensky/.github/workflows), [ROADMAP.md](../ROADMAP.md), [run_notch.bat](../run_notch.bat).

## Already present: do not count these as wholly missing

- PyQt6 Dynamic Island, animated Eyes, collapsed/expanded views, Stop control, tray, and global hotkeys.
- Chat/Workflows/Settings/Setup surfaces, model catalog and browsing UI, reduced-motion setting.
- Separate Screen Overlay, Pointer Reply Box, marks, Numbered Controls, and Approval Sheet.
- Windows input, accessibility worker, allowlisted launch, virtual-pointer infrastructure, optional local OCR.
- Action validation, risk classification, approval policies, local voice-approval gate, typed-text preview accumulation, and ambiguous-invoke no-fallback behavior.
- Credential Manager secret storage, child environment scrubbing, atomic preferences/chat/Workflow storage.
- Local Whisper capture/VAD/early-command pipeline and model/server/downloader infrastructure.

“Present” describes code paths, not complete certification of every runtime edge case. In particular the integration gaps above still apply.

## Intentional differences to preserve

Notch's Eyes-only Collapsed View, hover Stop Circle, Atomic Design UI, Python runtime, Credential Manager storage, strict `step.effect` validation, and atomic preference writes are intentional product/engineering decisions. Opensky's different bar UI and Electron implementation are not missing features. Do not copy reference shortcomings merely for parity.

Do not add TTS to this backlog on a claim of reference parity: the checked-out OpenAI Realtime path requests text output, and the Gemini path extracts output transcription rather than playing assistant audio.

## Recommended build order

1. Complete observation-bound execution, final pre-input checks, typing interruption, and single input ownership.
2. Wire shared desktop tools/instructions and correct result messages into HTTP providers; complete ChatGPT protocol and account flow.
3. Finish the local command grammar and a strict Workflow compiler/replayer; stop reporting completion for unsupported steps.
4. Connect downloads/installers/readiness checks and make Setup functional on a clean Windows machine.
5. Add conversation context, screen-free replies, streaming, and honest Settings behavior; wire Fast tier.
6. Implement Live voice as a real opt-in transport and screen/audio session.
7. Add Windows packaging/release validation, startup preference, instructions/privacy settings, and remaining launcher/media polish.
8. Take up explicitly deferred providers, localization, updates, CLI, and other operating systems according to product priorities.

No application code or existing project documents were changed for this assessment. The supporting reference inventory is [opensky-feature-inventory.md](opensky-feature-inventory.md).

## Verification after preparation and conversation changes

The production download paths were exercised in an isolated workspace directory. The pinned Codex archive and Whisper archive/model passed digest verification and fixed-name extraction. Codex executable startup, app-server initialization and local account detection passed. Whisper startup and multipart silence inference passed. These checks used synthetic audio and did not capture the desktop or microphone or submit a ChatGPT model request.

Conversation requests now carry bounded recent text history. Explicit conversation-only follow-ups omit screenshots, control hints and desktop tools. HTTP adapters display streamed text deltas and validate completed responses before returning tool calls. ChatGPT receives the same bounded conversation context. New Chat cancels the Task and clears history.

The original gap list above is a historical assessment. Live microphone capture, production model turns and interactive UI practice still need user-assisted validation. Live cloud voice, additional Settings controls, app catalog expansion, video export and distribution remain outstanding.

## Windows parity implementation follow-through

The remaining Windows implementation pass adds task-scoped Live transports, user instructions and sharing consent, startup/listening/pacing settings, shortcut recording, additional API gateway profiles and model discovery, first-run provider configuration, reference interface/local-command localization, native video export, terminal requests, release discovery and verified update download/install controls, and Windows packaging/CI.

Native voice and desktop acceptance is deferred at the user's request. Live transports were tested with synthetic wire events. Published-release and clean-machine installation acceptance are pending. macOS/Linux drivers remain outside the Windows v1 implementation, and local AI/MiniCPM downloads remain excluded.

## Final Windows validation

- 133 regression tests passed at default and 150% Qt scaling.
- Offscreen visual review covered Chat, Workflows, Settings, Setup and the Collapsed View. Font discovery, Settings width and dark scroll surfaces were corrected.
- Synthetic WebM output was encoded and decoded.
- The packaged desktop launcher passed its offscreen self-check. The terminal launcher passed its help check. The packaged accessibility worker initialized and answered its non-enumerating health check.
- The per-user Windows installer compiled successfully. The portable ZIP and installer have SHA-256 entries in dist/SHA256SUMS.txt.
- Whisper passed native readiness with synthetic silence under Windows process-job ownership. A forced-parent-exit test verified helper termination.
- User-deferred live provider/model, microphone, interactive desktop and clean-machine installation checks remain pending. Installers are unsigned, and no release has been published.
