"""Molecule: ViewSwitcher segmented tabs (Chat · Workflows · Settings)."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from ui.tokens import SPACE_1, build_tab_button_style

VIEW_TABS: tuple[tuple[str, str], ...] = (
    ("chat", "Chat"),
    ("workflows", "Workflows"),
    ("settings", "Settings"),
)


class ViewSwitcher(QWidget):
    """Compact header tab switcher keeping all views one click or Tab away."""

    tab_changed = pyqtSignal(str)

    def __init__(self, initial: str = "chat", parent: QWidget | None = None):
        super().__init__(parent)
        self._active = initial
        self._buttons: dict[str, QPushButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_1)

        for key, label in VIEW_TABS:
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAccessibleName(f"Switch to {label}")
            btn.clicked.connect(lambda _checked=False, k=key: self.set_active(k, emit=True))
            self._buttons[key] = btn
            layout.addWidget(btn)

        self._refresh()

    @property
    def active_tab(self) -> str:
        return self._active

    def set_active(self, key: str, *, emit: bool = False) -> None:
        if key not in self._buttons:
            return
        self._active = key
        self._refresh()
        if emit:
            self.tab_changed.emit(key)

    def _refresh(self) -> None:
        for key, btn in self._buttons.items():
            btn.setStyleSheet(build_tab_button_style(active=(key == self._active)))
