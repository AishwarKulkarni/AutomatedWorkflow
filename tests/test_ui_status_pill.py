import unicodedata
from unittest.mock import patch, MagicMock
import pytest
from PyQt6.QtWidgets import QApplication
from ui.ui import Notch, strip_emojis, STATUS_PILL_ACTIVE_STYLE, STATUS_PILL_DONE_STYLE


def has_emoji(text: str) -> bool:
    """Check if any character in text is an emoji or pictograph."""
    for ch in text:
        cat = unicodedata.category(ch)
        cp = ord(ch)
        if cat in ('So', 'Sk') or cp > 0xFFFF or (0x2600 <= cp <= 0x27BF) or cp in (0x200D, 0xFE0E, 0xFE0F):
            return True
    return False


def test_strip_emojis():
    """Verify strip_emojis removes all pictographs, emojis, and symbols."""
    raw_samples = [
        ("Reading guide 📖", "Reading guide"),
        ("Focusing app 🎯", "Focusing app"),
        ("Executing actions ⚡🚀", "Executing actions"),
        ("Done ✅", "Done"),
        ("Sending shortcut ⌨️", "Sending shortcut"),
    ]
    for raw, expected in raw_samples:
        cleaned = strip_emojis(raw)
        assert cleaned == expected
        assert not has_emoji(cleaned)


@pytest.fixture
def notch_widget(qapp):
    """Fixture that instantiates Notch with background threads mocked to prevent side-effects."""
    with patch("ui.ui.HotkeyThread"), \
         patch("ui.ui.VoiceTranscriber"), \
         patch("ui.ui.TTSManager"), \
         patch("ui.ui.ActionController"), \
         patch("ui.ui.WakeWordListener"):
        notch = Notch()
        notch.show()
        yield notch
        notch.hide()
        notch.deleteLater()


def test_status_pill_initially_hidden(notch_widget):
    """Verify status pill is initialized cleanly and hidden by default."""
    assert hasattr(notch_widget, "status_pill")
    assert notch_widget.status_pill.objectName() == "StatusPill"
    assert notch_widget.status_pill.text() == ""
    assert not notch_widget.status_pill.isVisible()


def test_status_pill_active_transition(notch_widget):
    """Verify status pill displays active plain-text status with zero emojis."""
    notch_widget._on_status_updated("Focusing app")

    assert notch_widget.status_pill.text() == "Focusing app"
    assert notch_widget.status_pill.isVisible()
    assert not has_emoji(notch_widget.status_pill.text())
    assert "StatusPill" in notch_widget.status_pill.styleSheet()


def test_status_pill_strips_emojis_on_update(notch_widget):
    """Verify status pill strictly sanitizes text to contain zero emojis even if sent with emojis."""
    notch_widget._on_status_updated("Reading guide 📖✨")

    assert notch_widget.status_pill.text() == "Reading guide"
    assert not has_emoji(notch_widget.status_pill.text())


def test_status_pill_completion_transition_and_dismiss(notch_widget):
    """Verify status pill transitions to subtle completion state and dismisses on timer."""
    notch_widget._on_status_updated("Reading guide")
    assert notch_widget.status_pill.isVisible()

    # Transition to completion state
    notch_widget._on_status_updated("Done")
    assert notch_widget.status_pill.text() == "Done"
    assert notch_widget.status_pill.isVisible()
    assert not has_emoji(notch_widget.status_pill.text())
    assert notch_widget._status_dismiss_timer.isActive()

    # Trigger dismissal timeout
    notch_widget._dismiss_status()
    assert notch_widget.status_pill.text() == ""
    assert not notch_widget.status_pill.isVisible()


def test_status_dismissed_on_new_chat(notch_widget):
    """Verify status pill is cleanly dismissed when a new chat starts."""
    notch_widget._on_status_updated("Executing actions")
    assert notch_widget.status_pill.isVisible()

    notch_widget.start_new_chat()
    assert notch_widget.status_pill.text() == ""
    assert not notch_widget.status_pill.isVisible()


def test_status_dismissed_on_error(notch_widget):
    """Verify status pill is cleanly dismissed if an agent error occurs."""
    notch_widget._on_status_updated("Executing actions")
    assert notch_widget.status_pill.isVisible()

    notch_widget._on_error("Test failure")
    assert notch_widget.status_pill.text() == ""
    assert not notch_widget.status_pill.isVisible()
