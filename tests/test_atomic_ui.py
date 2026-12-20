from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from ui.atoms import EyeExpression, MicButton, PixelEyesWidget
from ui.molecules import ChatInputBar, ChatTranscript, NotchHeader, render_transcript_html
from ui.organisms import ChatPanel
from ui.templates import NotchShell


def test_input_bar_emits_signals(qapp):
    input_bar = ChatInputBar()
    submitted = []
    mic_clicks = []
    input_bar.submitted.connect(lambda: submitted.append(input_bar.input.text()))
    input_bar.mic_pressed.connect(lambda: mic_clicks.append(True))

    input_bar.input.setText("hello notch")
    QTest.keyClick(input_bar.input, Qt.Key.Key_Return)
    assert submitted == ["hello notch"]

    assert isinstance(input_bar.ptt_btn, MicButton)
    input_bar.ptt_btn.left_pressed.emit()
    assert mic_clicks == [True]


def test_transcript_molecule_renders_messages(qapp):
    html_out = render_transcript_html([
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there."},
    ])
    assert "Hello" in html_out
    assert "Hi there." in html_out

    transcript = ChatTranscript()
    transcript.render_messages([{"role": "user", "content": "Hi"}])
    assert "Hi" in transcript.toPlainText()


def test_shell_toggles_between_eyes_and_chat(qapp):
    shell = NotchShell()
    try:
        assert isinstance(shell.header, NotchHeader)
        assert isinstance(shell.chat_page, ChatPanel)
        assert isinstance(shell.eyes_widget, PixelEyesWidget)
        assert hasattr(shell, "workflows_page")
        assert hasattr(shell, "settings_page")
        assert hasattr(shell, "setup_page")

        assert shell.expanded is False
        assert shell.eyes_widget.isHidden() is False
        assert shell.chat_page.isHidden() is True

        shell.expand()
        assert shell.expanded is True
        assert shell.eyes_widget.isHidden() is True
        assert shell.chat_page.isHidden() is False

        shell.collapse()
        assert shell.expanded is False
        assert shell.eyes_widget.isHidden() is False
        assert shell.chat_page.isHidden() is True
    finally:
        shell.close()


def test_pixel_eyes_atom_renders_all_expressions_and_blinks(qapp):
    eyes = PixelEyesWidget()
    try:
        eyes.show()
        for expr in EyeExpression:
            eyes.set_state(expr, "idle", animate=False)
            assert eyes.expression == expr
            assert not eyes.grab().isNull()

        eyes.set_state(EyeExpression.NEUTRAL, "idle", animate=True)
        eyes.trigger_blink()
        assert eyes._blinking is True
        eyes._tick_animation()
        assert not eyes.grab().isNull()

        eyes._enter_sleepy_idle()
        assert eyes.is_sleeping is True
        assert eyes.expression == EyeExpression.SLEEPY

        eyes.look_at_point(1400, 600, hold_ms=1000, source="target")
        assert eyes.is_sleeping is True
        eyes.poke()
        assert eyes.is_sleeping is False
        assert eyes.expression == EyeExpression.NEUTRAL

        eyes.look_at_point(1400, 600, hold_ms=1000, source="target")
        for _ in range(8):
            eyes._tick_animation()
        assert eyes._cur_gaze_dx != 0.0 or eyes._cur_gaze_dy != 0.0

        eyes._release_gaze_hold()
        eyes._step_idle_gaze()
        assert (eyes._target_gaze_dx, eyes._target_gaze_dy) != (0.0, 0.0) or eyes._gaze_mode == "auto"
    finally:
        eyes.set_active(False)
        eyes.close()
