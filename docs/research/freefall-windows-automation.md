# Research: Freefall Windows Desktop Automation Patterns & Notch Refactoring Analysis

> **Source Repository:** [`walidboulanouar/freefall`](https://github.com/walidboulanouar/freefall) (MIT License) — inspected directly from primary source files in `clients/windows/`, `clients/core/src/`, `src/freefall/`, and `docs/release-notes/` on 2026-12-29.
> **Target Repository:** Notch Desktop Automation Assistant (`src/automation/`, `src/capabilities/`, `src/agent/`, `src/ui/`).
> **Goal:** Replace Notch's brittle existing desktop automation patterns with Freefall's battle-tested Windows automation techniques while **keeping Notch's PyQt6 Dynamic Island theme/Atomic Design UI (`src/ui/`)** and **keeping plug-and-play capabilities (`src/capabilities/`)**.

---

## 1. Executive Summary

Freefall is a voice-and-screen desktop agent built around a **dual-track acting model** and **defense-in-depth safety/privacy primitives** on Windows:

1. **Numbered Accessibility Element Tables (`#N`) + Pattern-First Acting** instead of fragile name-matching clicks. Every UIA read caches properties in one `TreeScope_Subtree` pass, filters offscreen nodes accurately, excludes other processes and password subtrees, assigns stable frame-local IDs (`#1`, `#2`, ...), carries dialog context, and re-locates the element before acting (`stale_target` if moved/changed).
2. **Dual Execution Modes: Background Mode vs. Drive Mode:**
   - **Background mode (non-intrusive):** Never moves the user's cursor and never steals foreground focus. Acts via UIA control patterns (`Invoke`, `Toggle`, `SelectionItem`, `ExpandCollapse`, `ValuePattern.SetValue`, `LegacyIAccessible.DoDefaultAction`) and targeted `PostMessageW` (`WM_LBUTTONDOWN/UP`, `WM_CHAR`, `WM_KEYDOWN/UP`, `WM_MOUSEWHEEL`) with **smart child-window resolution** (handles Windows 11 Notepad's `RichEditD2DPT`, WinForms/VCL `RealGetWindowClassW`, and skips `ApplicationFrameHost`).
   - **Drive mode (full physical input):** Uses `SendInput` tagged with `OUR_TAG = 0x05C7D1FE` in `dwExtraInfo`, **paced at 1 character per call with a 15 ms gap** (measured 30/30 exact on Windows 11 Notepad vs. dropped/repeated chars on burst `SendInput`), **modifier guard** (refuses to start while user holds Shift/Ctrl/Alt/Win), **held key/button tracking** with guaranteed release, and **per-character `TypingWatch`** abort on user input/focus change.
3. **Typing Delivery Verification (Readback):** After background typing, polls UIA `TextPattern`/`ValuePattern` (never on password fields), checks `SendMessageTimeoutW(WM_NULL, SMTO_ABORTIFHUNG)` if unchanged so busy UI threads aren't false-failed, and returns `type_not_delivered` instead of silently succeeding.
4. **Hardware-Level Safety & Kill Switch:** Listen-only `WH_KEYBOARD_LL` + `WH_MOUSE_LL` hooks ignore events tagged with `OUR_TAG`; **Esc pressed twice within 1.0 s** immediately halts everything and releases held input; **user input takeover** interrupts mid-batch; **fail-closed** if the hook message loop exits or fails.
5. **Privacy & Capture Hygiene:**
   - Process identity pinned by **`(pid, creation_FILETIME)`** (`OpenProcess` + `WaitForSingleObject(0)` + `GetProcessTimes`), not bare PID.
   - Store/UWP windows attributed to their inner `Windows.UI.Core.CoreWindow` process, never `ApplicationFrameHost.exe`.
   - File Explorer shell windows (`Progman`, `WorkerW`, `Shell_TrayWnd`, `Shell_SecondaryTrayWnd`, `#32769`) excluded when a folder window is open.
   - **Password field protection:** `IsPassword` and `ES_PASSWORD` checked everywhere (fail-closed); password fields appear only as role + bounding box with zero name/value/children, never read back, and never auto-focused in background mode.
   - **Password manager window blackout:** Known password managers (`1Password`, `Bitwarden`, `KeePassXC`, `KeePass`, `Dashlane`, `LastPass`, `Proton Pass`, `CredentialUIBroker`, Explorer `"Credential Manager"`) are blacked out (with occlusion subtraction for opaque non-layered windows above them) before JPEG encoding.
   - **Single-instance acting lock:** Exclusive file lock (`msvcrt.locking` on Windows) so two agent runs can never fight over input.
   - **Frame change gating:** Byte-exact gray diff → thumbnail mean diff → 4×4 cell diff (ignoring blinking caret rects `≤4×48`) plus heartbeat.

---

## 2. Primary-Source Findings: How Freefall Automates Windows

All claims below come directly from `walidboulanouar/freefall` source files.

### 2.1 Process Identity, Window Enumeration & Store/Shell Filtering
- **Sources:** `clients/windows/src/winlist.rs`, `clients/windows/src/win/probe.rs`, `clients/windows/README.md`.
- **PID + Creation Time Binding:** `TargetBinding { pid, start_time }` uses `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE)` + `WaitForSingleObject(h, 0) == WAIT_TIMEOUT` + `GetProcessTimes` creation `FILETIME`. Checking `WaitForSingleObject(0)` avoids the Windows pitfall where an exited process object remains open and `GetProcessTimes` exit time is undefined while running (`probe.rs`, lines 43–63).
- **Store / UWP Attribution:** `ApplicationFrameHost.exe` hosts every Store app frame. `winlist::owner()` checks **both** `class == "ApplicationFrameWindow"` **and** `frame_host == true` (verified via `QueryFullProcessImageNameW`), then inspects child windows for `Windows.UI.Core.CoreWindow` owned by a different PID (`winlist.rs`, lines 129–148). Private binding explicitly refuses `ApplicationFrameHost` and `WindowsTerminal` (multi-tab host could expose other programs).
- **Explorer Shell Filtering:** When File Explorer has a folder window (`CabinetWClass` or `ExploreWClass`), `winlist::ax_windows()` excludes shell classes `Progman`, `WorkerW`, `Shell_TrayWnd`, `Shell_SecondaryTrayWnd`, `#32769` so UIA and capture target the folder instead of desktop icons or the taskbar (`winlist.rs`, lines 73–118).
- **Window Visibility & Geometry:** Uses `IsWindowVisible`, `IsIconic`, `DWMWA_CLOAKED` (virtual desktops / suspended UWP), and `DWMWA_EXTENDED_FRAME_BOUNDS` (physical bounds excluding invisible resize borders). Also reads `WS_EX_LAYERED | WS_EX_TRANSPARENT` (`see_through`) and `GetWindowDisplayAffinity` (`excluded_from_capture`) for accurate occlusion math.

### 2.2 UI Automation Tree Read & Element Table (`#N`)
- **Sources:** `clients/windows/src/uia.rs`, `clients/windows/src/win/ax.rs`, `clients/core/src/privacy.rs`, `src/freefall/elements.py`.
- **One Batched Subtree Cache Request:** Calls `ElementFromHandleBuildCache(root, cache)` with `TreeScope_Subtree` and `ControlViewCondition` caching 11 core properties (`BoundingRectangle`, `ProcessId`, `ControlType`, `Name`, `HasKeyboardFocus`, `IsEnabled`, `AutomationId`, `HelpText`, `IsPassword`, `NativeWindowHandle`, `IsOffscreen`) plus 3 optional dialog properties (`ClassName`, `WindowPattern.IsModal`, `IsDialog` — added individually so older Windows builds don't fail).
- **Strict Value Reading Rule:** `ValuePattern.Value` is **never** in the cache request (`uia.rs`, lines 54–56). It is read afterwards only when `!is_password && !under_password && control_type in {Edit, ComboBox}` and clipped to `MAX_VALUE_CHARS = 200` (`uia.rs`, lines 107–118).
- **Bounded Walk with Smart Offscreen Filtering:** `MAX_NODES = 3000`, `MAX_SEEN = 60_000`, `MAX_DEPTH = 40`. Uses a clipped `view` rectangle (`shown()` / `narrow()`) so Chromium's hidden elements inside visible bounds stay while scrolled-away list items don't exhaust the budget. Password fields and focused elements are always kept even if offscreen (`uia.rs`, lines 210–292).
- **Dialog Context Extraction:** Detects dialogs via `IsDialog`, `WindowPattern.IsModal`, or Win32 class `#32770` (`uia.rs`, lines 94–105). Collects up to 200 chars of dialog title + inner text (`privacy.rs`, `dialog_text()`) and attaches it to every descendant control (so a generic `"OK"` button carries `"Delete report? This cannot be undone."`).
- **Normalized Roles & Ordering:** Maps UIA control types to concise roles (`button`, `field`, `document`, `link`, `tab`, `menuitem`, `cell`, `row`, `checkbox`, `radio`, `combobox`, `slider`, `text`, `image`, `window`, `group`). Note `DOCUMENT` is intentionally distinct from `EDIT` (`field`) so whole web pages aren't treated as focus-keeping text fields (`uia.rs`, lines 32–52). Sorted by `(enabled_control=0, disabled_control=1, content=2), y, x`, capped at `MAX_ELEMENTS = 150`.
- **Re-locate Before Acting (`stale_target`):** `uia::locate()` walks the last cached tree matching `(pid, start_time)`, role, `(title, label, id)`, and bounding rect within **±1 px** (`uia.rs`, lines 346–388). Password fields match by role + rect only. If the element moved or disappeared, it returns `stale_target`.
- **UIA Pattern Priority (`plan_act`):** For `press`: `Invoke` → `Toggle` → `SelectionItem` → `ExpandCollapse` → `Focus` (for `field`/`combobox`/`document`) → `LegacyIAccessible.DoDefaultAction` (classic Win32 fallback). For `insert`: `ValuePattern.SetValue(current + text)` after checking `!IsReadOnly` (never on password fields). In Background mode, pure focus actions return recoverable `background_focus` so focus isn't stolen (`uia.rs`, lines 413–474).
- **UIA Timeouts:** Uses `CUIAutomation8` (fallback `CUIAutomation`) cast to `IUIAutomation2` to set `SetConnectionTimeout(2000)` and `SetTransactionTimeout(2000)` so hung apps never stall for UIA's default 20 s (`win/input.rs`, lines 397–413).

### 2.3 Background Acting vs. Drive Mode Input
- **Sources:** `clients/windows/src/background.rs`, `clients/windows/src/keys.rs`, `clients/windows/src/win/input.rs`, `src/freefall/act/windows.py`, `src/freefall/_win32.py`.
- **Background Mode (`PostMessageW`):**
  - Mouse clicks verify `WindowFromPoint` belongs to the target process, convert screen → client coords with `ScreenToClient`, and post `WM_LBUTTONDOWN/UP` etc. Wheel messages keep screen coords (matching Win32 contract) and use `40 * lines` units (`WHEEL_DELTA / 3`).
  - **Modifier shortcuts refused in Background mode** (`background.rs`, lines 118–120) because `PostMessageW` does not update the thread keyboard state.
  - **Smart Keyboard Target Resolution (`background_key_target`, `winlist.rs` lines 318–391):** When an app is in the background, `GetGUIThreadInfo` often returns null `hwndFocus`/`hwndCaret`, and `hwndActive` is the outer frame (which drops `WM_CHAR` in Windows 11 Notepad). Freefall resolves in strict order:
    1. Reject with `off_target_window` if `focus`, `caret`, or `active` belongs to another process (e.g., WebView2 embed).
    2. `GUITHREADINFO.hwndFocus` or `hwndCaret` if non-null.
    3. Last clicked writable text child (tracked **only** from `click`/`double` batches, never drag/scroll/hold).
    4. Unique visible, enabled, non-read-only, non-password `Edit`/`RichEdit*` child (checked via **both** `GetClassNameW` and `RealGetWindowClassW` to catch WinForms `WindowsForms10.EDIT...` and VCL `TEdit`, plus `RichEditD2DPT`!).
    5. Refuse with `type_not_delivered` if multiple writable text controls exist and none was clicked/focused (`AmbiguousText`).
    6. Fail closed (`MAY_BE_PASSWORD`) if target is `ES_PASSWORD`, has UIA `IsPassword` anywhere in its subtree, or if the app is hung (`IsHungAppWindow`) / UIA unavailable.
  - **Typing Delivery Readback (`verify_typed`, `background.rs` lines 253–296):** For pure text batches (no control chars, ≤65,536 chars) on `Edit`/`ComboBox`/`Document`:
    - Snapshots `TextPattern` (full text + selection) or `ValuePattern` before posting (re-checking no password ancestor up to depth 40).
    - After posting, polls every `25 ms` up to `1000 ms`; any change counts as delivered (avoids duplicate typing under autocomplete/autocorrect/length limits).
    - If unchanged, runs `SendMessageTimeoutW(hwnd, WM_NULL, SMTO_ABORTIFHUNG, 2000)` to wait for busy UI threads, then polls another `300 ms`.
    - Returns `type_not_delivered` without ever leaking typed/field text in the error message.
- **Drive Mode (`SendInput`):**
  - **Tagged Events:** Every `INPUT` record sets `dwExtraInfo = OUR_TAG (0x05C7D1FE)` (`_win32.py`, line 14; `keys.rs`, line 336).
  - **Paced Typing (1 char / 15 ms):** Public issue #939 proved bursting `KEYEVENTF_UNICODE` drops/repeats chars in Windows 11 Notepad even though `SendInput` reports success. Both Rust (`keys.rs`, line 191) and Python (`act/windows.py`, line 104) send **1 character (full surrogate pair kept together) per `SendInput` call with a 15 ms gap**. `'\r\n'` / `'\n'` → `VK_RETURN`, `'\t'` → `VK_TAB`. Capped at 1,000 chars per call (~15 s).
  - **Keyboard Layout Support:** Resolves punctuation virtual keys via `VkKeyScanExW` against the foreground window's `HKL` and refuses keys requiring extra modifiers (`layout_vk`, `keys.rs` lines 489–502). Tracks `HeldLayout` so held keys release using the same layout they went down with.
  - **Modifier Guard:** Before starting, checks `GetAsyncKeyState` on all 8 side-specific modifier VKs (`L/R Shift`, `Ctrl`, `Alt`, `Win`), skipping keys the agent itself holds (`keys.rs`, lines 344–350).
  - **Partial `SendInput` & Held-Key Cleanup:** Tracks held keys/buttons in `Held`. If `SendInput` returns fewer events than sent (UIPI / secure desktop) or typing is aborted mid-string, immediately emits compensating key-up/button-up records (`ups_for`, `release_records`).
  - **Per-Character `TypingWatch`:** Between every typed character, checks (1) input hook count unchanged (and hooks not lost), (2) no user modifier held, (3) foreground window unchanged (with a narrow 5 s exception for Windows Start/Search `StartMenuExperienceHost.exe` / `SearchHost.exe` / `SearchApp.exe` under `Windows\SystemApps`).
  - **Pixel-Center Virtual Screen Mapping:** `absolute()` in `keys.rs` maps pixel center `(pixel + 0.5) * 65536 / size - 0.5` across `SM_X/Y/CX/CYVIRTUALSCREEN` and refuses out-of-bounds points instead of clamping.
  - **Per-Monitor DPI Awareness v2:** Process-wide `SetProcessDpiAwarenessContext(-4)` with fallback check to `shcore.SetProcessDpiAwareness(2)` (`_win32.py`, lines 19–44).

### 2.4 Low-Level Hooks, Kill Switch & Takeover
- **Sources:** `clients/windows/src/hooks.rs`, `clients/windows/src/win/monitor.rs`, `clients/core/src/safety.rs`, `src/freefall/act/interrupt_win.py`, `src/freefall/safety/killswitch.py`, `src/freefall/safety/acting.py`.
- **Listen-Only Global Hooks:** Runs `WH_KEYBOARD_LL` + `WH_MOUSE_LL` on a dedicated thread with its own message queue (`PeekMessageW` before `SetWindowsHookExW`). Always calls `CallNextHookEx` (never swallows input). Inspects `dwExtraInfo == OUR_TAG` to ignore Notch's own `SendInput` events.
- **Esc Twice Kill Switch:** Two real user `Esc` key-downs within `1.0 s` immediately set `KillAll` and release all held keys/buttons.
- **User Takeover:** While an action batch is running, real user key-down, mouse-down, scroll, or 3+ mouse-move events within `0.25 s` immediately trigger `Interrupt` so the agent stops fighting the user (`safety.rs`, lines 92–118).
- **Fail-Safe Hook Loss:** Properly distinguishes `GetMessageW` return values (`>0` message, `0` `WM_QUIT`, `-1` error) and treats unexpected `WM_QUIT` or `-1` as `hooks_lost` → `KillAll` (`hooks.rs`, lines 37–88). Bounded shutdown wait (1 s) prevents hangs.
- **Acting Lock:** Exclusive file lock (`msvcrt.locking(LK_NBLCK)`) with 200 ms retry window for Windows async handle cleanup (`acting.py`, lines 35–107).

### 2.5 Screen Capture, Privacy Blackout & Change Gate
- **Sources:** `clients/windows/src/frame.rs`, `clients/windows/src/win/capture.rs`, `clients/core/src/privacy.rs`, `src/freefall/capture/gate.py`, `src/freefall/capture/displays_win.py`.
- **Windows.Graphics.Capture (Rust client):** Per-monitor or per-window `GraphicsCaptureItem` with D3D11 staging readback, 3-buffer free-threaded pool (always keeps newest frame), automatic restart on window resize (closing old capture first for Windows 10 compatibility, public #3385), **fail-closed** if session 0 / privacy consent denied / unsupported / main window refused. Note: draws Windows' yellow capture border as a visible privacy indicator.
- **Private-Mode Window Compositing:** Composites each target top-level window onto a black canvas in paint order (`bottom → top`). Secondary windows refused by Windows 10 (`0x80070057`) are painted black at their z-order position instead of leaking what's behind them (`frame.rs`, lines 113–175).
- **Long-Edge Fit (Never Upscaled, Both Axes):** Caps longest edge (Freefall: 1920 px; Notch currently: 1280 px) so portrait and landscape frames share exact coordinate space with the model (`frame.rs`, lines 17–28).
- **Password Manager Blackout (with Occlusion Subtraction):** Checks `QueryFullProcessImageNameW` against known vault apps (`1Password`, `Bitwarden`, `KeePassXC`, `KeePass`, `Dashlane`, `LastPass`, `Proton Pass`, `CredentialUIBroker`) and Explorer window titled `"Credential Manager"`. Subtracts opaque non-layered captured windows in front (`visible_parts` / `visible_vaults_for`), runs **both before and after the grab** (`hidden_after_grab`), and zeroes pixels rounded outward before JPEG encoding.
- **Frame Change Gate (`ChangeGate`, `gate.py`):** 3-stage pure-Pillow gate: (1) byte-exact grayscale equality → unchanged, (2) 96×60 thumbnail mean diff ≥ 1.5 → changed, (3) 4×4 reduced cell max diff > 6.0 → changed (ignoring blinking text caret boxes `w ≤ 4, h ≤ 48`), plus `2.0 s` heartbeat.

### 2.6 Compact Prompting & Safety Rules
- **Sources:** `src/freefall/brain/prompt.py`, `src/freefall/elements.py`.
- Compact element table lines sent alongside screenshots: `#2 button "Search" @734,144` (with `(disabled)`, `(in open dialog)`, or `= "value"` annotations, values truncated to 60 chars).
- Format characters (`Cf` Unicode category: zero-width spaces, direction marks) are stripped rather than turned into spaces so obfuscated labels like `"Se\u200bnd"` normalize to `"Send"` (`elements.py`, lines 71–83).

---

## 3. Analysis of Notch's Current Structure

### 3.1 Existing Automation Layer (`src/automation/`) & Gaps

| File | Current Implementation | Key Limitations vs. Freefall |
|---|---|---|
| [desktop.py](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/automation/desktop.py) (716 lines) | Monolithic class mixing window enumeration, focus, app launch, `open_url`, UIA listing, `SendInput` mouse/keyboard, clipboard. | • **No PID+start_time identity** (bare `hwnd`/`process` strings).<br>• **No Store/UWP `CoreWindow` attribution** (matches `ApplicationFrameHost.exe` instead of app).<br>• **No Explorer shell filtering** (reads desktop/taskbar alongside folders).<br>• **No `IUIAutomation2` timeouts** (hung apps stall ~20 s).<br>• **No `IsPassword` / `ES_PASSWORD` protection** (reads/lists password fields & doesn't guard typing into them).<br>• **No numbered element table (`#N`) or `stale_target` re-location** — `click(target=...)` does fragile substring search and always hijacks the physical mouse.<br>• **No Background mode** (`InvokePattern`, `ValuePattern`, `PostMessageW`, child-editor lookup).<br>• **Burst `KEYEVENTF_UNICODE` `SendInput`** for ≤100 chars (known to drop/repeat chars in Windows 11 Notepad); **clipboard hijacking** for >100 chars or multiline.<br>• **No `OUR_TAG` in `dwExtraInfo`**; no modifier guard; no held-key release; no keyboard layout (`VkKeyScanExW`) handling; no `scroll` or `drag`.<br>• **No `verify_typed` readback**; no `Esc×2` kill switch or user-input takeover.<br>• **Per-call `_per_monitor_dpi()` toggle** instead of clean process-wide Per-Monitor DPI v2.<br>• **Uses `FindAllBuildCache(Subtree)` with no node/seen/depth budget** and no offscreen `view`-rect narrowing (can stall on Electron/browsers).<br>• **No dialog context extraction** or `Cf` Unicode normalization. |
| [perception.py](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/automation/perception.py) (175 lines) | `Pillow` `ImageGrab.grab(bbox=..., all_screens=True)` → crop → resize (1280px) → JPEG (Q80). | • **No password manager blackout** (vaults leak into screenshots).<br>• **No occlusion / background-window isolation** (`ImageGrab` captures whatever overlaps the target window, including unrelated apps).<br>• **No `ChangeGate`** (sends redundant frames).<br>• **No window owner check** before/after grab. |
| [app_locator.py](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/automation/app_locator.py) (381 lines) | `KNOWN_APP_TARGETS`, `where.exe`, fallback subpaths, UWP package scan, `Get-StartApps` PowerShell fallback. | • Works well for app launching (Freefall delegates app launching to `win` Start key / typing). **Keep as a clean standalone module** (used by `app_launcher` capability). |
| [system_tools.py](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/src/automation/system_tools.py) (107 lines) | `read_file`, guarded `write_file`, guarded `run_command` (PowerShell). | • Orthogonal to GUI automation; **keep intact** under `filesystem` and `shell` capabilities. |

### 3.2 What MUST Stay Untouched (User Requirements)

1. **Notch Theme, Design & Atomic UI (`src/ui/`):**
   - `tokens.py`, `atoms/`, `molecules/`, `organisms/`, `templates/notch_shell.py`, `ui.py`.
   - Zero changes to colors, fonts, `PixelEyesWidget`, Dynamic Island pill, expanded panel layout, inline `ApprovalBar`, or textfield status discipline.
   - Only minimal signal wiring in `ui.py` if we surface Freefall's `Esc×2` / user-takeover cancellation state (maps naturally to existing `error`/`done`/`idle` eye states & input placeholder text).
2. **Plug-and-Play Capabilities (`src/capabilities/`):**
   - `base.py` (`Capability`, `CapabilityTool`, `CapabilityContext`, `ToolResult`) and `registry.py` (`CapabilityRegistry.discover()`) remain the **single source of truth**.
   - **Zero** hardcoded tool schemas, status formatters, guarded descriptions, or dispatch branches in `src/agent/agent.py` or `src/agent/tools.py`.
   - Every new/updated Freefall automation feature exposes itself as a capability module in `src/capabilities/` (removable by deleting the `.py` file, or toggleable via `NOTCH_DISABLED_CAPABILITIES`).
3. **Voice, Memory, Providers & ReAct Core:**
   - `src/voice/*`, `src/agent/llm_client.py`, `src/agent/providers.py`, `src/agent/memory_manager.py`, `src/agent/context.py`, `src/agent/transcript.py` stay clean and decoupled.
   - `AgentManager` continues to accept `CapabilityContext` — we extend `CapabilityContext` (with optional `safety_monitor` / `element_store` / `acting_mode` or encapsulate inside the new `AutomationEngine` injected via `ctx.desktop` / `ctx.automation`).

---

## 4. Recommended Port Architecture: Pure-Python Freefall Patterns in Notch

We should **port Freefall's Windows automation patterns directly into pure Python** (`ctypes` + `uiautomation` + `Pillow`, matching Notch's single-process architecture and [ADR 0002](file:///c:/Flutter%20Drive/Personal%20Workspace/AutomatedWorkflow/docs/adr/0002-pure-python-desktop-and-real-browser-automation.md) without forcing a Rust toolchain or dual-process WebSocket daemon).

> **One trade-off to decide upfront:** True *background-occluded per-window pixel capture* (`Windows.Graphics.Capture` + D3D11 staging readback, which draws Windows' yellow capture border) requires either a small Rust/C++ helper (`freefall-windows` binary) or WinRT Python bindings (`winrt-Windows.Graphics.Capture` + D3D11 ctypes). Everything else in Freefall (process identity, Store/Explorer filtering, UIA cache + `#N` table + `stale_target`, pattern-first acting, Background `PostMessageW` + child editor lookup + typing readback, Drive `SendInput` with `OUR_TAG` + 15 ms pacing + modifier guard + `TypingWatch` + layout `VkKeyScanExW` + scroll/drag, `WH_KEYBOARD_LL`/`WH_MOUSE_LL` `Esc×2` + takeover, `acting.lock`, password-field masking, password-manager blackout, `ChangeGate`) ports **100% cleanly to pure Python** with zero new heavy dependencies.

### Target Module Layout

```text
src/automation/                     # Low-level Freefall-inspired Windows drivers (NO LLM logic)
├── __init__.py
├── win32.py                        # OUR_TAG, ensure_dpi_aware() v2, ProcessProbe (pid+FILETIME),
│                                   # window enumeration, DWM cloaked/bounds, Store CoreWindow owner,
│                                   # Explorer shell filtering, password-manager rect occlusion math
├── safety.py                       # KillSwitch (Esc×2 in 1.0s), InputArbiter (user takeover),
│                                   # Win32 WH_KEYBOARD_LL/WH_MOUSE_LL hook thread (listen-only),
│                                   # acting.lock (msvcrt.locking), fail-safe hooks_lost
├── elements.py                     # Normalized AxNode / ElementTable (#N), budget (3000/60000/40),
│                                   # offscreen view-rect narrowing, dialog extraction, Cf stripping,
│                                   # strict password masking, stale_target ±1px re-location
├── uia_driver.py                   # CUIAutomation8 + IUIAutomation2 2s timeouts, single cache request,
│                                   # pattern-first acting (Invoke/Toggle/Select/Expand/Value/DefaultAction/Focus),
│                                   # Background-mode focus refusal
├── input_bg.py                     # Background PostMessageW engine: mouse/wheel/key/char,
│                                   # background_key_target() (RealGetWindowClassW, RichEditD2DPT,
│                                   # ES_PASSWORD/UIA fail-closed), verify_typed() readback + WM_NULL settle
├── input_drive.py                  # Drive SendInput engine: OUR_TAG, 1-char/15ms pacing, VkKeyScanExW,
│                                   # modifier_guard, Held key/button tracking + ups_for cleanup,
│                                   # TypingWatch per-char check, pixel-center absolute mapping, scroll/drag
├── capture.py                      # Region/window capture + password-manager blackout (pre & post grab)
│                                   # + long-edge fit + ChangeGate (byte/thumb/4x4 cell, caret ignore)
├── app_locator.py                  # Kept: dynamic exe/UWP/Start Menu launcher
└── system_tools.py                 # Kept: read_file, guarded write_file, guarded run_command

src/capabilities/                   # Plug-and-play capabilities (auto-discovered, untouched contract)
├── window_management.py            # Updated: list_windows (with pid, start_time, store attribution), focus_window
├── ui_interaction.py               # Updated: inspect_elements (#N table), act_element (press/type/focus #N),
│                                   # click, scroll, drag, type_text (bg or paced drive + readback), press_keys
├── screen_vision.py                # Updated: capture_screen (with password-manager blackout + ChangeGate meta)
├── app_launcher.py                 # Kept (delegates to AppLocator + win32 process identity)
├── web_browser.py                  # Kept (open_url in real browser)
├── clipboard.py                    # Kept (moved cleanly out of monolithic desktop.py into clipboard.py or win32_clipboard.py)
├── filesystem.py                   # Kept (read_file, guarded write_file)
└── shell.py                        # Kept (guarded run_command)
```

### How Existing Patterns Map to Replacement Patterns

| Removed Old Pattern (`src/automation/desktop.py` / `perception.py`) | Ported Freefall Pattern |
|---|---|
| Bare `hwnd` / substring window matching | `(pid, creation_FILETIME)` identity, `CoreWindow` Store attribution, Explorer shell filtering, `DWMWA_EXTENDED_FRAME_BOUNDS` |
| Unbounded `FindAllBuildCache` + ad-hoc dicts | Single cached subtree walk with `(MAX_NODES=3000, MAX_SEEN=60000, MAX_DEPTH=40)`, `view`-rect offscreen narrowing, dialog context, `Cf` normalization |
| Substring `click(target="...")` always hijacking cursor | Numbered `#N` `ElementTable` + `stale_target` (±1 px) re-location + pattern-first acting (`Invoke`/`Toggle`/`Select`/`Expand`/`Value`/`LegacyIAccessible`) |
| Burst `SendInput` `KEYEVENTF_UNICODE` + silent clipboard overwrite | **Background mode:** `PostMessageW` with `background_key_target` + `verify_typed` readback; **Drive mode:** 1-char / 15 ms `SendInput` tagged `OUR_TAG` + `VkKeyScanExW` + `TypingWatch` |
| No password/secret protection | `IsPassword` / `ES_PASSWORD` fail-closed everywhere; password fields masked to role + rect; password manager windows blacked out (with occlusion subtraction) pre/post grab |
| No emergency stop / user-interference protection | Dedicated listen-only `WH_KEYBOARD_LL`/`WH_MOUSE_LL` thread checking `dwExtraInfo == OUR_TAG`, `Esc×2` kill switch (1.0 s), user takeover, `acting.lock`, `Held` key auto-release |
| Ungated `ImageGrab` screenshots | Pre/post-grab vault blackout, long-edge fit, `ChangeGate` (byte → 96×60 thumb → 4×4 cell ignoring caret blink) |
| Missing `scroll` / `drag` | Native `MOUSEEVENTF_WHEEL`/`HWHEEL` (`40 * lines` / `WHEEL_DELTA`), safe drag with `Held` tracking |
| `desktop.py` 716-line monolith | Focused single-responsibility modules in `src/automation/` wired cleanly behind `src/capabilities/` |

### Safety & UX Integration with Notch UI (Zero Theme Changes)

- **During `AgentManager.run()`:**
  - Acquires `acting.lock` so concurrent agent turns cannot race on mouse/keyboard.
  - Starts/checks the `InputMonitor` (`WH_KEYBOARD_LL`/`WH_MOUSE_LL`).
  - Pressing `Esc` twice within 1 s or clicking/typing physically during Drive mode sets the cancellation flag, releases any held keys/buttons, updates Notch's existing input placeholder status (`"Stopped by user"` / `"Cancelled"`), and switches `PixelEyesWidget` to the existing `"done"`/`"idle"` state — **zero visual redesign needed**.
- **Guarded Actions stay intact:**
  - `run_command` and `write_file` remain `guarded=True` in their capability modules.
  - Typing into a password field can also be gated via a `Guarded Action` pause or fail-closed refusal in Background mode, matching Freefall's `secure_field` rule!
- **Per-mode capability flexibility:**
  - Exposing `mode` (`"auto"` | `"background"` | `"drive"`, defaulting to `"background"` for element actions and `"drive"` only when shortcuts/cursor actions are requested or explicitly enabled) lets users choose non-intrusive control vs. full driving while keeping all capability modules plug-and-play.

---

## 5. Sources Cited

### Freefall (`walidboulanouar/freefall`)
- `clients/windows/README.md` — architecture overview, Windows API mapping, Store/Terminal refusals, Drive vs. Background modes.
- `clients/windows/src/winlist.rs` — `owner()`, `ax_windows()`, `shared_windows()`, `password_manager_rects_for()`, `background_key_target()`, `ChildWindow`, `ES_PASSWORD`/`ES_READONLY`, `find_target_in()`.
- `clients/windows/src/win/probe.rs` — `start_time()` (`OpenProcess` + `WaitForSingleObject(0)` + `GetProcessTimes`), `raw_window()`, `owner_of()`.
- `clients/windows/src/uia.rs` — `property::CACHED`/`DIALOG`, `is_dialog()`, `reads_value()`, `read_subtree()`, `Budget`, `to_ax()`, `locate()`, `plan_act()`.
- `clients/windows/src/win/ax.rs` — `WinAx`, `ElementFromHandleBuildCache`, `IUIAutomation*Pattern` execution.
- `clients/windows/src/background.rs` — `messages()`, `readback_target()`, `is_click_batch()`, `verify_typed()`, `MAX_READBACK_CHARS`, `READBACK_WAIT_MS`, `SETTLE_TIMEOUT_MS`.
- `clients/windows/src/keys.rs` — `wheel_units()`, `MODIFIER_VKS`, `absolute()`, `TYPE_GAP_MS = 15`, `pace_typing()`, `TypingWatch`, `is_start_image()`, `modifier_guard()`, `drive()`, `HeldLayout`, `ups_for()`, `layout_vk()`.
- `clients/windows/src/win/input.rs` — `CUIAutomation8`/`IUIAutomation2` 2 s timeouts, `uia_holds_password()`, `child_windows()`, `key_target()`, `Readback`, `WinInput::background()`, `WinInput::drive()`, `screen_and_layout()`.
- `clients/windows/src/hooks.rs` — `pumped()`, `loop_lost()`, `shutdown_monitor()`, `hooks_lost()`, `counts_as_user_input()`, `keyboard()`, `mouse()`.
- `clients/windows/src/frame.rs` — `MAX_EDGE`, `fit()`, `cut_off()`, `read_windows()`, `composite_windows()`, `capture_unavailable()`.
- `clients/windows/src/win/capture.rs` — `Windows.Graphics.Capture`, D3D11 staging readback, `BUFFERS = 3`, resize restart, pre/post-grab vault blackout.
- `clients/core/src/privacy.rs` — `TargetBinding`, `PASSWORD_MANAGER_APPS`, `PASSWORD_MANAGER_TITLES`, `visible_parts()`, `visible_vaults_for()`, `black_out()`, `FrameGuard`, `dialog_text()`, `element_table()`, `gate_table()`, `types_into_secure()`.
- `clients/core/src/safety.rs` — `EVENT_TAG = 0x05C7_D1FE`, `KillSwitch`, `InputArbiter`, `check_mode()`.
- `src/freefall/_win32.py` — `OUR_TAG`, `ensure_dpi_aware()` (v2 + shcore v1 verification).
- `src/freefall/act/windows.py` — Python `WindowsBackend`, `TYPE_GAP_S = 0.015`, `normalize_absolute()`, `EXTENDED_VKS`, `max_type_chars = 1_000`.
- `src/freefall/act/interrupt_win.py` — Python `WH_KEYBOARD_LL` + `WH_MOUSE_LL` listen-only hook thread.
- `src/freefall/safety/killswitch.py` — `KillSwitch`.
- `src/freefall/safety/acting.py` — `acting.lock` (`msvcrt.locking` on Windows).
- `src/freefall/capture/displays_win.py` — `list_displays()`, `cursor_position()`.
- `src/freefall/capture/gate.py` — `ChangeGate` (byte diff, thumbnail, 4×4 cell, caret blink ignore).
- `src/freefall/elements.py` — `parse_table()`, `ElementTable.lines()`, `Cf` format-char stripping.
- `src/freefall/brain/prompt.py` — Windows shortcut & command line prompt conventions.

### Notch (Current Workspace)
- `src/automation/desktop.py`, `src/automation/perception.py`, `src/automation/app_locator.py`, `src/automation/system_tools.py`
- `src/capabilities/base.py`, `src/capabilities/registry.py`, `src/capabilities/*.py`
- `src/agent/agent.py`, `src/agent/prompts.py`, `src/agent/tools.py`
- `src/ui/tokens.py`, `src/ui/ui.py`
- `docs/adr/0001-open-react-jarvis-over-gated-planner.md`, `docs/adr/0002-pure-python-desktop-and-real-browser-automation.md`
