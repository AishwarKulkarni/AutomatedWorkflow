"""Molecule: Chat text input field + toggle mic button."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from ui.atoms import ChatLineEdit, MicButton
from ui.tokens import INPUT_PLACEHOLDER, SPACE_2


class ChatInputBar(QWidget):
    """Combines the ChatLineEdit and MicButton into a unified input row."""

    submitted = pyqtSignal()
    mic_pressed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_2)

        self.input = ChatLineEdit(INPUT_PLACEHOLDER)
        self.input.submit_released.connect(self.submitted.emit)

        self.ptt_btn = MicButton()
        self.ptt_btn.left_pressed.connect(self.mic_pressed.emit)

        layout.addWidget(self.input)
        layout.addWidget(self.ptt_btn)
