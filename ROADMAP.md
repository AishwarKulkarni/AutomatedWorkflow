# Notch roadmap

Notch prioritizes reliability, responsive voice interaction, and safe desktop automation inside a small, readable Python codebase.

## Now · Stability & clean architecture

- Maintain strict Atomic Design boundaries in `src/ui/` (verified by `tests/test_atomic_ui.py`).
- Keep all LLM-callable tools in plug-and-play `src/capabilities/` modules discovered by `CapabilityRegistry.discover()`.
- Keep `Guarded Action` approval reliable across both button clicks and spoken/typed `"yes"` / `"no"`.
- Maintain comprehensive unit coverage across agent, capabilities, desktop tools, memory, UI, and voice pipeline.

## Next · Everyday reliability

- **Multi-monitor & DPI polish:** Harden Per-Monitor V2 DPI coordinate mapping for `click` and `capture_screen` across mixed-scale displays.
- **Voice tuning:** Continue refining Silero VAD silence detection, AEC3 echo cancellation, and barge-in responsiveness.
- **Packaging:** Keep `Notch.exe`, `NotchCLI.exe`, and `Notch-Setup.exe` builds reproducible and documented in [docs/cli.md](docs/cli.md).

## Later · Extensibility

- Additional opt-in capability modules in `src/capabilities/` (always keeping destructive/mutating actions guarded).
- Optional `Windows.Graphics.Capture` + D3D11 per-window capture backend for occluded background windows ([Ticket 0001](docs/tickets/0001-windows-graphics-capture-backend.md)).
- Expanded design token syncing and visual screenshot coverage for `design/SCREENS.md`.

## How to help

Pick a focused bug fix, test improvement, or capability module and follow [CONTRIBUTING.md](CONTRIBUTING.md). Keep PRs scoped to a single behavior and include `pytest` output.
