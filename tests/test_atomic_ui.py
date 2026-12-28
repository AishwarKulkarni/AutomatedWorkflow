from ui.atoms import ActionButton, EyeExpression, MicButton, PixelEyesWidget
from ui.molecules import ApprovalBar, ChatInputBar, ChatTranscript, NotchHeader, render_transcript_html
from ui.organisms import ChatPanel, SettingsPanel
from ui.templates import NotchShell


def test_atomic_molecules_emit_clean_signals(qapp):
    approval_bar = ApprovalBar()
    decisions = []
    approval_bar.decision_submitted.connect(decisions.append)

    approval_bar.show_request("write to file notes.txt")
    assert approval_bar.isHidden() is False
    assert "notes.txt" in approval_bar.approval_label.text()
    approval_bar.approve_btn.click()
    approval_bar.cancel_approval_btn.click()
    assert decisions == [True, False]

    input_bar = ChatInputBar()
    submitted = []
    mic_clicks = []
    input_bar.submitted.connect(lambda: submitted.append(input_bar.input.text()))
    input_bar.mic_pressed.connect(lambda: mic_clicks.append(True))

    input_bar.input.setText("hello notch")
    input_bar.input.returnPressed.emit()
    assert submitted == ["hello notch"]

    assert isinstance(input_bar.ptt_btn, MicButton)
    input_bar.ptt_btn.left_pressed.emit()
    assert mic_clicks == [True]


def test_transcript_molecule_renders_messages_and_tool_status(qapp):
    html_out = render_transcript_html([
        {"role": "user", "content": "Open Notepad"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "1", "function": {"name": "open_app", "arguments": '{"app_name": "notepad"}'}}],
        },
        {"role": "assistant", "content": "Opened Notepad."},
    ])
    assert "Open Notepad" in html_out
    assert "Opening notepad..." in html_out
    assert "Opened Notepad." in html_out

    transcript = ChatTranscript()
    transcript.render_messages([{"role": "user", "content": "Hi"}])
    assert "Hi" in transcript.toPlainText()


def test_organisms_and_shell_template_operate_independently(qapp, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    shell = NotchShell(preferred_model_fn=lambda _pid: "llama-3.3-70b-versatile")
    try:
        assert isinstance(shell.header, NotchHeader)
        assert isinstance(shell.chat_page, ChatPanel)
        assert isinstance(shell.settings_page, SettingsPanel)
        assert isinstance(shell.eyes_widget, PixelEyesWidget)
        assert isinstance(shell.approve_btn, ActionButton)

        assert shell.expanded is False
        assert shell.eyes_widget.isHidden() is False
        shell.expand()
        assert shell.expanded is True
        assert shell.eyes_widget.isHidden() is True
        assert shell.pages.isHidden() is False

        applied = []
        shell.settings_page.settings_applied.connect(lambda p, m: applied.append((p, m)))
        shell.settings_page.load_provider("groq")
        shell.settings_page.apply_settings_btn.click()
        assert applied == [("groq", "llama-3.3-70b-versatile")]

        shell.collapse()
        assert shell.expanded is False
        assert shell.eyes_widget.isHidden() is False
        assert shell.pages.isHidden() is True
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
