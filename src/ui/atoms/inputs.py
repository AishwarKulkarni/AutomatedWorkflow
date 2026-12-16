"""Atoms: Text input and combo box controls for Notch."""

from __future__ import annotations

from PyQt6.QtWidgets import QComboBox, QLineEdit, QWidget

from ui.tokens import BORDER, FONT, INPUT_PLACEHOLDER, TEXT


class ChatLineEdit(QLineEdit):
    """Primary pill input field that also displays expanded activity status as placeholder."""

    def __init__(self, placeholder: str = INPUT_PLACEHOLDER, parent: QWidget | None = None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setFixedHeight(44)
        self.setStyleSheet(f"""
            QLineEdit {{
                background-color: #1A1A1C;
                color: {TEXT};
                border-radius: 22px;
                padding: 0 20px;
                border: 1px solid {BORDER};
                font: 14px {FONT};
            }}
            QLineEdit:focus {{
                border: 1px solid #45454A;
                background-color: #1E1E20;
            }}
        """)


class EditableModelComboBox(QComboBox):
    """Editable combo box for choosing or entering an LLM model ID."""

    def __init__(self, placeholder: str, accessible_name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setAccessibleName(accessible_name)
        line_edit = self.lineEdit()
        if line_edit is not None:
            line_edit.setPlaceholderText(placeholder)
