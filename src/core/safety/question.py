"""Plain-fact Approval Sheet text builder with visible invisible/bidi Unicode escapes."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from core.commands import ActionStep

_SPECIAL_ESCAPES: dict[str, str] = {
    "\n": "↵\n",
    "\r": "[CR]",
    "\t": "⇥",
    "\u200b": "[U+200B]",
    "\u200c": "[U+200C]",
    "\u200d": "[U+200D]",
    "\u202a": "[U+202A]",
    "\u202b": "[U+202B]",
    "\u202c": "[U+202C]",
    "\u202d": "[U+202D]",
    "\u202e": "[U+202E]",
    "\u2066": "[U+2066]",
    "\u2067": "[U+2067]",
    "\u2068": "[U+2068]",
    "\u2069": "[U+2069]",
    "\ufeff": "[U+FEFF]",
}

SCROLL_REQUIRED_CHARS = 180
SCROLL_REQUIRED_LINES = 5


def escape_invisible_chars(text: str) -> str:
    """Render invisible, zero-width, control, and bidi override characters visibly."""
    out: list[str] = []
    for ch in text or "":
        if ch in _SPECIAL_ESCAPES:
            out.append(_SPECIAL_ESCAPES[ch])
        elif unicodedata.category(ch) in ("Cc", "Cf"):
            out.append(f"[U+{ord(ch):04X}]")
        else:
            out.append(ch)
    return "".join(out)


@dataclass(frozen=True)
class ApprovalFacts:
    """Strictly local facts displayed on the Approval Sheet (zero model prose)."""

    title: str
    app_label: str
    risk: str
    detail_text: str
    needs_scroll: bool
    voice_allowed: bool


def build_approval_facts(
    step: ActionStep,
    *,
    risk: str,
    exe_name: str = "",
    target_label: str = "",
    typed_chunks: list[str] | None = None,
    voice_allowed: bool = False,
) -> ApprovalFacts:
    """Construct factual prompt content for ApprovalOverlay with zero model commentary."""
    app_label = exe_name or "current window"
    if step.action in ("click", "double_click", "right_click"):
        label = escape_invisible_chars(target_label) if target_label else "unnamed control"
        title = f"Click '{label}'?"
        detail = f"Action: {step.action} at ({step.x}, {step.y})\nApp: {app_label}\nCategory: {risk}"
    elif step.action == "type":
        escaped = escape_invisible_chars(step.text)
        title = f"Type text into {app_label}?"
        detail = f"Exact text:\n{escaped}"
    elif step.action == "press":
        chord = "+".join([*step.modifiers, step.key])
        title = f"Press {chord} in {app_label}?"
        chunks = [c for c in (typed_chunks or []) if c]
        if chunks and step.key == "enter":
            # Fixes Opensky gap #7: quote ALL typed chunks accumulated during this Task
            combined = escape_invisible_chars("".join(chunks))
            detail = f"Key: {chord}\nApp: {app_label}\nSubmits typed text:\n{combined}"
        else:
            detail = f"Key: {chord}\nApp: {app_label}\nCategory: {risk}"
    elif step.action == "record":
        title = f"Record screen for {step.duration_s} s?"
        detail = f"Saves a silent video to your Videos folder.\nApp: {app_label}"
    elif step.action == "copy_region":
        title = "Copy screen region to clipboard?"
        detail = f"Region: ({step.x}, {step.y}) to ({step.x2}, {step.y2})\nApp: {app_label}"
    else:
        title = f"Run {step.action} in {app_label}?"
        detail = f"Category: {risk}\nApp: {app_label}"

    needs_scroll = len(detail) > SCROLL_REQUIRED_CHARS or detail.count("\n") >= SCROLL_REQUIRED_LINES
    return ApprovalFacts(
        title=title,
        app_label=app_label,
        risk=risk,
        detail_text=detail,
        needs_scroll=needs_scroll,
        voice_allowed=voice_allowed,
    )
