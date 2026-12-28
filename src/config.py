"""Central configuration, path resolution, and shared helpers for Notch."""

from __future__ import annotations

import re
from pathlib import Path

# Project root resolved from src/config.py -> repo root (CWD-independent)
PROJECT_ROOT = Path(__file__).resolve().parent.parent

CONVERSATIONS_DIR = str(PROJECT_ROOT / "conversations")
DEFAULT_MEMORY_PATH = str(PROJECT_ROOT / "conversations" / "Memory.md")
DEFAULT_APP_NOTES_PATH = str(PROJECT_ROOT / "conversations" / "app-notes.json")

# Shared speaker & messaging constants
SPEAKER_USER = "YOU"
SPEAKER_ASSISTANT = "NOTCH"
DEFAULT_COMPLETION_TEXT = "Done, Boss."

# Shared region aliases & parsing
REGION_ALIASES: dict[str, str] = {
    "chat_panel": "right:35%",
}

_DIRECTIONAL_REGION_RE = re.compile(
    r"^(right|left|top|bottom)\s*[:=_-]?\s*(\d+(?:\.\d+)?)\s*(%?)$",
    re.IGNORECASE,
)
_RECT_REGION_RE = re.compile(
    r"^\s*\[?\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]?\s*$"
)


def normalize_region(region: str | None) -> str | None:
    """Normalize region aliases (e.g. 'chat_panel' -> 'right:35%')."""
    if not region:
        return None
    norm = str(region).strip()
    if not norm:
        return None
    return REGION_ALIASES.get(norm.lower(), norm)


def parse_region_crop(
    region: str | None,
    width: int,
    height: int,
) -> tuple[int, int, int, int] | None:
    """Calculate (left, top, right, bottom) pixel coordinates from a region specifier."""
    norm = normalize_region(region)
    if not norm or width <= 0 or height <= 0:
        return None

    dir_match = _DIRECTIONAL_REGION_RE.match(norm)
    if dir_match:
        side = dir_match.group(1).lower()
        pct = float(dir_match.group(2))
        has_percent = bool(dir_match.group(3))
        if has_percent or pct > 1.0:
            pct = pct / 100.0
        pct = max(0.01, min(1.0, pct))

        if side == "right":
            w = max(1, int(round(width * pct)))
            return (max(0, width - w), 0, width, height)
        if side == "left":
            w = max(1, int(round(width * pct)))
            return (0, 0, min(width, w), height)
        if side == "top":
            h = max(1, int(round(height * pct)))
            return (0, 0, width, min(height, h))
        if side == "bottom":
            h = max(1, int(round(height * pct)))
            return (0, max(0, height - h), width, height)

    rect_match = _RECT_REGION_RE.match(norm)
    if rect_match:
        x = int(rect_match.group(1))
        y = int(rect_match.group(2))
        w = int(rect_match.group(3))
        h = int(rect_match.group(4))

        left = max(0, min(width - 1, x))
        top = max(0, min(height - 1, y))
        right = max(left + 1, min(width, left + w))
        bottom = max(top + 1, min(height, top + h))
        return (left, top, right, bottom)

    return None
