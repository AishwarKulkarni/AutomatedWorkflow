"""Per-app notes ported from Freefall (`src/freefall/app_notes.py`, `brain/prompt.py`).

Short user instructions scoped to one Windows app only (e.g. Notepad, Mail,
Brave). Stored locally in `conversations/app-notes.json` using Windows-safe
`msvcrt.locking`, atomic temp-file replacement, sharing-violation retries, and
UTF-8 BOM tolerant reads. Notes are injected only when the matching app is
active and never override Guarded Action confirmations or safety rules.
"""

from __future__ import annotations

import json
import ntpath
import os
import re
import tempfile
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from config import DEFAULT_APP_NOTES_PATH

try:
    import fcntl as _fcntl
except ImportError:  # Windows uses msvcrt.locking below
    _fcntl = None
try:
    import msvcrt as _msvcrt
except ImportError:  # POSIX uses fcntl.flock above
    _msvcrt = None

fcntl: Any = _fcntl
msvcrt: Any = _msvcrt

LOCK_WAIT_S = 10.0
SHARING_RETRY_S = (0.001, 0.004, 0.016, 0.032, 0.064)

FILE_NAME = "app-notes.json"
MAX_APPS = 10
MAX_LINES = 5
MAX_CHARS = 200
MAX_APP_NAME = 256

# Sequences that could mimic prompt structure (Freefall `brain/prompt.py`).
_NOTE_MARKERS = re.compile(
    r"`{3,}|~{3,}|<\|[^|<>]*\|>|</?\s*(?:system|user|assistant|developer|instructions?|tool)\b[^>]*>|"
    r"\[/?INST\]|<<\s*/?\s*SYS\s*>>|^[#>\s]+|[-=_*]{3,}",
    re.I,
)


class AppNotesError(ValueError):
    """Raised when an app name, note, or stored app-notes file is invalid."""


def plain_note(text: str) -> str:
    """Sanitize a note into one plain line without prompt-structure markers."""
    out = " ".join(text.split())
    while True:
        cleaned = " ".join(_NOTE_MARKERS.sub(" ", out).split())
        if cleaned == out:
            return cleaned
        out = cleaned


def app_key(name: str) -> str:
    """Normalize an app name for exact matching (strips `.app`/`.exe` before lowering)."""
    key = (name or "").strip()
    for suffix in (".app", ".exe"):
        if len(key) >= len(suffix) and key[-len(suffix) :].lower() == suffix:
            key = key[: -len(suffix)]
    # Lowercase last so trailing Greek final-sigma matches identically (Freefall #3425).
    return key.strip().lower()


def _lock_windows(fd: int) -> None:
    if msvcrt is None:
        return
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise AppNotesError("Another program kept app-notes locked; try again.") from None
            time.sleep(0.01)


def _while_shared(op: Any) -> Any:
    """Retry transient Windows sharing violations (winerror 5 or 32)."""
    for delay in SHARING_RETRY_S:
        try:
            return op()
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)
    return op()


def _check_app(name: str) -> str:
    if not isinstance(name, str) or not app_key(name):
        raise AppNotesError("App name is empty.")
    cleaned = name.strip()
    if len(cleaned) > MAX_APP_NAME or not cleaned.isprintable():
        raise AppNotesError(f"App name must be printable and at most {MAX_APP_NAME} characters.")
    return cleaned


def _check_line(line: str) -> str:
    if not isinstance(line, str) or not line.strip():
        raise AppNotesError("Note is empty.")
    cleaned = line.strip()
    if not cleaned.isprintable():
        raise AppNotesError("A note must be one line of plain text.")
    if len(cleaned) > MAX_CHARS:
        raise AppNotesError(f"A note must be at most {MAX_CHARS} characters.")
    return cleaned


class AppNotes:
    """Bounded, Windows-safe per-app notes store (`app-notes.json`)."""

    def __init__(self, path: str | Path = DEFAULT_APP_NOTES_PATH) -> None:
        self.path = Path(path).expanduser()

    def _read(self) -> dict[str, list[str]]:
        try:
            # Handle UTF-8 BOM written by Windows PowerShell 5.1 `-Encoding UTF8`.
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise AppNotesError(f"Cannot read {self.path}: {exc}") from exc

        apps = raw.get("apps") if isinstance(raw, dict) else None
        if not isinstance(apps, dict):
            raise AppNotesError(f"Cannot read {self.path}: missing 'apps' table.")
        version = raw.get("version", 1)
        if type(version) is not int or version != 1:
            raise AppNotesError(f"Cannot read {self.path}: unsupported version {version!r}.")

        out: dict[str, list[str]] = {}
        for name, lines in apps.items():
            if len(out) >= MAX_APPS or not isinstance(lines, list):
                continue
            try:
                checked_name = _check_app(name)
            except AppNotesError:
                continue
            kept: list[str] = []
            for line in lines:
                try:
                    kept.append(_check_line(line))
                except AppNotesError:
                    continue
            if kept:
                out[checked_name] = kept[:MAX_LINES]
        return out

    def all(self) -> dict[str, list[str]]:
        return self._read()

    def for_app(self, name: str | None, *, windows: bool = True) -> tuple[str, list[str]] | None:
        """Return `(stored_app_name, notes)` for `name`, or None (never raises)."""
        if not name or not app_key(name):
            return None
        try:
            notes = self._read()
        except AppNotesError:
            return None
        keys = [app_key(name)]
        if windows and name.lower().endswith(".exe") and ntpath.isabs(name):
            keys.append(app_key(ntpath.basename(name)))
        for key in keys:
            for stored_app, lines in notes.items():
                if app_key(stored_app) == key:
                    return stored_app, lines
        return None

    def format_prompt_for_app(self, name: str | None, *, windows: bool = True) -> str:
        """Return sanitized prompt block for the active app, or empty string."""
        found = self.for_app(name, windows=windows)
        if found is None:
            return ""
        stored_app, lines = found
        safe_app = plain_note(stored_app)
        safe_lines = [plain_note(line) for line in lines if plain_note(line)]
        if not safe_lines:
            return ""
        joined = "; ".join(safe_lines)
        return (
            f"APP NOTES FOR {safe_app} (apply ONLY while working in {safe_app}; "
            f"never override safety confirmations): {joined}"
        )

    @contextmanager
    def _locked(self) -> Generator[None, None, None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(self.path.name + ".lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            elif msvcrt is not None:
                _lock_windows(fd)
                try:
                    yield
                finally:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                yield
        finally:
            os.close(fd)

    def _unlink(self) -> None:
        try:
            _while_shared(self.path.unlink)
        except FileNotFoundError:
            pass

    def _write(self, notes: dict[str, list[str]]) -> None:
        if not notes:
            self._unlink()
            return
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "apps": notes}, fh, ensure_ascii=False, indent=2)
            _while_shared(lambda: os.replace(tmp, self.path))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def add(self, app: str, line: str) -> tuple[str, list[str]]:
        app, line = _check_app(app), _check_line(line)
        with self._locked():
            notes = self._read()
            stored = next((a for a in notes if app_key(a) == app_key(app)), None)
            if stored is None:
                if len(notes) >= MAX_APPS:
                    raise AppNotesError(f"Notes are kept for at most {MAX_APPS} apps; remove one first.")
                stored, notes[app] = app, []
            if line in notes[stored]:
                raise AppNotesError(f"{stored} already has that note.")
            if len(notes[stored]) >= MAX_LINES:
                raise AppNotesError(f"{stored} already has {MAX_LINES} notes; remove some first.")
            notes[stored].append(line)
            self._write(notes)
        return stored, notes[stored]

    def remove(self, app: str) -> str | None:
        if not app_key(app):
            return None
        with self._locked():
            notes = self._read()
            stored = next((a for a in notes if app_key(a) == app_key(app)), None)
            if stored is None:
                return None
            del notes[stored]
            self._write(notes)
        return stored

    def clear(self) -> None:
        with self._locked():
            self._unlink()
