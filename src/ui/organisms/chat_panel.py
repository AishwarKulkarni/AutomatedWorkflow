"""Organism: Chat conversation panel combining transcript and input bar."""

from __future__ import annotations

from PyQt6.QtWidgets import QVBoxLayout, QWidget

from ui.molecules import ChatInputBar, ChatTranscript


class ChatPanel(QWidget):
    """Main chat interaction organism."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.transcript = ChatTranscript()
        layout.addWidget(self.transcript, 1)

        self.input_bar = ChatInputBar()
        layout.addWidget(self.input_bar)
