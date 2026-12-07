import html
import json
import math
import re
import unicodedata

from PyQt6.QtCore import Qt, QPropertyAnimation, QRect, QRectF, QEasingCurve, QTimer
from PyQt6.QtGui import QColor, QMouseEvent, QPainter
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QTextBrowser, QLabel, QFrame, QGraphicsDropShadowEffect,
    QPushButton,
)

from agent.agent import AgentManager
from agent.tools import (
    TOOL_CAPTURE_SCREEN,
    TOOL_EXECUTE_ACTIONS,
    TOOL_READ_SCREEN_OCR,
    TOOL_READ_WORKFLOW,
)
from automation.action_controller import ActionController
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
    "stop",
    "cancel",
    "never mind",
    "nevermind",
    "shut up",
    "be quiet",
    "quiet",
    "stop talking",
    "abort",
    "halt",
    "notch stop",
    "stop notch",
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
    """Removes all emojis and pictographs to guarantee strictly zero emojis."""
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
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_wave)

    def start(self):
        self.phase = 0.0
        self.timer.start(16)
        self.show()

    def stop(self):
        self.timer.stop()
        self.hide()

    def update_wave(self):
        self.phase += 0.08
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        num_bars = 5
        bar_width = 4.0
        spacing = 2.0
        total_width = num_bars * bar_width + (num_bars - 1) * spacing
        start_x = (self.width() - total_width) / 2.0

        accent = QColor(ACCENT)

        for i in range(num_bars):
            t = self.phase
            p = i * 0.8

            v1 = math.sin(t * 1.5 + p)
            v2 = math.sin(t * 0.7 - p * 1.2)
            v3 = math.sin(t * 2.2 + p * 0.5)

            val = (v1 + v2 + v3) / 3.0
            val = (val + 1.0) / 2.0
            val = math.pow(val, 1.2)

            dist = abs(i - (num_bars - 1) / 2.0)
            max_h = 16.0 - (dist * 3.5)
            min_h = 4.0

            h = min_h + val * (max_h - min_h)
            y = (self.height() - h) / 2.0
            x = start_x + i * (bar_width + spacing)

            opacity = int(140 + (val * 115))

            glow = QColor(accent)
            glow.setAlpha(int(opacity * 0.3))
            painter.setBrush(glow)
            painter.drawRoundedRect(QRectF(x - 1, y - 1, bar_width + 2, h + 2), (bar_width + 2) / 2.0, (bar_width + 2) / 2.0)

            core = QColor(accent)
            core.setAlpha(opacity)
            painter.setBrush(core)
            painter.drawRoundedRect(QRectF(x, y, bar_width, h), bar_width / 2.0, bar_width / 2.0)


class Notch(QMainWindow):
    def __init__(self):
        super().__init__()
        self.expanded = False
        self._tts_active = False
        self._current_session_file = None
        self._pending_prompt: str | None = None

        self.action_controller = ActionController()
        self.action_controller.start()

        self.agent = AgentManager(self.action_controller)
        self.agent.chunk.connect(self._on_chunk)
        self.agent.history_updated.connect(self._on_history_updated)
        self.agent.finished_ok.connect(self._on_done)
        self.agent.failed.connect(self._on_error)
        self.agent.status_updated.connect(self._on_status_updated)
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
        if app is not None:
            app.applicationStateChanged.connect(self._on_app_state_changed)

    def _on_app_state_changed(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            if self.expanded:
                self.collapse()

    # ---- UI ------------------------------------------------------------
    def _build_ui(self):
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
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

        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(16, 3, 16, 3)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 4, 0)

        self.notch_label = QLabel("NotchAI")
        self.notch_label.setStyleSheet(f"QLabel {{ color: {TEXT}; font: 800 12px {FONT}; letter-spacing: 1px; background-color: transparent; border: none; outline: none; }}")
        self.notch_label.hide()
        header.addWidget(self.notch_label)

        header.addStretch()

        self.status_label = QLabel("")
        self.status_label.setStyleSheet(f"QLabel {{ color: {MUTED}; font: 800 12px {FONT}; letter-spacing: 1.5px; background-color: transparent; border: none; outline: none; }}")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.hide()
        header.addWidget(self.status_label)

        self.wave_widget = WaveWidget()
        self.wave_widget.hide()
        header.addWidget(self.wave_widget)

        header.addStretch()

        self.new_chat_btn = QPushButton("+")
        self.new_chat_btn.setFixedSize(20, 20)
        self.new_chat_btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {MUTED}; border: none; font-size: 20px; font-weight: normal; margin-bottom: 2px; }} QPushButton:hover {{ color: {TEXT}; }}")
        self.new_chat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_chat_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.new_chat_btn.clicked.connect(self.start_new_chat)
        self.new_chat_btn.hide()
        header.addWidget(self.new_chat_btn)

        header.addSpacing(4)

        layout.addLayout(header)

        self.chat = QTextBrowser()
        self.chat.setStyleSheet(f"""
            QTextBrowser {{
                background: transparent;
                border: none;
                font: 14px {FONT};
                color: {TEXT};
            }}
            QScrollBar:vertical {{
                width: 4px;
                background: transparent;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: rgba(255, 255, 255, 0.15);
                border-radius: 2px;
                min-height: 20px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: rgba(255, 255, 255, 0.3);
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                border: none;
                background: none;
                height: 0;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: none;
            }}
        """)
        self.chat.setOpenLinks(False)
        self.chat.hide()
        layout.addWidget(self.chat)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_label.setStyleSheet(f"color: {ERROR_COLOR}; font: 11px {FONT}; background: transparent;")
        self.error_label.hide()
        layout.addWidget(self.error_label)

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

        self.input.hide()
        self.ptt_btn.hide()

        input_layout = QHBoxLayout()
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(8)
        input_layout.addWidget(self.input)
        input_layout.addWidget(self.ptt_btn)

        layout.addLayout(input_layout)

    def _place(self, w, h):
        screen = QApplication.primaryScreen().geometry()
        self.setGeometry((screen.width() - w) // 2, NOTCH_TOP_MARGIN, w, h)

    # ---- Cancellation & lifecycle -------------------------------------
    def _cancel_active_turn(self):
        self.agent.is_cancelled = True
        self.tts.stop()
        self._dismiss_status()

    # ---- expand / collapse ----------------------------------------------
    def toggle(self):
        if not self.isVisible():
            self.show()
        self.expand() if not self.expanded else self.collapse()

    def expand(self):
        self.expanded = True
        self._sync_activity_indicator()
        self._update_panel_style(22)
        self.panel.layout().setContentsMargins(16, 12, 16, 16)
        self.chat.show()
        self.input.show()
        self.ptt_btn.show()
        self.new_chat_btn.show()
        self.notch_label.show()
        if self.status_label.text():
            self.status_label.show()
        self._render()
        self._animate(*EXPANDED_SIZE)
        self._grab_focus()

    def collapse(self):
        self.expanded = False
        self._sync_activity_indicator()
        self._update_panel_style(_collapsed_radius())
        self.panel.layout().setContentsMargins(16, 3, 16, 3)
        self.chat.hide()
        self.input.hide()
        self.ptt_btn.hide()
        self.notch_label.hide()
        self.new_chat_btn.hide()
        self._update_collapsed_state()

    def _update_collapsed_state(self, animated=True):
        if self.expanded:
            return

        is_active = False
        if self.status_label.text():
            self.status_label.show()
            is_active = True
        else:
            self.status_label.hide()

        if hasattr(self, "wave_widget") and not self.wave_widget.isHidden():
            is_active = True

        w = COLLAPSED_ACTIVE_WIDTH if is_active else COLLAPSED_IDLE_WIDTH
        if is_active and self.status_label.text():
            text_w = self.status_label.fontMetrics().horizontalAdvance(self.status_label.text())
            w = max(w, text_w + 60)

        current = self.geometry()
        if current.width() == w and current.height() == COLLAPSED_HEIGHT:
            return

        if animated:
            self._animate(w, COLLAPSED_HEIGHT)
        else:
            self._place(w, COLLAPSED_HEIGHT)

    def _animate(self, w, h):
        screen = QApplication.primaryScreen().geometry()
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

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.expanded:
            self.collapse()
        else:
            super().keyPressEvent(event)

    def _is_mic_enabled(self) -> bool:
        return getattr(self.voice, "mic_enabled", False) is True

    def _mic_state(self) -> str:
        state = getattr(self.voice, "mic_state", "off")
        return state if isinstance(state, str) else "off"

    def _on_ptt_press(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_mic()

    def toggle_mic(self):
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
            self.status_label.setText("")
            self.status_label.hide()
            return

        if self._is_mic_enabled():
            if self._mic_state() == "listening":
                self._status_dismiss_timer.stop()
                self.status_label.setText("Listening")
                self.status_label.show()
                return
            if self.agent.isRunning():
                return
            self._status_dismiss_timer.stop()
            self.status_label.setText("Idle")
            self.status_label.show()
            return

        if not self.agent.isRunning() and not self._status_dismiss_timer.isActive():
            self.status_label.setText("")
            self.status_label.hide()

    def _on_tts_started(self):
        self._tts_active = True
        self._status_dismiss_timer.stop()
        self.status_label.setText("")
        self.status_label.hide()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_tts_finished(self):
        self._tts_active = False
        self._sync_activity_indicator()
        self._sync_mic_status_label()
        self._update_collapsed_state()

    def _sync_activity_indicator(self):
        active = self._tts_active
        if active and not self.expanded:
            if not self.wave_widget.timer.isActive():
                self.wave_widget.start()
            else:
                self.wave_widget.show()
        else:
            self.wave_widget.stop()

    def _update_ptt_button_style(self):
        self.ptt_btn.setStyleSheet(_build_ptt_button_style(active=self._is_mic_enabled()))

    # ---- chat -------------------------------------------------------------
    def start_new_chat(self):
        self._pending_prompt = None
        self._cancel_active_turn()
        if self.agent.isRunning():
            self.agent.wait(1500)
        self.save_conversation()
        session_snapshot = [dict(m) for m in getattr(self.agent, "session_history", self.agent.history)]
        self._current_session_file = None
        self.agent.clear_history()
        self.chat.clear()
        self.status_label.setText("")
        self._dismiss_status()
        self._update_collapsed_state()
        self.input.setDisabled(False)
        self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        if session_snapshot and hasattr(self.agent, "update_memory_from_session"):
            self.agent.update_memory_from_session(session_snapshot, background=True)

    def save_conversation(self):
        saved_path = self.agent.save_transcript(self._current_session_file)
        if saved_path:
            self._current_session_file = saved_path

    def send(self):
        text = self.input.text().strip()
        if not text:
            return
        self.tts.stop()
        self.error_label.clear()
        self.error_label.hide()
        self._dismiss_status()
        self.input.clear()
        self.input.setDisabled(True)
        self.input.setPlaceholderText("Thinking")
        self.status_label.setText("Thinking")
        self._update_collapsed_state()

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

    def _on_agent_thread_finished(self):
        pending = self._pending_prompt
        self._pending_prompt = None
        if pending:
            self._start_agent_turn(pending)
            return
        if not self.input.isEnabled():
            self.input.setDisabled(False)
            self.input.setPlaceholderText(INPUT_PLACEHOLDER)

    def _on_chunk(self, _chunk):
        self._render()

    def _on_history_updated(self, _history):
        self._render()

    def _on_status_updated(self, text: str):
        if not text:
            self._dismiss_status()
            return

        clean = strip_emojis(text)
        if not clean:
            self._dismiss_status()
            return

        if clean.lower() in ("done", "completed", "complete", "finished"):
            self._transition_status_done(clean)
            return

        self._status_dismiss_timer.stop()
        self.status_label.setText(clean)
        self.status_label.show()
        self.input.setPlaceholderText(clean)
        self._update_collapsed_state()

    def _transition_status_done(self, text: str = "Done"):
        clean = strip_emojis(text) or "Done"
        self.status_label.setText(clean)
        self.status_label.show()
        self.input.setPlaceholderText(clean)
        self._update_collapsed_state()
        self._status_dismiss_timer.stop()
        self._status_dismiss_timer.start(1200)

    def _dismiss_status(self):
        self._status_dismiss_timer.stop()
        if self._is_mic_enabled() and not self._tts_active:
            label = "Listening" if self._mic_state() == "listening" else "Idle"
            self.status_label.setText(label)
            self.status_label.show()
        else:
            self.status_label.setText("")
            self.status_label.hide()
        if self.input.isEnabled():
            self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self._update_collapsed_state()

    def _on_done(self, success: bool = True):
        self.input.setDisabled(False)
        self.input.setPlaceholderText(INPUT_PLACEHOLDER)

        tts_content = ""
        if self.agent.history and self.agent.history[-1]["role"] == "assistant":
            tts_content = (self.agent.history[-1].get("content") or "").strip()

        if success:
            if self._is_mic_enabled():
                self._sync_mic_status_label()
            else:
                self._transition_status_done("Done")
        else:
            if self._is_mic_enabled():
                self._sync_mic_status_label()
            else:
                self.status_label.setText("")
        self._update_collapsed_state()
        self.input.setFocus()
        self.save_conversation()

        if tts_content:
            self.tts.speak(tts_content)

    def _on_error(self, msg):
        print(f"AGENT ERROR: {msg}")
        self._dismiss_status()
        self.error_label.setText(msg)
        self.error_label.show()
        self._on_done(success=False)

    def _render(self):
        blocks = []
        messages = getattr(self.agent, "session_history", self.agent.history)
        for msg in messages:
            if msg.get("role") not in ("user", "assistant"):
                continue
            is_user = msg["role"] == "user"
            content_str = str(msg.get("content") or "")
            body = html.escape(content_str).replace("\n", "<br>")

            if msg.get("tool_calls"):
                html_lines = []
                if body:
                    html_lines.append(body)
                for c in msg.get("tool_calls", []):
                    fn_name = str(c.get("function", {}).get("name", "") or "")
                    try:
                        args_str = c.get("function", {}).get("arguments", "{}")
                        c_args = json.loads(args_str)
                        if not isinstance(c_args, dict):
                            c_args = {}
                    except Exception:
                        c_args = {}

                    if fn_name == TOOL_EXECUTE_ACTIONS:
                        actions = c_args.get("actions", [])
                        if isinstance(actions, list):
                            for action in actions:
                                if not isinstance(action, dict):
                                    continue
                                action_name = str(action.get("action_name", "?") or "?")
                                raw_args = action.get("args", [])
                                action_args = raw_args if isinstance(raw_args, list) else []
                                target = str(action.get("target_app") or "")
                                target_str = f" → <i>{html.escape(target)}</i>" if target else ""
                                args_display = (
                                    html.escape(", ".join(str(a) for a in action_args))
                                    if action_args
                                    else "<i>no args</i>"
                                )
                                html_lines.append(
                                    f"<br><i>Executing:</i> <b>{html.escape(action_name)}</b>"
                                    f"({args_display}){target_str}"
                                )
                    elif fn_name == TOOL_READ_WORKFLOW:
                        wf_name = str(c_args.get("workflow_name", "") or "")
                        display_name = html.escape(wf_name) if wf_name else "guide"
                        html_lines.append(f"<br><i>Reading guide:</i> <b>{display_name}</b>")
                    elif fn_name == TOOL_READ_SCREEN_OCR:
                        target = str(c_args.get("target_app") or "active window")
                        html_lines.append(f"<br><i>Reading screen:</i> <b>{html.escape(target)}</b>")
                    elif fn_name == TOOL_CAPTURE_SCREEN:
                        target = str(c_args.get("target_app") or "active window")
                        html_lines.append(f"<br><i>Capturing screen:</i> <b>{html.escape(target)}</b>")
                    else:
                        html_lines.append(f"<br><i>Tool:</i> <b>{html.escape(fn_name)}</b>")

                body = "<br>".join(html_lines)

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
        sb.setValue(sb.maximum())

    def closeEvent(self, event):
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
        self.action_controller.stop()
        super().closeEvent(event)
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
