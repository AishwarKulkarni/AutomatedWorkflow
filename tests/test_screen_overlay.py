from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect

from ui.templates.screen_overlay import ScreenOverlay, compute_reply_box_rect


def test_reply_box_positions_right_and_flips_left_near_edge():
    work = QRect(0, 0, 1280, 720)
    # Normal position: right of cursor
    rect = compute_reply_box_rect(QPoint(300, 200), (260, 80), work)
    assert rect.left() > 300
    assert work.contains(rect)

    # Near right edge: flips left of cursor
    rect_edge = compute_reply_box_rect(QPoint(1220, 200), (260, 80), work)
    assert rect_edge.right() < 1220
    assert work.contains(rect_edge)

    # Near bottom edge: flips above cursor
    rect_bottom = compute_reply_box_rect(QPoint(300, 700), (260, 80), work)
    assert rect_bottom.bottom() < 700
    assert work.contains(rect_bottom)


def test_pointer_reply_box_three_line_cap_and_suppression(qapp):
    overlay = ScreenOverlay()
    try:
        long_reply = " ".join(f"sentence{i}" for i in range(40))
        overlay.show_reply(long_reply, complete=True, cursor=QPoint(100, 100))
        assert overlay.reply_visible is True
        lines = overlay.visible_reply_lines()
        assert 1 <= len(lines) <= 3
        assert "sentence39" in lines[-1]

        # Suppression hides reply when Expanded View is open
        overlay.set_suppressed(True)
        assert overlay.reply_visible is False
        overlay.show_reply("ignored while expanded", complete=True)
        assert "ignored" not in overlay.reply_text

        overlay.set_suppressed(False)
        overlay.hide_reply()
        assert overlay.reply_visible is False
    finally:
        overlay.close()
