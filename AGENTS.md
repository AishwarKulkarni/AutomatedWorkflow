# Developer & Agent Guidelines for Notch

This file provides rules and architectural conventions for AI agents and developers working on the **Notch Desktop Automation Assistant** codebase.

For an architectural breakdown and technology stack reference, see [CONTEXT.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/CONTEXT.md), and for canonical terms see [GLOSSARY.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/GLOSSARY.md).

---

## 1. Core Principles

1. **Simple ReAct Jarvis Architecture:** Notch uses a single-model ReAct loop (`AgentManager`) with direct pure-Python tools (`DesktopAutomation`, `DesktopPerception`, `system_tools`) — no AutoHotkey IPC, no static app-guide gates, and no formal multi-step planner state machine.
2. **Guarded Action Safety:** `run_command` and `write_file` must always pause as `Guarded Action`s until explicitly approved by the user. GUI actions with external/destructive impact are confirmed conversationally.
3. **TTS-Friendly Spoken Output:** LLM replies are spoken aloud by `edge-tts`. Keep agent prompts instructing plain spoken text with no markdown formatting (no asterisks, bullets, tables, or code fences).
4. **UI Status Discipline:** In expanded mode, live status appears only inside the input textfield placeholder (with inline Approve/Cancel buttons during a `Guarded Action` pause). In collapsed mode, `status_label` displays only a single activity word (`Thinking`, `Clicking`, `Looking`, `Waiting`, etc.).

---

## 2. Coding Guidelines (`src/`)

- **Python Version:** 3.10+ (tested on Python 3.13 on Windows).
- **Threading Model:** Use PyQt6 `QThread` and `pyqtSignal` for any blocking or long-running work (LLM streaming, hotkeys, audio playback, STT inference) so the UI thread stays responsive at 60 FPS.
- **Error Handling:** Network requests (`LLMClient`) and Win32/UIA automation (`DesktopAutomation`, `system_tools`) must return structured error dictionaries or raise typed errors handled gracefully without crashing the Qt application.
- **Pure-Python Windows Automation:** Use `uiautomation` for control discovery and Win32 `ctypes` (`SendInput`, `user32`, `dwmapi`) under Per-Monitor V2 DPI awareness for mouse/keyboard/window operations.

---

## 3. Documentation Maintenance Rule

Whenever you change features, dependencies, tools, or architectural boundaries:
- **Always update [CONTEXT.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/CONTEXT.md)** (and [GLOSSARY.md](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/GLOSSARY.md) if domain terms change).
