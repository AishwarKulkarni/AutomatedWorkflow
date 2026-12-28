# Notch design

How Notch looks, reads, behaves, and stays modular. Follow this document for anything visible in the UI or spoken aloud.

| File | What it's for |
| --- | --- |
| [DESIGN.md](DESIGN.md) | Design rules, foundations, Atomic Design hierarchy, and copy rules |
| [design/COMPONENTS.md](design/COMPONENTS.md) | Component catalog across atoms, molecules, organisms, and templates |
| [design/FLOWS.md](design/FLOWS.md) | End-to-end user flows including approvals, cancels, and errors |
| [design/SCREENS.md](design/SCREENS.md) | Inventory of collapsed and expanded UI states |
| [design/tokens.json](design/tokens.json) | Machine-readable snapshot of design tokens from [src/ui/tokens.py](src/ui/tokens.py) |

## The idea

Notch stays out of the way as a dark floating pill at the top center of the screen, inspired by a dynamic island. When collapsed, it displays expressive glowing cyan OLED pixel eyes (`PixelEyesWidget`) that reflect its live state (`idle`, `sleep`, `listen`, `think`, `scan`, `approval`, `done`, `error`) and speaking animation. When expanded, it opens into a focused dark chat panel with quiet status cues inside the input field and inline safety approvals when needed.

## Rules

Cite these by number in reviews.

1. **Follow Atomic Design strictly.** Every widget lives in its proper layer: `tokens.py` → `atoms/` → `molecules/` → `organisms/` → `templates/` → `ui.py`.
2. **Use tokens, not scattered constants.** Colors, fonts, and layout dimensions belong in [src/ui/tokens.py](src/ui/tokens.py).
3. **Expressive eyes when collapsed.** In collapsed mode, `PixelEyesWidget` communicates state through expression, motion, and tint (`idle`, `sleep`, `listen`, `think`, `scan`, `approval`, `done`, `error`, plus speaking motion during TTS) — no text clutter in the pill.
4. **Quiet status when expanded.** In expanded mode, live status appears only inside the input textfield placeholder (with inline Approve/Cancel buttons during a `Guarded Action` pause).
5. **Spoken output is plain text.** Assistant replies are spoken by `edge-tts`; never emit markdown asterisks, bullets, tables, or code fences.
6. **Keep the UI thread at 60 FPS.** Run LLM streaming, audio playback, STT inference, and global hotkeys in `QThread` workers connected via `pyqtSignal`.
7. **Isolate organisms from services.** `ChatPanel` and `SettingsPanel` must not directly instantiate or couple to `AgentManager`, `VoiceTranscriber`, `TTSManager`, or `HotkeyThread`.
8. **Clean status text.** Strip emojis and pictographs via `strip_emojis()` so status labels remain crisp and consistent.

## Atomic Design layers

| Layer | Path | Import boundary |
| --- | --- | --- |
| **Tokens** | `src/ui/tokens.py` | No Qt widgets; pure constants, QSS builders, and text helpers |
| **Atoms** | `src/ui/atoms/` | Only `PyQt6` and `ui.tokens` |
| **Molecules** | `src/ui/molecules/` | Atoms, `PyQt6`, and `ui.tokens`; communicate outward via `pyqtSignal` |
| **Organisms** | `src/ui/organisms/` | Molecules, atoms, `PyQt6`, and `ui.tokens`; no direct backend/service coupling |
| **Templates** | `src/ui/templates/` | Window shell (`NotchShell`), frameless geometry, animations, focus, stacked pages |
| **Coordinator** | `src/ui/ui.py` | `Notch` subclassing `NotchShell`, wiring signals to agent, voice, TTS, hotkey, and `QSettings` |

## Foundations

### Color

Values from [src/ui/tokens.py](src/ui/tokens.py) and [design/tokens.json](design/tokens.json):

| Token | Hex | Use |
| --- | --- | --- |
| `BG` | `#151517` | Main floating panel background |
| `BORDER` | `#2A2A2D` | 1 px subtle border around panels and controls |
| `TEXT` | `#E0E0E0` | Primary readable text |
| `MUTED` | `#7A7A7D` | Secondary hints and placeholders |
| `ACCENT` | `#00FF7F` | Active highlight / pressed mic accent |
| `ERROR_COLOR` | `#FF453A` | Active recording mic button and error states |
| `EYES_COLOR` | `#36E4FF` | Default glowing cyan OLED pixel eyes (`idle`, `sleep`, `think`, `scan`) |
| `ICE` | `#D9F8FF` | `listen` eye tint |
| `OK` | `#4ADE80` | `done` eye tint (reverts after `1200 ms`) |
| `WARN` | `#FBBF24` | `approval` eye tint |
| `STOP` | `#FF5C57` | `error` eye tint (reverts after `2000 ms`) |

### Type

System sans-serif stack:

```
-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, sans-serif
```

### Dimensions

| Token | Value | Use |
| --- | --- | --- |
| `COLLAPSED_IDLE_WIDTH` | `170 px` | Idle floating pill width |
| `COLLAPSED_ACTIVE_WIDTH` | `180 px` | Active / listening floating pill width |
| `COLLAPSED_HEIGHT` | `60 px` | Floating pill height |
| `EYES_SIZE` | `88 × 26 px` | Collapsed pill pixel eyes widget |
| `EXPANDED_SIZE` | `460 × 520 px` | Expanded chat / settings panel |
| `NOTCH_TOP_MARGIN` | `4 px` | Gap from top edge of screen |

## Copy and voice style

- **Spoken replies:** Short, conversational, plain text. Address the user naturally without markdown syntax or emoji.
- **Placeholder status:** Brief present-participle phrasing (`Thinking...`, `Looking at the screen...`, `Waiting for approval...`).
- **Collapsed status:** One word only (`Thinking`, `Clicking`, `Typing`, `Looking`, `Waiting`, `Listening`).
- **Guarded Action prompts:** State the exact command or file path being modified before asking for confirmation.

## What's built

| Part | In the app today | Notes |
| --- | --- | --- |
| Atomic Design hierarchy | Yes | Verified by `tests/test_atomic_ui.py` |
| Floating collapsible notch shell | Yes | Smooth geometry transitions in `NotchShell` |
| Expressive pixel eyes indicator | Yes | `PixelEyesWidget` with state map, blink, gaze, poke, sleep, and reduced-motion support |
| Inline `Guarded Action` bar | Yes | `ApprovalBar` with Approve / Cancel buttons |
| Stacked Settings panel | Yes | Provider & model selection via `EditableModelComboBox` |
| Global hotkeys | Yes | `Ctrl+Space` toggle, `` ` `` mic toggle |
