"""Atoms: Reusable text labels for Notch."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QWidget

from ui.tokens import ERROR_COLOR, FONT, MUTED, TEXT


class BrandLabel(QLabel):
    """NotchAI title label shown in expanded mode."""

    def __init__(self, text: str = "NotchAI", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setStyleSheet(
            f"QLabel {{ color: {TEXT}; font: 800 12px {FONT}; letter-spacing: 1px; background: transparent; border: none; }}"
        )


class StatusLabel(QLabel):
    """Single-word collapsed activity indicator label."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setStyleSheet(
            f"QLabel {{ color: {MUTED}; font: 800 12px {FONT}; letter-spacing: 1.5px; background: transparent; border: none; }}"
        )
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)


class ErrorLabel(QLabel):
    """Inline selectable error banner label."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("", parent)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setStyleSheet(f"color: {ERROR_COLOR}; font: 11px {FONT}; background: transparent;")


class SectionTitleLabel(QLabel):
    """Panel title label (e.g. Settings)."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setObjectName("SettingsTitle")


class HintLabel(QLabel):
    """Secondary muted instructional label."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setObjectName("SettingsHint")
        self.setWordWrap(True)
