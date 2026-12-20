from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QEnterEvent, QKeyEvent
from PyQt6.QtTest import QTest

from core.config import ConfigStore
from ui.tokens import AGENT_EYE_COLOR_MAP, COLLAPSED_WIDTH, STOP_CIRCLE_ZONE
from ui.ui import EyeExpression, INPUT_PLACEHOLDER, Notch


def test_collapsed_eyes_and_expanded_chat_ui(qapp, tmp_path):
    store = ConfigStore(tmp_path)
    notch = Notch(config_store=store)
    try:
        assert notch.expanded is False
        assert notch.eyes_widget.isHidden() is False
        assert notch.eyes_widget.expression == EyeExpression.NEUTRAL
        assert notch.chat_page.isHidden() is True
        assert notch.stop_circle.isHidden() is True
        assert notch.width() == COLLAPSED_WIDTH + STOP_CIRCLE_ZONE

        notch.expand()
        assert notch.expanded is True
        assert notch.eyes_widget.isHidden() is True
        assert notch.chat_page.isHidden() is False
        assert notch.input.placeholderText() == INPUT_PLACEHOLDER

        notch.input.setText("Hello Notch")
        notch.send()
        assert notch.input.text() == ""
        assert "Hello Notch" in notch.chat.toPlainText()
        assert store.load_chats() == [{"role": "user", "content": "Hello Notch"}]

        notch.start_new_chat()
        assert notch.chat.toPlainText().strip() == ""
        assert store.load_chats() == []

        evt = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        notch.keyPressEvent(evt)
        assert notch.expanded is False
        assert notch.eyes_widget.isHidden() is False
    finally:
        notch.close()


def test_hover_stop_circle_only_during_active_task(qapp, tmp_path):
    notch = Notch(config_store=ConfigStore(tmp_path))
    try:
        notch.show()
        assert notch.stop_circle.isHidden() is True

        notch.set_task_active(True)
        # Not hovered yet
        assert notch.stop_circle.isHidden() is True

        notch.enterEvent(QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
        assert notch.stop_circle.isHidden() is False

        stopped = []
        notch.stop_requested.connect(lambda: stopped.append(True))
        notch.stop_circle.click()
        assert stopped == [True]
        assert notch.task_active is False
        assert notch.stop_circle.isHidden() is True
    finally:
        notch.close()


def test_eyes_agent_state_mapping(qapp, tmp_path):
    notch = Notch(config_store=ConfigStore(tmp_path))
    try:
        for state, expected_color in AGENT_EYE_COLOR_MAP.items():
            notch.set_agent_state(state)
            assert notch.eyes_widget.agent_state == state
            assert notch.eyes_widget._color.name().upper() == expected_color.upper()
    finally:
        notch.close()


def test_repeated_clicks_irritate_eyes(qapp, tmp_path):
    notch = Notch(config_store=ConfigStore(tmp_path))
    try:
        notch.show()
        QTest.mouseClick(notch.eyes_widget, Qt.MouseButton.LeftButton)
        QTest.mouseClick(notch.eyes_widget, Qt.MouseButton.LeftButton)
        assert notch.eyes_widget.expression == EyeExpression.NEUTRAL

        QTest.mouseClick(notch.eyes_widget, Qt.MouseButton.LeftButton)
        assert notch.eyes_widget.expression == EyeExpression.UNIMPRESSED
        assert notch.eyes_widget.behavior == "irritated"
    finally:
        notch.close()


def test_collapsed_reply_shows_pointer_reply_box(qapp, tmp_path):
    store = ConfigStore(tmp_path)
    notch = Notch(config_store=store)
    try:
        notch.append_assistant_reply("Done scrolling.")
        assert notch.overlay.reply_visible is True
        assert "Done scrolling." in notch.overlay.reply_text
        assert store.load_chats() == [{"role": "assistant", "content": "Done scrolling."}]
    finally:
        notch.close()
