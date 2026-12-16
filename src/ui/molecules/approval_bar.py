"""Molecule: Inline Guarded Action approval bar."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ui.atoms import ActionButton
from ui.tokens import BORDER, FONT, TEXT


class ApprovalBar(QFrame):
    """Inline confirmation strip shown above chat input during a Guarded Action pause."""

    decision_submitted = pyqtSignal(bool)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet(
            f"QFrame {{ background-color: #1D1D20; border: 1px solid {BORDER}; border-radius: 12px; }}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)

        self.approval_label = QLabel("")
        self.approval_label.setWordWrap(True)
        self.approval_label.setStyleSheet(
            f"color: {TEXT}; font: 12px {FONT}; border: none; background: transparent;"
        )
        layout.addWidget(self.approval_label, 1)

        self.approve_btn = ActionButton("Approve", variant="approve")
        self.approve_btn.clicked.connect(lambda: self.decision_submitted.emit(True))
        layout.addWidget(self.approve_btn)

        self.cancel_approval_btn = ActionButton("Cancel", variant="danger_hover")
        self.cancel_approval_btn.clicked.connect(lambda: self.decision_submitted.emit(False))
        layout.addWidget(self.cancel_approval_btn)

        self.hide()

    def show_request(self, summary: str) -> None:
        clean = (summary or "Confirm this action").strip()
        self.approval_label.setText(f"Confirm: {clean}")
        self.show()

    def clear_request(self) -> None:
        self.hide()
