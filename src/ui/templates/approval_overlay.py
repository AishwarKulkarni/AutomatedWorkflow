"""Template: Isolated non-focusable ApprovalOverlay window (WDA_EXCLUDEFROMCAPTURE).

Safety invariants (SECURITY.md §4, DESIGN.md §4):
- Separate top-level window with WindowDoesNotAcceptFocus + WA_ShowWithoutActivating.
- Never displays model prose — only local factual title + escaped monospace details.
- Long details require scrolling to bottom before Allow enables.
- 400 ms settle timer applies equally to BOTH mouse Allow click AND Ctrl+Shift+Enter.
- 24 s silence/timeout automatically rejects ('No').
"""

from __future__ import annotations

import time
from typing import Callable

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.atoms import Badge, CaptionLabel, HeadingLabel, PrimaryButton, SecondaryButton
from ui.tokens import (
    APPROVAL_MAX_PREVIEW_HEIGHT,
    APPROVAL_SETTLE_MS,
    APPROVAL_TIMEOUT_MS,
    APPROVAL_WIDTH,
    BG,
    BORDER,
    CAPTION_PX,
    MONO_FONT,
    NOTCH_TOP_MARGIN,
    RADIUS_CONTROL,
    RADIUS_SHELL,
    SPACE_2,
    SPACE_3,
    SPACE_4,
    SURFACE_WELL,
    TEXT,
)


class ApprovalOverlay(QWidget):
    """Non-focusable always-on-top Approval Sheet isolated from NotchShell."""

    decided = pyqtSignal(str, bool, str)  # (token, approved, source)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        clock: Callable[[], float] | None = None,
    ):
        super().__init__(parent)
        self._clock = clock or time.monotonic
        self._token: str | None = None
        self._opened_at: float = 0.0
        self._settle_done = False
        self._needs_scroll = False
        self._scrolled_to_end = True
        self._voice_allowed = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedWidth(APPROVAL_WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = QFrame()
        self.card.setObjectName("ApprovalCard")
        self.card.setStyleSheet(
            f"QFrame#ApprovalCard {{"
            f"  background-color: {BG};"
            f"  border: 1px solid {BORDER};"
            f"  border-radius: {RADIUS_SHELL}px;"
            f"}}"
        )
        outer.addWidget(self.card)

        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(SPACE_4, SPACE_4, SPACE_4, SPACE_4)
        layout.setSpacing(SPACE_3)

        top_row = QHBoxLayout()
        self.risk_badge = Badge("Review", tone="warn")
        self.voice_badge = CaptionLabel("Click or Ctrl+Shift+Enter")
        top_row.addWidget(self.risk_badge)
        top_row.addStretch()
        top_row.addWidget(self.voice_badge)
        layout.addLayout(top_row)

        self.title_label = HeadingLabel("")
        layout.addWidget(self.title_label)

        self.detail_view = QPlainTextEdit()
        self.detail_view.setReadOnly(True)
        self.detail_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.detail_view.setMaximumHeight(APPROVAL_MAX_PREVIEW_HEIGHT)
        mono = QFont(MONO_FONT.split(",")[0].strip().strip("'"))
        mono.setPixelSize(CAPTION_PX)
        self.detail_view.setFont(mono)
        self.detail_view.setStyleSheet(
            f"QPlainTextEdit {{"
            f"  background-color: {SURFACE_WELL};"
            f"  color: {TEXT};"
            f"  border: 1px solid {BORDER};"
            f"  border-radius: {RADIUS_CONTROL}px;"
            f"  padding: {SPACE_2}px;"
            f"}}"
        )
        sb = self.detail_view.verticalScrollBar()
        if sb is not None:
            sb.valueChanged.connect(self._check_scroll_position)
        layout.addWidget(self.detail_view)

        self.scroll_hint = CaptionLabel("Scroll to the end to enable Allow.")
        self.scroll_hint.hide()
        layout.addWidget(self.scroll_hint)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(SPACE_2)
        self.cancel_btn = SecondaryButton("Cancel")
        self.cancel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cancel_btn.clicked.connect(lambda: self._finish(False, "mouse"))
        self.allow_btn = PrimaryButton("Allow")
        self.allow_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.allow_btn.clicked.connect(self._on_allow_clicked)
        btn_row.addWidget(self.cancel_btn, 1)
        btn_row.addWidget(self.allow_btn, 1)
        layout.addLayout(btn_row)

        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.setInterval(APPROVAL_SETTLE_MS)
        self._settle_timer.timeout.connect(self._on_settle_complete)

        self._timeout_timer = QTimer(self)
        self._timeout_timer.setSingleShot(True)
        self._timeout_timer.setInterval(APPROVAL_TIMEOUT_MS)
        self._timeout_timer.timeout.connect(lambda: self._finish(False, "timeout"))

    def apply_platform_flags(self, exclude_fn=None, no_activate_fn=None) -> None:
        hwnd = int(self.winId())
        if no_activate_fn is not None:
            no_activate_fn(hwnd)
        if exclude_fn is not None:
            exclude_fn(hwnd, exclude=True)

    @property
    def is_open(self) -> bool:
        return self._token is not None

    @property
    def current_token(self) -> str | None:
        return self._token

    @property
    def allow_ready(self) -> bool:
        if self._token is None:
            return False
        elapsed_ms = (self._clock() - self._opened_at) * 1000.0
        if not self._settle_done and elapsed_ms < APPROVAL_SETTLE_MS:
            return False
        if self._needs_scroll and not self._scrolled_to_end:
            return False
        return True

    def open_request(
        self,
        *,
        token: str,
        title: str,
        detail_text: str,
        risk: str,
        needs_scroll: bool,
        voice_allowed: bool,
    ) -> None:
        self._token = token
        self._opened_at = self._clock()
        self._settle_done = False
        self._needs_scroll = bool(needs_scroll)
        self._scrolled_to_end = not self._needs_scroll
        self._voice_allowed = bool(voice_allowed)

        tone = "stop" if risk in ("pay", "delete") else "warn"
        self.risk_badge.setText(risk.capitalize())
        self.risk_badge.set_tone(tone)
        self.voice_badge.setText(
            "Say Allow or click" if self._voice_allowed else "Click or Ctrl+Shift+Enter"
        )
        self.title_label.setText(title)
        self.detail_view.setPlainText(detail_text)
        sb = self.detail_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(0)
        self.scroll_hint.setVisible(self._needs_scroll)

        self._sync_allow_enabled()
        self._settle_timer.start()
        self._timeout_timer.start()

        self.adjustSize()
        self._position_below_notch()
        self.show()

    def _position_below_notch(self) -> None:
        from PyQt6.QtWidgets import QApplication

        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.geometry()
        x = (geo.width() - self.width()) // 2
        self.move(x, NOTCH_TOP_MARGIN + 76)

    def _check_scroll_position(self) -> None:
        if not self._needs_scroll:
            return
        sb = self.detail_view.verticalScrollBar()
        if sb is None or sb.maximum() <= 0 or sb.value() >= sb.maximum() - 2:
            self._scrolled_to_end = True
            self.scroll_hint.hide()
            self._sync_allow_enabled()

    def mark_scrolled_to_end(self) -> None:
        """Scroll helper used when user or test scrolls preview to end."""
        sb = self.detail_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
        self._scrolled_to_end = True
        self.scroll_hint.hide()
        self._sync_allow_enabled()

    def _on_settle_complete(self) -> None:
        self._settle_done = True
        self._sync_allow_enabled()

    def _sync_allow_enabled(self) -> None:
        self.allow_btn.setEnabled(self.allow_ready)

    def _on_allow_clicked(self) -> None:
        if not self.allow_ready:
            return
        self._finish(True, "mouse")

    def try_keyboard_approve(self) -> bool:
        """Handle Ctrl+Shift+Enter with the EXACT SAME 400 ms settle + scroll gate."""
        if not self.allow_ready:
            return False
        self._finish(True, "keyboard")
        return True

    def try_voice_decision(self, approved: bool) -> bool:
        """Handle local-only voice approval; rejects Approve on hand-only categories."""
        if self._token is None:
            return False
        if not approved:
            self._finish(False, "voice")
            return True
        if not self._voice_allowed or not self.allow_ready:
            return False
        self._finish(True, "voice")
        return True

    def dismiss(self) -> None:
        if self._token is not None:
            self._finish(False, "cancel")

    def _finish(self, approved: bool, source: str) -> None:
        token = self._token
        if token is None:
            return
        self._token = None
        self._settle_timer.stop()
        self._timeout_timer.stop()
        self.hide()
        self.decided.emit(token, bool(approved), source)
