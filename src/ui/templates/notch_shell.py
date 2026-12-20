"""Template: Frameless Dynamic-Island window shell, animations, hover Stop Circle, and layout."""

from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, QRect, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ui.atoms import EyeExpression
from ui.molecules import NotchHeader, StopButton, ViewSwitcher
from ui.organisms import ChatPanel, SettingsPanel, SetupPanel, WorkflowsPanel
from ui.tokens import (
    ANIM_MORPH_MS,
    COLLAPSED_HEIGHT,
    COLLAPSED_PANEL_PAD_X,
    COLLAPSED_PANEL_PAD_Y,
    COLLAPSED_SHADOW_BOTTOM,
    COLLAPSED_SHADOW_LEFT,
    COLLAPSED_SHADOW_RIGHT,
    COLLAPSED_SHADOW_TOP,
    COLLAPSED_WIDTH,
    EXPANDED_PANEL_PAD,
    EXPANDED_SHADOW_MARGIN,
    EXPANDED_SIZE,
    INPUT_PLACEHOLDER,
    NOTCH_TOP_MARGIN,
    RADIUS_SHELL,
    SHADOW_COLOR_RGBA,
    SPACE_3,
    STOP_CIRCLE_GAP,
    STOP_CIRCLE_SIZE,
    STOP_CIRCLE_ZONE,
    build_panel_style,
    collapsed_radius,
    reduced_motion_enabled,
)


class NotchShell(QMainWindow):
    """Floating Dynamic-Island presentation shell with collapsed Eyes and expanded body."""

    stop_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.expanded = False
        self._task_active = False
        self._hovered = False
        self._agent_state = "idle"
        self._reduced_motion = reduced_motion_enabled()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        outer = QWidget()
        self._outer_layout = QHBoxLayout(outer)
        self._outer_layout.setContentsMargins(
            COLLAPSED_SHADOW_LEFT,
            COLLAPSED_SHADOW_TOP,
            COLLAPSED_SHADOW_RIGHT,
            COLLAPSED_SHADOW_BOTTOM,
        )
        self._outer_layout.setSpacing(0)
        self.setCentralWidget(outer)

        self.panel = QFrame()
        self.panel.setObjectName("MainPanel")
        self._update_panel_style(collapsed_radius())

        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(*SHADOW_COLOR_RGBA))
        self.panel.setGraphicsEffect(shadow)
        self._outer_layout.addWidget(self.panel)

        # Transparent right-side hover slot holding the external Stop Circle in Collapsed View.
        self._stop_zone = QWidget()
        self._stop_zone.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._stop_zone.setFixedWidth(STOP_CIRCLE_ZONE)
        stop_zone_layout = QHBoxLayout(self._stop_zone)
        stop_zone_layout.setContentsMargins(STOP_CIRCLE_GAP, 0, 0, 0)
        stop_zone_layout.setSpacing(0)
        self.stop_circle = StopButton()
        self.stop_circle.hide()
        self.stop_circle.stop_clicked.connect(self.stop_requested.emit)
        stop_zone_layout.addWidget(self.stop_circle, 0, Qt.AlignmentFlag.AlignVCenter)
        self._outer_layout.addWidget(self._stop_zone)

        self._panel_layout = QVBoxLayout(self.panel)
        self._panel_layout.setContentsMargins(
            COLLAPSED_PANEL_PAD_X,
            COLLAPSED_PANEL_PAD_Y,
            COLLAPSED_PANEL_PAD_X,
            COLLAPSED_PANEL_PAD_Y,
        )
        self._panel_layout.setSpacing(SPACE_3)

        self.header = NotchHeader()
        self.view_switcher = ViewSwitcher("chat")
        self.header.set_view_switcher(self.view_switcher)
        self._panel_layout.addWidget(self.header)

        self.body_stack = QStackedWidget()
        self.chat_page = ChatPanel()
        self.workflows_page = WorkflowsPanel()
        self.settings_page = SettingsPanel()
        self.setup_page = SetupPanel()
        self.body_stack.addWidget(self.chat_page)
        self.body_stack.addWidget(self.workflows_page)
        self.body_stack.addWidget(self.settings_page)
        self.body_stack.addWidget(self.setup_page)
        self.chat_page.hide()
        self.workflows_page.hide()
        self.settings_page.hide()
        self.setup_page.hide()
        self.body_stack.hide()
        self._panel_layout.addWidget(self.body_stack, 1)

        self.view_switcher.tab_changed.connect(self.switch_view)
        self._active_view = "chat"

        # Direct widget aliases
        self.notch_label = self.header.notch_label
        self.eyes_widget = self.header.eyes_widget
        self.new_chat_btn = self.header.new_chat_btn
        self.chat = self.chat_page.transcript
        self.input = self.chat_page.input_bar.input
        self.ptt_btn = self.chat_page.input_bar.ptt_btn

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(120)
        self._leave_timer.timeout.connect(self._clear_hover)

        self._place_collapsed()
        self._sync_eyes()

    def _render(self) -> None:
        pass

    # ---- State & Stop Circle -------------------------------------------
    @property
    def task_active(self) -> bool:
        return self._task_active

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self.eyes_widget.set_reduced_motion(self._reduced_motion)

    def set_task_active(self, active: bool) -> None:
        self._task_active = bool(active)
        self._sync_stop_circle()

    def set_agent_state(self, state: str) -> None:
        self._agent_state = state
        if not self.expanded:
            self.eyes_widget.set_agent_state(state, animate=not self._reduced_motion)

    def _sync_stop_circle(self) -> None:
        should_show = (not self.expanded) and self._task_active and self._hovered
        self.stop_circle.setVisible(should_show)

    def _clear_hover(self) -> None:
        self._hovered = False
        self._sync_stop_circle()

    def enterEvent(self, event) -> None:
        self._leave_timer.stop()
        self._hovered = True
        self._sync_stop_circle()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._leave_timer.start()
        super().leaveEvent(event)

    # ---- Geometry & animation ------------------------------------------
    def _screen_geometry(self) -> QRect | None:
        primary = QApplication.primaryScreen()
        return primary.geometry() if primary is not None else None

    def _collapsed_target_rect(self) -> QRect | None:
        screen = self._screen_geometry()
        if screen is None:
            return None
        # Anchor window left so the pill itself stays dead-center on screen;
        # the transparent Stop Circle zone extends outside its right edge.
        pill_x = (screen.width() - COLLAPSED_WIDTH) // 2
        total_w = COLLAPSED_WIDTH + STOP_CIRCLE_ZONE
        return QRect(pill_x, NOTCH_TOP_MARGIN, total_w, COLLAPSED_HEIGHT)

    def _expanded_target_rect(self) -> QRect | None:
        screen = self._screen_geometry()
        if screen is None:
            return None
        w, h = EXPANDED_SIZE
        return QRect((screen.width() - w) // 2, NOTCH_TOP_MARGIN, w, h)

    def _place_collapsed(self) -> None:
        rect = self._collapsed_target_rect()
        if rect is not None:
            self.setGeometry(rect)

    def _animate_to(self, target: QRect | None) -> None:
        if target is None:
            return
        if hasattr(self, "anim") and self.anim.state() == QPropertyAnimation.State.Running:
            self.anim.stop()
        if self._reduced_motion:
            self.setGeometry(target)
            return
        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.setDuration(ANIM_MORPH_MS)
        self.anim.setStartValue(self.geometry())
        self.anim.setEndValue(target)
        self.anim.setEasingCurve(QEasingCurve.Type.OutExpo)
        self.anim.start()

    def _grab_focus(self) -> None:
        self.raise_()
        self.activateWindow()
        self.input.setFocus()
        QTimer.singleShot(50, self.input.setFocus)

    def _update_panel_style(self, radius: int) -> None:
        self.panel.setStyleSheet(build_panel_style(radius))

    # ---- Expand / Collapse ---------------------------------------------
    def toggle(self) -> None:
        if not self.isVisible():
            self.show()
        self.expand() if not self.expanded else self.collapse()

    def switch_view(self, view: str) -> None:
        pages = {
            "chat": self.chat_page,
            "workflows": self.workflows_page,
            "settings": self.settings_page,
            "setup": self.setup_page,
        }
        target = pages.get(view, self.chat_page)
        self._active_view = view if view in pages else "chat"
        self.body_stack.setCurrentWidget(target)
        for name, page in pages.items():
            page.setVisible(name == self._active_view and self.expanded)
        if self._active_view in ("chat", "workflows", "settings"):
            self.view_switcher.set_active(self._active_view, emit=False)
        self.header.set_new_chat_visible(self._active_view == "chat")

    def expand(self) -> None:
        self.expanded = True
        self._stop_zone.hide()
        self.stop_circle.hide()
        self._outer_layout.setContentsMargins(
            EXPANDED_SHADOW_MARGIN,
            EXPANDED_SHADOW_MARGIN,
            EXPANDED_SHADOW_MARGIN,
            EXPANDED_SHADOW_MARGIN,
        )
        self.header.set_expanded(True)
        self._sync_eyes()
        self._update_panel_style(RADIUS_SHELL)
        self._panel_layout.setContentsMargins(*EXPANDED_PANEL_PAD)
        self.body_stack.show()
        self.switch_view(self._active_view)
        self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self._render()
        self._animate_to(self._expanded_target_rect())
        if self._active_view == "chat":
            self._grab_focus()

    def collapse(self, animated: bool = True) -> None:
        self.expanded = False
        self._update_panel_style(collapsed_radius())
        self._panel_layout.setContentsMargins(
            COLLAPSED_PANEL_PAD_X,
            COLLAPSED_PANEL_PAD_Y,
            COLLAPSED_PANEL_PAD_X,
            COLLAPSED_PANEL_PAD_Y,
        )
        self._outer_layout.setContentsMargins(
            COLLAPSED_SHADOW_LEFT,
            COLLAPSED_SHADOW_TOP,
            COLLAPSED_SHADOW_RIGHT,
            COLLAPSED_SHADOW_BOTTOM,
        )
        self.body_stack.hide()
        self.chat_page.hide()
        self.workflows_page.hide()
        self.settings_page.hide()
        self.setup_page.hide()
        self._stop_zone.show()
        self.header.set_expanded(False)
        self._sync_eyes()
        self._sync_stop_circle()
        target = self._collapsed_target_rect()
        if animated and not self._reduced_motion:
            self._animate_to(target)
        elif target is not None:
            self.setGeometry(target)

    def _sync_eyes(self) -> None:
        if self.expanded:
            self.eyes_widget.set_active(False)
            self.eyes_widget.hide()
            return
        self.eyes_widget.set_agent_state(self._agent_state, animate=not self._reduced_motion)
        self.eyes_widget.show()
        self.eyes_widget.set_active(True)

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
            self.collapse()
            return
        super().keyPressEvent(a0)

    def event(self, a0: QEvent | None) -> bool:
        return super().event(a0)

    def closeEvent(self, a0) -> None:
        self._leave_timer.stop()
        self.eyes_widget.set_active(False)
        super().closeEvent(a0)
