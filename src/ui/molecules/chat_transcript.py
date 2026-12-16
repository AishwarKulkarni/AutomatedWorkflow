"""Molecule: Scrollable HTML chat transcript viewer and message formatter."""

from __future__ import annotations

import html
import json
from typing import Any

from PyQt6.QtWidgets import QTextBrowser, QWidget

from agent.tools import format_tool_status
from config import SPEAKER_ASSISTANT, SPEAKER_USER
from ui.tokens import ACCENT, FONT, MUTED, TEXT


def render_transcript_html(messages: list[dict[str, Any]]) -> str:
    """Format user/assistant messages and tool activity into QTextBrowser HTML."""
    blocks: list[str] = []
    for msg in messages:
        role = msg.get("role")
        if role not in ("user", "assistant") or msg.get("_ephemeral_image"):
            continue

        is_user = role == "user"
        content_str = str(msg.get("content") or "")
        body = html.escape(content_str).replace("\n", "<br>")

        if not is_user and msg.get("tool_calls"):
            lines = [body] if body else []
            for call in msg.get("tool_calls") or []:
                fn = call.get("function", {})
                fn_name = str(fn.get("name") or "")
                try:
                    c_args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(c_args, dict):
                        c_args = {}
                except Exception:
                    c_args = {}
                expanded_label, _ = format_tool_status(fn_name, c_args)
                lines.append(
                    f'<span style="color: {MUTED}; font-size: 12px;"><i>{html.escape(expanded_label)}</i></span>'
                )
            body = "<br>".join(lines)

        if not is_user and not body.strip():
            continue

        if is_user:
            blocks.append(
                f'<div style="margin-bottom: 12px; text-align: right;">'
                f'<span style="color: {MUTED}; font-size: 10px; font-weight: 700; letter-spacing: 1px;">{SPEAKER_USER}</span><br>'
                f'<span style="color: #FFFFFF; font-size: 14px;">{body}</span>'
                f'</div>'
            )
        else:
            blocks.append(
                f'<div style="margin-bottom: 16px;">'
                f'<span style="color: {ACCENT}; font-size: 10px; font-weight: 700; letter-spacing: 1px;">{SPEAKER_ASSISTANT}</span><br>'
                f'<span style="color: {TEXT}; font-size: 14px; line-height: 1.6;">{body}</span>'
                f'</div>'
            )
    return "".join(blocks)


class ChatTranscript(QTextBrowser):
    """Scrollable conversation transcript widget."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet(f"""
            QTextBrowser {{
                background: transparent;
                border: none;
                font: 14px {FONT};
                color: {TEXT};
            }}
            QScrollBar:vertical {{ width: 4px; background: transparent; border: none; }}
            QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 0.15); border-radius: 2px; min-height: 20px; }}
            QScrollBar::handle:vertical:hover {{ background: rgba(255, 255, 255, 0.3); }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ border: none; background: none; height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
        """)
        self.setOpenLinks(False)

    def render_messages(self, messages: list[dict[str, Any]]) -> None:
        self.setHtml(render_transcript_html(messages))
        sb = self.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
