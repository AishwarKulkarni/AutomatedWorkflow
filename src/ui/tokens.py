"""Design tokens, layout dimensions, QSS builders, and UI text utilities."""

from __future__ import annotations

import re
import unicodedata

BG = "#151517"
BORDER = "#2A2A2D"
TEXT = "#E0E0E0"
MUTED = "#7A7A7D"
ACCENT = "#00FF7F"
ERROR_COLOR = "#FF453A"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, sans-serif"

COLLAPSED_IDLE_WIDTH = 170
COLLAPSED_ACTIVE_WIDTH = 180
COLLAPSED_HEIGHT = 60
EXPANDED_SIZE = (460, 520)
NOTCH_TOP_MARGIN = 4
INPUT_PLACEHOLDER = "Ask me anything..."

STOP_PHRASES = frozenset({
    "stop", "cancel", "never mind", "nevermind", "shut up",
    "be quiet", "quiet", "stop talking", "abort", "halt",
    "notch stop", "stop notch",
})


def collapsed_radius() -> int:
    return max(2, (COLLAPSED_HEIGHT - 28) // 2)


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
