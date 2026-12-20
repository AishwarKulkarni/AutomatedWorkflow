"""Atoms: Toggle switch and semantic status badge."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent, QPaintEvent, QPainter
from PyQt6.QtWidgets import QLabel, QWidget

from ui.tokens import (
    ACCENT,
    BORDER,
    BORDER_FOCUS,
    MIN_HIT_TARGET,
    ON_ACCENT,
    SURFACE_WELL,
    TEXT,
    build_badge_style,
)


class ToggleSwitch(QWidget):
    """Accessible pill toggle switch drawn strictly with design tokens."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = False, *, accessible_name: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._checked = bool(checked)
        self.setFixedSize(44, max(24, MIN_HIT_TARGET - 8))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if accessible_name:
            self.setAccessibleName(accessible_name)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool, *, emit: bool = False) -> None:
        new_val = bool(checked)
        if new_val == self._checked:
            return
        self._checked = new_val
        self.update()
        if emit:
            self.toggled.emit(self._checked)

    def mousePressEvent(self, a0: QMouseEvent | None) -> None:
        if a0 is not None and a0.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked, emit=True)
            a0.accept()
            return
        super().mousePressEvent(a0)

    def keyPressEvent(self, a0: QKeyEvent | None) -> None:
        if a0 is not None and a0.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.setChecked(not self._checked, emit=True)
            a0.accept()
            return
        super().keyPressEvent(a0)

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track_rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = track_rect.height() / 2.0

        track_color = QColor(ACCENT if self._checked else SURFACE_WELL)
        border_color = QColor(BORDER_FOCUS if self.hasFocus() else (ACCENT if self._checked else BORDER))
        p.setBrush(track_color)
        p.setPen(border_color)
        p.drawRoundedRect(track_rect, radius, radius)

        knob_d = track_rect.height() - 6.0
        knob_x = (track_rect.right() - knob_d - 3.0) if self._checked else (track_rect.left() + 3.0)
        knob_rect = QRectF(knob_x, track_rect.top() + 3.0, knob_d, knob_d)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ON_ACCENT if self._checked else TEXT))
        p.drawEllipse(knob_rect)
        p.end()


class Badge(QLabel):
    """Compact semantic label paired with text (never color alone)."""

    def __init__(self, text: str, *, tone: str = "neutral", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        self.setStyleSheet(build_badge_style(tone))
