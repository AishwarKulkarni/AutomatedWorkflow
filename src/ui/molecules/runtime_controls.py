"""Molecule exposing runtime installation and cancellation intents."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from ui.atoms import CaptionLabel, SecondaryButton
from ui.tokens import SPACE_2


class RuntimeControls(QWidget):
    install_requested = pyqtSignal(str)
    cancel_requested = pyqtSignal()
    mic_test_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_2)
        self.buttons = []
        for name, label in (("whisper", "Download voice control"), ("codex", "Download ChatGPT connector")):
            button = SecondaryButton(label)
            button.clicked.connect(lambda _, kind=name: self.install_requested.emit(kind))
            layout.addWidget(button)
            self.buttons.append(button)
        self.mic_button = SecondaryButton("Test microphone")
        self.mic_button.clicked.connect(self.mic_test_requested.emit)
        layout.addWidget(self.mic_button)
        self.cancel_button = SecondaryButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel_requested.emit)
        self.cancel_button.setEnabled(False)
        layout.addWidget(self.cancel_button)
        self.status = CaptionLabel("")
        layout.addWidget(self.status)

    def set_status(self, text, busy):
        self.status.setText(text)
        self.cancel_button.setEnabled(busy)
        for button in self.buttons + [self.mic_button]:
            button.setEnabled(not busy)
