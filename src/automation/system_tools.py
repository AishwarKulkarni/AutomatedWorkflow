"""Guarded OS shell and local file tools for Notch."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

MAX_OUTPUT_CHARS = 8000
MAX_READ_LINES = 400


def _resolve_path(path: str) -> Path:
    expanded = os.path.expandvars(os.path.expanduser((path or "").strip()))
    return Path(expanded).resolve()


def read_file(path: str, start_line: int = 1, max_lines: int = 200) -> dict[str, Any]:
    raw = (path or "").strip()
    if not raw:
        return {"success": False, "error": "path is required."}
    target = _resolve_path(raw)
    if not target.exists():
        return {"success": False, "error": f"File not found: {target}"}
    if not target.is_file():
        return {"success": False, "error": f"Not a file: {target}"}

    start = max(1, int(start_line))
    limit = max(1, min(MAX_READ_LINES, int(max_lines)))
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return {"success": False, "error": f"Failed to read '{target}': {exc}"}

    total = len(lines)
    end = min(total, start - 1 + limit)
    selected = lines[start - 1 : end]
    numbered = "\n".join(f"{idx}: {line}" for idx, line in enumerate(selected, start=start))
    if len(numbered) > MAX_OUTPUT_CHARS:
        numbered = numbered[:MAX_OUTPUT_CHARS] + "\n...[truncated]"
    return {
        "success": True,
        "path": str(target),
        "start_line": start,
        "end_line": end,
        "total_lines": total,
        "content": numbered,
    }


def write_file(path: str, content: str, append: bool = False) -> dict[str, Any]:
    raw = (path or "").strip()
    if not raw:
        return {"success": False, "error": "path is required."}
    target = _resolve_path(raw)
    text = str(content or "")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target.open(mode, encoding="utf-8") as fh:
            fh.write(text)
        return {
            "success": True,
            "path": str(target),
            "bytes_written": len(text.encode("utf-8")),
            "append": bool(append),
        }
    except OSError as exc:
        return {"success": False, "error": f"Failed to write '{target}': {exc}"}


def run_command(command: str, cwd: str | None = None, timeout: int = 30) -> dict[str, Any]:
    cmd = (command or "").strip()
    if not cmd:
        return {"success": False, "error": "command is required."}

    work_dir: str | None = None
    if cwd and cwd.strip():
        resolved = _resolve_path(cwd)
        if not resolved.is_dir():
            return {"success": False, "error": f"Working directory not found: {resolved}"}
        work_dir = str(resolved)

    bounded_timeout = max(1, min(120, int(timeout)))
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=bounded_timeout,
            check=False,
            shell=False,
        )
        stdout = (proc.stdout or "")[:MAX_OUTPUT_CHARS]
        stderr = (proc.stderr or "")[:MAX_OUTPUT_CHARS]
        return {
            "success": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": stdout,
            "stderr": stderr,
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"Command timed out after {bounded_timeout}s."}
    except OSError as exc:
        return {"success": False, "error": f"Failed to run command: {exc}"}
