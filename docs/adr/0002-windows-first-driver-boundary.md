---
status: accepted
---

# Windows 11-First with Platform Driver Boundary

Opensky maintains complex, platform-specific backends for macOS, Windows, and four Linux display stacks (X11, Hyprland, GNOME Wayland, niri/Sway). To ship dependable desktop control quickly without spreading effort thin across OSes we are not actively testing, we decided to target **Windows 11 first** while placing every OS-specific dependency behind `src/drivers/base.py`.

## Consequences
- Core orchestration, safety guards, workflows, and UI never import `ctypes`, WinRT, or Win32 APIs directly.
- Adding macOS or Linux later means implementing a new driver module under `src/drivers/` without re-architecting `src/core/` or `src/ui/`.
- v1 can take full advantage of Windows-native capabilities (DPAPI `keyring`, `WH_KEYBOARD_LL`, `WDA_EXCLUDEFROMCAPTURE`, `IUIAutomation`, WinRT OCR) without lowest-common-denominator compromises.
