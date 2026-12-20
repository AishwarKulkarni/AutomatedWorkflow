"""Window shell templates."""

from ui.templates.approval_overlay import ApprovalOverlay
from ui.templates.notch_shell import NotchShell
from ui.templates.screen_overlay import NumberBadge, OverlayMark, ScreenOverlay, compute_reply_box_rect, wrap_reply_lines
from ui.templates.tray import NotchTray, build_tray_icon

__all__ = [
    "ApprovalOverlay",
    "NotchShell",
    "NotchTray",
    "NumberBadge",
    "OverlayMark",
    "ScreenOverlay",
    "build_tray_icon",
    "compute_reply_box_rect",
    "wrap_reply_lines",
]
