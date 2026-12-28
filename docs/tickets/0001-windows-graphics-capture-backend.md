# Ticket 0001: Add optional `Windows.Graphics.Capture` + D3D11 per-window capture backend

- **Status:** Open (backlog)
- **Type:** Enhancement
- **Area:** `src/automation/capture.py`
- **Created:** 2026-12-29

## Problem

Notch's current screenshot backend ([capture.py](../../src/automation/capture.py)) uses `Pillow`'s `ImageGrab.grab(bbox=...)`, which grabs a rectangle off the visible screen rather than the target window's own surface.

If the user asks Notch to inspect a background app (for example **Notepad**) while another window (such as **Chrome** or a chat app) overlaps it, the screenshot captures the overlapping window instead of Notepad and can leak unrelated screen content to the vision model.

## Goal

Add an optional **`Windows.Graphics.Capture` + D3D11 staging readback** backend behind `src/automation/capture.py` (modeled on `walidboulanouar/freefall`'s `clients/windows/src/win/capture.rs` and `frame.rs`) so Notch can capture a target app's own rendered pixels even when covered by other windows.

### Constraints (must preserve)

- Keep **Notch's PyQt6 Dynamic Island theme and Atomic Design UI** (`src/ui/`) unchanged.
- Keep **plug-and-play capabilities** (`src/capabilities/screen_vision.py`, `CapabilityRegistry.discover()`) unchanged — `capture_screen` should automatically use the new backend when enabled/available.
- Keep `ImageGrab` + pre/post-grab password-manager blackout as the default fallback on unsupported sessions.

## Proposed Scope

1. **Capture backend interface** inside `src/automation/capture.py` allowing `ScreenCapture` to select between `ImageGrab` (default fallback) and a `Windows.Graphics.Capture` backend (`WgcCapture`).
2. **Per-window isolation & compositing** (Freefall `win/capture.rs` & `frame.rs` patterns):
   - Use `IGraphicsCaptureItemInterop::CreateForWindow` per target top-level window (skipping Explorer shell classes and attributing Store/UWP apps via `win32.get_owner_of`).
   - 3-buffer free-threaded `Direct3D11CaptureFramePool` keeping only the newest frame.
   - Automatic stream restart when content grows past buffer size (closing old stream first for Windows 10 compatibility).
   - Composite target windows in paint order on black; paint refused secondary windows (`0x80070057` on Windows 10) black at their z-order rect instead of leaking underneath.
   - Check process identity (`TargetBinding`: `pid` + `start_time`) before and after reads; drop frames if owner changed.
   - Keep pre/post-grab password-manager blackout, long-edge fit (`1280px`), and `ChangeGate` metadata.
3. **Fail-closed availability checks:**
   - Detect Session 0, denied `graphicsCaptureProgrammatic` privacy consent, and `GraphicsCaptureSession::IsSupported() == false`, falling back cleanly with clear diagnostics.
4. **Implementation option decision** (choose when starting):
   - **Option A:** Pure-Python WinRT + D3D11 `ctypes` (single process, extra pip wheel deps).
   - **Option B:** Small optional native Rust/C++ helper binary (mirrors Freefall's `freefall-windows`, zero Python WinRT deps, requires a build step).
5. **Windows visual indicator:** Windows automatically renders its thin yellow capture border around captured windows while the session is active.

## Acceptance Criteria

- [ ] Capturing a partially or fully occluded target window returns only that window's pixels (overlapping windows excluded).
- [ ] Password-manager windows remain blacked out pre/post-grab; `TargetBinding` mismatch drops the frame.
- [ ] `src/capabilities/screen_vision.py` and `src/ui/` require no structural changes.
- [ ] Unsupported environments (Session 0, denied consent, missing GPU/dependency) degrade gracefully without crashing Qt.
- [ ] Unit tests cover compositing, paint order, refused secondary windows, resize detection, and fallback selection.
- [ ] Docs (`docs/local.md`, `SECURITY.md`, `CONTEXT.md`) updated in the same change.

## References

- Research report: [freefall-windows-automation.md](../research/freefall-windows-automation.md)
- Freefall reference: `walidboulanouar/freefall` (`clients/windows/src/win/capture.rs`, `clients/windows/src/frame.rs`)
- Current backend: [src/automation/capture.py](../../src/automation/capture.py)
