"""Organism: Chat conversation panel combining transcript, errors, approval bar, and input."""

from __future__ import annotations

from PyQt6.QtWidgets import QVBoxLayout, QWidget

from ui.atoms import ErrorLabel
from ui.molecules import ApprovalBar, ChatInputBar, ChatTranscript


class ChatPanel(QWidget):
    """Main chat interaction organism."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.transcript = ChatTranscript()
        layout.addWidget(self.transcript, 1)

        self.error_label = ErrorLabel()
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.approval_bar = ApprovalBar()
        layout.addWidget(self.approval_bar)

        self.input_bar = ChatInputBar()
        layout.addWidget(self.input_bar)

    def show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    def clear_error(self) -> None:
        self.error_label.clear()
        self.error_label.hide()
