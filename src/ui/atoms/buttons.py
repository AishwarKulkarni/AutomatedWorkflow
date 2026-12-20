"""Atoms: Reusable button components for Notch."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QPushButton, QWidget

from ui.tokens import (
    ICON_BUTTON_SIZE,
    MIC_BUTTON_SIZE,
    MIN_HIT_TARGET,
    PRIMARY_BUTTON_HEIGHT,
    build_danger_button_style,
    build_icon_button_style,
    build_primary_button_style,
    build_ptt_button_style,
    build_secondary_button_style,
)


from ui.tokens import translate_interface

class TranslatedButton(QPushButton):
    def __init__(self, text="", parent=None):
        super().__init__(translate_interface(text), parent)

    def setText(self, text):
        super().setText(translate_interface(text))


class IconButton(TranslatedButton):
    """Minimal transparent icon button used in the Notch header."""

    def __init__(
        self,
        text: str,
        *,
        size: tuple[int, int] = ICON_BUTTON_SIZE,
        stylesheet: str | None = None,
        tooltip: str | None = None,
        accessible_name: str | None = None,
        focusable: bool = True,
        parent: QWidget | None = None,
    ):
        super().__init__(text, parent)
        self.setFixedSize(max(MIN_HIT_TARGET, size[0]), max(MIN_HIT_TARGET, size[1]))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if not focusable:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if tooltip:
            self.setToolTip(tooltip)
        if accessible_name:
            self.setAccessibleName(accessible_name)
        self.setStyleSheet(stylesheet if stylesheet is not None else build_icon_button_style())


class MicButton(TranslatedButton):
    """Microphone toggle button visual atom."""

    left_pressed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Mic", parent)
        self.setFixedSize(max(MIN_HIT_TARGET, MIC_BUTTON_SIZE[0] + 12), MIC_BUTTON_SIZE[1])
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Toggle microphone")
        self.setToolTip("Toggle microphone")
        self.set_active(False)

    def set_active(self, active: bool) -> None:
        self.setText("Stop" if active else "Mic")
        self.setAccessibleName("Stop listening" if active else "Toggle microphone")
        self.setStyleSheet(build_ptt_button_style(active=active))

    def mousePressEvent(self, e: QMouseEvent | None) -> None:
        if e is not None and e.button() == Qt.MouseButton.LeftButton:
            self.left_pressed.emit()
            return
        super().mousePressEvent(e)


class PrimaryButton(TranslatedButton):
    """Main cyan call-to-action button (one per screen per DESIGN.md)."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setMinimumHeight(PRIMARY_BUTTON_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(build_primary_button_style())


class SecondaryButton(TranslatedButton):
    """Secondary neutral button."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setMinimumHeight(MIN_HIT_TARGET)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(build_secondary_button_style())


class DangerButton(TranslatedButton):
    """Destructive or stop action button."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setMinimumHeight(MIN_HIT_TARGET)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(build_danger_button_style())

