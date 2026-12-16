from unittest.mock import MagicMock

from ui.ui import INPUT_PLACEHOLDER, Notch


def _make_notch(monkeypatch):
    monkeypatch.setattr("ui.ui.HotkeyThread", MagicMock)
    monkeypatch.setattr("ui.ui.VoiceTranscriber", MagicMock)
    monkeypatch.setattr("ui.ui.TTSManager", MagicMock)
    monkeypatch.setattr("ui.ui.EchoReferenceBuffer", MagicMock)
    return Notch()


def test_expanded_shows_status_only_in_textfield_and_collapsed_shows_one_word(qapp, monkeypatch):
    notch = _make_notch(monkeypatch)
    try:
        notch._on_status_updated("Opening brave...", "Opening")
        assert notch.expanded is False
        assert notch.status_label.isHidden() is False
        assert notch.status_label.text() == "Opening"
        assert notch.input.placeholderText() == "Opening brave..."

        notch.expand()
        assert notch.status_label.isHidden() is True
        assert notch.input.placeholderText() == "Opening brave..."

        notch._on_status_updated("Taking screenshot...", "Looking")
        assert notch.status_label.isHidden() is True
        assert notch.input.placeholderText() == "Taking screenshot..."

        notch.collapse()
        assert notch.status_label.isHidden() is False
        assert notch.status_label.text() == "Looking"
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

        notch._on_approval_requested({})
        assert notch.approval_bar.isHidden() is True
        assert not hasattr(notch, "subagent_checkbox")
        assert notch.input.placeholderText() in ("Taking screenshot...", INPUT_PLACEHOLDER)
    finally:
        notch._status_dismiss_timer.stop()
        notch.close()
