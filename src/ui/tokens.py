"""Design tokens, layout dimensions, QSS builders, and UI text utilities."""

from __future__ import annotations

import re
import sys
import unicodedata

BG = "#151517"
BORDER = "#2A2A2D"
TEXT = "#E0E0E0"
MUTED = "#7A7A7D"
ACCENT = "#00FF7F"
ERROR_COLOR = "#FF453A"
EYES_COLOR = "#36E4FF"
ICE = "#D9F8FF"
OK = "#4ADE80"
WARN = "#FBBF24"
STOP = "#FF5C57"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, sans-serif"

COLLAPSED_IDLE_WIDTH = 170
COLLAPSED_ACTIVE_WIDTH = 180
COLLAPSED_HEIGHT = 60
EYES_SIZE = (88, 26)
EYES_DONE_REVERT_MS = 1200
EYES_ERROR_REVERT_MS = 2000
EXPANDED_SIZE = (460, 520)
NOTCH_TOP_MARGIN = 4
INPUT_PLACEHOLDER = "Ask me anything..."

AGENT_EYE_COLOR_MAP: dict[str, str] = {
    "idle": EYES_COLOR,
    "sleep": EYES_COLOR,
    "listen": ICE,
    "think": EYES_COLOR,
    "scan": EYES_COLOR,
    "approval": WARN,
    "done": OK,
    "error": STOP,
}

STOP_PHRASES = frozenset({
    "stop", "cancel", "never mind", "nevermind", "shut up",
    "be quiet", "quiet", "stop talking", "abort", "halt",
    "notch stop", "stop notch",
})


def collapsed_radius() -> int:
    return max(2, (COLLAPSED_HEIGHT - 28) // 2)


def reduced_motion_enabled() -> bool:
    """Check Windows 'Show animations' preference; defaults to False off-Windows."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        spi_get_client_area_animation = 0x1042
        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            spi_get_client_area_animation, 0, ctypes.byref(enabled), 0
        )
        if ok:
            return not bool(enabled.value)
    except Exception:
        return False
    return False


def build_ptt_button_style(active: bool = False) -> str:
    background = ERROR_COLOR if active else "#1A1A1C"
    foreground = "#FFFFFF" if active else TEXT
    hover = "#FF5A50" if active else "#252528"
    pressed = "#E63E34" if active else ACCENT
    pressed_foreground = "#FFFFFF" if active else "#000000"
    return f"""
        QPushButton {{
            background-color: {background};
            color: {foreground};
            border-radius: 22px;
            border: 1px solid {BORDER};
            font-size: 18px;
        }}
        QPushButton:hover {{ background-color: {hover}; }}
        QPushButton:pressed {{ background-color: {pressed}; color: {pressed_foreground}; }}
    """


def build_panel_style(radius: int) -> str:
    return f"""
        QFrame#MainPanel {{
            background-color: {BG};
            border: 1px solid {BORDER};
            border-radius: {radius}px;
        }}
    """


def strip_emojis(text: str) -> str:
    """Remove emojis and pictographs so UI status text stays clean."""
    cleaned = []
    for ch in text:
        cat = unicodedata.category(ch)
        cp = ord(ch)
        if cat in ("So", "Sk") or cp > 0xFFFF or (0x2600 <= cp <= 0x27BF) or cp in (0x200D, 0xFE0E, 0xFE0F):
            continue
        cleaned.append(ch)
    return re.sub(r"\s+", " ", "".join(cleaned)).strip()


def is_stop_phrase(text: str) -> bool:
    """Return True if a spoken phrase is a local cancellation command."""
    normalized = re.sub(r"[^\w\s]", "", text.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized in STOP_PHRASES
