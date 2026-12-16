"""Markdown transcript persistence for Notch conversations."""

from __future__ import annotations

import datetime
import os
from typing import Any

from config import CONVERSATIONS_DIR, SPEAKER_ASSISTANT, SPEAKER_USER


def save_transcript(history: list[dict[str, Any]], filepath: str | None = None) -> str:
    """Write user/assistant conversation turns to a Markdown transcript file."""
    if not history:
        return ""

    target_dir = os.path.dirname(filepath) if filepath else CONVERSATIONS_DIR
    if target_dir:
        os.makedirs(target_dir, exist_ok=True)
    if not filepath:
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = os.path.join(CONVERSATIONS_DIR, f"chat_{timestamp}.md")

    with open(filepath, "w", encoding="utf-8") as f:
        for msg in history:
            role_key = msg.get("role")
            if role_key not in ("user", "assistant") or msg.get("_ephemeral_image"):
                continue
            if role_key == "assistant" and not msg.get("content") and not msg.get("tool_calls"):
                continue
            role = SPEAKER_USER if role_key == "user" else SPEAKER_ASSISTANT
            f.write(f"### {role}\n")
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function", {})
                f.write(f"**Tool Call:** {fn.get('name')}\n```json\n{fn.get('arguments')}\n```\n")
            if msg.get("content"):
                f.write(f"{msg['content']}\n")
            f.write("\n")
    return filepath
