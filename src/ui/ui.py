"""Thin Notch coordinator wiring shell, overlay, tray, persistence, and hotkeys."""

from __future__ import annotations

from core.diagnostics import event

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

from core.config import ConfigStore
from core.options import set_option
from core.router import RequestRouter, RouteResult
from core.safety import ApprovalPolicy, Guard
from core.secrets import SecretVault
from core.workflows import WorkflowStore
from drivers.hotkey import EscCoordinator, GlobalHotkeyHook, HotkeyMatcher
from drivers.windowing import apply_click_through, apply_no_activate, apply_window_exclusion
from ui.atoms import EyeExpression
from ui.templates import ApprovalOverlay, NotchShell, NotchTray, NumberBadge, OverlayMark, ScreenOverlay
from ui.tokens import INPUT_PLACEHOLDER, set_interface_language, translate_interface

__all__ = ["EyeExpression", "INPUT_PLACEHOLDER", "Notch"]


class Notch(NotchShell):
    """Top-level Notch coordinator with collapsed Eyes, overlay reply box, and persistent Chat."""

    _hotkey_triggered = pyqtSignal(str)
    voice_toggle_requested = pyqtSignal()
    message_submitted = pyqtSignal(str)
    chat_reset = pyqtSignal()
    workflow_run_requested = pyqtSignal(str, dict)  # (name, values)
    test_connection_requested = pyqtSignal()

    def __init__(
        self,
        *,
        config_store: ConfigStore | None = None,
        workflow_store: WorkflowStore | None = None,
        secret_vault: SecretVault | None = None,
        enable_global_hotkeys: bool = False,
        enable_tray: bool = False,
    ):
        from ui.templates.fonts import ensure_fonts
        ensure_fonts()
        self.config_store = config_store or ConfigStore()
        self.workflow_store = workflow_store or WorkflowStore(self.config_store.data_dir)
        self.secret_vault = secret_vault
        self.preferences: dict[str, Any] = self.config_store.load_preferences()
        set_interface_language(self.preferences.get("interface_language", "en"))
        self._messages: list[dict[str, Any]] = self.config_store.load_chats()
        self._listening = False
        self._esc = EscCoordinator()

        self.overlay = ScreenOverlay()
        self.approval_overlay = ApprovalOverlay()
        self.guard = Guard(policy=ApprovalPolicy(self.preferences.get("review_mode", "matters")))
        self.router = RequestRouter()
        self.hotkey_matcher = HotkeyMatcher(self.preferences.get("hotkeys"))
        self.hotkey_hook = GlobalHotkeyHook(
            self.hotkey_matcher,
            on_action=lambda action: self._hotkey_triggered.emit(action),
            is_approval_open=lambda: self.approval_overlay.is_open,
        )
        self.tray: NotchTray | None = None

        super().__init__()

        if self.preferences.get("reduced_motion"):
            self.set_reduced_motion(True)
            self.overlay.set_reduced_motion(True)

        self.header.new_chat_clicked.connect(self.start_new_chat)
        self.chat_page.input_bar.submitted.connect(self.send)
        self.chat_page.input_bar.mic_pressed.connect(self.toggle_listening)
        self.stop_requested.connect(self.stop_active_task)
        self._hotkey_triggered.connect(self._on_global_hotkey)

        # Phase 5 organisms wiring
        self.settings_page.load_preferences(self.preferences)
        from PyQt6.QtWidgets import QAbstractButton, QLabel, QComboBox
        for widget in self.findChildren(QAbstractButton) + self.findChildren(QLabel):
            widget.setText(translate_interface(widget.text()))
        for widget in self.findChildren(QComboBox):
            for index in range(widget.count()):
                widget.setItemText(index, translate_interface(widget.itemText(index)))
        self.settings_page.option_changed.connect(self.update_option)
        self.settings_page.api_key_submitted.connect(self._save_api_key)
        self.settings_page.test_connection_requested.connect(self._on_test_connection)
        self.settings_page.hotkey_preset_selected.connect(self._apply_voice_hotkey)
        self.settings_page.hotkey_recording_changed.connect(self.hotkey_matcher.set_paused)
        self.settings_page.clear_history_requested.connect(self.start_new_chat)
        self.settings_page.rerun_setup_requested.connect(self._open_setup)

        self.workflows_page.workflow_saved.connect(self._save_workflow)
        self.workflows_page.workflow_deleted.connect(self._delete_workflow)
        self.workflows_page.workflow_run_requested.connect(self._run_workflow)
        self._refresh_workflows()

        self.setup_page.ai_setup.load_preferences(self.preferences)
        self.setup_page.ai_setup.option_changed.connect(self._setup_option)
        self.setup_page.ai_setup.key_submitted.connect(self._save_api_key)
        self.setup_page.ai_setup.test_requested.connect(self.test_connection_requested.emit)
        self.setup_page.set_step(str(self.preferences.get("setup_step") or "welcome"))
        self.setup_page.step_changed.connect(lambda step: self.update_option("setup_step", step))
        self.setup_page.hotkey_preset_selected.connect(self._apply_voice_hotkey)
        self.setup_page.setup_completed.connect(self._complete_setup)

        self._render()
        self.protect_surfaces()

        if enable_tray:
            self._init_tray()
        if enable_global_hotkeys:
            self.hotkey_hook.start()

        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.applicationStateChanged.connect(self._on_app_state_changed)

    def _init_tray(self) -> None:
        self.tray = NotchTray(self)
        self.tray.toggle_requested.connect(self.toggle)
        self.tray.chat_requested.connect(lambda: (self.switch_view("chat"), self.expand()))
        self.tray.settings_requested.connect(lambda: (self.switch_view("settings"), self.expand()))
        self.tray.stop_requested.connect(self.stop_requested.emit)
        self.tray.quit_requested.connect(self._quit_app)
        self.tray.show()

    def _quit_app(self) -> None:
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def showEvent(self, a0) -> None:
        super().showEvent(a0)
        self.protect_surfaces()

    def protect_surfaces(self) -> None:
        self.overlay.apply_platform_flags(
            exclude_fn=apply_window_exclusion,
            click_through_fn=apply_click_through,
        )
        self.approval_overlay.apply_platform_flags(
            exclude_fn=apply_window_exclusion,
            no_activate_fn=apply_no_activate,
        )

    def _on_app_state_changed(self, state) -> None:
        if state != Qt.ApplicationState.ApplicationActive and self.expanded:
            self.collapse()

    def _on_global_hotkey(self, action: str) -> None:
        event("ui", "hotkey", action=action)
        if action == "voice":
            self.toggle_listening()
        elif action == "toggle":
            self.toggle()
        elif action == "stop":
            self.handle_escape()
        elif action == "approve":
            self.approval_overlay.try_keyboard_approve()

    def handle_escape(self) -> str:
        """Stop active Task/listening first; collapse on idle or second Esc within 1 s."""
        outcome = self._esc.handle_escape(
            task_active=self.task_active,
            listening=self._listening,
            expanded=self.expanded,
        )
        event("ui", "escape", outcome=outcome)
        if outcome == "stop":
            self.stop_requested.emit()
        elif outcome == "collapse":
            self.collapse()
        return outcome

    def toggle_listening(self) -> None:
        event("voice", "toggle", active=not self._listening)
        self._listening = not self._listening
        self.ptt_btn.set_active(self._listening)
        self.set_task_active(self._listening)
        self.set_agent_state("listen" if self._listening else "idle")
        self.voice_toggle_requested.emit()

    def stop_active_task(self) -> None:
        event("ui", "task_stopped")
        self._listening = False
        self.ptt_btn.set_active(False)
        self.set_task_active(False)
        self.set_agent_state("idle")
        self.overlay.hide_reply()
        self.overlay.clear_marks()
        self.overlay.clear_numbers()
        self.overlay.set_virtual_pointer(None)
        if self.approval_overlay.is_open:
            self.approval_overlay.dismiss()

    def apply_route_result(self, result: RouteResult) -> None:
        """Render overlay marks or Numbered Controls produced by RequestRouter."""
        if result.route == "numbers":
            if result.number_action == "show":
                badges = [NumberBadge(e.number, e.control.x, e.control.y, e.control.w, e.control.h) for e in result.numbered_entries]
                self.overlay.set_numbers(badges)
            elif result.number_action == "hide":
                self.overlay.clear_numbers()
            elif result.number_action == "click":
                self.overlay.clear_numbers()
        marks = [
            OverlayMark(kind=s.action, x=s.x, y=s.y, x2=s.x2, y2=s.y2, text=s.text)
            for s in result.steps
            if s.action in ("label", "box", "line")
        ]
        if marks:
            self.overlay.set_marks(marks)
        if result.message:
            self.append_assistant_reply(result.message)

    def expand(self) -> None:
        event("ui", "expanded")
        self.overlay.set_suppressed(True)
        super().expand()

    def collapse(self, animated: bool = True) -> None:
        event("ui", "collapsed")
        super().collapse(animated=animated)
        self.overlay.set_suppressed(False)

    def _setup_option(self, name, value):
        self.update_option(name, value)
        self.settings_page.load_preferences(self.preferences)

    def update_option(self, name: str, value: object) -> None:
        event("settings", "update_requested", name=name)
        if name == "start_at_login":
            from drivers.startup import set_launch_at_login
            try:
                set_launch_at_login(bool(value))
            except OSError:
                self.settings_page.show_status("Could not update Windows startup. Check the installation.")
                self.settings_page.load_preferences(self.preferences)
                return
        old_review = self.preferences.get("review_mode")
        try:
            candidate = set_option(self.preferences, name, value)
            self.config_store.save_preferences(candidate)
        except (ValueError, OSError):
            event("settings", "update_failed", name=name)
            if name == "start_at_login":
                try:
                    set_launch_at_login(bool(self.preferences.get("start_at_login")))
                except OSError:
                    pass
            self.settings_page.show_status("Could not save this setting. Check its value and use a unique shortcut.")
            self.settings_page.load_preferences(self.preferences)
            return
        self.preferences = candidate
        event("settings", "update_saved", name=name)
        if name in ("provider", "review_mode") or self.preferences.get("review_mode") != old_review:
            self.guard.policy = ApprovalPolicy(self.preferences["review_mode"])
            self.settings_page.load_preferences(self.preferences)
        elif name == "reduced_motion":
            self.set_reduced_motion(bool(self.preferences["reduced_motion"]))
            self.overlay.set_reduced_motion(bool(self.preferences["reduced_motion"]))
        elif name == "hotkeys":
            self.hotkey_matcher.update_bindings(self.preferences["hotkeys"])
            self.settings_page.load_preferences(self.preferences)

    def _apply_voice_hotkey(self, spec: str) -> None:
        hotkeys = dict(self.preferences.get("hotkeys") or {})
        hotkeys["voice"] = spec
        self.update_option("hotkeys", hotkeys)

    def _on_test_connection(self) -> None:
        event("settings", "connection_test_requested")
        self.settings_page.show_status("Testing connection...")
        self.test_connection_requested.emit()

    def _save_api_key(self, provider: str, key: str) -> None:
        event("settings", "credential_save_requested", provider=provider)
        vault = self.secret_vault or SecretVault()
        base_url = str(self.preferences.get("custom_base_url") or "") if provider == "custom" else ""
        try:
            vault.save_key(provider, key, base_url=base_url)
        except Exception as exc:
            event("settings", "credential_save_failed", provider=provider)
            self.settings_page.show_status(f"Could not save key: {exc}")

    def _save_workflow(self, name: str, steps: list[str]) -> None:
        event("workflow", "save_requested", steps=len(steps))
        try:
            self.workflow_store.save(name, steps, source="ui")
        except ValueError as exc:
            event("workflow", "save_failed")
            self.workflows_page.status_label.setText(str(exc))
            return
        self.workflows_page._clear_editor()
        self.workflows_page.status_label.setText("Workflow saved.")
        self._refresh_workflows()
        event("workflow", "saved")

    def _delete_workflow(self, name: str) -> None:
        event("workflow", "delete_requested")
        self.workflow_store.delete(name, source="ui")
        self._refresh_workflows()

    def _run_workflow(self, name: str) -> None:
        from PyQt6.QtWidgets import QInputDialog

        wf = self.workflow_store.load_all().get(name)
        if wf is None:
            return
        values: dict[str, str] = {}
        for field_name in wf.placeholders:
            val, ok = QInputDialog.getText(self, f"Run {name}", f"Enter value for '{field_name}':")
            if not ok or not val.strip():
                return
            values[field_name] = val.strip()
        self.switch_view("chat")
        self.workflow_run_requested.emit(name, values)

    def _refresh_workflows(self) -> None:
        all_wf = self.workflow_store.load_all()
        self.workflows_page.set_workflows(
            {k: (v.steps, v.has_sensitive_steps, v.placeholders) for k, v in all_wf.items()}
        )

    def _open_setup(self) -> None:
        event("setup", "opened")
        self.update_option("setup_step", "welcome")
        self.setup_page.set_step("welcome")
        self.switch_view("setup")
        if not self.expanded:
            self.expand()

    def _complete_setup(self) -> None:
        event("setup", "completed")
        self.update_option("onboarded", True)
        self.switch_view("chat")

    def start_new_chat(self) -> None:
        event("chat", "new_chat")
        self.chat_reset.emit()
        self._messages.clear()
        self.config_store.clear_chats()
        self.chat.clear()
        self.input.clear()
        self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self.input.setFocus()

    def append_assistant_reply(self, text: str, *, complete: bool = True) -> None:
        """Persist assistant reply to Chat and show Pointer Reply Box if collapsed."""
        cleaned = (text or "").strip()
        if not cleaned:
            return
        self._messages.append({"role": "assistant", "content": cleaned})
        self.config_store.save_chats(self._messages)
        self._render()
        if not self.expanded:
            self.overlay.show_reply(cleaned, complete=complete)

    def append_user_transcript(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})
        self.config_store.save_chats(self._messages)
        self._render()

    def preview_reply(self, text: str) -> None:
        messages = self._messages + [{"role": "assistant", "content": text}] if text else self._messages
        self.chat.render_messages(messages)
        if not self.expanded and text:
            self.overlay.show_reply(text, complete=False)
        elif not text:
            self.overlay.hide_reply()

    def send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        event("chat", "message_sent", characters=len(text))
        self.input.clear()
        self._messages.append({"role": "user", "content": text})
        self.config_store.save_chats(self._messages)
        self._render()
        self.message_submitted.emit(text)

    def _render(self) -> None:
        self.chat.render_messages(self._messages)

    def keyPressEvent(self, a0: QKeyEvent | None) -> None:
        if a0 is not None and a0.key() == Qt.Key.Key_Escape:
            self.handle_escape()
            a0.accept()
            return
        super().keyPressEvent(a0)

    def closeEvent(self, a0) -> None:
        self.hotkey_hook.stop()
        if self.tray is not None:
            self.tray.hide()
        self.approval_overlay.close()
        self.overlay.close()
        super().closeEvent(a0)
