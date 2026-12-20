"""Organism: WorkflowsPanel for browsing, creating/editing, and running {{field}} templates."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from ui.atoms import CaptionLabel, ChatLineEdit, HeadingLabel, PrimaryButton, SecondaryButton
from ui.molecules import WorkflowRow
from ui.tokens import (
    BODY_PX,
    BORDER,
    BORDER_FOCUS,
    FONT,
    RADIUS_CONTROL,
    SPACE_2,
    SPACE_3,
    SURFACE_WELL,
    TEXT,
)


class WorkflowsPanel(QWidget):
    """Browse, create/edit/delete, and run saved Workflow templates."""

    workflow_saved = pyqtSignal(str, list)  # (name, steps)
    workflow_deleted = pyqtSignal(str)
    workflow_run_requested = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(SPACE_3)

        root.addWidget(HeadingLabel("Workflows"))
        self.status_label = CaptionLabel("Saved sequences run locally and ask before sensitive steps.")
        root.addWidget(self.status_label)

        # Inline editor for creating/editing templates
        self.name_input = ChatLineEdit("Workflow name (e.g. Morning setup)")
        root.addWidget(self.name_input)

        self.steps_input = QPlainTextEdit()
        self.steps_input.setPlaceholderText("One step per line, e.g.\nopen downloads\nscroll down")
        self.steps_input.setFixedHeight(84)
        self.steps_input.setStyleSheet(
            f"QPlainTextEdit {{"
            f"  background-color: {SURFACE_WELL};"
            f"  color: {TEXT};"
            f"  border: 1px solid {BORDER};"
            f"  border-radius: {RADIUS_CONTROL}px;"
            f"  padding: {SPACE_2}px;"
            f"  font: 400 {BODY_PX}px {FONT};"
            f"}}"
            f"QPlainTextEdit:focus {{ border: 2px solid {BORDER_FOCUS}; }}"
        )
        root.addWidget(self.steps_input)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(SPACE_2)
        self.save_btn = PrimaryButton("Save workflow")
        self.save_btn.clicked.connect(self._on_save)
        self.clear_btn = SecondaryButton("Clear")
        self.clear_btn.clicked.connect(self._clear_editor)
        btn_row.addWidget(self.save_btn, 1)
        btn_row.addWidget(self.clear_btn)
        root.addLayout(btn_row)

        # Scrollable list of saved workflow cards
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._list_host = QWidget()
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(SPACE_2)
        self._list_layout.addStretch()
        self._scroll.setWidget(self._list_host)
        root.addWidget(self._scroll, 1)

        self._rows_data: dict[str, tuple[str, ...]] = {}

    def _on_save(self) -> None:
        name = self.name_input.text().strip()
        steps = [line.strip() for line in self.steps_input.toPlainText().splitlines() if line.strip()]
        if not name or not steps:
            self.status_label.setText("Enter a name and at least one step.")
            return
        self.workflow_saved.emit(name, steps)

    def _clear_editor(self) -> None:
        self.name_input.clear()
        self.steps_input.clear()

    def _on_edit(self, name: str) -> None:
        steps = self._rows_data.get(name, ())
        self.name_input.setText(name)
        self.steps_input.setPlainText("\n".join(steps))

    def set_workflows(self, items: dict[str, tuple[tuple[str, ...], bool, list[str]]]) -> None:
        """Populate rows from {name: (steps, sensitive, placeholders)}."""
        self._rows_data = {k: v[0] for k, v in items.items()}
        while self._list_layout.count() > 1:
            child = self._list_layout.takeAt(0)
            widget = child.widget() if child is not None else None
            if widget is not None:
                widget.deleteLater()

        if not items:
            empty = CaptionLabel("No saved workflows yet.")
            self._list_layout.insertWidget(0, empty)
            return

        for idx, (name, (steps, sensitive, placeholders)) in enumerate(items.items()):
            row = WorkflowRow(name, len(steps), sensitive=sensitive, placeholders=placeholders)
            row.run_clicked.connect(self.workflow_run_requested.emit)
            row.edit_clicked.connect(self._on_edit)
            row.delete_clicked.connect(self.workflow_deleted.emit)
            self._list_layout.insertWidget(idx, row)
