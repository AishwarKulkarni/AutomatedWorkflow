from unittest.mock import MagicMock

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from ui.tokens import AGENT_EYE_COLOR_MAP
from ui.ui import EyeExpression, INPUT_PLACEHOLDER, Notch


def _make_notch(monkeypatch):
    monkeypatch.setattr("ui.ui.HotkeyThread", MagicMock)
    monkeypatch.setattr("ui.ui.VoiceTranscriber", MagicMock)
    monkeypatch.setattr("ui.ui.TTSManager", MagicMock)
    monkeypatch.setattr("ui.ui.EchoReferenceBuffer", MagicMock)
    return Notch()


def test_expanded_shows_status_only_in_textfield_and_collapsed_drives_eye_states(qapp, monkeypatch):
    notch = _make_notch(monkeypatch)
    try:
        assert notch.expanded is False
        assert notch.eyes_widget.isHidden() is False
        assert notch.eyes_widget.expression == EyeExpression.NEUTRAL

        notch._on_status_updated("Opening brave...", "Opening")
        assert notch.eyes_widget.agent_state == "think"
        assert notch.eyes_widget.expression == EyeExpression.FOCUSED
        assert notch.input.placeholderText() == "Opening brave..."

        notch.expand()
        assert notch.eyes_widget.isHidden() is True
        assert notch.input.placeholderText() == "Opening brave..."

        notch._on_status_updated("Taking screenshot...", "Looking")
        assert notch.eyes_widget.isHidden() is True
        assert notch.input.placeholderText() == "Taking screenshot..."

        notch.collapse()
        assert notch.eyes_widget.isHidden() is False
        assert notch.eyes_widget.agent_state == "scan"
        assert notch.eyes_widget.behavior == "scan"

        notch._on_done(success=True)
        assert notch.eyes_widget.agent_state == "done"
        assert notch.eyes_widget.expression == EyeExpression.HAPPY

        notch._on_error("boom")
        assert notch.eyes_widget.agent_state == "error"
        assert notch.eyes_widget.expression == EyeExpression.WORRIED
    finally:
        notch._status_dismiss_timer.stop()
        notch.close()


def test_eyes_agent_state_mapping(qapp, monkeypatch):
    notch = _make_notch(monkeypatch)
    try:
        for state, expected_color in AGENT_EYE_COLOR_MAP.items():
            notch.set_agent_state(state)
            assert notch.eyes_widget.agent_state == state
            assert notch.eyes_widget._color.name().upper() == expected_color.upper()
    finally:
        notch._status_dismiss_timer.stop()
        notch.close()


def test_repeated_clicks_irritate_eyes(qapp, monkeypatch):
    notch = _make_notch(monkeypatch)
    try:
        notch.show()
        QTest.mouseClick(notch.eyes_widget, Qt.MouseButton.LeftButton)
        QTest.mouseClick(notch.eyes_widget, Qt.MouseButton.LeftButton)
        assert notch.eyes_widget.expression == EyeExpression.NEUTRAL

        QTest.mouseClick(notch.eyes_widget, Qt.MouseButton.LeftButton)
        assert notch.eyes_widget.expression == EyeExpression.UNIMPRESSED
        assert notch.eyes_widget.behavior == "irritated"
    finally:
        notch._status_dismiss_timer.stop()
        notch.close()


def test_approval_bar_toggles_and_submits(qapp, monkeypatch):
    notch = _make_notch(monkeypatch)
    try:
        notch.expand()
        assert notch.approval_bar.isHidden() is True

        notch._on_approval_requested({"tool": "run_command", "summary": "run PowerShell command: ls"})
        assert notch.approval_bar.isHidden() is False
        assert "ls" in notch.approval_label.text()
        notch.collapse()
        assert notch.eyes_widget.agent_state == "approval"

        notch.expand()
        notch._on_approval_requested({})
        assert notch.approval_bar.isHidden() is True
        assert not hasattr(notch, "subagent_checkbox")
        assert notch.input.placeholderText() in ("Taking screenshot...", INPUT_PLACEHOLDER)
    finally:
        notch._status_dismiss_timer.stop()
        notch.close()
