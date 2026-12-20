"""Molecule: Scrollable HTML chat transcript viewer and message formatter."""

from __future__ import annotations

import html
from typing import Any

from PyQt6.QtWidgets import QTextBrowser, QWidget

from ui.tokens import (
    ACCENT,
    BODY_PX,
    CAPTION_PX,
    SPACE_3,
    SPACE_4,
    SPEAKER_ASSISTANT,
    SPEAKER_USER,
    TEXT,
    TEXT_MUTED,
    build_transcript_style,
)


def render_transcript_html(messages: list[dict[str, Any]]) -> str:
    """Format user/assistant messages into QTextBrowser HTML using design tokens."""
    blocks: list[str] = []
    for msg in messages:
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue

        is_user = role == "user"
        content_str = str(msg.get("content") or "")
        body = html.escape(content_str).replace("\n", "<br>")
        if not body.strip():
            continue

        if is_user:
            blocks.append(
                f'<div style="margin-bottom: {SPACE_3}px; text-align: right;">'
                f'<span style="color: {TEXT_MUTED}; font-size: {CAPTION_PX}px; font-weight: 600;">{SPEAKER_USER}</span><br>'
                f'<span style="color: {TEXT}; font-size: {BODY_PX}px;">{body}</span>'
                f"</div>"
            )
        else:
            blocks.append(
                f'<div style="margin-bottom: {SPACE_4}px;">'
                f'<span style="color: {ACCENT}; font-size: {CAPTION_PX}px; font-weight: 600;">{SPEAKER_ASSISTANT}</span><br>'
                f'<span style="color: {TEXT}; font-size: {BODY_PX}px; line-height: 1.55;">{body}</span>'
                f"</div>"
            )
    return "".join(blocks)


class ChatTranscript(QTextBrowser):
    """Scrollable conversation transcript widget."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet(build_transcript_style())
        self.setOpenLinks(False)

    def render_messages(self, messages: list[dict[str, Any]]) -> None:
        self.setHtml(render_transcript_html(messages))
        sb = self.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
