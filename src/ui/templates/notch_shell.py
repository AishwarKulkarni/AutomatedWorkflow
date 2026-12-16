"""Template: Frameless Dynamic-Island window shell, animations, and page layout."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QTimer, Qt
from PyQt6.QtGui import QColor, QKeyEvent
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ui.molecules import NotchHeader
from ui.organisms import ChatPanel, SettingsPanel
from ui.tokens import (
    ACCENT,
    COLLAPSED_ACTIVE_WIDTH,
    COLLAPSED_HEIGHT,
    COLLAPSED_IDLE_WIDTH,
    EXPANDED_SIZE,
    INPUT_PLACEHOLDER,
    NOTCH_TOP_MARGIN,
    build_panel_style,
    collapsed_radius,
    strip_emojis,
)
from utils.utils import _steal_windows_focus


class NotchShell(QMainWindow):
    """Floating Dynamic-Island presentation shell independent of agent/voice logic."""

    def __init__(
        self,
        *,
        preferred_model_fn: Callable[[str], str] | None = None,
        is_busy_fn: Callable[[], bool] | None = None,
    ):
        super().__init__()
        self.expanded = False
        self._collapsed_status = ""
        self._expanded_status = ""
        self._tts_active = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(16, 12, 16, 16)
        self.setCentralWidget(outer)

        self.panel = QFrame()
        self.panel.setObjectName("MainPanel")
        self._update_panel_style(collapsed_radius())

        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 120))
        self.panel.setGraphicsEffect(shadow)
        outer_layout.addWidget(self.panel)

        self._panel_layout = QVBoxLayout(self.panel)
        self._panel_layout.setContentsMargins(16, 3, 16, 3)
        self._panel_layout.setSpacing(12)

        self.header = NotchHeader()
        self._panel_layout.addWidget(self.header)

        self.pages = QStackedWidget()
        self.pages.hide()
        self._panel_layout.addWidget(self.pages, 1)

        self.chat_page = ChatPanel()
        self.pages.addWidget(self.chat_page)

        self.settings_page = SettingsPanel(
            preferred_model_fn=preferred_model_fn,
            is_busy_fn=is_busy_fn,
        )
        self.pages.addWidget(self.settings_page)

        # Compatibility aliases for direct widget access by coordinator/tests
        self.notch_label = self.header.notch_label
        self.status_label = self.header.status_label
        self.wave_widget = self.header.wave_widget
        self.new_chat_btn = self.header.new_chat_btn
        self.settings_btn = self.header.settings_btn

        self.chat = self.chat_page.transcript
        self.error_label = self.chat_page.error_label
        self.approval_bar = self.chat_page.approval_bar
        self.approval_label = self.chat_page.approval_bar.approval_label
        self.approve_btn = self.chat_page.approval_bar.approve_btn
        self.cancel_approval_btn = self.chat_page.approval_bar.cancel_approval_btn
        self.input = self.chat_page.input_bar.input
        self.ptt_btn = self.chat_page.input_bar.ptt_btn

        self.provider_combo = self.settings_page.provider_combo
        self.model_combo = self.settings_page.model_combo
        self.settings_hint = self.settings_page.settings_hint
        self.apply_settings_btn = self.settings_page.apply_settings_btn

    # ---- Activity indicators (overridden/queried via hooks) ------------
    def _is_mic_enabled(self) -> bool:
        return False

    def _mic_state(self) -> str:
        return "off"

    def _render(self) -> None:
        pass

    # ---- Geometry & animation ------------------------------------------
    def _screen_geometry(self) -> QRect | None:
        primary = QApplication.primaryScreen()
        return primary.geometry() if primary is not None else None

    def _place(self, w: int, h: int) -> None:
        screen = self._screen_geometry()
        if screen is None:
            return
        self.setGeometry((screen.width() - w) // 2, NOTCH_TOP_MARGIN, w, h)

    def _animate(self, w: int, h: int) -> None:
        screen = self._screen_geometry()
        if screen is None:
            return
        if hasattr(self, "anim") and self.anim.state() == QPropertyAnimation.State.Running:
            self.anim.stop()
        target = QRect((screen.width() - w) // 2, NOTCH_TOP_MARGIN, w, h)
        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.setDuration(300)
        self.anim.setStartValue(self.geometry())
        self.anim.setEndValue(target)
        self.anim.setEasingCurve(QEasingCurve.Type.OutExpo)
        self.anim.start()

    def _grab_focus(self) -> None:
        self.raise_()
        self.activateWindow()
        _steal_windows_focus(int(self.winId()))
        self.input.setFocus()
        QTimer.singleShot(50, self.input.setFocus)

    def _update_panel_style(self, radius: int) -> None:
        self.panel.setStyleSheet(build_panel_style(radius))

    # ---- Expand / Collapse / Pages -------------------------------------
    def toggle(self) -> None:
        if not self.isVisible():
            self.show()
        self.expand() if not self.expanded else self.collapse()

    def expand(self) -> None:
        self.expanded = True
        self.header.set_expanded(True)
        self._sync_activity_indicator()
        self._update_panel_style(22)
        self._panel_layout.setContentsMargins(16, 12, 16, 16)
        self.pages.show()
        self.input.setPlaceholderText(self._expanded_status or INPUT_PLACEHOLDER)
        self._render()
        self._animate(*EXPANDED_SIZE)
        self._grab_focus()

    def collapse(self) -> None:
        self.expanded = False
        self._sync_activity_indicator()
        self._update_panel_style(collapsed_radius())
        self._panel_layout.setContentsMargins(16, 3, 16, 3)
        self.pages.hide()
        self.pages.setCurrentWidget(self.chat_page)
        self.header.set_expanded(False)
        self._update_collapsed_state()

    def _show_chat(self) -> None:
        self.pages.setCurrentWidget(self.chat_page)
        self.input.setFocus()

    def _update_collapsed_state(self, animated: bool = True) -> None:
        if self.expanded:
            self.status_label.hide()
            return

        if self._collapsed_status:
            self.status_label.setText(self._collapsed_status)
            self.status_label.show()
        else:
            self.status_label.setText("")
            self.status_label.hide()

        self._sync_activity_indicator()
        is_active = bool(self._collapsed_status) or (
            hasattr(self, "wave_widget") and not self.wave_widget.isHidden()
        )
        w = COLLAPSED_ACTIVE_WIDTH if is_active else COLLAPSED_IDLE_WIDTH
        if is_active and self._collapsed_status:
            text_w = max(
                self.status_label.fontMetrics().horizontalAdvance(self._collapsed_status),
                self.status_label.sizeHint().width(),
            )
            w = max(w, text_w + 60)

        current = self.geometry()
        if current.width() == w and current.height() == COLLAPSED_HEIGHT:
            return
        if animated:
            self._animate(w, COLLAPSED_HEIGHT)
        else:
            self._place(w, COLLAPSED_HEIGHT)

    def _sync_activity_indicator(self) -> None:
        if not hasattr(self, "wave_widget"):
            return
        if self.expanded:
            self.wave_widget.stop()
            return
        if self._tts_active:
            self.wave_widget.start(color=ACCENT, animated=True)
        elif self._is_mic_enabled() and not self._collapsed_status:
            is_speaking = self._mic_state() == "listening"
            self.wave_widget.start(color="#FFFFFF", animated=is_speaking)
        else:
            self.wave_widget.stop()

    def _apply_status(self, expanded_text: str, collapsed_word: str) -> None:
        self._expanded_status = strip_emojis(expanded_text)
        self._collapsed_status = strip_emojis(collapsed_word).split(" ")[0] if collapsed_word else ""
        if self._expanded_status:
            self.input.setPlaceholderText(self._expanded_status)
        else:
            self.input.setPlaceholderText(INPUT_PLACEHOLDER)

        if hasattr(self, "wave_widget") and self._collapsed_status:
            self.wave_widget.stop()
        self._update_collapsed_state()

    def keyPressEvent(self, a0: QKeyEvent | None) -> None:
        if a0 is not None and a0.key() == Qt.Key.Key_Escape and self.expanded:
            if self.pages.currentWidget() is self.settings_page:
                self._show_chat()
            else:
                self.collapse()
        else:
            super().keyPressEvent(a0)
