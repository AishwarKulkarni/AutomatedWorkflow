"""Atoms: Text input controls for Notch."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLineEdit, QWidget

from ui.tokens import INPUT_HEIGHT, INPUT_PLACEHOLDER, build_input_style


class ChatLineEdit(QLineEdit):
    """Primary chat input field styled strictly from design tokens."""

    submit_released = pyqtSignal()

    def __init__(self, placeholder: str = INPUT_PLACEHOLDER, parent: QWidget | None = None):
        super().__init__(parent)
        self._submit_pending = False
        self.setPlaceholderText(placeholder)
        self.setFixedHeight(INPUT_HEIGHT)
        self.setStyleSheet(build_input_style())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.isAutoRepeat():
                event.accept()
                return
            self._submit_pending = True
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        super().keyReleaseEvent(event)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.isAutoRepeat():
            pending, self._submit_pending = self._submit_pending, False
            if pending and self.hasAcceptableInput():
                self.submit_released.emit()

    def focusOutEvent(self, event):
        self._submit_pending = False
        super().focusOutEvent(event)
