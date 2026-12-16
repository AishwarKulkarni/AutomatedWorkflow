"""Molecule: Notch header bar (collapsed pill status/wave + expanded controls)."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from ui.atoms import BrandLabel, IconButton, StatusLabel, WaveWidget
from ui.tokens import MUTED, TEXT


class NotchHeader(QWidget):
    """Top bar adapting between collapsed Dynamic Island pill and expanded header."""

    new_chat_clicked = pyqtSignal()
    settings_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)

        self.notch_label = BrandLabel("NotchAI")
        self.notch_label.hide()
        layout.addWidget(self.notch_label)
        layout.addStretch()

        # Shown only in collapsed view as a single activity word (e.g. Thinking, Clicking).
        self.status_label = StatusLabel("")
        self.status_label.hide()
        layout.addWidget(self.status_label)

        self.wave_widget = WaveWidget()
        self.wave_widget.hide()
        layout.addWidget(self.wave_widget)
        layout.addStretch()

        self.new_chat_btn = IconButton(
            "+",
            size=(20, 20),
            focusable=False,
            stylesheet=(
                f"QPushButton {{ background: transparent; color: {MUTED}; border: none; font-size: 20px; margin-bottom: 2px; }} "
                f"QPushButton:hover {{ color: {TEXT}; }}"
            ),
        )
        self.new_chat_btn.clicked.connect(self.new_chat_clicked.emit)
        self.new_chat_btn.hide()
        layout.addWidget(self.new_chat_btn)

        self.settings_btn = IconButton(
            "⚙",
            size=(24, 24),
            tooltip="Settings",
            accessible_name="Settings",
        )
        self.settings_btn.clicked.connect(self.settings_clicked.emit)
        self.settings_btn.hide()
        layout.addWidget(self.settings_btn)

    def set_expanded(self, expanded: bool) -> None:
        if expanded:
            self.status_label.hide()
            self.wave_widget.stop()
            self.notch_label.show()
            self.new_chat_btn.show()
            self.settings_btn.show()
        else:
            self.notch_label.hide()
            self.new_chat_btn.hide()
            self.settings_btn.hide()
