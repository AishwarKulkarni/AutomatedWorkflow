"""Atom: Animated 5-bar waveform / flat idle voice activity indicator."""

from __future__ import annotations

import math

from PyQt6.QtCore import Qt, QRectF, QTimer
from PyQt6.QtGui import QColor, QPaintEvent, QPainter
from PyQt6.QtWidgets import QWidget

from ui.tokens import ACCENT


class WaveWidget(QWidget):
    """Compact audio waveform indicator shown inside the collapsed Notch pill."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(50, 20)
        self.phase = 0.0
        self._color = QColor(ACCENT)
        self._animated = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_wave)

    def start(self, color: str | QColor = ACCENT, animated: bool = True) -> None:
        self._color = QColor(color)
        self._animated = animated
        if animated:
            if not self.timer.isActive():
                self.phase = 0.0
                self.timer.start(16)
        else:
            self.timer.stop()
        self.update()
        self.show()

    def stop(self) -> None:
        self._animated = False
        self.timer.stop()
        self.hide()

    def update_wave(self) -> None:
        self.phase += 0.08
        self.update()

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        num_bars = 5
        bar_width = 4.0
        spacing = 2.0
        total_width = num_bars * bar_width + (num_bars - 1) * spacing
        start_x = (self.width() - total_width) / 2.0
        base_color = QColor(self._color)

        if not self._animated:
            line_h = 3.0
            line_y = (self.height() - line_h) / 2.0
            glow = QColor(base_color)
            glow.setAlpha(55)
            painter.setBrush(glow)
            painter.drawRoundedRect(QRectF(start_x - 1, line_y - 1, total_width + 2, line_h + 2), 2.5, 2.5)
            core = QColor(base_color)
            core.setAlpha(185)
            painter.setBrush(core)
            painter.drawRoundedRect(QRectF(start_x, line_y, total_width, line_h), 1.5, 1.5)
            return

        for i in range(num_bars):
            t = self.phase
            p = i * 0.8
            val = (math.sin(t * 1.5 + p) + math.sin(t * 0.7 - p * 1.2) + math.sin(t * 2.2 + p * 0.5)) / 3.0
            val = math.pow((val + 1.0) / 2.0, 1.2)
            dist = abs(i - (num_bars - 1) / 2.0)
            max_h = 16.0 - (dist * 3.5)
            h = 4.0 + val * (max_h - 4.0)
            y = (self.height() - h) / 2.0
            x = start_x + i * (bar_width + spacing)
            opacity = int(140 + (val * 115))

            glow = QColor(base_color)
            glow.setAlpha(int(opacity * 0.3))
            painter.setBrush(glow)
            painter.drawRoundedRect(QRectF(x - 1, y - 1, bar_width + 2, h + 2), 3.0, 3.0)

            core = QColor(base_color)
            core.setAlpha(opacity)
            painter.setBrush(core)
            painter.drawRoundedRect(QRectF(x, y, bar_width, h), 2.0, 2.0)
