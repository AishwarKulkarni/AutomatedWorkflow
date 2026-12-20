"""Organism: SettingsPanel with Opensky-matching Model selector, More models browser, Speed, and Live pair."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from providers.catalog import (
    BROWSABLE_PROVIDERS,
    PROVIDER_DISPLAY_NAMES,
    ModelOption,
    curated_models_for,
    default_model_for,
    filter_models,
    is_live_model,
    live_pair_for,
    model_display_name,
)
from ui.atoms import (
    CaptionLabel,
    ChatLineEdit,
    DangerButton,
    HeadingLabel,
    SecondaryButton,
    ToggleSwitch,
)
from ui.molecules import ChoiceItem, ModelChoiceList, SettingRow
from ui.molecules.runtime_controls import RuntimeControls
from ui.atoms.shortcut_edit import ShortcutEdit
from ui.tokens import (
    BODY_PX,
    BORDER,
    BORDER_FOCUS,
    FONT,
    RADIUS_CONTROL,
    SPACE_2,
    SPACE_3,
    SPACE_4,
    SURFACE_WELL,
    TEXT,
    WARN,
    build_tab_button_style,
)

PROVIDER_LABELS: list[tuple[str, str]] = [
    ("here", "Local On-Device (Qwen3-VL 2B)"),
    ("custom", "Ollama / Custom Server"),
    ("chatgpt", "ChatGPT Plan"),
    ("openai", "OpenAI API"),
    ("gemini", "Google Gemini"),
    ("openrouter", "OpenRouter"),
    ("deepseek", "DeepSeek"),
    ("vercel", "Vercel AI Gateway"),
    ("trustedrouter", "TrustedRouter"),
]

REVIEW_LABELS: list[tuple[str, str]] = [
    ("matters", "Only when it matters"),
    ("all", "Every click and keystroke"),
    ("never", "Never"),
]


def _combo_style() -> str:
    return (
        f"QComboBox {{"
        f"  background-color: {SURFACE_WELL};"
        f"  color: {TEXT};"
        f"  border: 1px solid {BORDER};"
        f"  border-radius: {RADIUS_CONTROL}px;"
        f"  padding: 4px {SPACE_2}px;"
        f"  font: 400 {BODY_PX}px {FONT};"
        f"}}"
        f"QComboBox:focus {{ border: 2px solid {BORDER_FOCUS}; }}"
    )


class SettingsPanel(QWidget):
    """Scrollable Settings organism with Opensky-identical model cards & searchable More models browser."""

    option_changed = pyqtSignal(str, object)
    model_selected = pyqtSignal(str, str)  # (provider_id, model_id)
    models_browse_requested = pyqtSignal(str)  # provider_id
    api_key_submitted = pyqtSignal(str, str)  # (provider, key)
    test_connection_requested = pyqtSignal()
    chatgpt_sign_in_requested = pyqtSignal()
    updates_requested = pyqtSignal()
    update_download_requested = pyqtSignal()
    update_install_requested = pyqtSignal()
    hotkey_preset_selected = pyqtSignal(str)  # voice hotkey string
    hotkey_recording_changed = pyqtSignal(bool)
    clear_history_requested = pyqtSignal()
    rerun_setup_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._current_provider = "custom"
        self._current_model = ""
        self._current_speed = ""
        self._browsed_models: list[ModelOption] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self._stack = QStackedWidget()
        root.addWidget(self._stack)

        # Page 0: Main Settings (incl. Opensky Your AI model cards)
        self._main_page = self._build_main_page()
        self._stack.addWidget(self._main_page)

        # Page 1: Opensky "More models" searchable catalog sub-page
        self._models_page = self._build_models_page()
        self._stack.addWidget(self._models_page)

    def _build_main_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        from ui.tokens import build_scroll_area_style
        scroll.setStyleSheet(build_scroll_area_style())
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, SPACE_2, 0)
        layout.setSpacing(SPACE_3)

        # ---- Your AI ----
        layout.addWidget(HeadingLabel("Your AI"))
        self.provider_combo = QComboBox()
        self.provider_combo.setStyleSheet(_combo_style())
        for pid, label in PROVIDER_LABELS:
            self.provider_combo.addItem(label, pid)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        layout.addWidget(SettingRow("Active provider", "Choose where prompts and screenshots go.", self.provider_combo))

        # Opensky-style Model radio card selector
        self.model_heading = CaptionLabel("Model")
        layout.addWidget(self.model_heading)
        self.model_list = ModelChoiceList()
        self.model_list.selected.connect(self._on_model_card_selected)
        layout.addWidget(self.model_list)

        self.more_models_btn = SecondaryButton("More models ›")
        self.more_models_btn.clicked.connect(self.open_models_browser)
        layout.addWidget(self.more_models_btn)

        # ChatGPT plan Speed toggle (Normal / Fast) matching Opensky settings.js:250
        self.speed_container = QWidget()
        speed_row = QHBoxLayout(self.speed_container)
        speed_row.setContentsMargins(0, 0, 0, 0)
        speed_row.setSpacing(SPACE_2)
        self.speed_normal_btn = QPushButton("Normal")
        self.speed_normal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.speed_normal_btn.clicked.connect(lambda: self._on_speed_selected(""))
        self.speed_fast_btn = QPushButton("Fast")
        self.speed_fast_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.speed_fast_btn.clicked.connect(lambda: self._on_speed_selected("priority"))
        speed_btns = QWidget()
        sb_layout = QHBoxLayout(speed_btns)
        sb_layout.setContentsMargins(0, 0, 0, 0)
        sb_layout.setSpacing(SPACE_2)
        sb_layout.addWidget(self.speed_normal_btn)
        sb_layout.addWidget(self.speed_fast_btn)
        speed_row.addWidget(SettingRow("Speed", "Fast uses more of your plan.", speed_btns))
        self.speed_container.hide()
        layout.addWidget(self.speed_container)

        # Opensky-style Live conversation pair toggle (strictly opt-in!)
        self.live_pair_toggle = ToggleSwitch(False, accessible_name="Live conversation")
        self.live_pair_toggle.toggled.connect(self._on_live_pair_toggled)
        self.live_pair_row = SettingRow(
            "Live conversation",
            "Follows along as you talk. Costs more.",
            self.live_pair_toggle,
        )
        self.live_pair_row.hide()
        layout.addWidget(self.live_pair_row)

        self.custom_url_input = ChatLineEdit("Custom server URL (https:// or http://127.0.0.1:...)")
        self.custom_url_input.editingFinished.connect(
            lambda: self.option_changed.emit("custom_base_url", self.custom_url_input.text().strip())
        )
        layout.addWidget(self.custom_url_input)

        key_row = QVBoxLayout()
        key_row.setSpacing(SPACE_2)
        self.key_input = ChatLineEdit("API key (stored in Windows Credential Manager)")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        save_key_btn = SecondaryButton("Save key")
        save_key_btn.clicked.connect(self._on_save_key)
        key_row.addWidget(self.key_input, 1)
        key_row.addWidget(save_key_btn)
        layout.addLayout(key_row)

        self.test_conn_btn = SecondaryButton("Test connection")
        self.test_conn_btn.clicked.connect(self.test_connection_requested.emit)
        self.status_label = CaptionLabel("")
        self.status_label.hide()
        test_row = QHBoxLayout()
        test_row.setSpacing(SPACE_2)
        self.sign_in_btn = SecondaryButton("Sign in with ChatGPT")
        self.sign_in_btn.clicked.connect(self.chatgpt_sign_in_requested.emit)
        test_row.addWidget(self.sign_in_btn)
        test_row.addWidget(self.test_conn_btn)
        test_row.addWidget(self.status_label, 1)
        layout.addLayout(test_row)

        self.runtime_controls = RuntimeControls()
        layout.addWidget(self.runtime_controls)

        # ---- Voice & "Who hears you" ----
        layout.addWidget(HeadingLabel("Voice & who hears you"))
        self.who_hears_label = CaptionLabel("Microphone audio stays on this PC with local Whisper.")
        layout.addWidget(self.who_hears_label)

        self.voice_toggle = ToggleSwitch(True, accessible_name="Enable voice input")
        self.voice_toggle.toggled.connect(lambda v: self.option_changed.emit("voice_enabled", v))
        layout.addWidget(SettingRow("Voice control", "Use local Whisper for speech commands.", self.voice_toggle))

        self.live_toggle = ToggleSwitch(False, accessible_name="Enable live cloud audio")
        self.live_toggle.toggled.connect(self._on_live_opt_in_changed)
        layout.addWidget(
            SettingRow("Live cloud audio (opt-in)", "Off by default. Streams audio only when enabled.", self.live_toggle)
        )

        self.extra_toggles = {}
        for key, title, caption in (
            ("share_controls", "Share button names", "Send sanitized accessibility hints to the selected AI. Names may contain private text."),
            ("automatic_updates", "Automatic update checks", "Check GitHub for new Notch releases on launch and every six hours."),
            ("start_at_login", "Open at login", "Start quietly when you sign in to Windows."),
            ("auto_listen", "Listen on opening", "Start the microphone on a normal app launch."),
            ("slow_actions", "Show actions slowly", "Pause briefly before input so you can follow the task."),
        ):
            toggle = ToggleSwitch(False, accessible_name=title)
            toggle.toggled.connect(lambda value, name=key: self.option_changed.emit(name, value))
            self.extra_toggles[key] = toggle
            layout.addWidget(SettingRow(title, caption, toggle))
        self.instructions_input = ChatLineEdit("Custom instructions for your AI")
        self.instructions_input.setMaxLength(3000)
        self.instructions_input.editingFinished.connect(
            lambda: self.option_changed.emit("custom_instructions", self.instructions_input.text()))
        layout.addWidget(SettingRow("Custom instructions", "Applied to future AI requests.", self.instructions_input))

        self.language_combos = {}
        for key, title, caption, choices in (
            ("interface_language", "Interface language", "Restart Notch to apply. Untranslated messages use English.",
             (("en", "English"), ("ko", "한국어"), ("zh-Hans", "简体中文"), ("zh-Hant", "繁體中文"))),
            ("speech_language", "Speech language", "Used by local Whisper for future voice requests.",
             tuple((code, code) for code in ("auto", "en", "ko", "zh", "ja", "hi", "fr", "de", "es", "pt", "it", "ar"))),
        ):
            combo = QComboBox()
            combo.setStyleSheet(_combo_style())
            for code, label in choices:
                combo.addItem(label, code)
            combo.currentIndexChanged.connect(lambda _, name=key, box=combo: self.option_changed.emit(name, box.currentData()))
            self.language_combos[key] = combo
            layout.addWidget(SettingRow(title, caption, combo))

        # ---- Approval Policy ----
        layout.addWidget(HeadingLabel("Approval Policy"))
        self.review_combo = QComboBox()
        self.review_combo.setStyleSheet(_combo_style())
        for key, label in REVIEW_LABELS:
            self.review_combo.addItem(label, key)
        self.review_combo.currentIndexChanged.connect(self._on_review_changed)
        layout.addWidget(SettingRow("Ask before risky actions", "Numbered controls always ask.", self.review_combo))

        # ---- Hotkeys & backtick warning ----
        layout.addWidget(HeadingLabel("Hotkeys"))
        self.hotkey_warning = CaptionLabel(
            "Default bare ` toggles voice globally and blocks typing ` in other apps.",
            color=WARN,
        )
        layout.addWidget(self.hotkey_warning)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(SPACE_2)
        for spec, text in (("`", "Bare `"), ("Ctrl+`", "Ctrl+`"), ("Alt+`", "Alt+`")):
            btn = SecondaryButton(text)
            btn.clicked.connect(lambda _c=False, s=spec: self.hotkey_preset_selected.emit(s))
            preset_row.addWidget(btn)
        layout.addLayout(preset_row)
        self.hotkey_editors = {}
        for key, label in (("voice", "Microphone shortcut"), ("toggle", "Expand or collapse shortcut"),
                           ("stop", "Stop shortcut"), ("approve", "Approval shortcut")):
            editor = ShortcutEdit()
            editor.recording_changed.connect(self.hotkey_recording_changed.emit)
            editor.shortcut_changed.connect(lambda spec, name=key: self.option_changed.emit("hotkeys", {name: spec}))
            self.hotkey_editors[key] = editor
            layout.addWidget(SettingRow(label, "Focus this field and press the new shortcut.", editor))

        # ---- Pointer & Data ----
        layout.addWidget(HeadingLabel("Pointer & data"))
        layout.addWidget(SettingRow("Pointer mode", "Virtual Pointer lets your physical mouse move freely."))
        self.reduced_motion_toggle = ToggleSwitch(False, accessible_name="Reduce motion")
        self.reduced_motion_toggle.toggled.connect(lambda v: self.option_changed.emit("reduced_motion", v))
        layout.addWidget(SettingRow("Reduce motion", "Use instant transitions instead of animations.", self.reduced_motion_toggle))

        data_row = QVBoxLayout()
        data_row.setSpacing(SPACE_2)
        clear_btn = DangerButton("Clear chat history")
        clear_btn.clicked.connect(self.clear_history_requested.emit)
        setup_btn = SecondaryButton("Run setup again")
        setup_btn.clicked.connect(self.rerun_setup_requested.emit)
        data_row.addWidget(clear_btn)
        data_row.addWidget(setup_btn)
        updates_btn = SecondaryButton("Check for updates")
        updates_btn.clicked.connect(self.updates_requested.emit)
        data_row.addWidget(updates_btn)
        layout.addLayout(data_row)
        self.update_download_btn = SecondaryButton("Download update")
        self.update_download_btn.clicked.connect(self.update_download_requested.emit)
        self.update_download_btn.hide()
        layout.addWidget(self.update_download_btn)
        self.update_install_btn = SecondaryButton("Install update and close Notch")
        self.update_install_btn.clicked.connect(self.update_install_requested.emit)
        self.update_install_btn.hide()
        layout.addWidget(self.update_install_btn)

        layout.addSpacing(SPACE_4)
        layout.addStretch()
        scroll.setWidget(body)
        return scroll

    def _build_models_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_3)

        top = QHBoxLayout()
        top.setSpacing(SPACE_2)
        self.back_from_models_btn = SecondaryButton("‹ Back")
        self.back_from_models_btn.clicked.connect(self.close_models_browser)
        self.models_page_title = HeadingLabel("More models")
        top.addWidget(self.back_from_models_btn)
        top.addWidget(self.models_page_title, 1)
        layout.addLayout(top)

        self.model_search_input = ChatLineEdit("Search models")
        self.model_search_input.setAccessibleName("Search models")
        self.model_search_input.textChanged.connect(self._render_browsed_models)
        layout.addWidget(self.model_search_input)

        self.models_status_label = CaptionLabel("Looking…")
        layout.addWidget(self.models_status_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.browsed_model_list = ModelChoiceList()
        self.browsed_model_list.selected.connect(self._on_browsed_model_selected)
        scroll.setWidget(self.browsed_model_list)
        layout.addWidget(scroll, 1)
        return page

    # ---- Navigation: Your AI <-> More models ---------------------------
    @property
    def models_browser_open(self) -> bool:
        return self._stack.currentWidget() is self._models_page

    def open_models_browser(self) -> None:
        self.model_search_input.clear()
        self.models_page_title.setText(f"More {PROVIDER_DISPLAY_NAMES.get(self._current_provider, '')} models".strip())
        self.models_status_label.setText("Looking…")
        self.models_status_label.show()
        self.browsed_model_list.set_items([], "")
        self._stack.setCurrentWidget(self._models_page)
        self.models_browse_requested.emit(self._current_provider)

    def close_models_browser(self) -> None:
        self._stack.setCurrentWidget(self._main_page)

    def set_browsed_models(self, models: list[ModelOption], *, error: str = "") -> None:
        if error:
            self._browsed_models = []
            self.browsed_model_list.set_items([], "")
            self.models_status_label.setText(error)
            self.models_status_label.show()
            return
        self._browsed_models = list(models)
        self._render_browsed_models()

    def _render_browsed_models(self) -> None:
        query = self.model_search_input.text()
        shown = filter_models(self._browsed_models, query)
        if not shown:
            self.browsed_model_list.set_items([], "")
            self.models_status_label.setText("Nothing found. Only models that can see are listed.")
            self.models_status_label.show()
            return
        self.models_status_label.hide()
        items = [
            ChoiceItem(
                value=m.id,
                title=m.name or model_display_name(m.id),
                detail=m.detail if m.detail else ("" if m.name == m.id else m.id),
                badge=m.badge,
            )
            for m in shown
        ]
        self.browsed_model_list.set_items(items, self._current_model)

    def _on_browsed_model_selected(self, model_id: str) -> None:
        self._current_model = model_id
        self.model_selected.emit(self._current_provider, model_id)
        self.option_changed.emit("model", model_id)
        self._refresh_model_cards()
        self.close_models_browser()

    # ---- Model Cards, Speed, Live Pair ---------------------------------
    def _refresh_model_cards(self) -> None:
        opts = curated_models_for(self._current_provider, self._current_model)
        self.model_heading.setVisible(bool(opts))
        self.model_list.setVisible(bool(opts))
        items = [
            ChoiceItem(value=m.id, title=m.name, detail=m.detail, badge=m.badge)
            for m in opts
        ]
        self.model_list.set_items(items, self._current_model)
        self.more_models_btn.setVisible(self._current_provider in BROWSABLE_PROVIDERS)
        self.custom_url_input.setVisible(self._current_provider == "custom")

        is_chat = self._current_provider == "chatgpt"
        self.speed_container.setVisible(is_chat)
        self.sign_in_btn.setVisible(is_chat)
        self.test_conn_btn.setVisible(not is_chat)
        self.speed_normal_btn.setStyleSheet(build_tab_button_style(active=(self._current_speed != "priority")))
        self.speed_fast_btn.setStyleSheet(build_tab_button_style(active=(self._current_speed == "priority")))

        pair = live_pair_for(self._current_provider)
        self.live_pair_row.setVisible(pair is not None)
        if pair is not None:
            is_live = is_live_model(self._current_provider, self._current_model)
            self.live_pair_toggle.setChecked(is_live and self.live_toggle.isChecked(), emit=False)
            svc_name = PROVIDER_DISPLAY_NAMES.get(self._current_provider, self._current_provider)
            self.live_pair_row.caption_label.setText(
                f"Non-local voice requests and screen frames go to {svc_name} after local recognition."
                if is_live
                else "Follows along as you talk. Costs more."
            )
            self.live_pair_row.caption_label.show()

    def _on_model_card_selected(self, model_id: str) -> None:
        self._current_model = model_id
        self.model_selected.emit(self._current_provider, model_id)
        self.option_changed.emit("model", model_id)
        self._refresh_model_cards()
        self._update_who_hears()

    def _on_speed_selected(self, speed: str) -> None:
        self._current_speed = speed
        self.option_changed.emit("speed", speed)
        self._refresh_model_cards()

    def _on_live_pair_toggled(self, on: bool) -> None:
        pair = live_pair_for(self._current_provider)
        if pair is None:
            return
        quiet, live = pair
        chosen = live if on else quiet
        self._current_model = chosen.id
        self.option_changed.emit("live_audio_opt_in", bool(on))
        self.live_toggle.setChecked(bool(on), emit=False)
        self.model_selected.emit(self._current_provider, chosen.id)
        self.option_changed.emit("model", chosen.id)
        self._refresh_model_cards()
        self._update_who_hears()

    def _on_live_opt_in_changed(self, on: bool) -> None:
        if live_pair_for(self._current_provider):
            self._on_live_pair_toggled(on)
        else:
            self.option_changed.emit("live_audio_opt_in", bool(on))
            self._update_who_hears()

    def _on_provider_changed(self) -> None:
        pid = self.provider_combo.currentData()
        if pid:
            self.key_input.clear()
            self._current_provider = str(pid)
            self._current_model = default_model_for(self._current_provider)
            self.option_changed.emit("provider", self._current_provider)
            self.option_changed.emit("model", self._current_model)
            self._refresh_model_cards()
            self._update_who_hears()

    def _on_review_changed(self) -> None:
        mode = self.review_combo.currentData()
        if mode:
            self.option_changed.emit("review_mode", str(mode))

    def show_status(self, message: str) -> None:
        self.status_label.setText(message)
        self.status_label.setVisible(bool(message))

    def _on_save_key(self) -> None:
        key = self.key_input.text().strip()
        pid = str(self.provider_combo.currentData() or "custom")
        if key:
            self.api_key_submitted.emit(pid, key)
            self.key_input.clear()
            self.show_status("Key saved securely in Windows Credential Manager.")

    def _update_who_hears(self) -> None:
        if self.live_toggle.isChecked() and self._current_provider in ("openai", "gemini", "openrouter"):
            provider_name = PROVIDER_DISPLAY_NAMES.get(self._current_provider, self.provider_combo.currentText())
            self.who_hears_label.setText(f"After local command recognition, non-local voice requests and screen frames go to {provider_name}. Approval audio stays local.")
        else:
            self.who_hears_label.setText("Microphone audio stays on this PC with local Whisper.")

    def load_preferences(self, prefs: dict[str, Any]) -> None:
        pid = str(prefs.get("provider") or "custom")
        self._current_provider = pid
        self._current_model = str(prefs.get("model") or default_model_for(pid))
        self._current_speed = str(prefs.get("speed") or "")
        for key, editor in self.hotkey_editors.items():
            editor.set_shortcut((prefs.get("hotkeys") or {}).get(key, ""))
        for key, combo in self.language_combos.items():
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(prefs.get(key, "auto" if key == "speech_language" else "en"))))
            combo.blockSignals(False)
        for key, toggle in self.extra_toggles.items():
            toggle.setChecked(bool(prefs.get(key, False)), emit=False)
        self.instructions_input.setText(str(prefs.get("custom_instructions") or ""))

        idx = self.provider_combo.findData(pid)
        if idx >= 0:
            self.provider_combo.blockSignals(True)
            self.provider_combo.setCurrentIndex(idx)
            self.provider_combo.blockSignals(False)

        mode = prefs.get("review_mode", "matters")
        ridx = self.review_combo.findData(mode)
        if ridx >= 0:
            self.review_combo.blockSignals(True)
            self.review_combo.setCurrentIndex(ridx)
            self.review_combo.blockSignals(False)

        self.custom_url_input.setText(str(prefs.get("custom_base_url") or ""))
        self.voice_toggle.setChecked(bool(prefs.get("voice_enabled", True)), emit=False)
        self.live_toggle.setChecked(bool(prefs.get("live_audio_opt_in", False)), emit=False)
        self.reduced_motion_toggle.setChecked(bool(prefs.get("reduced_motion", False)), emit=False)
        self._refresh_model_cards()
        self._update_who_hears()
