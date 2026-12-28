"""Template: Frameless Dynamic-Island window shell, animations, and page layout."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QTimer, Qt
from PyQt6.QtGui import QCloseEvent, QColor, QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ui.atoms import EyeExpression
from ui.molecules import NotchHeader
from ui.organisms import ChatPanel, SettingsPanel
from ui.tokens import (
    COLLAPSED_HEIGHT,
    COLLAPSED_IDLE_WIDTH,
    EXPANDED_SIZE,
    EYES_COLOR,
    INPUT_PLACEHOLDER,
    NOTCH_TOP_MARGIN,
    build_panel_style,
    collapsed_radius,
    reduced_motion_enabled,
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
        self._agent_state = "idle"
        self._reduced_motion = reduced_motion_enabled()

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
        self.eyes_widget = self.header.eyes_widget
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

        self._sync_eyes()

    # ---- Activity indicators (overridden/queried via hooks) ------------
    def _is_mic_enabled(self) -> bool:
        return False

    def _mic_state(self) -> str:
        return "off"

    def _render(self) -> None:
        pass

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self.eyes_widget.set_reduced_motion(self._reduced_motion)

    def set_agent_state(self, state: str) -> None:
        self._agent_state = state
        if not self.expanded:
            self.eyes_widget.set_agent_state(state, animate=not self._reduced_motion)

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
        if self._reduced_motion:
            self.setGeometry(target)
            return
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
        if self._agent_state in ("done", "error"):
            self._agent_state = "idle"
        self.header.set_expanded(True)
        self._sync_eyes()
        self._update_panel_style(22)
        self._panel_layout.setContentsMargins(16, 12, 16, 16)
        self.pages.show()
        self.input.setPlaceholderText(self._expanded_status or INPUT_PLACEHOLDER)
        self._render()
        self._animate(*EXPANDED_SIZE)
        self._grab_focus()

    def collapse(self) -> None:
        self.expanded = False
        self._update_panel_style(collapsed_radius())
        self._panel_layout.setContentsMargins(16, 3, 16, 3)
        self.pages.hide()
        self.pages.setCurrentWidget(self.chat_page)
        self.header.set_expanded(False)
        self._sync_eyes()
        self._update_collapsed_state()

    def _show_chat(self) -> None:
        self.pages.setCurrentWidget(self.chat_page)
        self.input.setFocus()

    def _update_collapsed_state(self, animated: bool = True) -> None:
        if self.expanded:
            return

        self._sync_eyes()
        w = COLLAPSED_IDLE_WIDTH
        current = self.geometry()
        if current.width() == w and current.height() == COLLAPSED_HEIGHT:
            return
        if animated and not self._reduced_motion:
            self._animate(w, COLLAPSED_HEIGHT)
        else:
            self._place(w, COLLAPSED_HEIGHT)

    def _sync_eyes(self) -> None:
        if self.expanded:
            self.eyes_widget.set_active(False)
            self.eyes_widget.hide()
            return
        if self._tts_active and self._agent_state not in ("approval", "error"):
            self.eyes_widget.set_color(EYES_COLOR)
            self.eyes_widget.set_state(EyeExpression.NEUTRAL, "speak", animate=not self._reduced_motion)
        else:
            self.eyes_widget.set_agent_state(self._agent_state, animate=not self._reduced_motion)
        self.eyes_widget.show()
        self.eyes_widget.set_active(True)

    def _sync_activity_indicator(self) -> None:
        self._sync_eyes()

    def _apply_status(self, expanded_text: str, collapsed_word: str) -> None:
        self._expanded_status = strip_emojis(expanded_text)
        self._collapsed_status = strip_emojis(collapsed_word).split(" ")[0] if collapsed_word else ""
        if self._expanded_status:
            self.input.setPlaceholderText(self._expanded_status)
        else:
            self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self._update_collapsed_state()

    def mousePressEvent(self, a0: QMouseEvent | None) -> None:
        if (
            a0 is not None
            and a0.button() == Qt.MouseButton.LeftButton
            and not self.expanded
        ):
            self.eyes_widget.poke()
            a0.accept()
            return
        super().mousePressEvent(a0)

    def mouseDoubleClickEvent(self, a0: QMouseEvent | None) -> None:
        if a0 is not None and a0.button() == Qt.MouseButton.LeftButton:
            self.toggle()
            a0.accept()
            return
        super().mouseDoubleClickEvent(a0)

    def keyPressEvent(self, a0: QKeyEvent | None) -> None:
        if a0 is not None and a0.key() == Qt.Key.Key_Escape and self.expanded:
            if self.pages.currentWidget() is self.settings_page:
                self._show_chat()
            else:
                self.collapse()
        else:
            super().keyPressEvent(a0)

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        self.eyes_widget.set_active(False)
        super().closeEvent(a0)
