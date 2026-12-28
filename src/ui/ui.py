"""Application page coordinator wiring NotchShell to Agent, Voice, TTS, and Hotkeys."""

from __future__ import annotations

import logging

from PyQt6.QtCore import QSettings, QTimer, Qt
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QApplication

from agent.agent import AgentManager
from agent.llm_client import LLMClient
from agent.providers import PROVIDERS
from automation.engine import DesktopEngine
from automation.safety import InputMonitor
from ui.atoms import EyeExpression, WaveWidget
from ui.templates import NotchShell
from ui.tokens import (
    ACCENT,
    BG,
    BORDER,
    COLLAPSED_ACTIVE_WIDTH,
    COLLAPSED_HEIGHT,
    COLLAPSED_IDLE_WIDTH,
    ERROR_COLOR,
    EXPANDED_SIZE,
    EYES_DONE_REVERT_MS,
    FONT,
    INPUT_PLACEHOLDER,
    MUTED,
    NOTCH_TOP_MARGIN,
    TEXT,
    is_stop_phrase,
    strip_emojis,
)
from utils.utils import HotkeyThread
from voice.audio_utils import EchoReferenceBuffer
from voice.transcriber import VoiceTranscriber
from voice.tts import TTSManager

logger = logging.getLogger(__name__)

_SCAN_STATUS_WORDS = frozenset({
    "looking", "scanning", "reading", "capturing", "screenshot", "ocr",
    "checking", "inspecting", "finding", "searching", "observing", "viewing",
})
_APPROVAL_STATUS_WORDS = frozenset({"waiting", "approval", "confirm", "confirming"})
_DONE_STATUS_WORDS = frozenset({"done", "completed", "complete", "finished"})


def _eye_state_for_status(collapsed_word: str) -> str:
    word = (collapsed_word or "").strip().split(" ")[0].lower()
    if word in _DONE_STATUS_WORDS:
        return "done"
    if word in _APPROVAL_STATUS_WORDS:
        return "approval"
    if word in _SCAN_STATUS_WORDS:
        return "scan"
    return "think"


class Notch(NotchShell):
    """Notch Desktop Assistant coordinator window built on NotchShell."""

    def __init__(self):
        self._settings = QSettings("Notch", "Notch")
        provider_id = self._settings.value("provider", "groq", type=str)
        if provider_id not in PROVIDERS:
            provider_id = "groq"
        model = self._preferred_model(provider_id)
        logger.info("Initializing Notch UI (provider=%s, model=%s)", provider_id, model)

        self._current_session_file = None
        self._pending_prompt: str | None = None

        self.agent = AgentManager(client=LLMClient(provider_id, model))
        super().__init__(
            preferred_model_fn=self._preferred_model,
            is_busy_fn=lambda: self.agent.isRunning() or self._pending_prompt is not None,
        )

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

        self._wire_shell_signals()
        self._update_collapsed_state(animated=False)

        self.hotkeys = HotkeyThread()
        self.hotkeys.toggle.connect(self.toggle)
        self.hotkeys.toggle_voice.connect(self.toggle_mic)
        self.hotkeys.start()

        self.input_monitor = InputMonitor(
            on_kill=lambda reason: self.agent.emergency_stop(reason),
            is_busy_fn=lambda: self.agent.isRunning(),
        )
        if isinstance(self.agent.desktop, DesktopEngine):
            self.agent.desktop.attach_monitor(self.input_monitor)
        try:
            self.input_monitor.start()
        except Exception as exc:
            logger.debug("Input monitor hook not started: %s", exc)

        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.applicationStateChanged.connect(self._on_app_state_changed)

    def _wire_shell_signals(self) -> None:
        self.header.new_chat_clicked.connect(self.start_new_chat)
        self.header.settings_clicked.connect(self._toggle_settings)
        self.chat_page.approval_bar.decision_submitted.connect(self._resolve_approval)
        self.chat_page.input_bar.submitted.connect(self.send)
        self.chat_page.input_bar.mic_pressed.connect(self.toggle_mic)
        self.settings_page.back_requested.connect(self._show_chat)
        self.settings_page.settings_applied.connect(self._apply_model_settings)

    def _on_app_state_changed(self, state) -> None:
        if state != Qt.ApplicationState.ApplicationActive and self.expanded:
            self.collapse()

    # ---- Settings ------------------------------------------------------
    def _preferred_model(self, provider_id: str) -> str:
        provider = PROVIDERS[provider_id]
        return self._settings.value(f"models/{provider_id}", "", type=str).strip() or provider.configured_model()

    def _update_settings_status(self) -> None:
        self.settings_page.update_status()

    def _toggle_settings(self) -> None:
        if self.pages.currentWidget() is self.settings_page:
            self._show_chat()
            return
        self.settings_page.load_provider(self.agent.client.provider_id)
        self.pages.setCurrentWidget(self.settings_page)
        self.provider_combo.setFocus()

    def _apply_model_settings(self, provider_id: str, model: str) -> None:
        if not self.agent.set_model_client(LLMClient(provider_id, model)):
            self._update_settings_status()
            return
        self._settings.setValue(f"models/{provider_id}", model)
        self._settings.setValue("provider", provider_id)
        self._settings.sync()
        self.chat_page.clear_error()
        self._show_chat()

    # ---- Cancellation --------------------------------------------------
    def _cancel_active_turn(self) -> None:
        self.agent.is_cancelled = True
        self.tts.stop()
        self._dismiss_status()

    # ---- Voice / Mic ---------------------------------------------------
    def _is_mic_enabled(self) -> bool:
        return getattr(self.voice, "mic_enabled", False) is True

    def _mic_state(self) -> str:
        state = getattr(self.voice, "mic_state", "off")
        return state if isinstance(state, str) else "off"

    def toggle_mic(self) -> None:
        logger.info("Mic toggled (was_enabled=%s)", self._is_mic_enabled())
        self.voice.toggle_mic()
        self._update_ptt_button_style()
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def toggle_voice_recording(self) -> None:
        self.toggle_mic()

    def _on_barge_in_detected(self) -> None:
        self.tts.stop()

    def _on_mic_state_changed(self, _state: str) -> None:
        self._update_ptt_button_style()
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_transcription_ready(self, text: str) -> None:
        if is_stop_phrase(text):
            self._pending_prompt = None
            self.approval_bar.clear_request()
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

    def _idle_eye_state(self) -> str:
        if self.agent.has_pending_approval():
            return "approval"
        if self._is_mic_enabled() and self._mic_state() == "listening":
            return "listen"
        return "idle"

    def _on_voice_status(self, status: str) -> None:
        if status in ("Audio Error", "Error loading model"):
            self.chat_page.show_error(status)
            self.set_agent_state("error")
        elif status == "Ready" and self.error_label.text() in ("Audio Error", "Error loading model"):
            self.chat_page.clear_error()
            if not self.agent.isRunning() and not self._status_dismiss_timer.isActive():
                self.set_agent_state(self._idle_eye_state())
        self._update_ptt_button_style()
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _sync_mic_status_label(self) -> None:
        if self._tts_active:
            self._status_dismiss_timer.stop()
            self._collapsed_status = ""
            return
        if not self.agent.isRunning() and not self._status_dismiss_timer.isActive() and not self.agent.has_pending_approval():
            self._collapsed_status = ""
            self.set_agent_state(self._idle_eye_state())

    def _on_tts_started(self) -> None:
        self._tts_active = True
        self._status_dismiss_timer.stop()
        self._collapsed_status = ""
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_tts_finished(self) -> None:
        self._tts_active = False
        self._sync_mic_status_label()
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _update_ptt_button_style(self) -> None:
        self.ptt_btn.set_active(self._is_mic_enabled())

    # ---- Chat & Status -------------------------------------------------
    def start_new_chat(self) -> None:
        self._show_chat()
        self._pending_prompt = None
        self.approval_bar.clear_request()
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

    def save_conversation(self) -> None:
        saved_path = self.agent.save_transcript(self._current_session_file)
        if saved_path:
            self._current_session_file = saved_path

    def _on_approval_requested(self, payload: dict) -> None:
        if not payload:
            self.approval_bar.clear_request()
            if not self.agent.isRunning() and not self._status_dismiss_timer.isActive():
                self.set_agent_state(self._idle_eye_state())
            return
        self.approval_bar.show_request(str(payload.get("summary") or "Confirm this action"))
        self.set_agent_state("approval")

    def _resolve_approval(self, approved: bool) -> None:
        if self.agent.isRunning():
            return
        self.tts.stop()
        self.approval_bar.clear_request()
        self.chat_page.clear_error()
        self.input.setDisabled(True)
        status = ("Running approved action...", "Running") if approved else ("Cancelling...", "Cancelling")
        self._apply_status(*status)
        self.set_agent_state("think" if approved else "idle")
        self.agent.submit_approval(approved)
        self.agent.is_cancelled = False
        self.agent.start()
        self._update_settings_status()

    def send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.tts.stop()
        self.chat_page.clear_error()
        self.approval_bar.clear_request()
        self._status_dismiss_timer.stop()
        self.input.clear()
        self.input.setDisabled(True)
        self._apply_status("Thinking...", "Thinking")
        self.set_agent_state("think")

        if self.agent.isRunning():
            self.agent.is_cancelled = True
            if not self.agent.wait(500):
                self._pending_prompt = text
                return

        self._start_agent_turn(text)

    def _start_agent_turn(self, text: str) -> None:
        self.agent.add_user_message(text)
        self.agent.is_cancelled = False
        self.agent.start()
        self._update_settings_status()

    def _on_agent_thread_finished(self) -> None:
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

    def _on_chunk(self, _chunk: str) -> None:
        self._render()

    def _on_history_updated(self, _history: list) -> None:
        self._render()

    def _on_status_updated(self, expanded_text: str, collapsed_word: str) -> None:
        if not expanded_text and not collapsed_word:
            self._dismiss_status()
            return
        clean_expanded = strip_emojis(expanded_text)
        clean_collapsed = strip_emojis(collapsed_word)
        if clean_collapsed.lower() in _DONE_STATUS_WORDS:
            self._transition_status_done(clean_collapsed)
            return
        self._status_dismiss_timer.stop()
        self._apply_status(clean_expanded, clean_collapsed)
        self.set_agent_state(_eye_state_for_status(clean_collapsed))

    def _transition_status_done(self, word: str = "Done") -> None:
        clean = strip_emojis(word) or "Done"
        self._apply_status(clean, clean)
        self.set_agent_state("done")
        self._status_dismiss_timer.stop()
        self._status_dismiss_timer.start(EYES_DONE_REVERT_MS)

    def _dismiss_status(self) -> None:
        self._status_dismiss_timer.stop()
        self._expanded_status = ""
        self._collapsed_status = ""
        if self.input.isEnabled():
            self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self.set_agent_state(self._idle_eye_state())
        self._sync_activity_indicator()
        self._update_collapsed_state()

    def _on_done(self, success: bool = True, *, eye_state: str | None = None) -> None:
        self.input.setDisabled(False)
        tts_content = ""
        if self.agent.history and self.agent.history[-1]["role"] == "assistant":
            tts_content = (self.agent.history[-1].get("content") or "").strip()

        if self.agent.has_pending_approval():
            self._apply_status("Waiting for approval...", "Waiting")
            self.set_agent_state("approval")
        elif eye_state == "error":
            self.set_agent_state("error")
        elif success:
            if self._is_mic_enabled() and self._mic_state() == "listening":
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

    def _on_error(self, msg: str) -> None:
        logger.error("Agent error: %s", msg)
        self._status_dismiss_timer.stop()
        self._expanded_status = ""
        self._collapsed_status = ""
        if self.input.isEnabled():
            self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self.chat_page.show_error(msg)
        self._on_done(success=False, eye_state="error")

    def _on_incomplete(self) -> None:
        self._on_done(success=False)

    def _render(self) -> None:
        messages = getattr(self.agent, "session_history", self.agent.history)
        self.chat.render_messages(messages)

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        logger.info("Closing Notch application")
        self._pending_prompt = None
        self.agent.is_cancelled = True
        self.voice.shutdown()
        self.tts.shutdown()
        self.hotkeys.stop()
        self.hotkeys.wait(1000)
        if hasattr(self, "input_monitor"):
            self.input_monitor.stop()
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


__all__ = [
    "ACCENT",
    "BG",
    "BORDER",
    "COLLAPSED_ACTIVE_WIDTH",
    "COLLAPSED_HEIGHT",
    "COLLAPSED_IDLE_WIDTH",
    "ERROR_COLOR",
    "EXPANDED_SIZE",
    "EyeExpression",
    "FONT",
    "INPUT_PLACEHOLDER",
    "MUTED",
    "NOTCH_TOP_MARGIN",
    "Notch",
    "TEXT",
    "WaveWidget",
    "strip_emojis",
]
