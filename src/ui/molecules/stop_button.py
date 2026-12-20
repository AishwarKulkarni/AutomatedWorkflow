"""Molecule: External Stop Circle revealed on hover during active Tasks."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QPushButton, QWidget

from ui.tokens import STOP_CIRCLE_SIZE, build_stop_circle_style


class StopButton(QPushButton):
    """Compact circular stop control displayed beside the Collapsed View pill."""

    stop_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("×", parent)
        self.setFixedSize(STOP_CIRCLE_SIZE, STOP_CIRCLE_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Stop current task")
        self.setToolTip("Stop current task (Esc)")
        self.setStyleSheet(build_stop_circle_style())
        self.clicked.connect(self.stop_clicked.emit)
