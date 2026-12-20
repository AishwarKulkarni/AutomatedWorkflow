"""Molecule for choosing and connecting an AI during first-run Setup."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QComboBox, QLineEdit, QVBoxLayout, QWidget

from ui.atoms import CaptionLabel, ChatLineEdit, SecondaryButton
from ui.tokens import SPACE_2, build_input_style


class ProviderSetup(QWidget):
    option_changed = pyqtSignal(str, object)
    key_submitted = pyqtSignal(str, str)
    sign_in_requested = pyqtSignal()
    test_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_2)
        self.provider = QComboBox()
        self.provider.setStyleSheet(build_input_style().replace("QLineEdit", "QComboBox"))
        for key, label in (("chatgpt", "ChatGPT Plan"), ("openai", "OpenAI API"), ("gemini", "Google Gemini"),
                           ("openrouter", "OpenRouter"), ("custom", "Custom Server")):
            self.provider.addItem(label, key)
        self.provider.currentIndexChanged.connect(self._changed)
        self.model = ChatLineEdit("Model ID (optional)")
        self.model.editingFinished.connect(lambda: self.option_changed.emit("model", self.model.text()))
        self.url = ChatLineEdit("Custom server URL")
        self.url.editingFinished.connect(lambda: self.option_changed.emit("custom_base_url", self.url.text()))
        self.key = ChatLineEdit("API key")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.save = SecondaryButton("Save key")
        self.save.clicked.connect(self._save)
        self.sign_in = SecondaryButton("Sign in with ChatGPT")
        self.sign_in.clicked.connect(self.sign_in_requested.emit)
        self.test = SecondaryButton("Test connection")
        self.test.clicked.connect(self.test_requested.emit)
        self.status = CaptionLabel("")
        for widget in (self.provider, self.model, self.url, self.key, self.save, self.sign_in, self.test, self.status):
            layout.addWidget(widget)

    def _save(self):
        value = self.key.text()
        self.key.clear()
        if value.strip():
            self.key_submitted.emit(self.provider.currentData(), value.strip())

    def _changed(self):
        self.model.clear()
        self.key.clear()
        self.option_changed.emit("provider", self.provider.currentData())
        self.option_changed.emit("model", "")
        self._visibility()

    def _visibility(self):
        pid = self.provider.currentData()
        self.url.setVisible(pid == "custom")
        self.sign_in.setVisible(pid == "chatgpt")
        self.test.setVisible(pid != "chatgpt")
        self.key.setVisible(pid != "chatgpt")
        self.save.setVisible(pid != "chatgpt")

    def load_preferences(self, preferences):
        self.provider.blockSignals(True)
        self.provider.setCurrentIndex(max(0, self.provider.findData(preferences.get("provider"))))
        self.provider.blockSignals(False)
        self.model.setText(str(preferences.get("model") or ""))
        self.url.setText(str(preferences.get("custom_base_url") or ""))
        self._visibility()
