import html
import json
import logging
import math
import re
import unicodedata

logger = logging.getLogger(__name__)

from PyQt6.QtCore import Qt, QPropertyAnimation, QRect, QRectF, QEasingCurve, QSettings, QTimer
from PyQt6.QtGui import QCloseEvent, QColor, QKeyEvent, QMouseEvent, QPaintEvent, QPainter
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QTextBrowser, QLabel, QFrame, QGraphicsDropShadowEffect,
    QComboBox, QPushButton, QStackedWidget,
)

from agent.agent import AgentManager
from agent.llm_client import LLMClient
from agent.providers import PROVIDERS
from agent.tools import format_tool_status
from config import SPEAKER_ASSISTANT, SPEAKER_USER
from utils.utils import HotkeyThread, _steal_windows_focus
from voice.audio_utils import EchoReferenceBuffer
from voice.transcriber import VoiceTranscriber
from voice.tts import TTSManager

# ---- Look & feel -----------------------------------------------------------
BG = "#151517"
BORDER = "#2A2A2D"
TEXT = "#E0E0E0"
MUTED = "#7A7A7D"
ACCENT = "#00FF7F"
ERROR_COLOR = "#FF453A"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, sans-serif"
COLLAPSED_IDLE_WIDTH = 170
COLLAPSED_ACTIVE_WIDTH = 180
COLLAPSED_HEIGHT = 60
EXPANDED_SIZE = (460, 520)
NOTCH_TOP_MARGIN = 4
INPUT_PLACEHOLDER = "Ask me anything..."

_STOP_PHRASES = frozenset({
    "stop", "cancel", "never mind", "nevermind", "shut up",
    "be quiet", "quiet", "stop talking", "abort", "halt",
    "notch stop", "stop notch",
})


def _is_stop_phrase(text: str) -> bool:
    normalized = re.sub(r"[^\w\s]", "", text.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized in _STOP_PHRASES


def _collapsed_radius() -> int:
    return max(2, (COLLAPSED_HEIGHT - 28) // 2)


def _build_ptt_button_style(active: bool = False) -> str:
    background = ERROR_COLOR if active else "#1A1A1C"
    foreground = "#FFFFFF" if active else TEXT
    hover = "#FF5A50" if active else "#252528"
    pressed = "#E63E34" if active else ACCENT
    pressed_foreground = "#FFFFFF" if active else "#000000"
    return f"""
        QPushButton {{
            background-color: {background};
            color: {foreground};
            border-radius: 22px;
            border: 1px solid {BORDER};
            font-size: 18px;
        }}
        QPushButton:hover {{ background-color: {hover}; }}
        QPushButton:pressed {{ background-color: {pressed}; color: {pressed_foreground}; }}
    """


def strip_emojis(text: str) -> str:
    """Removes emojis and pictographs so UI status text stays clean."""
    cleaned = []
    for ch in text:
        cat = unicodedata.category(ch)
        cp = ord(ch)
        if cat in ("So", "Sk") or cp > 0xFFFF or (0x2600 <= cp <= 0x27BF) or cp in (0x200D, 0xFE0E, 0xFE0F):
            continue
        cleaned.append(ch)
    return re.sub(r"\s+", " ", "".join(cleaned)).strip()


class WaveWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(50, 20)
        self.phase = 0.0
        self._color = QColor(ACCENT)
        self._animated = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_wave)

    def start(self, color: str | QColor = ACCENT, animated: bool = True):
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

    def stop(self):
        self._animated = False
        self.timer.stop()
        self.hide()

    def update_wave(self):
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


class Notch(QMainWindow):
    def __init__(self):
        super().__init__()
        self.expanded = False
        self._tts_active = False
        self._current_session_file = None
        self._pending_prompt: str | None = None
        self._collapsed_status = ""
        self._expanded_status = ""

        self._settings = QSettings("Notch", "Notch")
        provider_id = self._settings.value("provider", "groq", type=str)
        if provider_id not in PROVIDERS:
            provider_id = "groq"
        model = self._preferred_model(provider_id)
        logger.info("Initializing Notch UI (provider=%s, model=%s)", provider_id, model)

        self.agent = AgentManager(client=LLMClient(provider_id, model))
        self.agent.chunk.connect(self._on_chunk)
        self.agent.history_updated.connect(self._on_history_updated)
        self.agent.finished_ok.connect(self._on_done)
        self.agent.finished_incomplete.connect(self._on_incomplete)
        self.agent.failed.connect(self._on_error)
        self.agent.status_updated.connect(self._on_status_updated)
        self.agent.approval_requested.connect(self._on_approval_requested)
        self.agent.finished.connect(self._on_agent_thread_finished)

        self._status_dismiss_timer = QTimer(self)
        self._status_dismiss_timer.setSingleShot(True)
        self._status_dismiss_timer.timeout.connect(self._dismiss_status)

        self.echo_ref = EchoReferenceBuffer()
        self.tts = TTSManager(echo_ref=self.echo_ref)
        self.tts.playback_started.connect(self._on_tts_started)
        self.tts.playback_finished.connect(self._on_tts_finished)

        self.voice = VoiceTranscriber(
            echo_ref=self.echo_ref,
            is_tts_active_fn=lambda: self._tts_active,
            is_agent_busy_fn=lambda: self.agent.isRunning(),
        )
        self.voice.transcription_ready.connect(self._on_transcription_ready)
        self.voice.barge_in_detected.connect(self._on_barge_in_detected)
        self.voice.mic_state_changed.connect(self._on_mic_state_changed)
        self.voice.status_changed.connect(self._on_voice_status)

        self._build_ui()
        self._update_collapsed_state(animated=False)

        self.hotkeys = HotkeyThread()
        self.hotkeys.toggle.connect(self.toggle)
        self.hotkeys.toggle_voice.connect(self.toggle_mic)
        self.hotkeys.start()

        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.applicationStateChanged.connect(self._on_app_state_changed)

    def _on_app_state_changed(self, state):
        if state != Qt.ApplicationState.ApplicationActive and self.expanded:
            self.collapse()

    # ---- UI ------------------------------------------------------------
    def _build_ui(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(16, 12, 16, 16)
        self.setCentralWidget(outer)

        self.panel = QFrame()
        self.panel.setObjectName("MainPanel")
        self._update_panel_style(_collapsed_radius())

        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 120))
        self.panel.setGraphicsEffect(shadow)
        outer_layout.addWidget(self.panel)

        self._panel_layout = QVBoxLayout(self.panel)
        layout = self._panel_layout
        layout.setContentsMargins(16, 3, 16, 3)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 4, 0)

        self.notch_label = QLabel("NotchAI")
        self.notch_label.setStyleSheet(
            f"QLabel {{ color: {TEXT}; font: 800 12px {FONT}; letter-spacing: 1px; background: transparent; border: none; }}"
        )
        self.notch_label.hide()
        header.addWidget(self.notch_label)
        header.addStretch()

        # Shown only in collapsed view as a single activity word (e.g. Thinking, Clicking).
        self.status_label = QLabel("")
        self.status_label.setStyleSheet(
            f"QLabel {{ color: {MUTED}; font: 800 12px {FONT}; letter-spacing: 1.5px; background: transparent; border: none; }}"
        )
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.hide()
        header.addWidget(self.status_label)

        self.wave_widget = WaveWidget()
        self.wave_widget.hide()
        header.addWidget(self.wave_widget)
        header.addStretch()

        self.new_chat_btn = QPushButton("+")
        self.new_chat_btn.setFixedSize(20, 20)
        self.new_chat_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {MUTED}; border: none; font-size: 20px; margin-bottom: 2px; }} "
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        self.new_chat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_chat_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.new_chat_btn.clicked.connect(self.start_new_chat)
        self.new_chat_btn.hide()
        header.addWidget(self.new_chat_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setFixedSize(24, 24)
        self.settings_btn.setToolTip("Settings")
        self.settings_btn.setAccessibleName("Settings")
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {MUTED}; border: none; font: 17px 'Segoe UI Symbol'; }} "
            f"QPushButton:hover, QPushButton:focus {{ color: {TEXT}; }}"
        )
        self.settings_btn.clicked.connect(self._toggle_settings)
        self.settings_btn.hide()
        header.addWidget(self.settings_btn)

        layout.addLayout(header)

        self.pages = QStackedWidget()
        self.pages.hide()
        layout.addWidget(self.pages, 1)

        self.chat_page = QWidget()
        self.pages.addWidget(self.chat_page)
        chat_layout = QVBoxLayout(self.chat_page)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(10)

        self.chat = QTextBrowser()
        self.chat.setStyleSheet(f"""
            QTextBrowser {{
                background: transparent;
                border: none;
                font: 14px {FONT};
                color: {TEXT};
            }}
            QScrollBar:vertical {{ width: 4px; background: transparent; border: none; }}
            QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 0.15); border-radius: 2px; min-height: 20px; }}
            QScrollBar::handle:vertical:hover {{ background: rgba(255, 255, 255, 0.3); }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ border: none; background: none; height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
        """)
        self.chat.setOpenLinks(False)
        chat_layout.addWidget(self.chat, 1)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_label.setStyleSheet(f"color: {ERROR_COLOR}; font: 11px {FONT}; background: transparent;")
        self.error_label.hide()
        chat_layout.addWidget(self.error_label)

        # Inline Guarded Action approval bar
        self.approval_bar = QFrame()
        self.approval_bar.setStyleSheet(
            f"QFrame {{ background-color: #1D1D20; border: 1px solid {BORDER}; border-radius: 12px; }}"
        )
        approval_layout = QHBoxLayout(self.approval_bar)
        approval_layout.setContentsMargins(10, 6, 10, 6)
        approval_layout.setSpacing(8)

        self.approval_label = QLabel("")
        self.approval_label.setWordWrap(True)
        self.approval_label.setStyleSheet(f"color: {TEXT}; font: 12px {FONT}; border: none; background: transparent;")
        approval_layout.addWidget(self.approval_label, 1)

        self.approve_btn = QPushButton("Approve")
        self.approve_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.approve_btn.setStyleSheet(
            f"QPushButton {{ background-color: {ACCENT}; color: #000000; border: none; border-radius: 8px; padding: 5px 12px; font: 600 12px {FONT}; }}"
            "QPushButton:hover { background-color: #33FF99; }"
        )
        self.approve_btn.clicked.connect(lambda: self._resolve_approval(True))
        approval_layout.addWidget(self.approve_btn)

        self.cancel_approval_btn = QPushButton("Cancel")
        self.cancel_approval_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_approval_btn.setStyleSheet(
            f"QPushButton {{ background-color: #2A2A2D; color: {TEXT}; border: none; border-radius: 8px; padding: 5px 12px; font: 600 12px {FONT}; }}"
            f"QPushButton:hover {{ background-color: {ERROR_COLOR}; color: #FFFFFF; }}"
        )
        self.cancel_approval_btn.clicked.connect(lambda: self._resolve_approval(False))
        approval_layout.addWidget(self.cancel_approval_btn)

        self.approval_bar.hide()
        chat_layout.addWidget(self.approval_bar)

        self.input = QLineEdit()
        self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self.input.setFixedHeight(44)
        self.input.setStyleSheet(f"""
            QLineEdit {{
                background-color: #1A1A1C;
                color: {TEXT};
                border-radius: 22px;
                padding: 0 20px;
                border: 1px solid {BORDER};
                font: 14px {FONT};
            }}
            QLineEdit:focus {{
                border: 1px solid #45454A;
                background-color: #1E1E20;
            }}
        """)
        self.input.returnPressed.connect(self.send)

        self.ptt_btn = QPushButton("🎙")
        self.ptt_btn.setFixedSize(44, 44)
        self.ptt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ptt_btn.setStyleSheet(_build_ptt_button_style(active=False))
        self.ptt_btn.mousePressEvent = self._on_ptt_press

        input_layout = QHBoxLayout()
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(8)
        input_layout.addWidget(self.input)
        input_layout.addWidget(self.ptt_btn)
        chat_layout.addLayout(input_layout)

        self._build_settings_page()

    def _build_settings_page(self):
        self.settings_page = QWidget()
        self.settings_page.setStyleSheet(f"""
            QLabel {{ color: {TEXT}; font: 13px {FONT}; }}
            QLabel#SettingsTitle {{ font: 600 21px {FONT}; }}
            QLabel#SettingsHint {{ color: #A0A0A4; }}
            QComboBox, QPushButton {{
                background-color: #1A1A1C;
                color: {TEXT};
                border: 1px solid {BORDER};
                border-radius: 12px;
                padding: 0 12px;
                min-height: 38px;
                font: 14px {FONT};
            }}
            QComboBox:hover, QComboBox:focus, QPushButton:hover, QPushButton:focus {{ border-color: #45454A; }}
            QComboBox::drop-down {{ border: none; width: 26px; }}
            QComboBox QAbstractItemView {{
                background-color: #1E1E20;
                color: {TEXT};
                border: 1px solid {BORDER};
                selection-background-color: #343438;
                selection-color: {TEXT};
                outline: none;
            }}
            QComboBox QLineEdit {{ color: {TEXT}; background: transparent; border: none; }}
            QPushButton#ApplySettings {{ color: {ACCENT}; font-weight: 600; }}
            QPushButton#ApplySettings:disabled {{ color: {MUTED}; }}
        """)
        layout = QVBoxLayout(self.settings_page)
        layout.setContentsMargins(4, 8, 4, 0)
        layout.setSpacing(6)

        title = QLabel("Settings")
        title.setObjectName("SettingsTitle")
        layout.addWidget(title)
        layout.addSpacing(4)

        self.provider_combo = QComboBox()
        for provider_id, provider in PROVIDERS.items():
            self.provider_combo.addItem(provider.name, provider_id)
        provider_label = QLabel("Provider")
        provider_label.setBuddy(self.provider_combo)
        self.provider_combo.setAccessibleName("Provider")
        layout.addWidget(provider_label)
        layout.addWidget(self.provider_combo)
        layout.addSpacing(2)

        self.model_combo = self._create_editable_model_combo("Choose or enter a model ID", "Model")
        model_label = QLabel("Model")
        model_label.setBuddy(self.model_combo)
        layout.addWidget(model_label)
        layout.addWidget(self.model_combo)
        layout.addSpacing(6)

        self.settings_hint = QLabel()
        self.settings_hint.setObjectName("SettingsHint")
        self.settings_hint.setWordWrap(True)
        layout.addWidget(self.settings_hint)
        layout.addStretch()

        buttons = QHBoxLayout()
        back_button = QPushButton("Back to chat")
        back_button.clicked.connect(self._show_chat)
        buttons.addWidget(back_button)
        buttons.addStretch()
        self.apply_settings_btn = QPushButton("Apply")
        self.apply_settings_btn.setObjectName("ApplySettings")
        self.apply_settings_btn.clicked.connect(self._apply_model_settings)
        buttons.addWidget(self.apply_settings_btn)
        layout.addLayout(buttons)

        self.provider_combo.currentIndexChanged.connect(self._update_model_choices)
        self.model_combo.currentTextChanged.connect(self._update_settings_status)
        self.pages.addWidget(self.settings_page)

    @staticmethod
    def _create_editable_model_combo(placeholder: str, accessible_name: str) -> QComboBox:
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setAccessibleName(accessible_name)
        line_edit = combo.lineEdit()
        if line_edit is not None:
            line_edit.setPlaceholderText(placeholder)
        return combo

    def _preferred_model(self, provider_id: str) -> str:
        provider = PROVIDERS[provider_id]
        return self._settings.value(f"models/{provider_id}", "", type=str).strip() or provider.configured_model()

    def _update_model_choices(self):
        provider_id = self.provider_combo.currentData()
        provider = PROVIDERS[provider_id]
        preferred = self._preferred_model(provider_id) or provider.models[0]
        choices = (preferred, provider.configured_model(), *provider.models)
        models = list(dict.fromkeys(model for model in choices if model))
        self.model_combo.clear()
        self.model_combo.addItems(models)
        self._update_settings_status()

    def _update_settings_status(self):
        provider = PROVIDERS[self.provider_combo.currentData()]
        has_key = bool(provider.api_key())
        has_model = bool(self.model_combo.currentText().strip())
        busy = self.agent.isRunning() or self._pending_prompt is not None
        if not has_key:
            message = f"Set {provider.key_variable} in .env and restart Notch to use {provider.name}."
        elif busy:
            message = "Wait for the current reply to finish before changing models."
        else:
            message = "Choose a model or enter a model ID with tool calling support (vision-capable recommended)."
        self.settings_hint.setText(message)
        self.apply_settings_btn.setEnabled(has_key and has_model and not busy)

    def _toggle_settings(self):
        if self.pages.currentWidget() is self.settings_page:
            self._show_chat()
            return
        self.provider_combo.setCurrentIndex(self.provider_combo.findData(self.agent.client.provider_id))
        self._update_model_choices()
        self.pages.setCurrentWidget(self.settings_page)
        self.provider_combo.setFocus()

    def _show_chat(self):
        self.pages.setCurrentWidget(self.chat_page)
        self.input.setFocus()

    def _apply_model_settings(self):
        self._update_settings_status()
        if not self.apply_settings_btn.isEnabled():
            return
        provider_id = self.provider_combo.currentData()
        model = self.model_combo.currentText().strip()
        if not self.agent.set_model_client(LLMClient(provider_id, model)):
            self._update_settings_status()
            return
        self._settings.setValue(f"models/{provider_id}", model)
        self._settings.setValue("provider", provider_id)
        self._settings.sync()
        self.error_label.hide()
        self._show_chat()

    def _screen_geometry(self) -> QRect | None:
        primary = QApplication.primaryScreen()
        return primary.geometry() if primary is not None else None

    def _place(self, w, h):
        screen = self._screen_geometry()
        if screen is None:
            return
        self.setGeometry((screen.width() - w) // 2, NOTCH_TOP_MARGIN, w, h)

    # ---- Cancellation & lifecycle -------------------------------------
    def _cancel_active_turn(self):
        self.agent.is_cancelled = True
        self.tts.stop()
        self._dismiss_status()

    # ---- Expand / Collapse ---------------------------------------------
    def toggle(self):
        if not self.isVisible():
            self.show()
        self.expand() if not self.expanded else self.collapse()

    def expand(self):
        self.expanded = True
        self.status_label.hide()
        self._sync_activity_indicator()
        self._update_panel_style(22)
        self._panel_layout.setContentsMargins(16, 12, 16, 16)
        self.pages.show()
        self.new_chat_btn.show()
        self.settings_btn.show()
        self.notch_label.show()
        self.input.setPlaceholderText(self._expanded_status or INPUT_PLACEHOLDER)
        self._render()
        self._animate(*EXPANDED_SIZE)
        self._grab_focus()

    def collapse(self):
        self.expanded = False
        self._sync_activity_indicator()
        self._update_panel_style(_collapsed_radius())
        self._panel_layout.setContentsMargins(16, 3, 16, 3)
        self.pages.hide()
        self.pages.setCurrentWidget(self.chat_page)
        self.notch_label.hide()
        self.new_chat_btn.hide()
        self.settings_btn.hide()
        self._update_collapsed_state()

    def _update_collapsed_state(self, animated=True):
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

    def _animate(self, w, h):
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

    def _grab_focus(self):
        self.raise_()
        self.activateWindow()
        _steal_windows_focus(int(self.winId()))
        self.input.setFocus()
        QTimer.singleShot(50, self.input.setFocus)

    def keyPressEvent(self, a0: QKeyEvent | None) -> None:
        if a0 is not None and a0.key() == Qt.Key.Key_Escape and self.expanded:
            if self.pages.currentWidget() is self.settings_page:
                self._show_chat()
            else:
                self.collapse()
        else:
            super().keyPressEvent(a0)

    # ---- Voice / Mic ---------------------------------------------------
    def _is_mic_enabled(self) -> bool:
        return getattr(self.voice, "mic_enabled", False) is True

    def _mic_state(self) -> str:
        state = getattr(self.voice, "mic_state", "off")
        return state if isinstance(state, str) else "off"

    def _on_ptt_press(self, e: QMouseEvent | None) -> None:
        if e is not None and e.button() == Qt.MouseButton.LeftButton:
            self.toggle_mic()

    def toggle_mic(self):
        logger.info("Mic toggled (was_enabled=%s)", self._is_mic_enabled())
        self.voice.toggle_mic()
        self._update_ptt_button_style()
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def toggle_voice_recording(self):
        self.toggle_mic()

    def _on_barge_in_detected(self):
        self.tts.stop()

    def _on_mic_state_changed(self, _state: str):
        self._update_ptt_button_style()
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_transcription_ready(self, text):
        if _is_stop_phrase(text):
            self._pending_prompt = None
            self.approval_bar.hide()
            self._cancel_active_turn()
            if not self.input.isEnabled():
                self.input.setDisabled(False)
                self.input.setPlaceholderText(INPUT_PLACEHOLDER)
            self._sync_mic_status_label()
            self._sync_activity_indicator()
            self._update_collapsed_state()
            return
        self.tts.stop()
        self.input.setText(text)
        self.send()

    def _on_voice_status(self, status):
        if status in ("Audio Error", "Error loading model"):
            self.error_label.setText(status)
            self.error_label.show()
        elif status == "Ready" and self.error_label.text() in ("Audio Error", "Error loading model"):
            self.error_label.clear()
            self.error_label.hide()
        self._update_ptt_button_style()
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _sync_mic_status_label(self):
        if self._tts_active:
            self._status_dismiss_timer.stop()
            self._collapsed_status = ""
            self.status_label.setText("")
            self.status_label.hide()
            return
        if not self.agent.isRunning() and not self._status_dismiss_timer.isActive() and not self.agent.has_pending_approval():
            self._collapsed_status = ""
            self.status_label.setText("")
            self.status_label.hide()

    def _on_tts_started(self):
        self._tts_active = True
        self._status_dismiss_timer.stop()
        self._collapsed_status = ""
        self.status_label.setText("")
        self.status_label.hide()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_tts_finished(self):
        self._tts_active = False
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _sync_activity_indicator(self):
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

    def _update_ptt_button_style(self):
        self.ptt_btn.setStyleSheet(_build_ptt_button_style(active=self._is_mic_enabled()))

    # ---- Chat & Status -------------------------------------------------
    def start_new_chat(self):
        self._show_chat()
        self._pending_prompt = None
        self.approval_bar.hide()
        self._cancel_active_turn()
        if self.agent.isRunning():
            self.agent.wait(1500)
        self.save_conversation()
        session_snapshot = [dict(m) for m in getattr(self.agent, "session_history", self.agent.history)]
        self._current_session_file = None
        self.agent.clear_history()
        self.chat.clear()
        self._dismiss_status()
        self.input.setDisabled(False)
        self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        if session_snapshot and hasattr(self.agent, "update_memory_from_session"):
            self.agent.update_memory_from_session(session_snapshot, background=True)

    def save_conversation(self):
        saved_path = self.agent.save_transcript(self._current_session_file)
        if saved_path:
            self._current_session_file = saved_path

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

    def _on_approval_requested(self, payload: dict) -> None:
        if not payload:
            self.approval_bar.hide()
            return
        summary = str(payload.get("summary") or "Confirm this action").strip()
        self.approval_label.setText(f"Confirm: {summary}")
        self.approval_bar.show()

    def _resolve_approval(self, approved: bool) -> None:
        if self.agent.isRunning():
            return
        self.tts.stop()
        self.approval_bar.hide()
        self.error_label.clear()
        self.error_label.hide()
        self.input.setDisabled(True)
        status = ("Running approved action...", "Running") if approved else ("Cancelling...", "Cancelling")
        self._apply_status(*status)
        self.agent.submit_approval(approved)
        self.agent.is_cancelled = False
        self.agent.start()
        self._update_settings_status()

    def send(self):
        text = self.input.text().strip()
        if not text:
            return
        self.tts.stop()
        self.error_label.clear()
        self.error_label.hide()
        self.approval_bar.hide()
        self._status_dismiss_timer.stop()
        self.input.clear()
        self.input.setDisabled(True)
        self._apply_status("Thinking...", "Thinking")

        if self.agent.isRunning():
            self.agent.is_cancelled = True
            if not self.agent.wait(500):
                self._pending_prompt = text
                return

        self._start_agent_turn(text)

    def _start_agent_turn(self, text: str):
        self.agent.add_user_message(text)
        self.agent.is_cancelled = False
        self.agent.start()
        self._update_settings_status()

    def _on_agent_thread_finished(self):
        pending = self._pending_prompt
        self._pending_prompt = None
        if pending:
            self._start_agent_turn(pending)
            return
        if not self.input.isEnabled():
            self.input.setDisabled(False)
            if not self._expanded_status:
                self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self._update_settings_status()

    def _on_chunk(self, _chunk):
        self._render()

    def _on_history_updated(self, _history):
        self._render()

    def _on_status_updated(self, expanded_text: str, collapsed_word: str):
        if not expanded_text and not collapsed_word:
            self._dismiss_status()
            return
        clean_expanded = strip_emojis(expanded_text)
        clean_collapsed = strip_emojis(collapsed_word)
        if clean_collapsed.lower() in ("done", "completed", "complete", "finished"):
            self._transition_status_done(clean_collapsed)
            return
        self._status_dismiss_timer.stop()
        self._apply_status(clean_expanded, clean_collapsed)

    def _transition_status_done(self, word: str = "Done"):
        clean = strip_emojis(word) or "Done"
        self._apply_status(clean, clean)
        self._status_dismiss_timer.stop()
        self._status_dismiss_timer.start(1200)

    def _dismiss_status(self):
        self._status_dismiss_timer.stop()
        self._expanded_status = ""
        self._collapsed_status = ""
        self.status_label.setText("")
        self.status_label.hide()
        if self.input.isEnabled():
            self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_done(self, success: bool = True):
        self.input.setDisabled(False)
        tts_content = ""
        if self.agent.history and self.agent.history[-1]["role"] == "assistant":
            tts_content = (self.agent.history[-1].get("content") or "").strip()

        if self.agent.has_pending_approval():
            self._apply_status("Waiting for approval...", "Waiting")
        elif success:
            if self._is_mic_enabled():
                self._dismiss_status()
            else:
                self._transition_status_done("Done")
        else:
            self._dismiss_status()

        self._update_collapsed_state()
        self.input.setFocus()
        self.save_conversation()
        if tts_content:
            self.tts.speak(tts_content)

    def _on_error(self, msg):
        logger.error("Agent error: %s", msg)
        self._dismiss_status()
        self.error_label.setText(msg)
        self.error_label.show()
        self._on_done(success=False)

    def _on_incomplete(self):
        self._on_done(success=False)

    def _render(self):
        blocks = []
        messages = getattr(self.agent, "session_history", self.agent.history)

        for msg in messages:
            role = msg.get("role")
            if role not in ("user", "assistant") or msg.get("_ephemeral_image"):
                continue

            is_user = role == "user"
            content_str = str(msg.get("content") or "")
            body = html.escape(content_str).replace("\n", "<br>")

            if not is_user and msg.get("tool_calls"):
                lines = [body] if body else []
                for call in msg.get("tool_calls") or []:
                    fn = call.get("function", {})
                    fn_name = str(fn.get("name") or "")
                    try:
                        c_args = json.loads(fn.get("arguments") or "{}")
                        if not isinstance(c_args, dict):
                            c_args = {}
                    except Exception:
                        c_args = {}
                    expanded_label, _ = format_tool_status(fn_name, c_args)
                    lines.append(f'<span style="color: {MUTED}; font-size: 12px;"><i>{html.escape(expanded_label)}</i></span>')
                body = "<br>".join(lines)

            if not is_user and not body.strip():
                continue

            if is_user:
                blocks.append(
                    f'<div style="margin-bottom: 12px; text-align: right;">'
                    f'<span style="color: {MUTED}; font-size: 10px; font-weight: 700; letter-spacing: 1px;">{SPEAKER_USER}</span><br>'
                    f'<span style="color: #FFFFFF; font-size: 14px;">{body}</span>'
                    f'</div>'
                )
            else:
                blocks.append(
                    f'<div style="margin-bottom: 16px;">'
                    f'<span style="color: {ACCENT}; font-size: 10px; font-weight: 700; letter-spacing: 1px;">{SPEAKER_ASSISTANT}</span><br>'
                    f'<span style="color: {TEXT}; font-size: 14px; line-height: 1.6;">{body}</span>'
                    f'</div>'
                )

        self.chat.setHtml("".join(blocks))
        sb = self.chat.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        logger.info("Closing Notch application")
        self._pending_prompt = None
        self.agent.is_cancelled = True
        self.voice.shutdown()
        self.tts.shutdown()
        self.hotkeys.stop()
        self.hotkeys.wait(1000)
        if self.agent.isRunning():
            self.agent.wait(1500)
        self.save_conversation()
        if hasattr(self.agent, "update_memory_from_session"):
            self.agent.update_memory_from_session(background=True)
        if hasattr(self.agent, "wait_for_memory_updates"):
            self.agent.wait_for_memory_updates(timeout=3.0)
        super().closeEvent(a0)
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _update_panel_style(self, radius):
        self.panel.setStyleSheet(f"""
            QFrame#MainPanel {{
                background-color: {BG};
                border: 1px solid {BORDER};
                border-radius: {radius}px;
            }}
        """)
