"""Windows windowing isolation helpers (capture exclusion, click-through, no-activate)."""

from __future__ import annotations

import sys

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000


def _is_real_windows_hwnd(hwnd: int) -> bool:
    return sys.platform == "win32" and isinstance(hwnd, int) and hwnd > 0


def apply_window_exclusion(hwnd: int, *, exclude: bool = True) -> bool:
    """Apply WDA_EXCLUDEFROMCAPTURE so screenshots exclude Notch overlays/sheets."""
    if not _is_real_windows_hwnd(hwnd):
        return False
    try:
        import ctypes

        affinity = WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, affinity))
    except Exception:
        return False


def apply_click_through(hwnd: int) -> bool:
    """Make a layered window click-through and non-activating on Windows."""
    if not _is_real_windows_hwnd(hwnd):
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        get_long = user32.GetWindowLongPtrW if hasattr(user32, "GetWindowLongPtrW") else user32.GetWindowLongW
        set_long = user32.SetWindowLongPtrW if hasattr(user32, "SetWindowLongPtrW") else user32.SetWindowLongW
        style = get_long(hwnd, GWL_EXSTYLE)
        new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        set_long(hwnd, GWL_EXSTYLE, new_style)
        return True
    except Exception:
        return False


def apply_no_activate(hwnd: int) -> bool:
    """Prevent a window from accepting activation/focus on Windows."""
    if not _is_real_windows_hwnd(hwnd):
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        get_long = user32.GetWindowLongPtrW if hasattr(user32, "GetWindowLongPtrW") else user32.GetWindowLongW
        set_long = user32.SetWindowLongPtrW if hasattr(user32, "SetWindowLongPtrW") else user32.SetWindowLongW
        style = get_long(hwnd, GWL_EXSTYLE)
        new_style = style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        set_long(hwnd, GWL_EXSTYLE, new_style)
        return True
    except Exception:
        return False
