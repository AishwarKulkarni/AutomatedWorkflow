"""Organism: First-run 6-step guided SetupPanel inside the Expanded View."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ui.atoms import BodyLabel, CaptionLabel, PrimaryButton, SecondaryButton, TitleLabel
from ui.tokens import SPACE_2, SPACE_3, SPACE_4, WARN, build_scroll_area_style
from ui.molecules.runtime_controls import RuntimeControls
from ui.molecules.provider_setup import ProviderSetup

SETUP_STEPS: tuple[tuple[str, str, str, str], ...] = (
    (
        "welcome",
        "Welcome to Notch",
        "Notch floats quietly at the top of your screen. Local commands run on your PC with zero cloud calls.",
        "Start setup",
    ),
    (
        "mic",
        "Test your microphone",
        "Voice stays on this PC using local Whisper. Notch never switches silently to a cloud audio service.",
        "Continue",
    ),
    (
        "ai",
        "Choose your AI",
        "Choose your AI and connect it here. Download the connector below for ChatGPT Plan.",
        "Continue",
    ),
    (
        "hotkey",
        "Voice hotkey notice",
        "Bare ` toggles voice globally and prevents typing ` in other apps. You can switch to Ctrl+` or Alt+` in Settings.",
        "Continue",
    ),
    (
        "practice",
        "Try 3 quick practice tasks",
        "Choose a task, switch to another app, then release the mouse and keys. Notch waits for a stable window. Use Ctrl+Space to return.\nFor numbered controls, choose a window with buttons or links. You can skip practice and return from Settings.",
        "Finish practice",
    ),
    (
        "ready",
        "Notch is ready",
        "Press Ctrl+Space to open or close Notch, bare ` to speak, and Esc to stop immediately.",
        "Open Chat",
    ),
)


class SetupPanel(QWidget):
    """Guided 6-step first-run onboarding panel."""

    step_changed = pyqtSignal(str)
    hotkey_preset_selected = pyqtSignal(str)
    setup_completed = pyqtSignal()
    practice_requested = pyqtSignal(str)
    practice_skipped = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._index = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, SPACE_2, 0, SPACE_2)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(build_scroll_area_style())
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(content)
        root.addWidget(scroll)
        layout.setSpacing(SPACE_3)

        self.progress_label = CaptionLabel("")
        layout.addWidget(self.progress_label)

        self.title_label = TitleLabel("")
        layout.addWidget(self.title_label)

        self.body_label = BodyLabel("", muted=True)
        layout.addWidget(self.body_label)

        self.hotkey_presets = QWidget()
        preset_layout = QHBoxLayout(self.hotkey_presets)
        preset_layout.setContentsMargins(0, 0, 0, 0)
        preset_layout.setSpacing(SPACE_2)
        for spec, text in (("`", "Keep bare `"), ("Ctrl+`", "Use Ctrl+`"), ("Alt+`", "Use Alt+`")):
            btn = SecondaryButton(text)
            btn.clicked.connect(lambda _c=False, s=spec: self.hotkey_preset_selected.emit(s))
            preset_layout.addWidget(btn)
        self.hotkey_presets.hide()
        layout.addWidget(self.hotkey_presets)

        self.notice_label = CaptionLabel("", color=WARN)
        self.notice_label.hide()
        layout.addWidget(self.notice_label)

        self.ai_setup = ProviderSetup()
        layout.addWidget(self.ai_setup)
        self.runtime_controls = RuntimeControls()
        layout.addWidget(self.runtime_controls)
        self.practice_buttons = QWidget()
        practice_layout = QVBoxLayout(self.practice_buttons)
        for command in ("scroll down", "open downloads", "show numbers"):
            button = SecondaryButton(command.capitalize())
            button.clicked.connect(lambda _, text=command: self.practice_requested.emit(text))
            practice_layout.addWidget(button)
        self.practice_status = CaptionLabel("")
        practice_layout.addWidget(self.practice_status)
        layout.addWidget(self.practice_buttons)
        self._practiced = set()
        self._practice_deferred = False
        layout.addStretch()

        nav = QHBoxLayout()
        nav.setSpacing(SPACE_2)
        self.back_btn = SecondaryButton("Back")
        self.back_btn.clicked.connect(self.prev_step)
        self.next_btn = PrimaryButton("Continue")
        self.next_btn.clicked.connect(self.next_step)
        nav.addWidget(self.back_btn)
        self.skip_btn = SecondaryButton("Skip practice")
        self.skip_btn.clicked.connect(self.skip_practice)
        nav.addWidget(self.skip_btn)
        nav.addStretch()
        nav.addWidget(self.next_btn)
        layout.addSpacing(SPACE_4)
        root.addLayout(nav)

        self._render()

    def practice_result(self, command, message, ok):
        if ok:
            self._practiced.add(command)
        self.practice_status.setText(message)
        self._render()

    def skip_practice(self):
        if self.current_step != "practice":
            return
        self.practice_skipped.emit()
        self._practice_deferred = True
        self.set_step("ready")
        self.step_changed.emit(self.current_step)

    @property
    def current_step(self) -> str:
        return SETUP_STEPS[self._index][0]

    def set_step(self, step_id: str) -> None:
        if step_id == "welcome":
            self._practiced.clear()
            self._practice_deferred = False
            self.practice_status.setText("")
        for idx, (sid, _t, _b, _c) in enumerate(SETUP_STEPS):
            if sid == step_id:
                self._index = idx
                self._render()
                return

    def next_step(self) -> None:
        if self.current_step == "practice" and len(self._practiced) != 3:
            return
        if self._index >= len(SETUP_STEPS) - 1:
            self.setup_completed.emit()
            return
        self._index += 1
        self._render()
        self.step_changed.emit(self.current_step)

    def prev_step(self) -> None:
        if self._index <= 0:
            return
        self._index -= 1
        self._render()
        self.step_changed.emit(self.current_step)

    def _render(self) -> None:
        step_id, title, body, cta = SETUP_STEPS[self._index]
        self.progress_label.setText(f"Step {self._index + 1} of {len(SETUP_STEPS)}")
        self.title_label.setText(title)
        self.body_label.setText(body)
        if step_id == "ready" and self._practice_deferred:
            self.body_label.setText(body + "\nPractice was skipped. You can try it later from Settings > Setup.")
        self.next_btn.setText(cta)
        self.ai_setup.setVisible(step_id == "ai")
        self.runtime_controls.setVisible(step_id in ("mic", "ai"))
        self.runtime_controls.buttons[0].setVisible(step_id == "mic")
        self.runtime_controls.buttons[1].setVisible(step_id == "ai")
        self.runtime_controls.mic_button.setVisible(step_id == "mic")
        self.practice_buttons.setVisible(step_id == "practice")
        self.skip_btn.setVisible(step_id == "practice")
        self.next_btn.setEnabled(step_id != "practice" or len(self._practiced) == 3)
        self.back_btn.setVisible(self._index > 0)
        is_hotkey = step_id == "hotkey"
        self.hotkey_presets.setVisible(is_hotkey)
        self.notice_label.setVisible(is_hotkey)
        if is_hotkey:
            self.notice_label.setText("Change anytime in Settings > Hotkeys.")
