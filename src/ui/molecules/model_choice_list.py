"""Molecule: Opensky-style radio choice cards for selecting provider models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent, QPaintEvent, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ui.atoms import Badge, BodyLabel, CaptionLabel
from ui.tokens import (
    ACCENT,
    BORDER,
    SPACE_1,
    SPACE_2,
    SPACE_3,
    build_choice_card_style,
)


@dataclass(frozen=True)
class ChoiceItem:
    value: str
    title: str
    detail: str = ""
    badge: str = ""


class _RadioDot(QWidget):
    """Crisp OLED cyan radio ring drawn strictly from design tokens."""

    def __init__(self, selected: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._selected = selected
        self.setFixedSize(18, 18)

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self.update()

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        outer = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        p.setPen(QPen(QColor(ACCENT if self._selected else BORDER), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(outer)
        if self._selected:
            inner = QRectF(5.0, 5.0, self.width() - 10.0, self.height() - 10.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ACCENT))
            p.drawEllipse(inner)
        p.end()


class ModelChoiceCard(QFrame):
    """Clickable, keyboard-accessible model choice card matching Opensky's Settings > AI."""

    chosen = pyqtSignal(str)

    def __init__(self, item: ChoiceItem, *, selected: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.value = item.value
        self._selected = bool(selected)
        self.setObjectName("ChoiceCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(item.title)

        row = QHBoxLayout(self)
        row.setContentsMargins(SPACE_3, SPACE_2, SPACE_3, SPACE_2)
        row.setSpacing(SPACE_3)

        self._dot = _RadioDot(selected=self._selected)
        row.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(SPACE_1)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(SPACE_2)
        self.title_label = BodyLabel(item.title)
        title_row.addWidget(self.title_label)
        if item.badge:
            self.badge = Badge(item.badge, tone="accent")
            title_row.addWidget(self.badge)
        else:
            self.badge = None
        title_row.addStretch()
        text_col.addLayout(title_row)

        if item.detail:
            self.detail_label = CaptionLabel(item.detail)
            text_col.addWidget(self.detail_label)
        else:
            self.detail_label = None

        row.addLayout(text_col, 1)
        self.set_selected(self._selected)

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self._dot.set_selected(self._selected)
        self.setStyleSheet(build_choice_card_style(self._selected))

    def mousePressEvent(self, a0: QMouseEvent | None) -> None:
        if a0 is not None and a0.button() == Qt.MouseButton.LeftButton:
            self.chosen.emit(self.value)
            a0.accept()
            return
        super().mousePressEvent(a0)

    def keyPressEvent(self, a0: QKeyEvent | None) -> None:
        if a0 is not None and a0.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.chosen.emit(self.value)
            a0.accept()
            return
        super().keyPressEvent(a0)


class ModelChoiceList(QWidget):
    """Vertical list of Opensky-style radio choice cards."""

    selected = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(SPACE_2)
        self._cards: dict[str, ModelChoiceCard] = {}
        self._current = ""

    @property
    def current_value(self) -> str:
        return self._current

    def set_items(self, items: Sequence[ChoiceItem], current: str = "") -> None:
        self._current = current
        self._cards.clear()
        while self._layout.count():
            child = self._layout.takeAt(0)
            widget = child.widget() if child is not None else None
            if widget is not None:
                widget.deleteLater()

        for item in items:
            card = ModelChoiceCard(item, selected=(item.value == current))
            card.chosen.connect(self._on_chosen)
            self._cards[item.value] = card
            self._layout.addWidget(card)

    def set_current(self, value: str) -> None:
        self._current = value
        for val, card in self._cards.items():
            card.set_selected(val == value)

    def _on_chosen(self, value: str) -> None:
        self.set_current(value)
        self.selected.emit(value)
