"""Template: Click-through ScreenOverlay hosting Pointer Reply Box, marks, numbers, and Virtual Pointer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QTimer, Qt
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetrics, QPaintEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from ui.tokens import (
    ACCENT,
    BG,
    BODY_PX,
    BORDER,
    CAPTION_PX,
    FONT,
    ON_ACCENT,
    PANEL_ALPHA_BG,
    RADIUS_CARD,
    RADIUS_CONTROL,
    REPLY_BOX_DISMISS_MS,
    REPLY_BOX_FADE_MS,
    REPLY_BOX_MAX_LINES,
    REPLY_BOX_MAX_WIDTH,
    REPLY_BOX_OFFSET,
    REPLY_BOX_PADDING,
    TEXT,
)


@dataclass(frozen=True)
class OverlayMark:
    """Normalized (0..1000) overlay mark: 'label', 'box', or 'line'."""

    kind: str  # "label" | "box" | "line"
    x: int
    y: int
    x2: int = 0
    y2: int = 0
    text: str = ""


@dataclass(frozen=True)
class NumberBadge:
    """Temporary Numbered Control badge rendered over a foreground UI control."""

    number: int
    x: int  # normalized 0..1000
    y: int  # normalized 0..1000
    w: int = 0
    h: int = 0


def compute_reply_box_rect(
    cursor: QPoint,
    box_size: tuple[int, int],
    work_area: QRect,
    offset: tuple[int, int] = REPLY_BOX_OFFSET,
) -> QRect:
    """Position the Pointer Reply Box to the right of cursor, flipping left near the edge."""
    w, h = box_size
    ox, oy = offset
    x = cursor.x() + ox
    y = cursor.y() + oy

    # Flip to the left of cursor if right edge would overflow monitor work area
    if x + w > work_area.right():
        x = cursor.x() - ox - w
    # Flip above cursor if bottom edge would overflow
    if y + h > work_area.bottom():
        y = cursor.y() - oy - h

    # Clamp strictly inside work area
    x = max(work_area.left(), min(x, max(work_area.left(), work_area.right() - w)))
    y = max(work_area.top(), min(y, max(work_area.top(), work_area.bottom() - h)))
    return QRect(x, y, w, h)


def wrap_reply_lines(text: str, font: QFont, max_text_width: int) -> list[str]:
    """Word-wrap text into lines matching the rendered font width."""
    metrics = QFontMetrics(font)
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if metrics.horizontalAdvance(candidate) <= max_text_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _parse_rgba(css: str) -> QColor:
    if css.startswith("rgba(") and css.endswith(")"):
        parts = [p.strip() for p in css[5:-1].split(",")]
        if len(parts) == 4:
            return QColor(int(parts[0]), int(parts[1]), int(parts[2]), int(float(parts[3])))
    return QColor(BG)


class ScreenOverlay(QWidget):
    """Separate transparent, click-through, non-focusable overlay over the primary display."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._apply_geometry()

        # Pointer Reply Box state
        self._reply_text = ""
        self._reply_visible = False
        self._reply_opacity = 0.0
        self._reply_suppressed = False
        self._cursor_pos = QPoint(200, 200)
        self._scroll_offset_lines = 0.0
        self._reduced_motion = False

        # Phase 2 overlay state
        self._marks: list[OverlayMark] = []
        self._numbers: list[NumberBadge] = []
        self._virtual_pointer: QPointF | None = None

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self._begin_fade_out)

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(16)
        self._fade_timer.timeout.connect(self._step_fade)

        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(33)
        self._cursor_timer.timeout.connect(self._poll_cursor)

    def _apply_geometry(self) -> None:
        primary = QApplication.primaryScreen()
        if primary is not None:
            self.setGeometry(primary.geometry())

    def _work_area(self) -> QRect:
        primary = QApplication.primaryScreen()
        if primary is not None:
            return primary.availableGeometry()
        return self.rect()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)

    def apply_platform_flags(self, exclude_fn=None, click_through_fn=None) -> None:
        """Apply OS window isolation flags injected by coordinator (keeps ui/ ctypes-free)."""
        hwnd = int(self.winId())
        if click_through_fn is not None:
            click_through_fn(hwnd)
        if exclude_fn is not None:
            exclude_fn(hwnd, exclude=True)

    # ---- Pointer Reply Box API ----------------------------------------
    @property
    def reply_visible(self) -> bool:
        return self._reply_visible and not self._reply_suppressed and self._reply_opacity > 0.0

    @property
    def reply_text(self) -> str:
        return self._reply_text

    def set_suppressed(self, suppressed: bool) -> None:
        """Suppress Pointer Reply Box while Expanded View is open."""
        self._reply_suppressed = bool(suppressed)
        if self._reply_suppressed:
            self._dismiss_timer.stop()
            self._fade_timer.stop()
            self._cursor_timer.stop()
        self.update()

    def show_reply(
        self,
        text: str,
        *,
        complete: bool = True,
        cursor: QPoint | None = None,
    ) -> None:
        """Show or stream-update the 3-line auto-scrolling Pointer Reply Box."""
        cleaned = (text or "").strip()
        if not cleaned or self._reply_suppressed:
            return
        self._reply_text = cleaned
        self._reply_visible = True
        self._reply_opacity = 1.0
        self._fade_timer.stop()
        self._dismiss_timer.stop()
        self._cursor_pos = cursor if cursor is not None else QCursor.pos()
        if not self._cursor_timer.isActive():
            self._cursor_timer.start()
        if complete:
            self._dismiss_timer.start(REPLY_BOX_DISMISS_MS)
        if not self.isVisible():
            self.show()
        self.update()

    def hide_reply(self) -> None:
        self._dismiss_timer.stop()
        self._fade_timer.stop()
        self._cursor_timer.stop()
        self._reply_visible = False
        self._reply_opacity = 0.0
        self._reply_text = ""
        self.update()
        self._maybe_hide_window()

    def _begin_fade_out(self) -> None:
        if self._reduced_motion:
            self.hide_reply()
            return
        self._fade_timer.start()

    def _step_fade(self) -> None:
        step = 16.0 / max(1, REPLY_BOX_FADE_MS)
        self._reply_opacity = max(0.0, self._reply_opacity - step)
        if self._reply_opacity <= 0.0:
            self.hide_reply()
            return
        self.update()

    def _poll_cursor(self) -> None:
        if not self.reply_visible:
            self._cursor_timer.stop()
            return
        pos = QCursor.pos()
        if pos != self._cursor_pos:
            self._cursor_pos = pos
            self.update()

    def visible_reply_lines(self) -> list[str]:
        """Return the last REPLY_BOX_MAX_LINES wrapped lines for rendering/tests."""
        font = QFont(FONT.split(",")[0].strip().strip("'"))
        font.setPixelSize(BODY_PX)
        max_text_w = REPLY_BOX_MAX_WIDTH - (REPLY_BOX_PADDING * 2)
        all_lines = wrap_reply_lines(self._reply_text, font, max_text_w)
        return all_lines[-REPLY_BOX_MAX_LINES:]

    def current_reply_rect(self) -> QRect | None:
        if not self._reply_text:
            return None
        lines = self.visible_reply_lines()
        if not lines:
            return None
        font = QFont(FONT.split(",")[0].strip().strip("'"))
        font.setPixelSize(BODY_PX)
        fm = QFontMetrics(font)
        line_h = fm.height() + 2
        text_w = max(fm.horizontalAdvance(line) for line in lines)
        box_w = min(REPLY_BOX_MAX_WIDTH, text_w + REPLY_BOX_PADDING * 2 + 4)
        box_h = len(lines) * line_h + REPLY_BOX_PADDING * 2
        return compute_reply_box_rect(self._cursor_pos, (box_w, box_h), self._work_area())

    # ---- Phase 2 Marks, Numbers & Virtual Pointer ----------------------
    def set_marks(self, marks: Sequence[OverlayMark]) -> None:
        self._marks = list(marks)
        if self._marks and not self.isVisible():
            self.show()
        self.update()
        self._maybe_hide_window()

    def clear_marks(self) -> None:
        self._marks.clear()
        self.update()
        self._maybe_hide_window()

    def set_numbers(self, badges: Sequence[NumberBadge]) -> None:
        self._numbers = list(badges)
        if self._numbers and not self.isVisible():
            self.show()
        self.update()
        self._maybe_hide_window()

    def clear_numbers(self) -> None:
        self._numbers.clear()
        self.update()
        self._maybe_hide_window()

    def set_virtual_pointer(self, norm_x: float | None, norm_y: float | None = None) -> None:
        if norm_x is None or norm_y is None:
            self._virtual_pointer = None
        else:
            self._virtual_pointer = QPointF(float(norm_x), float(norm_y))
            if not self.isVisible():
                self.show()
        self.update()
        self._maybe_hide_window()

    def _maybe_hide_window(self) -> None:
        if not self._reply_visible and not self._marks and not self._numbers and self._virtual_pointer is None:
            self.hide()

    def _to_px(self, norm_x: float, norm_y: float) -> QPointF:
        return QPointF(
            (norm_x / 1000.0) * max(1, self.width()),
            (norm_y / 1000.0) * max(1, self.height()),
        )

    # ---- Painting ------------------------------------------------------
    def paintEvent(self, a0: QPaintEvent | None) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        self._paint_marks(p)
        self._paint_numbers(p)
        self._paint_virtual_pointer(p)
        if self.reply_visible:
            self._paint_reply_box(p)
        p.end()

    def _paint_marks(self, p: QPainter) -> None:
        if not self._marks:
            return
        accent = QColor(ACCENT)
        bg = _parse_rgba(PANEL_ALPHA_BG)
        text_color = QColor(TEXT)
        font = QFont(FONT.split(",")[0].strip().strip("'"))
        font.setPixelSize(BODY_PX)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)

        for mark in self._marks:
            pt1 = self._to_px(mark.x, mark.y)
            if mark.kind == "box":
                pt2 = self._to_px(mark.x2, mark.y2)
                rect = QRectF(pt1, pt2).normalized().adjusted(-10, -10, 10, 10)
                p.setPen(QPen(accent, 2.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect, RADIUS_CONTROL, RADIUS_CONTROL)
            elif mark.kind == "line":
                pt2 = self._to_px(mark.x2, mark.y2)
                p.setPen(QPen(accent, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(pt1, pt2)
            elif mark.kind == "label" and mark.text:
                tw = fm.horizontalAdvance(mark.text)
                pill = QRectF(pt1.x(), pt1.y(), tw + 20, fm.height() + 10)
                p.setPen(QPen(accent, 1.5))
                p.setBrush(bg)
                p.drawRoundedRect(pill, RADIUS_CONTROL, RADIUS_CONTROL)
                p.setPen(text_color)
                p.drawText(pill, Qt.AlignmentFlag.AlignCenter, mark.text)

    def _paint_numbers(self, p: QPainter) -> None:
        if not self._numbers:
            return
        font = QFont(FONT.split(",")[0].strip().strip("'"))
        font.setPixelSize(CAPTION_PX)
        font.setWeight(QFont.Weight.Bold)
        p.setFont(font)
        accent = QColor(ACCENT)
        on_accent = QColor(ON_ACCENT)
        for badge in self._numbers:
            pt = self._to_px(badge.x, badge.y)
            rect = QRectF(pt.x(), pt.y(), 24.0, 22.0)
            p.setPen(QPen(on_accent, 1.0))
            p.setBrush(accent)
            p.drawRoundedRect(rect, 6.0, 6.0)
            p.setPen(on_accent)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(badge.number))

    def _paint_virtual_pointer(self, p: QPainter) -> None:
        if self._virtual_pointer is None:
            return
        tip = self._to_px(self._virtual_pointer.x(), self._virtual_pointer.y())
        path = QPainterPath()
        path.moveTo(tip)
        path.lineTo(tip.x() + 0.0, tip.y() + 20.0)
        path.lineTo(tip.x() + 5.5, tip.y() + 15.0)
        path.lineTo(tip.x() + 14.0, tip.y() + 14.5)
        path.closeSubpath()
        p.setPen(QPen(QColor(ON_ACCENT), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QColor(ACCENT))
        p.drawPath(path)

    def _paint_reply_box(self, p: QPainter) -> None:
        rect = self.current_reply_rect()
        if rect is None:
            return
        lines = self.visible_reply_lines()
        p.save()
        p.setOpacity(self._reply_opacity)

        bg = _parse_rgba(PANEL_ALPHA_BG)
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(rect), RADIUS_CARD, RADIUS_CARD)

        font = QFont(FONT.split(",")[0].strip().strip("'"))
        font.setPixelSize(BODY_PX)
        p.setFont(font)
        p.setPen(QColor(TEXT))
        fm = QFontMetrics(font)
        line_h = fm.height() + 2
        y = rect.top() + REPLY_BOX_PADDING + fm.ascent()
        for line in lines:
            p.drawText(rect.left() + REPLY_BOX_PADDING, y, line)
            y += line_h
        p.restore()
