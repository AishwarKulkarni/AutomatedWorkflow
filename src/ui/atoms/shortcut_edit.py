"""Atom for recording one keyboard shortcut while global interception is paused."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QKeySequenceEdit

from ui.tokens import INPUT_HEIGHT, build_input_style


class ShortcutEdit(QKeySequenceEdit):
    recording_changed = pyqtSignal(bool)
    shortcut_changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setMaximumSequenceLength(1)
        self.setFixedHeight(INPUT_HEIGHT)
        self.setStyleSheet(build_input_style())
        self.editingFinished.connect(self._finish)

    def _finish(self):
        value = self.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        if value:
            self.shortcut_changed.emit(value)

    def focusInEvent(self, event):
        self.recording_changed.emit(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.recording_changed.emit(False)

    def set_shortcut(self, value):
        self.setKeySequence(QKeySequence(value))
