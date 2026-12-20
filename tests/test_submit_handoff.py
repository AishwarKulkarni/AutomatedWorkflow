"""Typed submission must release Enter before desktop takeover checks run."""
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
import pytest

from core.agent import NotchAgent
from core.config import ConfigStore
from drivers.base import UserInputState
from tests.fakes import FakeDriver
from ui.ui import Notch


@pytest.mark.parametrize("target", ["downloads", "brave"])
@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_submission_does_not_count_as_user_takeover(qapp, tmp_path, target, key):
    driver = FakeDriver()
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, async_turns=False,
                       provider_factory=lambda *_: pytest.fail("Open command reached AI"))
    try:
        notch.expand()
        notch.input.setText("open " + target)
        driver.input_state = UserInputState(key_down=True)
        QTest.keyPress(notch.input, key)
        assert driver.events == []
        driver.input_state = UserInputState()
        QTest.keyRelease(notch.input, key)
        assert driver.events == [("open", target)], notch.chat.toPlainText()
        assert "Task stopped" not in notch.chat.toPlainText()
    finally:
        agent.shutdown()
        notch.close()

def test_held_enter_submits_once_and_new_input_still_blocks(qapp, tmp_path):
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtWidgets import QApplication
    driver = FakeDriver()
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, async_turns=False)
    try:
        notch.input.setText("open downloads")
        QTest.keyPress(notch.input, Qt.Key.Key_Return)
        for _ in range(4):
            QApplication.sendEvent(notch.input, QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "", True))
            QApplication.sendEvent(notch.input, QKeyEvent(
                QEvent.Type.KeyRelease, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "", True))
        assert driver.events == []
        QTest.keyRelease(notch.input, Qt.Key.Key_Return)
        assert driver.events == [("open", "downloads")]

        notch.input.setText("open brave")
        QTest.keyPress(notch.input, Qt.Key.Key_Return)
        driver.input_state = UserInputState(key_down=True)
        QTest.keyRelease(notch.input, Qt.Key.Key_Return)
        assert driver.events == [("open", "downloads")]
        assert "Task stopped" in notch.chat.toPlainText()
    finally:
        agent.shutdown()
        notch.close()


def test_settings_line_edits_keep_native_enter_signal(qapp):
    from ui.atoms import ChatLineEdit
    field = ChatLineEdit()
    committed = []
    submitted = []
    field.returnPressed.connect(lambda: committed.append(True))
    field.submit_released.connect(lambda: submitted.append(True))
    field.setText("model-name")
    QTest.keyPress(field, Qt.Key.Key_Return)
    assert committed == [True] and submitted == []
    QTest.keyRelease(field, Qt.Key.Key_Return)
    assert submitted == [True]
    field.close()
