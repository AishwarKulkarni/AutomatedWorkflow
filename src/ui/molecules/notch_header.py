"""Molecule: Notch header bar (collapsed pixel eyes + expanded title/new-chat button)."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from ui.atoms import BrandLabel, IconButton, PixelEyesWidget
from ui.tokens import BRAND_NAME, ICON_BUTTON_SIZE, SPACE_1, SPACE_2, build_icon_button_style


class NotchHeader(QWidget):
    """Top bar adapting between collapsed Dynamic Island pixel eyes and expanded header."""

    new_chat_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE_1, 0, SPACE_1, 0)
        layout.setSpacing(SPACE_2)

        self.notch_label = BrandLabel(BRAND_NAME)
        self.notch_label.hide()
        layout.addWidget(self.notch_label)

        self._left_stretch_index = layout.count()
        layout.addStretch()

        # Collapsed view displays only the expressive pixel eyes centered in the pill.
        self.eyes_widget = PixelEyesWidget()
        layout.addWidget(self.eyes_widget)
        layout.addStretch()

        self.new_chat_btn = IconButton(
            "+",
            size=ICON_BUTTON_SIZE,
            focusable=True,
            tooltip="New chat",
            accessible_name="New chat",
            stylesheet=build_icon_button_style(),
        )
        self.new_chat_btn.clicked.connect(self.new_chat_clicked.emit)
        self.new_chat_btn.hide()
        layout.addWidget(self.new_chat_btn)

        self._expanded_switcher: QWidget | None = None
        self._show_new_chat = True

    def set_view_switcher(self, switcher: QWidget) -> None:
        """Mount optional ViewSwitcher inside the expanded header."""
        layout = self.layout()
        if layout is None:
            return
        self._expanded_switcher = switcher
        switcher.hide()
        if hasattr(layout, "insertWidget"):
            layout.insertWidget(self._left_stretch_index + 1, switcher)

    def set_new_chat_visible(self, visible: bool) -> None:
        self._show_new_chat = bool(visible)
        if not self.notch_label.isHidden():
            self.new_chat_btn.setVisible(self._show_new_chat)

    def set_expanded(self, expanded: bool) -> None:
        if expanded:
            self.eyes_widget.set_active(False)
            self.eyes_widget.hide()
            self.notch_label.show()
            if self._expanded_switcher is not None:
                self._expanded_switcher.show()
            self.new_chat_btn.setVisible(self._show_new_chat)
        else:
            self.notch_label.hide()
            if self._expanded_switcher is not None:
                self._expanded_switcher.hide()
            self.new_chat_btn.hide()
            self.eyes_widget.show()
            self.eyes_widget.set_active(True)
