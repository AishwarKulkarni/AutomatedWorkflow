---
status: accepted
---

# Pure Python/PyQt6 Dynamic Island Instead of Electron

Notch needs a lightweight, persistent, always-on-top **Dynamic Island** with expressive custom-painted OLED Eyes, an external hover-only Stop Circle, and a click-through Pointer Reply Box without shipping Chromium. We decided to build Notch in **pure Python and PyQt6** using the Atomic Design hierarchy in `src/ui/` and a 3-window isolation model (`NotchShell`, `ScreenOverlay`, `ApprovalOverlay`), treating Opensky's Electron codebase strictly as a read-only reference.

## Considered Options
- **Fork Opensky (Electron):** Fast initial parity, but couples the app to Chromium's memory/windowing overhead and replaces our custom PyQt6 Dynamic Island and Eyes UI.
- **Python + PyQt6 (chosen):** Zero Chromium runtime, direct access to Win32/COM/WinRT APIs, crisp native-feel custom painting for `PixelEyesWidget`, and lower idle footprint while preserving Opensky's safety isolation across three separate windows.

## Consequences
- Native servers (`whisper-server.exe`, `llama-server.exe`) and optional `codex` connector are downloaded as standalone SHA-verified binaries on demand rather than bundled via `electron-builder`.
- API keys use Windows Credential Manager (`keyring`/DPAPI) instead of Electron `safeStorage`.
