"""Molecule: Reusable Settings row with title, supporting caption, and trailing control."""

from __future__ import annotations

from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from ui.atoms import BodyLabel, CaptionLabel
from ui.tokens import SPACE_1, SPACE_2, SPACE_3


class SettingRow(QWidget):
    """Label + caption on the left, interactive control on the right."""

    def __init__(
        self,
        title: str,
        caption: str = "",
        control: QWidget | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        stacked = isinstance(control, (QComboBox, QLineEdit))
        row = QVBoxLayout(self) if stacked else QHBoxLayout(self)
        row.setContentsMargins(0, SPACE_1, 0, SPACE_1)
        row.setSpacing(SPACE_3)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(SPACE_1)
        self.title_label = BodyLabel(title)
        text_col.addWidget(self.title_label)
        self.caption_label = CaptionLabel(caption)
        if not caption:
            self.caption_label.hide()
        text_col.addWidget(self.caption_label)

        row.addLayout(text_col, 1)
        if control is not None:
            row.addWidget(control, 0)
        self.control = control
