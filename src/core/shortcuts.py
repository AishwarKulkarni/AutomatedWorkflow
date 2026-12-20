"""Exact phrase -> Local Command shortcut table with 15 s scroll follow-up state."""

from __future__ import annotations

import re
import time
from typing import Callable

from core.commands import ActionStep, validate_step
from core.local_phrases import QUICK_COMMANDS

SCROLL_STEP_DEFAULT = 480
SCROLL_STEP_SMALL = 240
SCROLL_FOLLOWUP_WINDOW_S = 15.0

_OPEN_RE = re.compile(r"^(?:(?:can|could) you )?(?:open|launch)\s+(.+)$", re.IGNORECASE)
_OPEN_INTENT_RE = re.compile(r"\b(open|launch|start)\b", re.IGNORECASE)
_OPEN_REQUEST_PREFIX = re.compile(
    r"^(?:(?:hey|hi)\s+)?(?:notch[,]?[\s]+)?"
    r"(?:(?:(?:can|could|would)\s+you(?:\s+please)?)|"
    r"(?:i\s+(?:want|need)\s+you\s+to)|please|kindly)?\s*$"
)
# These names mirror the fixed Windows app and folder catalogs. Only this set can be
# extracted from a natural sentence; the driver still verifies the target before launch.
_OPEN_NAMES = frozenset({
    "browser", "brave", "brave browser", "chrome", "google chrome", "edge", "microsoft edge",
    "firefox", "file explorer", "file manager", "file managegr", "explorer", "files",
    "notepad", "calculator", "calc", "paint", "mspaint", "snipping tool", "task manager",
    "cmd", "terminal", "control panel", "vs code", "visual studio code", "code",
    "word", "excel", "powerpoint", "outlook", "slack", "settings", "windows settings",
    "display settings", "sound settings", "bluetooth", "wifi", "wi-fi", "network settings",
    "downloads", "download", "documents", "docs", "desktop", "pictures", "photos",
    "videos", "music",
})
_OPEN_CANONICAL = {"brave browser": "brave", "file managegr": "file manager"}
_BROWSER_APPS = frozenset({"brave", "chrome", "google chrome", "edge", "microsoft edge", "firefox"})
_LABEL_RE = re.compile(r"^(?:label|show\s+label)\s+(.+)$", re.IGNORECASE)
_POINT_RE = re.compile(r"^(?:point\s+(?:to|at)|highlight|where\s+is)\s+(.+)$", re.IGNORECASE)
_CLICK_NUM_RE = re.compile(r"^(?:click|press|tap|select)\s+(?:number\s+)?(\d{1,2})$", re.IGNORECASE)


def normalize_phrase(text: str) -> str:
    """Normalize spoken/typed command phrase for exact matching."""
    cleaned = (text or "").strip().lower()
    cleaned = re.sub(r"[.!?,]+$", "", cleaned)
    return " ".join(cleaned.split())


def natural_open_target(phrase: str) -> str | None:
    """Find one known launch target in a direct request, without guessing apps."""
    match = _OPEN_INTENT_RE.search(phrase)
    if match is None or not _OPEN_REQUEST_PREFIX.fullmatch(phrase[:match.start()]):
        return None
    remainder = phrase[match.end():].strip()
    if re.search(r"\b(?:and|then|or|but)\b", remainder):
        return None  # Combined or ambiguous requests belong to the agent.
    found = []
    for name in sorted(_OPEN_NAMES, key=len, reverse=True):
        hit = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", remainder)
        if hit and not any(start <= hit.start() and hit.end() <= end for start, end, _ in found):
            found.append((hit.start(), hit.end(), _OPEN_CANONICAL.get(name, name)))
    targets = {target for _, _, target in found}
    if "browser" in targets and any(target in _BROWSER_APPS for target in targets):
        targets.remove("browser")
    return next(iter(targets)) if len(targets) == 1 else None


_CHORD_GROUPS = {
    "ctrl+t": ("new tab", "open new tab", "open a new tab"),
    "ctrl+tab": ("next tab",), "ctrl+shift+tab": ("previous tab",),
    "ctrl+9": ("last tab",), "ctrl+shift+t": ("reopen closed tab", "reopen the last tab"),
    "ctrl+l": ("address bar", "focus the address bar", "select the address bar"),
    "ctrl+f": ("find on page", "find on this page"),
    "ctrl+=": ("zoom in",), "ctrl+-": ("zoom out",), "ctrl+0": ("reset zoom", "actual size"),
    "ctrl+a": ("select all",), "ctrl+c": ("copy selection", "copy the selection", "copy selected text"),
    "ctrl+b": ("bold the selection", "bold selected text"),
    "ctrl+i": ("italicize the selection", "italicize selected text"),
    "ctrl+u": ("underline the selection", "underline selected text"),
    "alt+tab": ("switch apps",), "home": ("start of line",), "end": ("end of line",),
    "shift+home": ("select to the start of the line",), "shift+end": ("select to the end of the line",),
    "ctrl+shift+left": ("select previous word",), "ctrl+shift+right": ("select next word",),
    "ctrl+home": ("scroll to the top", "scroll to top", "go to top", "top of page"),
    "ctrl+end": ("scroll to the bottom", "scroll to bottom", "go to bottom", "bottom of page"),
}
_CHORDS = {phrase: chord for chord, phrases in _CHORD_GROUPS.items() for phrase in phrases}
_ALIASES = {"primary": "ctrl", "control": "ctrl", "windows": "win", "del": "delete",
            "bs": "backspace", "cr": "enter", "pgup": "pageup", "pgdn": "pagedown",
            "page up": "pageup", "page down": "pagedown", "spacebar": "space",
            "equals": "=", "equal": "=", "minus": "-", "dash": "-", "period": ".",
            "dot": ".", "comma": ",", "slash": "/", "bracketleft": "[", "bracketright": "]"}
CLEAR_MARKS = {"clear labels", "clear overlay", "clear marks"}
CURSOR_CLICKS = {"click": "click", "right click": "right_click", "double click": "double_click",
                 "right-click": "right_click", "double-click": "double_click"}


def chord_step(chord):
    parts = [_ALIASES.get(p.strip(), p.strip()) for p in chord.lower().split("+")]
    return validate_step({"action": "press", "effect": "navigate", "modifiers": parts[:-1], "key": parts[-1]})


class LocalCommands:
    """Matches exact built-in phrases locally (zero screenshot, zero AI call)."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._last_scroll_dir: int = 0
        self._last_scroll_at: float = -999.0

    def match_number_command(self, text: str) -> tuple[str, int | None] | None:
        """Match 'show numbers' | 'hide numbers' | 'click N'."""
        norm = normalize_phrase(text)
        if norm in ("show numbers", "numbers", "number controls"):
            return ("show", None)
        if norm in ("hide numbers", "clear numbers", "dismiss numbers"):
            return ("hide", None)
        m = _CLICK_NUM_RE.match(norm)
        if m:
            return ("click", int(m.group(1)))
        return None

    def match_point_command(self, text: str) -> str | None:
        """Match 'point to <label>' / 'highlight <label>'."""
        raw = (text or "").strip()
        m = _POINT_RE.match(raw)
        if m:
            return m.group(1).strip().rstrip(".!?")
        return None

    def match(self, text: str) -> list[ActionStep] | None:
        """Return validated ActionSteps for an exact Local Command, or None."""
        norm = normalize_phrase(text)
        if not norm:
            return None

        literal = re.fullmatch(r"type\s+(.+)", text.strip(), re.I | re.S)
        if literal:
            return [validate_step({"action": "type", "effect": "edit", "text": literal[1]})]
        relative = re.fullmatch(r"(?:go|switch) to (?:the )?((?:next|previous|last) tab)", norm)
        tab = re.fullmatch(r"(?:(?:go|switch) to )?tab ([1-9])", norm)
        shortcut = _CHORDS.get(relative[1] if relative else norm)
        if tab or shortcut:
            return [chord_step("ctrl+" + tab[1] if tab else shortcut)]
        if norm.startswith("press "):
            chord = text.strip()[6:].strip()
            arrow = re.fullmatch(r"(?:the )?(left|right|up|down) arrow(?: key)?", norm[6:])
            return [chord_step(arrow[1] if arrow else chord)]
        if norm == "wait":
            return [ActionStep("wait", "none", wait_ms=400)]
        if norm in ("screenshot", "take a screenshot", "copy a screenshot"):
            return [ActionStep("copy_region", "read", x2=1000, y2=1000)]
        record = re.fullmatch(r"record (\d{1,4})(?: seconds?)?", norm)
        if record:
            return [validate_step({"action": "record", "effect": "record", "duration_s": int(record[1])})]
        scroll = re.fullmatch(r"scroll (up|down) (\d+|again|more|a (?:little(?: bit)?|bit)(?: more)?)", norm)
        if scroll:
            amount = int(scroll[2]) if scroll[2].isdigit() else (
                SCROLL_STEP_SMALL if scroll[2].startswith("a ") else SCROLL_STEP_DEFAULT)
            if not 1 <= amount <= 3000:
                raise ValueError("Scroll distance must be between 1 and 3000.")
            return self._record_scroll(amount if scroll[1] == "down" else -amount)

        quick = QUICK_COMMANDS.get(norm.casefold())
        if quick in ("up", "down"):
            return self._record_scroll(-SCROLL_STEP_DEFAULT if quick == "up" else SCROLL_STEP_DEFAULT)
        if quick in ("calculator", "browser"):
            return [ActionStep("open", "navigate", target=quick)]

        # Scroll commands
        if norm in ("scroll down", "page down a bit", "go down"):
            return self._record_scroll(SCROLL_STEP_DEFAULT)
        if norm in ("scroll up", "page up a bit", "go up"):
            return self._record_scroll(-SCROLL_STEP_DEFAULT)
        if norm in ("page down",):
            return [ActionStep(action="press", effect="navigate", key="pagedown")]
        if norm in ("page up",):
            return [ActionStep(action="press", effect="navigate", key="pageup")]

        # 15 s scroll follow-up
        if (self._clock() - self._last_scroll_at) <= SCROLL_FOLLOWUP_WINDOW_S and self._last_scroll_dir != 0:
            if norm in ("a little more", "more", "keep going", "again"):
                return self._record_scroll(self._last_scroll_dir * SCROLL_STEP_SMALL)
            if norm in ("scroll back", "go back", "undo scroll"):
                return self._record_scroll(-self._last_scroll_dir * SCROLL_STEP_DEFAULT)

        # Navigation shortcuts
        if norm in ("go back", "navigate back", "browser back"):
            return [ActionStep(action="press", effect="navigate", modifiers=("alt",), key="left")]
        if norm in ("go forward", "navigate forward", "browser forward"):
            return [ActionStep(action="press", effect="navigate", modifiers=("alt",), key="right")]
        if norm in ("refresh", "reload"):
            return [ActionStep(action="press", effect="navigate", key="f5")]
        if norm in ("clear labels", "clear overlay", "clear marks"):
            return [ActionStep(action="wait", effect="none", wait_ms=0)]

        # Open allowlisted app/folder
        natural_target = natural_open_target(norm)
        if natural_target:
            return [ActionStep(action="open", effect="navigate", target=natural_target)]
        m_open = _OPEN_RE.match(norm)
        if m_open and not re.search(r"\b(?:and|then|or|but)\b", m_open[1]):
            target = re.sub(r"^(?:up )?(?:the |my )?", "", m_open[1]).removesuffix(" app").removesuffix(" folder")
            target = {"brave browser": "brave", "file managegr": "file manager"}.get(target, target)
            return [ActionStep(action="open", effect="navigate", target=target)]

        # Label overlay mark (preserve original casing)
        m_label = _LABEL_RE.match((text or "").strip())
        if m_label:
            label_text = m_label.group(1).strip()[:120]
            if label_text:
                return [ActionStep(action="label", effect="none", x=500, y=500, text=label_text)]

        return None

    def _record_scroll(self, dy: int) -> list[ActionStep]:
        self._last_scroll_dir = 1 if dy > 0 else -1
        self._last_scroll_at = self._clock()
        return [ActionStep(action="scroll", effect="navigate", x=500, y=500, dy=dy)]
