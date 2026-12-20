"""Design tokens, layout dimensions, motion helpers, and QSS builders."""

from __future__ import annotations

import sys

# ---------------------------------------------------------------------------
# Color Palette (Matte Obsidian + OLED Cyan — DESIGN.md §2; no legacy mint)
# ---------------------------------------------------------------------------
BG = "#151517"
SURFACE_WELL = "#1D1D21"
SURFACE_HOVER = "#25262B"
BORDER = "#2E3036"
BORDER_FOCUS = "#36E4FF"

TEXT = "#F2F5F7"
TEXT_MUTED = "#A4ACB5"
MUTED = TEXT_MUTED

EYES_COLOR = "#36E4FF"
ACCENT = "#36E4FF"
ACCENT_HOVER = "#63ECFF"
ON_ACCENT = "#0A0E12"
ICE = "#D9F8FF"

OK = "#4ADE80"
WARN = "#FBBF24"
STOP = "#FF5C57"
STOP_HOVER = "#FF7873"
ERROR_COLOR = STOP

PANEL_ALPHA_BG = "rgba(21, 21, 23, 240)"
OVERLAY_SCRIM_BG = "rgba(21, 21, 23, 224)"
SHADOW_COLOR_RGBA = (0, 0, 0, 128)
SCROLLBAR_THUMB = "rgba(242, 245, 247, 44)"
SCROLLBAR_THUMB_HOVER = "rgba(242, 245, 247, 88)"

# ---------------------------------------------------------------------------
# Typography (DESIGN.md §3 — 13 px minimum enforced across all UI text)
# ---------------------------------------------------------------------------
FONT = "'Segoe UI', Inter, system-ui, sans-serif"
MONO_FONT = "'Cascadia Mono', 'Consolas', monospace"

TITLE_PX = 22
HEADING_PX = 16
BODY_PX = 14
LABEL_PX = 13
CAPTION_PX = 13

# ---------------------------------------------------------------------------
# Spacing & Corner Radii (4 px grid, Windows 11 crisp geometry)
# ---------------------------------------------------------------------------
SPACE_1 = 4
SPACE_2 = 8
SPACE_3 = 12
SPACE_4 = 16
SPACE_5 = 20
SPACE_6 = 24

RADIUS_SHELL = 16
RADIUS_CARD = 12
RADIUS_CONTROL = 8
RADIUS_FULL = 999

# ---------------------------------------------------------------------------
# Surface Dimensions & Motion
# ---------------------------------------------------------------------------
COLLAPSED_WIDTH = 170
COLLAPSED_HEIGHT = 64
COLLAPSED_SHADOW_LEFT = 16
COLLAPSED_SHADOW_TOP = 8
COLLAPSED_SHADOW_BOTTOM = 16
COLLAPSED_SHADOW_RIGHT = 16
COLLAPSED_PANEL_PAD_X = 16
COLLAPSED_PANEL_PAD_Y = 3

EYES_SIZE = (88, 26)
STOP_CIRCLE_SIZE = 32
STOP_CIRCLE_GAP = 8
STOP_CIRCLE_ZONE = STOP_CIRCLE_GAP + STOP_CIRCLE_SIZE

EXPANDED_SIZE = (460, 520)
EXPANDED_SHADOW_MARGIN = 16
EXPANDED_PANEL_PAD = (16, 12, 16, 16)
NOTCH_TOP_MARGIN = 4

MIN_HIT_TARGET = 32
PRIMARY_BUTTON_HEIGHT = 38
INPUT_HEIGHT = 40
ICON_BUTTON_SIZE = (32, 32)
MIC_BUTTON_SIZE = (40, 40)

REPLY_BOX_MAX_WIDTH = 300
REPLY_BOX_PADDING = 12
REPLY_BOX_OFFSET = (18, 12)
REPLY_BOX_MAX_LINES = 3
REPLY_BOX_DISMISS_MS = 4000
REPLY_BOX_FADE_MS = 300

APPROVAL_WIDTH = 380
APPROVAL_SETTLE_MS = 400
APPROVAL_TIMEOUT_MS = 24_000
APPROVAL_MAX_PREVIEW_HEIGHT = 240

ANIM_HOVER_MS = 180
ANIM_MORPH_MS = 300
EYES_DONE_REVERT_MS = 1200
EYES_ERROR_REVERT_MS = 2000

INPUT_PLACEHOLDER = "Ask Notch anything..."
BRAND_NAME = "Notch"
SPEAKER_USER = "YOU"
SPEAKER_ASSISTANT = "NOTCH"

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


def collapsed_radius() -> int:
    """Pill corner radius for the collapsed Dynamic Island panel."""
    return max(2, (COLLAPSED_HEIGHT - COLLAPSED_SHADOW_TOP - COLLAPSED_SHADOW_BOTTOM) // 2)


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


def build_focus_ring_qss() -> str:
    return f"outline: 2px solid {BORDER_FOCUS}; outline-offset: 2px;"


def build_panel_style(radius: int) -> str:
    return (
        f"QFrame#MainPanel {{"
        f"  background-color: {BG};"
        f"  border: 1px solid {BORDER};"
        f"  border-radius: {radius}px;"
        f"}}"
    )


def build_card_style() -> str:
    return (
        f"QFrame#Card {{"
        f"  background-color: {SURFACE_WELL};"
        f"  border: 1px solid {BORDER};"
        f"  border-radius: {RADIUS_CARD}px;"
        f"}}"
    )


def build_brand_label_style() -> str:
    return (
        f"QLabel {{"
        f"  color: {TEXT};"
        f"  font: 650 {LABEL_PX}px {FONT};"
        f"  letter-spacing: 0.4px;"
        f"  background: transparent;"
        f"  border: none;"
        f"}}"
    )


def build_heading_label_style() -> str:
    return (
        f"QLabel {{"
        f"  color: {TEXT};"
        f"  font: 620 {HEADING_PX}px {FONT};"
        f"  background: transparent;"
        f"  border: none;"
        f"}}"
    )


def build_title_label_style() -> str:
    return (
        f"QLabel {{"
        f"  color: {TEXT};"
        f"  font: 650 {TITLE_PX}px {FONT};"
        f"  background: transparent;"
        f"  border: none;"
        f"}}"
    )


def build_body_label_style(muted: bool = False) -> str:
    color = TEXT_MUTED if muted else TEXT
    return (
        f"QLabel {{"
        f"  color: {color};"
        f"  font: 400 {BODY_PX}px {FONT};"
        f"  background: transparent;"
        f"  border: none;"
        f"}}"
    )


def build_caption_label_style(color: str | None = None) -> str:
    fg = color or TEXT_MUTED
    return (
        f"QLabel {{"
        f"  color: {fg};"
        f"  font: 400 {CAPTION_PX}px {FONT};"
        f"  background: transparent;"
        f"  border: none;"
        f"}}"
    )


def build_icon_button_style(size_px: int = LABEL_PX + 3) -> str:
    return (
        f"QPushButton {{"
        f"  background: transparent;"
        f"  color: {TEXT_MUTED};"
        f"  border: 1px solid transparent;"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  font: 600 {max(CAPTION_PX, size_px)}px {FONT};"
        f"}}"
        f"QPushButton:hover {{ color: {TEXT}; background-color: {SURFACE_WELL}; }}"
        f"QPushButton:focus {{ border: 2px solid {BORDER_FOCUS}; color: {TEXT}; }}"
    )


def build_ptt_button_style(active: bool = False) -> str:
    background = STOP if active else SURFACE_WELL
    foreground = ON_ACCENT if active else TEXT
    hover = STOP_HOVER if active else SURFACE_HOVER
    border = STOP if active else BORDER
    return (
        f"QPushButton {{"
        f"  background-color: {background};"
        f"  color: {foreground};"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  border: 1px solid {border};"
        f"  font: 600 {HEADING_PX}px {FONT};"
        f"}}"
        f"QPushButton:hover {{ background-color: {hover}; }}"
        f"QPushButton:pressed {{ background-color: {ACCENT}; color: {ON_ACCENT}; border-color: {ACCENT}; }}"
        f"QPushButton:focus {{ border: 2px solid {BORDER_FOCUS}; }}"
    )


def build_stop_circle_style() -> str:
    radius = STOP_CIRCLE_SIZE // 2
    return (
        f"QPushButton {{"
        f"  background-color: {BG};"
        f"  color: {STOP};"
        f"  border: 1px solid {STOP};"
        f"  border-radius: {radius}px;"
        f"  font: 700 {LABEL_PX}px {FONT};"
        f"}}"
        f"QPushButton:hover {{ background-color: {STOP}; color: {ON_ACCENT}; }}"
        f"QPushButton:pressed {{ background-color: {STOP_HOVER}; color: {ON_ACCENT}; }}"
        f"QPushButton:focus {{ border: 2px solid {BORDER_FOCUS}; }}"
    )


def build_scroll_area_style() -> str:
    return (
        f"QScrollArea {{ background: {BG}; border: none; }}"
        f"QScrollArea > QWidget > QWidget {{ background: {BG}; }}"
        f"QScrollBar:vertical {{ background: {BG}; width: {SPACE_2}px; margin: 0; }}"
        f"QScrollBar::handle:vertical {{ background: {TEXT_MUTED}; min-height: {SPACE_4}px; border-radius: {SPACE_1}px; }}"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
    )


_INTERFACE_LANGUAGE = "en"


def set_interface_language(language):
    global _INTERFACE_LANGUAGE
    _INTERFACE_LANGUAGE = language


def translate_interface(text):
    from ui.locale_data import TRANSLATIONS
    return TRANSLATIONS.get(_INTERFACE_LANGUAGE, {}).get(text, text)


def build_input_style() -> str:
    return (
        f"QLineEdit {{"
        f"  background-color: {SURFACE_WELL};"
        f"  color: {TEXT};"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  padding: 0 {SPACE_3}px;"
        f"  border: 1px solid {BORDER};"
        f"  font: 400 {BODY_PX}px {FONT};"
        f"}}"
        f"QLineEdit:focus {{"
        f"  border: 2px solid {BORDER_FOCUS};"
        f"  background-color: {SURFACE_HOVER};"
        f"}}"
    )


def build_primary_button_style() -> str:
    return (
        f"QPushButton {{"
        f"  background-color: {ACCENT};"
        f"  color: {ON_ACCENT};"
        f"  border: none;"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  padding: 0 {SPACE_4}px;"
        f"  min-height: {PRIMARY_BUTTON_HEIGHT}px;"
        f"  font: 600 {LABEL_PX}px {FONT};"
        f"}}"
        f"QPushButton:hover {{ background-color: {ACCENT_HOVER}; }}"
        f"QPushButton:disabled {{ background-color: {BORDER}; color: {TEXT_MUTED}; }}"
        f"QPushButton:focus {{ border: 2px solid {TEXT}; }}"
    )


def build_secondary_button_style() -> str:
    return (
        f"QPushButton {{"
        f"  background-color: {SURFACE_WELL};"
        f"  color: {TEXT};"
        f"  border: 1px solid {BORDER};"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  padding: 0 {SPACE_4}px;"
        f"  min-height: {MIN_HIT_TARGET}px;"
        f"  font: 600 {LABEL_PX}px {FONT};"
        f"}}"
        f"QPushButton:hover {{ background-color: {SURFACE_HOVER}; }}"
        f"QPushButton:disabled {{ color: {TEXT_MUTED}; }}"
        f"QPushButton:focus {{ border: 2px solid {BORDER_FOCUS}; }}"
    )


def build_danger_button_style() -> str:
    return (
        f"QPushButton {{"
        f"  background-color: {SURFACE_WELL};"
        f"  color: {STOP};"
        f"  border: 1px solid {STOP};"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  padding: 0 {SPACE_3}px;"
        f"  min-height: {MIN_HIT_TARGET}px;"
        f"  font: 600 {LABEL_PX}px {FONT};"
        f"}}"
        f"QPushButton:hover {{ background-color: {STOP}; color: {ON_ACCENT}; }}"
        f"QPushButton:focus {{ border: 2px solid {BORDER_FOCUS}; }}"
    )


def build_transcript_style() -> str:
    return (
        f"QTextBrowser {{"
        f"  background: transparent;"
        f"  border: none;"
        f"  font: 400 {BODY_PX}px {FONT};"
        f"  color: {TEXT};"
        f"}}"
        f"QScrollBar:vertical {{ width: {SPACE_1}px; background: transparent; border: none; }}"
        f"QScrollBar::handle:vertical {{ background: {SCROLLBAR_THUMB}; border-radius: 2px; min-height: {SPACE_5}px; }}"
        f"QScrollBar::handle:vertical:hover {{ background: {SCROLLBAR_THUMB_HOVER}; }}"
        f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ border: none; background: none; height: 0; }}"
        f"QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}"
    )


def build_tab_button_style(active: bool = False) -> str:
    fg = ON_ACCENT if active else TEXT_MUTED
    bg = ACCENT if active else "transparent"
    hover_bg = ACCENT_HOVER if active else SURFACE_WELL
    hover_fg = ON_ACCENT if active else TEXT
    return (
        f"QPushButton {{"
        f"  background-color: {bg};"
        f"  color: {fg};"
        f"  border: 1px solid transparent;"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  padding: 0 {SPACE_3}px;"
        f"  min-height: {MIN_HIT_TARGET}px;"
        f"  font: 600 {LABEL_PX}px {FONT};"
        f"}}"
        f"QPushButton:hover {{ background-color: {hover_bg}; color: {hover_fg}; }}"
        f"QPushButton:focus {{ border: 2px solid {BORDER_FOCUS}; }}"
    )


def build_badge_style(tone: str = "neutral") -> str:
    if tone == "ok":
        fg, border = OK, OK
    elif tone == "warn":
        fg, border = WARN, WARN
    elif tone == "stop":
        fg, border = STOP, STOP
    elif tone == "accent":
        fg, border = ACCENT, ACCENT
    else:
        fg, border = TEXT_MUTED, BORDER
    return (
        f"QLabel {{"
        f"  color: {fg};"
        f"  background-color: {SURFACE_WELL};"
        f"  border: 1px solid {border};"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  padding: 2px {SPACE_2}px;"
        f"  font: 600 {CAPTION_PX}px {FONT};"
        f"}}"
    )


def build_choice_card_style(selected: bool = False) -> str:
    border = ACCENT if selected else BORDER
    bg = SURFACE_HOVER if selected else SURFACE_WELL
    return (
        f"QFrame#ChoiceCard {{"
        f"  background-color: {bg};"
        f"  border: 1px solid {border};"
        f"  border-radius: {RADIUS_CARD}px;"
        f"}}"
        f"QFrame#ChoiceCard:hover {{"
        f"  background-color: {SURFACE_HOVER};"
        f"  border: 1px solid {ACCENT if selected else TEXT_MUTED};"
        f"}}"
    )
