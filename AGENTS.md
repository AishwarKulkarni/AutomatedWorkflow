# Developer & Agent Guidelines for Notch

Notch is a **Windows 11-first Python/PyQt6 AI desktop agent** with a persistent always-on-top **Dynamic Island**, expressive animated **Eyes**, local Whisper voice control, and Opensky-grade desktop safety. Read [GLOSSARY.md](GLOSSARY.md), [CONTEXT.md](CONTEXT.md), [PRODUCT.md](PRODUCT.md), [DESIGN.md](DESIGN.md), and the relevant section of [SECURITY.md](SECURITY.md) before changing code. See [ROADMAP.md](ROADMAP.md) for current build priorities.

The `Opensky/` directory (currently `Notch/` until renamed) is a **read-only reference codebase**. Never import or run Node/Electron code from it.

---

## Atomic Design UI (`src/ui/`)

All UI code must strictly follow the Atomic Design hierarchy. Never collapse widgets, design tokens, and orchestration back into a monolithic `ui.py`:

- **`tokens.py`:** Colors (matte obsidian `#151517` + glowing OLED cyan `#36E4FF`, calm semantic colors only — **no mint `#00FF7F`**), typography (`>= 13 px` minimum), dimensions, radii, and QSS builders. No Qt widgets.
- **`atoms/`:** Smallest indivisible widgets (`PixelEyesWidget`, `IconButton`, `MicButton`, `BrandLabel`, `ChatLineEdit`, plus toggle switches and badges as added). Must import only from `PyQt6` and `ui.tokens`.
- **`molecules/`:** Functional groups of atoms (`NotchHeader`, `ViewSwitcher`, `ChatInputBar`, `ChatTranscript`, `StopButton`, `SettingRow`, `WorkflowRow`). Communicate outward via `pyqtSignal`s and pure methods.
- **`organisms/`:** Full feature panels (`ChatPanel`, `WorkflowsPanel`, `SettingsPanel`, `SetupPanel`) composed from molecules and atoms.
- **`templates/`:** Window shells & layout/animation containers (`NotchShell`, `ScreenOverlay`, `ApprovalOverlay`) handling frameless geometry, animations, hover regions, content protection, and focus isolation.
- **`ui.py` (`Notch`):** Thin coordinator wiring shell/panel signals, state, and controller calls.

---

## Core Engineering & Safety Rules

- **Desktop control:** Validate the entire Action batch (1–8 steps, including `step.effect`) before the first Action. Recheck cancellation, focus, target identity, and screenshot patch after waits and immediately before input. Stop, user takeover, or an ambiguous target must halt further input. **Never automatically retry clicks or typing.**
- **Consent & approvals:** Keep **Approval Policy** defaults (`Only when it matters`) and mandatory reviews (Numbered Controls, sensitive Workflow steps). No timer, model reply, or synthetic event can approve an Action. Keep `pay`, `delete`, `run`, `unknown`, and unnamed clicks **hand/key-only** (never voice). Keep built-in **Local Commands** local. **Never send model output or screen text to a shell.**
- **Window & secret isolation:** Keep the **Approval Sheet** in its own non-focusable (`WindowDoesNotAcceptFocus`), `WDA_EXCLUDEFROMCAPTURE` window separate from the **Dynamic Island**. Keep API keys exclusively in Windows Credential Manager (`keyring`/DPAPI) with zero plaintext fallback. Strip `*_API_KEY` env vars from child processes and helper workers. Keep secrets out of logs, errors, and chat transcripts.
- **Data honesty:** Never silently fall back from local models/Whisper to a cloud provider. Exclude **Screen Overlay** and **Pointer Reply Box** from screenshots. Write `preferences.json`, `workflows.json`, and chat history atomically (`temp file + os.replace`).
- **UI & copy discipline:** Follow [DESIGN.md](DESIGN.md). Obsidian + OLED cyan only, zero raw colors/sizes/corners outside `tokens.py`, `>= 13 px` text, `>= 4.5:1` contrast, keyboard focus outlines, and **no dot or waveform inside the Collapsed View** (Eyes + hover-only external **Stop Circle**).
- **Hotkeys:** Bare `` ` `` toggles the microphone globally (suppressed so text fields never receive `` ` ``) and works in **Collapsed View**. `Ctrl+Space` expands/collapses the Dynamic Island. `Esc` stops an active Task first, then collapses on second press within 1 s. All hotkeys must remain rebindable in Settings.

---

## Verification

- Run `pytest` for all code changes, using fake drivers, synthetic screenshots/audio, and temporary directories — never real API keys, live mic, or real desktop input unless explicitly consented.
- For safety/guard changes, include failing regression tests covering cancellation during waits, focus changes, target replacement, `step.effect` validation, multi-chunk typed-text quoting, and replay prevention.
- For UI changes, verify both **Collapsed View** (Eyes expressions + hover **Stop Circle** + **Pointer Reply Box**) and **Expanded View** (`Chat` / `Workflows` / `Settings` / `Setup`) at default and high-DPI Windows scaling.
- Whenever features, dependencies, or architectural boundaries change, update [CONTEXT.md](CONTEXT.md) (and [GLOSSARY.md](GLOSSARY.md) if domain terms change).
