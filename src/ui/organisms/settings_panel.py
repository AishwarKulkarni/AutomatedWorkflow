"""Organism: Provider & model configuration panel."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from agent.providers import PROVIDERS
from ui.atoms import EditableModelComboBox, HintLabel, SectionTitleLabel
from ui.tokens import ACCENT, BORDER, FONT, MUTED, TEXT


class SettingsPanel(QWidget):
    """Settings page organism for selecting LLM provider and model ID."""

    back_requested = pyqtSignal()
    settings_applied = pyqtSignal(str, str)

    def __init__(
        self,
        *,
        preferred_model_fn: Callable[[str], str] | None = None,
        is_busy_fn: Callable[[], bool] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._preferred_model_fn = preferred_model_fn or (lambda pid: PROVIDERS[pid].configured_model())
        self._is_busy_fn = is_busy_fn or (lambda: False)

        self.setStyleSheet(f"""
            QLabel {{ color: {TEXT}; font: 13px {FONT}; }}
            QLabel#SettingsTitle {{ font: 600 21px {FONT}; }}
            QLabel#SettingsHint {{ color: #A0A0A4; }}
            QComboBox, QPushButton {{
                background-color: #1A1A1C;
                color: {TEXT};
                border: 1px solid {BORDER};
                border-radius: 12px;
                padding: 0 12px;
                min-height: 38px;
                font: 14px {FONT};
            }}
            QComboBox:hover, QComboBox:focus, QPushButton:hover, QPushButton:focus {{ border-color: #45454A; }}
            QComboBox::drop-down {{ border: none; width: 26px; }}
            QComboBox QAbstractItemView {{
                background-color: #1E1E20;
                color: {TEXT};
                border: 1px solid {BORDER};
                selection-background-color: #343438;
                selection-color: {TEXT};
                outline: none;
            }}
            QComboBox QLineEdit {{ color: {TEXT}; background: transparent; border: none; }}
            QPushButton#ApplySettings {{ color: {ACCENT}; font-weight: 600; }}
            QPushButton#ApplySettings:disabled {{ color: {MUTED}; }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 0)
        layout.setSpacing(6)

        layout.addWidget(SectionTitleLabel("Settings"))
        layout.addSpacing(4)

        self.provider_combo = QComboBox()
        for provider_id, provider in PROVIDERS.items():
            self.provider_combo.addItem(provider.name, provider_id)
        provider_label = QLabel("Provider")
        provider_label.setBuddy(self.provider_combo)
        self.provider_combo.setAccessibleName("Provider")
        layout.addWidget(provider_label)
        layout.addWidget(self.provider_combo)
        layout.addSpacing(2)

        self.model_combo = EditableModelComboBox("Choose or enter a model ID", "Model")
        model_label = QLabel("Model")
        model_label.setBuddy(self.model_combo)
        layout.addWidget(model_label)
        layout.addWidget(self.model_combo)
        layout.addSpacing(6)

        self.settings_hint = HintLabel()
        layout.addWidget(self.settings_hint)
        layout.addStretch()

        buttons = QHBoxLayout()
        self.back_button = QPushButton("Back to chat")
        self.back_button.clicked.connect(self.back_requested.emit)
        buttons.addWidget(self.back_button)
        buttons.addStretch()
        self.apply_settings_btn = QPushButton("Apply")
        self.apply_settings_btn.setObjectName("ApplySettings")
        self.apply_settings_btn.clicked.connect(self._on_apply_clicked)
        buttons.addWidget(self.apply_settings_btn)
        layout.addLayout(buttons)

        self.provider_combo.currentIndexChanged.connect(self.update_model_choices)
        self.model_combo.currentTextChanged.connect(self.update_status)

    def load_provider(self, provider_id: str) -> None:
        self.provider_combo.setCurrentIndex(self.provider_combo.findData(provider_id))
        self.update_model_choices()

    def update_model_choices(self) -> None:
        provider_id = self.provider_combo.currentData()
        provider = PROVIDERS[provider_id]
        preferred = self._preferred_model_fn(provider_id) or provider.models[0]
        choices = (preferred, provider.configured_model(), *provider.models)
        models = list(dict.fromkeys(model for model in choices if model))
        self.model_combo.clear()
        self.model_combo.addItems(models)
        self.update_status()

    def update_status(self) -> None:
        provider = PROVIDERS[self.provider_combo.currentData()]
        has_key = bool(provider.api_key())
        has_model = bool(self.model_combo.currentText().strip())
        busy = self._is_busy_fn()
        if not has_key:
            message = f"Set {provider.key_variable} in .env and restart Notch to use {provider.name}."
        elif busy:
            message = "Wait for the current reply to finish before changing models."
        else:
            message = "Choose a model or enter a model ID with tool calling support (vision-capable recommended)."
        self.settings_hint.setText(message)
        self.apply_settings_btn.setEnabled(has_key and has_model and not busy)

    def _on_apply_clicked(self) -> None:
        self.update_status()
        if not self.apply_settings_btn.isEnabled():
            return
        provider_id = self.provider_combo.currentData()
        model = self.model_combo.currentText().strip()
        self.settings_applied.emit(provider_id, model)
