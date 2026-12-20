"""Molecule: Saved Workflow row displaying name, step summary, Run/Edit/Delete actions."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ui.atoms import Badge, BodyLabel, CaptionLabel, DangerButton, SecondaryButton
from ui.tokens import SPACE_1, SPACE_2, SPACE_3, build_card_style


class WorkflowRow(QFrame):
    """Card row for one saved Workflow template."""

    run_clicked = pyqtSignal(str)
    edit_clicked = pyqtSignal(str)
    delete_clicked = pyqtSignal(str)

    def __init__(
        self,
        name: str,
        step_count: int,
        *,
        sensitive: bool = False,
        placeholders: list[str] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.workflow_name = name
        self.setObjectName("Card")
        self.setStyleSheet(build_card_style())

        outer = QHBoxLayout(self)
        outer.setContentsMargins(SPACE_3, SPACE_2, SPACE_3, SPACE_2)
        outer.setSpacing(SPACE_2)

        info = QVBoxLayout()
        info.setSpacing(SPACE_1)
        title_line = QHBoxLayout()
        title_line.setSpacing(SPACE_2)
        title_line.addWidget(BodyLabel(name))
        if sensitive:
            title_line.addWidget(Badge("Asks first", tone="warn"))
        title_line.addStretch()
        info.addLayout(title_line)

        meta = f"{step_count} step{'s' if step_count != 1 else ''}"
        if placeholders:
            meta += f" · Fields: {', '.join(placeholders)}"
        info.addWidget(CaptionLabel(meta))
        outer.addLayout(info, 1)

        run_btn = SecondaryButton("Run")
        run_btn.clicked.connect(lambda: self.run_clicked.emit(self.workflow_name))
        edit_btn = SecondaryButton("Edit")
        edit_btn.clicked.connect(lambda: self.edit_clicked.emit(self.workflow_name))
        del_btn = DangerButton("Delete")
        del_btn.clicked.connect(lambda: self.delete_clicked.emit(self.workflow_name))

        outer.addWidget(run_btn)
        outer.addWidget(edit_btn)
        outer.addWidget(del_btn)
