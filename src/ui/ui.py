import os
import html
import keyboard
import datetime
import json
import math
import re
import unicodedata
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QTextBrowser, QLabel, QFrame, QGraphicsDropShadowEffect,
    QPushButton,
)
from PyQt6.QtCore import Qt, QPropertyAnimation, QRect, QRectF, QEasingCurve, QTimer, QEvent
from PyQt6.QtGui import QColor, QMouseEvent, QPainter
from agent.agent import AgentManager
from automation.action_controller import ActionController
from utils.utils import HotkeyThread, _steal_windows_focus
from voice.transcriber import VoiceTranscriber
from voice.tts import TTSManager
from voice.wake_word import WakeWordListener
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

STATUS_PILL_ACTIVE_STYLE = f"""
    QLabel#StatusPill {{
        background-color: rgba(0, 255, 127, 0.08);
        color: {ACCENT};
        border: 1px solid rgba(0, 255, 127, 0.25);
        border-radius: 10px;
        padding: 2px 10px;
        font: 600 11px {FONT};
    }}
"""

STATUS_PILL_DONE_STYLE = f"""
    QLabel#StatusPill {{
        background-color: rgba(255, 255, 255, 0.04);
        color: {MUTED};
        border: 1px solid #2A2A2D;
        border-radius: 10px;
        padding: 2px 10px;
        font: 500 11px {FONT};
    }}
"""

def strip_emojis(text: str) -> str:
    """Removes all emojis and pictographs to guarantee strictly zero emojis."""
    cleaned = []
    for ch in text:
        cat = unicodedata.category(ch)
        cp = ord(ch)
        if cat in ('So', 'Sk') or cp > 0xFFFF or (0x2600 <= cp <= 0x27BF) or cp in (0x200D, 0xFE0E, 0xFE0F):
            continue
        cleaned.append(ch)
    return re.sub(r'\s+', ' ', ''.join(cleaned)).strip()


class WaveWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(50, 20)
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_wave)
        
    def start(self):
        self.phase = 0.0
        self.timer.start(16) # ~60 FPS for fluid Apple-like animation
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
            # Different phases and speeds for each bar for organic liquid motion
            p = i * 0.8
            
            v1 = math.sin(t * 1.5 + p)
            v2 = math.sin(t * 0.7 - p * 1.2)
            v3 = math.sin(t * 2.2 + p * 0.5)
            
            val = (v1 + v2 + v3) / 3.0 
            val = (val + 1.0) / 2.0 # Normalize to 0-1
            val = math.pow(val, 1.2) # Snappy ease
            
            # Envelope to ensure center bars are taller (Dynamic Island style)
            dist = abs(i - (num_bars - 1) / 2.0)
            max_h = 16.0 - (dist * 3.5)
            min_h = 4.0
            
            h = min_h + val * (max_h - min_h)
            y = (self.height() - h) / 2.0
            x = start_x + i * (bar_width + spacing)
            
            opacity = int(140 + (val * 115))
            
            # Subtle glow for premium feel
            glow = QColor(accent)
            glow.setAlpha(int(opacity * 0.3))
            painter.setBrush(glow)
            painter.drawRoundedRect(QRectF(x - 1, y - 1, bar_width + 2, h + 2), (bar_width + 2) / 2.0, (bar_width + 2) / 2.0)
            
            # Core bar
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
        
        self.action_controller = ActionController()
        self.action_controller.start()
        
        self.agent = AgentManager(self.action_controller)
        self.agent.chunk.connect(self._on_chunk)
        self.agent.history_updated.connect(self._on_history_updated)
        self.agent.finished_ok.connect(self._on_done)
        self.agent.failed.connect(self._on_error)
        self.agent.status_updated.connect(self._on_status_updated)
        
        self._status_dismiss_timer = QTimer(self)
        self._status_dismiss_timer.setSingleShot(True)
        self._status_dismiss_timer.timeout.connect(self._dismiss_status)
        
        self.voice = VoiceTranscriber()
        self.voice.transcription_ready.connect(self._on_transcription_ready)
        self.voice.status_changed.connect(self._on_voice_status)
        
        self.wake_word = WakeWordListener()
        self.wake_word.wake_word_detected.connect(self._on_wake_word_detected)
        self.wake_word.start_listening()
        
        self.tts = TTSManager()
        self.tts.playback_started.connect(self._on_tts_started)
        self.tts.playback_finished.connect(self._on_tts_finished)
        
        self._build_ui()
        self._update_collapsed_state(animated=False)

        self.hotkeys = HotkeyThread()
        self.hotkeys.toggle.connect(self.toggle)
        self.hotkeys.toggle_voice.connect(self.toggle_voice_recording)
        self.hotkeys.start()

        QApplication.instance().applicationStateChanged.connect(self._on_app_state_changed)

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
        self._update_panel_style(max(2, (COLLAPSED_HEIGHT - 28) // 2))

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

        self.title = QLabel("")
        self.title.setStyleSheet(f"QLabel {{ color: {MUTED}; font: 800 12px {FONT}; letter-spacing: 1.5px; background-color: transparent; border: none; outline: none; }}")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.hide()
        header.addWidget(self.title)

        self.wave_widget = WaveWidget()
        self.wave_widget.hide()
        header.addWidget(self.wave_widget)

        self.status_pill = QLabel("")
        self.status_pill.setObjectName("StatusPill")
        self.status_pill.setStyleSheet(STATUS_PILL_ACTIVE_STYLE)
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_pill.hide()
        header.addWidget(self.status_pill)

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
        self.input.setPlaceholderText("Ask me anything...")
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
        self.ptt_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #1A1A1C;
                color: {TEXT};
                border-radius: 22px;
                border: 1px solid {BORDER};
                font-size: 18px;
            }}
            QPushButton:hover {{ background-color: #252528; }}
            QPushButton:pressed {{ background-color: {ACCENT}; color: #000; }}
        """)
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
        self.setGeometry((screen.width() - w) // 2, 4, w, h)

    # ---- expand / collapse ----------------------------------------------
    def toggle(self):
        self.agent.is_cancelled = True
        self.tts.stop()
        self._dismiss_status()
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
        if hasattr(self, "title") and self.title.text():
            self.title.show()
        self._render()
        self._animate(*EXPANDED_SIZE)
        self._grab_focus()

    def collapse(self):
        self.expanded = False
        self._sync_activity_indicator()
        self._update_panel_style(max(2, (COLLAPSED_HEIGHT - 28) // 2))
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
        if self.title.text():
            self.title.show()
            is_active = True
        else:
            self.title.hide()
            
        if hasattr(self, 'wave_widget') and self.wave_widget.isVisible():
            is_active = True
            
        w = COLLAPSED_ACTIVE_WIDTH if is_active else COLLAPSED_IDLE_WIDTH
        if is_active and self.title.text():
            text_w = self.title.fontMetrics().horizontalAdvance(self.title.text())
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
        target = QRect((screen.width() - w) // 2, 4, w, h)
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
            self.close()
        else:
            super().keyPressEvent(event)

    def _on_ptt_press(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_voice_recording()
            
    def toggle_voice_recording(self):
        self.agent.is_cancelled = True
        self.tts.stop()
        self._dismiss_status()
        if self.voice.is_recording:
            self.voice.stop_recording()
        else:
            self.voice.start_recording()
        self._update_ptt_button_style()

    def _on_wake_word_detected(self, phrase="notch"):
        self.agent.is_cancelled = True
        self.tts.stop()
        self._dismiss_status()
        if not self.voice.is_recording:
            self.wake_word.pause_listening()
            self.voice.start_recording()
            self._update_ptt_button_style()
            self._sync_activity_indicator()
            self._update_collapsed_state()

    def toggle_wake_word(self):
        new_state = not self.wake_word.is_enabled
        self.wake_word.set_enabled(new_state)
        return new_state

    def _on_transcription_ready(self, text):
        self.input.setText(text)
        self.send()
        
    def _on_voice_status(self, status):
        if status == "Recording...":
            self.wake_word.pause_listening()
        elif status in ("Ready", "Error transcribing", "Audio Error"):
            self.wake_word.resume_listening()
        self._update_ptt_button_style()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_tts_started(self):
        self._tts_active = True
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_tts_finished(self):
        self._tts_active = False
        self._sync_activity_indicator()
        self.title.setText("")
        self._update_collapsed_state()

    def _sync_activity_indicator(self):
        active = self.voice.is_recording or self._tts_active
        if active and not self.expanded:
            if not self.wave_widget.timer.isActive():
                self.wave_widget.start()
            else:
                self.wave_widget.show()
        else:
            self.wave_widget.stop()

    def _update_ptt_button_style(self):
        active = self.voice.is_recording
        background = ERROR_COLOR if active else "#1A1A1C"
        foreground = "#FFFFFF" if active else TEXT
        hover = "#FF5A50" if active else "#252528"
        pressed = "#E63E34" if active else ACCENT
        pressed_foreground = "#FFFFFF" if active else "#000000"
        self.ptt_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {background};
                color: {foreground};
                border-radius: 22px;
                border: 1px solid {BORDER};
                font-size: 18px;
            }}
            QPushButton:hover {{ background-color: {hover}; }}
            QPushButton:pressed {{ background-color: {pressed}; color: {pressed_foreground}; }}
        """)

    # ---- chat -------------------------------------------------------------
    def start_new_chat(self):
        self.agent.is_cancelled = True
        self.save_conversation()
        session_snapshot = list(getattr(self.agent, "session_history", self.agent.history))
        self._current_session_file = None
        self.agent.clear_history()
        self.chat.clear()
        self.title.setText("")
        self._dismiss_status()
        self._update_collapsed_state()
        self.input.setDisabled(False)
        self.input.setPlaceholderText("Ask me anything...")
        if session_snapshot and hasattr(self.agent, "update_memory_from_session"):
            self.agent.update_memory_from_session(session_snapshot, background=True)

    def save_conversation(self):
        history = getattr(self.agent, "session_history", self.agent.history)
        if not history:
            return
        os.makedirs("conversations", exist_ok=True)
        if not getattr(self, "_current_session_file", None):
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            self._current_session_file = os.path.join("conversations", f"chat_{timestamp}.md")
        filepath = self._current_session_file
        if hasattr(self.agent, "save_transcript"):
            self.agent.save_transcript(filepath)
        else:
            with open(filepath, "w", encoding="utf-8") as f:
                for msg in history:
                    if msg.get("role") == "assistant" and not msg.get("content") and not msg.get("tool_calls"):
                        continue
                    role = "YOU" if msg["role"] == "user" else "NOTCH"
                    f.write(f"### {role}\n")
                    
                    if msg.get("tool_calls"):
                        for tc in msg["tool_calls"]:
                            fn = tc.get("function", {})
                            f.write(f"**Tool Call:** {fn.get('name')}\n```json\n{fn.get('arguments')}\n```\n")
                    
                    if msg.get("content"):
                        f.write(f"{msg['content']}\n")
                    f.write("\n")

    def send(self):
        text = self.input.text().strip()
        if not text:
            return
        self.error_label.clear()
        self.error_label.hide()
        self._dismiss_status()
        self.input.clear()
        self.input.setDisabled(True)
        self.input.setPlaceholderText("Thinking")
        self.title.setText("Thinking")
        self._update_collapsed_state()

        self.agent.add_user_message(text)
        
        self.agent.is_cancelled = False
        self.agent.start()

    def _on_chunk(self, chunk):
        self._render()

    def _on_history_updated(self, history):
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

        if hasattr(self, "_status_dismiss_timer"):
            self._status_dismiss_timer.stop()

        self.title.setText(clean)
        self.title.show()
        if hasattr(self, "input"):
            self.input.setPlaceholderText(clean)
        if hasattr(self, "status_pill"):
            self.status_pill.hide()
        self._update_collapsed_state()

    def _transition_status_done(self, text: str = "Done"):
        clean = strip_emojis(text) or "Done"
        self.title.setText(clean)
        self.title.show()
        if hasattr(self, "input"):
            self.input.setPlaceholderText(clean)
        if hasattr(self, "status_pill"):
            self.status_pill.hide()
        self._update_collapsed_state()
        if hasattr(self, "_status_dismiss_timer"):
            self._status_dismiss_timer.stop()
            self._status_dismiss_timer.start(1200)

    def _dismiss_status(self):
        if hasattr(self, "_status_dismiss_timer"):
            self._status_dismiss_timer.stop()
        self.title.setText("")
        self.title.hide()
        if hasattr(self, "status_pill"):
            self.status_pill.setText("")
            self.status_pill.hide()
        if hasattr(self, "input") and self.input.isEnabled():
            self.input.setPlaceholderText("Ask me anything...")
        self._update_collapsed_state()

    def _on_done(self, success: bool = True):
        self.input.setDisabled(False)
        self.input.setPlaceholderText("Ask me anything...")
        if success:
            self._transition_status_done("Done")
        else:
            self.title.setText("")
        self._update_collapsed_state()
        self.input.setFocus()
        self.save_conversation()
        
        if self.agent.history and self.agent.history[-1]["role"] == "assistant":
            content = self.agent.history[-1].get("content", "")
            if content:
                self.tts.speak(content)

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
            if msg["role"] not in ("user", "assistant"):
                continue
            is_user = msg["role"] == "user"
            content_str = msg.get("content") or ""
            body = (content_str if not is_user and "<span" in content_str
                    else html.escape(content_str).replace("\n", "<br>"))
            if msg.get("tool_calls"):
                html_lines = []
                if body:
                    html_lines.append(body)
                for c in msg.get("tool_calls", []):
                    fn_name = c.get("function", {}).get("name", "")
                    try:
                        args_str = c.get("function", {}).get("arguments", "{}")
                        c_args = json.loads(args_str)
                    except Exception:
                        c_args = {}

                    if fn_name == "execute_actions":
                        actions = c_args.get("actions", [])
                        for action in actions:
                            action_name = action.get("action_name", "?")
                            action_args = action.get("args", [])
                            target = action.get("target_app", "")
                            target_str = f" → <i>{html.escape(target)}</i>" if target else ""
                            args_display = html.escape(", ".join(str(a) for a in action_args)) if action_args else "<i>no args</i>"
                            html_lines.append(
                                f"<br><i>Executing:</i> <b>{html.escape(action_name)}</b>"
                                f"({args_display}){target_str}"
                            )
                    elif fn_name == "read_workflow":
                        wf_name = c_args.get("workflow_name", "")
                        display_name = html.escape(wf_name) if wf_name else "guide"
                        html_lines.append(f"<br><i>Reading guide:</i> <b>{display_name}</b>")
                    else:
                        html_lines.append(f"<br><i>Unknown tool:</i> <b>{html.escape(fn_name)}</b>")


                body = "<br>".join(html_lines)

            if is_user:
                blocks.append(
                    f'<div style="margin-bottom: 12px; text-align: right;">'
                    f'<span style="color: {MUTED}; font-size: 10px; font-weight: 700; letter-spacing: 1px;">YOU</span><br>'
                    f'<span style="color: #FFFFFF; font-size: 14px;">{body}</span>'
                    f'</div>'
                )
            else:
                blocks.append(
                    f'<div style="margin-bottom: 16px;">'
                    f'<span style="color: {ACCENT}; font-size: 10px; font-weight: 700; letter-spacing: 1px;">NOTCH</span><br>'
                    f'<span style="color: {TEXT}; font-size: 14px; line-height: 1.6;">{body}</span>'
                    f'</div>'
                )

        self.chat.setHtml("".join(blocks))
        sb = self.chat.verticalScrollBar()
        sb.setValue(sb.maximum())

    def closeEvent(self, event):
        self.wake_word.stop_listening()
        self.save_conversation()
        if hasattr(self.agent, "update_memory_from_session"):
            self.agent.update_memory_from_session(background=False)
        if hasattr(self.agent, "wait_for_memory_updates"):
            self.agent.wait_for_memory_updates(timeout=5.0)
        self.action_controller.stop()
        keyboard.unhook_all()
        super().closeEvent(event)
        os._exit(0)

    def _update_panel_style(self, radius):
        self.panel.setStyleSheet(f"""
            QFrame#MainPanel {{
                background-color: {BG};
                border: 1px solid {BORDER};
                border-radius: {radius}px;
            }}
        """)

