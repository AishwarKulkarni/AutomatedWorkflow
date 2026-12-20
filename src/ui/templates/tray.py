"""Template: System Tray icon and menu for Notch."""

from __future__ import annotations

from PyQt6.QtCore import QObject, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from ui.tokens import BG, BRAND_NAME, EYES_COLOR


def build_tray_icon() -> QIcon:
    """Generate a crisp OLED cyan Eyes tray icon with zero external asset files."""
    size = 32
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(BG))
    p.drawRoundedRect(QRectF(1.0, 6.0, 30.0, 20.0), 10.0, 10.0)
    p.setBrush(QColor(EYES_COLOR))
    p.drawRoundedRect(QRectF(7.0, 11.5, 6.5, 9.0), 2.5, 2.5)
    p.drawRoundedRect(QRectF(18.5, 11.5, 6.5, 9.0), 2.5, 2.5)
    p.end()
    return QIcon(pm)


class NotchTray(QObject):
    """System tray icon exposing quick Notch actions."""

    toggle_requested = pyqtSignal()
    chat_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    stop_requested = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.icon = QSystemTrayIcon(build_tray_icon(), self)
        self.icon.setToolTip(BRAND_NAME)

        menu = QMenu()
        self.toggle_action = QAction("Show or hide Notch", menu)
        self.toggle_action.triggered.connect(self.toggle_requested.emit)
        menu.addAction(self.toggle_action)

        self.chat_action = QAction("Open Chat", menu)
        self.chat_action.triggered.connect(self.chat_requested.emit)
        menu.addAction(self.chat_action)

        self.settings_action = QAction("Settings", menu)
        self.settings_action.triggered.connect(self.settings_requested.emit)
        menu.addAction(self.settings_action)

        menu.addSeparator()

        self.stop_action = QAction("Stop current task", menu)
        self.stop_action.triggered.connect(self.stop_requested.emit)
        menu.addAction(self.stop_action)

        menu.addSeparator()

        self.quit_action = QAction("Quit Notch", menu)
        self.quit_action.triggered.connect(self.quit_requested.emit)
        menu.addAction(self.quit_action)

        self.menu = menu
        self.icon.setContextMenu(menu)
        self.icon.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.toggle_requested.emit()

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.icon.show()

    def hide(self) -> None:
        self.icon.hide()
