from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

from config import DEFAULT_MEMORY_PATH as _CONFIG_MEMORY_PATH

logger = logging.getLogger(__name__)

DEFAULT_MEMORY_PATH = _CONFIG_MEMORY_PATH
MAX_MEMORY_CHARS = 4000
MAX_TRANSCRIPT_CHARS = 8000

MEMORY_TEMPLATE = (
    "# Notch Long-Term Memory\n\n"
    "## User Profile\n\n"
    "## Preferences & Habits\n\n"
    "## Known Links & Targets\n\n"
    "## Ongoing Projects\n"
)

_MEMORY_EXTRACTION_PROMPT = (
    "You maintain a concise long-term Markdown memory file (Memory.md) for Notch, a desktop assistant.\n"
    "Given the existing Memory.md and a session transcript, update Memory.md with ONLY durable, reusable facts "
    "that will help in future sessions:\n"
    "- User identity, role, or preferred name/style\n"
    "- Ongoing projects or tools they regularly work on\n"
    "- Explicit preferences, corrections, or habits\n"
    "- Specific personal links, channels, file paths, or account targets the user shared\n\n"
    "Rules:\n"
    "- Do NOT store transient chit-chat (greetings, today's date, one-off questions, or temporary errors).\n"
    "- Preserve valid existing facts unless corrected or superseded in this conversation; merge duplicates.\n"
    "- Keep the Markdown structure concise with bullet points under clear ## headings (total under 3500 characters).\n"
    "- If nothing durable was learned or changed, reply with exactly: NO_UPDATES\n"
    "- Otherwise, output ONLY the complete updated Memory.md Markdown content with no wrapping code fences or extra commentary."
)

_memory_lock = threading.Lock()


def ensure_memory_file(memory_path: str | Path = DEFAULT_MEMORY_PATH) -> Path:
    """Ensures the Memory.md file exists with the clean template."""
    path = Path(memory_path)
    with _memory_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(MEMORY_TEMPLATE, encoding="utf-8")
    return path


def _has_meaningful_entries(content: str) -> bool:
    """Returns True if Memory.md contains at least one non-heading, non-empty line."""
    for line in content.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return True
    return False


def read_memory(memory_path: str | Path = DEFAULT_MEMORY_PATH) -> str:
    """Reads Memory.md safely, returning empty string if missing."""
    path = Path(memory_path)
    with _memory_lock:
        if not path.exists():
            return ""
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError as err:
            logger.warning(f"Failed to read memory file {path}: {err}")
            return ""


def get_memory_prompt(memory_path: str | Path = DEFAULT_MEMORY_PATH) -> str:
    """
    Returns the formatted persistent memory block for the system prompt,
    or an empty string when no durable facts are stored yet.
    """
    content = read_memory(memory_path)
    if not content or not _has_meaningful_entries(content):
        return ""
    if len(content) > MAX_MEMORY_CHARS:
        content = content[:MAX_MEMORY_CHARS].rstrip() + "\n..."
    return (
        "## Persistent Memory (from past conversations)\n"
        "Use these remembered facts naturally when relevant without forcing them into every reply:\n"
        f"{content}\n\n"
    )


def format_session_for_extraction(session_history: list[dict]) -> str:
    """Extracts user and assistant text turns into a compact transcript for memory distillation."""
    lines: list[str] = []
    has_user = False
    for msg in session_history:
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            has_user = True
            lines.append(f"USER: {content}")
        else:
            lines.append(f"NOTCH: {content}")

    if not has_user or not lines:
        return ""

    transcript = "\n".join(lines)
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        transcript = transcript[-MAX_TRANSCRIPT_CHARS:]
    return transcript


def _clean_llm_memory_output(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2 and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    if len(text) > MAX_MEMORY_CHARS:
        text = text[:MAX_MEMORY_CHARS].rstrip()
    return text


def extract_and_update_memory(
    session_history: list[dict],
    client: Any,
    memory_path: str | Path = DEFAULT_MEMORY_PATH,
    timeout: int = 8,
) -> bool:
    """
    Distills durable user facts from session_history and updates Memory.md.
    Returns True if Memory.md was updated, False otherwise.
    """
    if not session_history or client is None or not client.is_configured():
        return False

    transcript = format_session_for_extraction(session_history)
    if not transcript:
        return False

    path = ensure_memory_file(memory_path)
    existing = read_memory(path) or MEMORY_TEMPLATE

    messages = [
        {"role": "system", "content": _MEMORY_EXTRACTION_PROMPT},
        {
            "role": "user",
            "content": f"Existing Memory.md:\n{existing}\n\nSession Transcript:\n{transcript}",
        },
    ]

    try:
        response_text = client.complete_chat(messages, timeout=timeout)
    except Exception as err:
        logger.warning(f"Session memory extraction skipped: {err}")
        return False

    cleaned = _clean_llm_memory_output(response_text)
    if not cleaned or cleaned.upper() == "NO_UPDATES" or not cleaned.startswith("#"):
        return False
    if cleaned == existing:
        return False

    with _memory_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(cleaned + "\n", encoding="utf-8")
    return True
