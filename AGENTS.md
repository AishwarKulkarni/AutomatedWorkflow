# Developer & Agent Guidelines for Notch

This file provides rules and architectural conventions for AI agents and developers working on the **Notch Desktop Automation Assistant** codebase.

For an architectural breakdown and technology stack reference, see [CONTEXT.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/CONTEXT.md), and for canonical terms see [GLOSSARY.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/GLOSSARY.md). For feature rules, UI standards, security, and contribution workflows, see [PRODUCT.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/PRODUCT.md), [DESIGN.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/DESIGN.md), [SECURITY.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/SECURITY.md), [CONTRIBUTING.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/CONTRIBUTING.md), and [ROADMAP.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/ROADMAP.md).

---

## 1. Core Principles

1. **Simple ReAct Jarvis Architecture:** Notch uses a single-model ReAct loop (`AgentManager`) with direct pure-Python tools (`DesktopAutomation`, `DesktopPerception`, `system_tools`) — no AutoHotkey IPC, no static app-guide gates, and no formal multi-step planner state machine.
2. **Guarded Action Safety:** `run_command` and `write_file` must always pause as `Guarded Action`s until explicitly approved by the user. GUI actions with external/destructive impact are confirmed conversationally.
3. **TTS-Friendly Spoken Output:** LLM replies are spoken aloud by `edge-tts`. Keep agent prompts instructing plain spoken text with no markdown formatting (no asterisks, bullets, tables, or code fences).
4. **UI Status Discipline:** In expanded mode, live status appears only inside the input textfield placeholder (with inline Approve/Cancel buttons during a `Guarded Action` pause). In collapsed mode, `PixelEyesWidget` expresses the active state (`idle`, `sleep`, `listen`, `think`, `scan`, `approval`, `done`, `error`) and speaking animation.

---

## 2. Architecture & Separation of Concerns (Strictly Enforced)

### Atomic Design UI (`src/ui/`)
All UI code must strictly follow the Atomic Design hierarchy. Never collapse widgets, design tokens, and orchestration back into a monolithic `ui.py`:
- **`tokens.py`:** Colors, typography, dimensions, QSS builders, and pure UI text helpers (`strip_emojis`, `is_stop_phrase`). No Qt widgets.
- **`atoms/`:** Smallest indivisible widgets (`PixelEyesWidget`, `WaveWidget`, `IconButton`, `ActionButton`, `MicButton`, `BrandLabel`, `StatusLabel`, `ErrorLabel`, `SectionTitleLabel`, `HintLabel`, `ChatLineEdit`, `EditableModelComboBox`). Must import only from `PyQt6` and `ui.tokens`.
- **`molecules/`:** Functional groups of atoms (`NotchHeader`, `ApprovalBar`, `ChatInputBar`, `ChatTranscript`). Communicate outward via `pyqtSignal`s and pure methods.
- **`organisms/`:** Full feature panels (`ChatPanel`, `SettingsPanel`) composed from molecules and atoms. Must not directly instantiate or couple to `AgentManager`, `VoiceTranscriber`, `TTSManager`, or `HotkeyThread` (receive callbacks/signals instead).
- **`templates/`:** Window shell & layout/animation container (`NotchShell`) handling frameless geometry, animations, focus, and stacked page navigation.
- **`ui.py` (`Notch`):** Thin coordinator wiring `NotchShell` to `AgentManager`, `VoiceTranscriber`, `TTSManager`, `HotkeyThread`, and `QSettings`.

### Plug-and-Play Capabilities (`src/capabilities/`)
All LLM-callable tools and Notch capabilities must live in `src/capabilities/` so features can be added, removed, or disabled without touching the agent loop:
- **One Capability Per Module:** Define each capability as a standalone module in `src/capabilities/` exporting `CAPABILITY = Capability(...)` (or `CAPABILITIES`) using `CapabilityTool`, `CapabilityContext`, and `ToolResult` from [base.py](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/capabilities/base.py).
- **No Hardcoded Tool Dispatch:** Never add tool schemas, status `if/elif` mappings, guarded-action descriptions, or `_dispatch_tool` branches to [agent.py](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/agent/agent.py) or [tools.py](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/agent/tools.py). `CapabilityRegistry.discover()` must remain the single source of truth.
- **Guarded Capabilities:** Any capability with destructive, filesystem-mutating, or shell-executing impact must set `guarded=True` and provide a `guarded_description_formatter` on its `CapabilityTool`.
- **Keep Capabilities Focused:** Put low-level OS/Win32/UIA drivers in `src/automation/` and wrap them into agent-facing tools inside `src/capabilities/`.

### Agent Layer Boundaries (`src/agent/`)
- Keep ReAct loop orchestration in `agent.py`, sliding-window compaction in `context.py`, Markdown transcript persistence in `transcript.py`, prompt composition in `prompts.py`, and HTTP streaming in `llm_client.py`.

---

## 3. Coding Guidelines (`src/`)

- **Python Version:** 3.10+ (tested on Python 3.13 on Windows).
- **Threading Model:** Use PyQt6 `QThread` and `pyqtSignal` for any blocking or long-running work (LLM streaming, hotkeys, audio playback, STT inference) so the UI thread stays responsive at 60 FPS.
- **Error Handling:** Network requests (`LLMClient`) and Win32/UIA automation (`DesktopAutomation`, `system_tools`) must return structured error dictionaries or raise typed errors handled gracefully without crashing the Qt application.
- **Pure-Python Windows Automation:** Use `uiautomation` for control discovery and Win32 `ctypes` (`SendInput`, `user32`, `dwmapi`) under Per-Monitor V2 DPI awareness for mouse/keyboard/window operations.

---

## 4. Documentation Maintenance Rule

Whenever you change features, dependencies, tools, UI, providers, security behavior, or architectural boundaries, **update every affected doc in the same change** (do not leave docs stale):

| If your change touches… | Also update (when affected) |
| --- | --- |
| Features, behavioral rules, or code/test layout | [PRODUCT.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/PRODUCT.md), [CONTEXT.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/CONTEXT.md), [README.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/README.md) |
| Domain terminology | [GLOSSARY.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/GLOSSARY.md) |
| UI tokens, widgets, layouts, or user flows | [DESIGN.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/DESIGN.md), [design/tokens.json](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/design/tokens.json), [design/COMPONENTS.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/design/COMPONENTS.md), [design/FLOWS.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/design/FLOWS.md), [design/SCREENS.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/design/SCREENS.md) |
| Capabilities, tools, hotkeys, or stop phrases | [docs/commands.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/docs/commands.md), [src/capabilities/README.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/capabilities/README.md) |
| LLM providers, models, or `.env` variables | [docs/providers.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/docs/providers.md), [SECURITY.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/SECURITY.md) |
| Local voice pipeline, automation, or storage | [docs/local.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/docs/local.md) |
| `Guarded Action`s, permissions, data leaving the device, or key handling | [SECURITY.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/SECURITY.md) |
| CLI, tests, or Windows packaging | [docs/cli.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/docs/cli.md), [CONTRIBUTING.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/CONTRIBUTING.md) |
| Priorities or major architecture decisions | [ROADMAP.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/ROADMAP.md), `docs/adr/` |
