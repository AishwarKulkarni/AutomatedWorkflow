from __future__ import annotations

from PyQt6.QtCore import Qt

from ui.templates.approval_overlay import ApprovalOverlay


def test_approval_overlay_is_non_focusable_and_enforces_400ms_settle_for_mouse_and_keyboard(qapp):
    now = [0.0]
    sheet = ApprovalOverlay(clock=lambda: now[0])
    decisions: list[tuple[str, bool, str]] = []
    sheet.decided.connect(lambda tok, ok, src: decisions.append((tok, ok, src)))
    try:
        assert bool(sheet.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus) is True

        sheet.open_request(
            token="t1",
            title="Delete file?",
            detail_text="App: explorer.exe",
            risk="delete",
            needs_scroll=False,
            voice_allowed=False,
        )
        # Before 400 ms settle: BOTH mouse and keyboard approve MUST fail
        assert sheet.allow_ready is False
        assert sheet.allow_btn.isEnabled() is False
        assert sheet.try_keyboard_approve() is False
        assert sheet.try_voice_decision(True) is False  # hand-only category

        # After 400 ms settle: keyboard Ctrl+Shift+Enter works; voice STILL blocked
        now[0] = 0.5
        sheet._on_settle_complete()
        assert sheet.allow_ready is True
        assert sheet.try_voice_decision(True) is False
        assert sheet.try_keyboard_approve() is True
        assert decisions == [("t1", True, "keyboard")]
    finally:
        sheet.close()


def test_approval_overlay_requires_scroll_to_end_for_long_text(qapp):
    now = [0.0]
    sheet = ApprovalOverlay(clock=lambda: now[0])
    try:
        sheet.open_request(
            token="t2",
            title="Send long message?",
            detail_text="\n".join(f"line {i}" for i in range(40)),
            risk="send",
            needs_scroll=True,
            voice_allowed=True,
        )
        now[0] = 1.0
        sheet._on_settle_complete()
        # Settle passed, but not scrolled to end yet
        assert sheet.allow_ready is False
        assert sheet.try_keyboard_approve() is False

        sheet.mark_scrolled_to_end()
        assert sheet.allow_ready is True
        assert sheet.try_voice_decision(True) is True
    finally:
        sheet.close()
