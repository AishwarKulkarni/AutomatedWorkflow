"""Atoms: Reusable button components for Notch."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QPushButton, QWidget

from ui.tokens import ACCENT, ERROR_COLOR, FONT, MUTED, TEXT, build_ptt_button_style


class IconButton(QPushButton):
    """Minimal transparent icon button used in the Notch header."""

    def __init__(
        self,
        text: str,
        *,
        size: tuple[int, int] = (24, 24),
        stylesheet: str | None = None,
        tooltip: str | None = None,
        accessible_name: str | None = None,
        focusable: bool = True,
        parent: QWidget | None = None,
    ):
        super().__init__(text, parent)
        self.setFixedSize(*size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if not focusable:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if tooltip:
            self.setToolTip(tooltip)
        if accessible_name:
            self.setAccessibleName(accessible_name)
        if stylesheet:
            self.setStyleSheet(stylesheet)
        else:
            self.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {MUTED}; border: none; font: 17px 'Segoe UI Symbol'; }} "
                f"QPushButton:hover, QPushButton:focus {{ color: {TEXT}; }}"
            )


class ActionButton(QPushButton):
    """Compact pill action button (approve, cancel, settings actions)."""

    def __init__(self, text: str, *, variant: str = "secondary", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if variant == "approve":
            self.setStyleSheet(
                f"QPushButton {{ background-color: {ACCENT}; color: #000000; border: none; border-radius: 8px; padding: 5px 12px; font: 600 12px {FONT}; }}"
                "QPushButton:hover { background-color: #33FF99; }"
            )
        elif variant == "danger_hover":
            self.setStyleSheet(
                f"QPushButton {{ background-color: #2A2A2D; color: {TEXT}; border: none; border-radius: 8px; padding: 5px 12px; font: 600 12px {FONT}; }}"
                f"QPushButton:hover {{ background-color: {ERROR_COLOR}; color: #FFFFFF; }}"
            )


class MicButton(QPushButton):
    """Push-to-toggle microphone button with active/idle visual state."""

    left_pressed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("🎙", parent)
        self.setFixedSize(44, 44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_active(False)

    def set_active(self, active: bool) -> None:
        self.setStyleSheet(build_ptt_button_style(active=active))

    def mousePressEvent(self, e: QMouseEvent | None) -> None:
        if e is not None and e.button() == Qt.MouseButton.LeftButton:
            self.left_pressed.emit()
            return
        super().mousePressEvent(e)
