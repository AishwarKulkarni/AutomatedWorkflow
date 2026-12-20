"""Allowlisted Windows app, MSIX URI, and folder launcher (realpath verified, shell=False)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from drivers.base import OpenResult

# Safe known user folders
_FOLDER_ALIASES: dict[str, str] = {
    "downloads": "Downloads",
    "download": "Downloads",
    "documents": "Documents",
    "docs": "Documents",
    "desktop": "Desktop",
    "pictures": "Pictures",
    "photos": "Pictures",
    "videos": "Videos",
    "music": "Music",
}

# Strict allowlist of Windows executables (relative to trusted system roots) or URI schemes
_ALLOWED_EXES: dict[str, tuple[str, ...]] = {
    "notepad": ("System32\\notepad.exe", "notepad.exe"),
    "calculator": ("System32\\calc.exe",),
    "calc": ("System32\\calc.exe",),
    "explorer": ("explorer.exe",),
    "file explorer": ("explorer.exe",),
    "file manager": ("explorer.exe",),
    "files": ("explorer.exe",),
    "paint": ("System32\\mspaint.exe",),
    "mspaint": ("System32\\mspaint.exe",),
    "snipping tool": ("System32\\SnippingTool.exe",),
    "task manager": ("System32\\Taskmgr.exe",),
    "cmd": ("System32\\cmd.exe",),
    "terminal": ("WindowsApps\\Microsoft.WindowsTerminal*\\wt.exe",),
    "control panel": ("System32\\control.exe",),
    "brave": ("Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe",),
}

_ALLOWED_URIS: dict[str, str] = {
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "display settings": "ms-settings:display",
    "sound settings": "ms-settings:sound",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "network settings": "ms-settings:network",
    "browser": "https://",
}

_ALLOWED_BROWSER_FALLBACK = "msedge.exe"


def _trusted_roots() -> list[Path]:
    roots: list[Path] = []
    for var in ("WINDIR", "SystemRoot", "ProgramFiles", "ProgramFiles(x86)"):
        val = os.environ.get(var)
        if val:
            roots.append(Path(os.path.realpath(val)))
    return roots


def _is_under_trusted_root(path: str, roots: list[Path]) -> bool:
    real = Path(os.path.realpath(path))
    for root in roots:
        try:
            real.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def resolve_allowed_target(name: str, *, home_dir: Path | None = None) -> tuple[str, list[str]] | None:
    """Resolve an allowlisted alias to ('folder'|'exe'|'uri', argv) or None."""
    key = " ".join((name or "").strip().lower().split())
    if not key:
        return None

    # Reject any shell metacharacters, paths with traversal, or arbitrary flags
    if any(ch in key for ch in (";", "&", "|", "`", "$", "(", ")", "<", ">", "\n", "\r", "\0")):
        return None
    if ".." in key or key.startswith("-") or key.startswith("/"):
        return None
    key = {"brave browser": "brave", "file managegr": "file manager"}.get(key, key)

    # 1. Known user folders
    folder_name = _FOLDER_ALIASES.get(key)
    if folder_name is not None:
        base = home_dir or Path.home()
        real_folder = os.path.realpath(str(base / folder_name))
        real_home = os.path.realpath(str(base))
        try:
            Path(real_folder).relative_to(Path(real_home))
        except ValueError:
            return None
        return ("folder", [real_folder])

    # 2. Safe MSIX / Windows Settings URIs
    uri = _ALLOWED_URIS.get(key)
    if uri is not None:
        if uri == "https://":
            # Launch browser without navigating to an untrusted URL
            edge_paths = [
                os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", _ALLOWED_BROWSER_FALLBACK),
                os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", _ALLOWED_BROWSER_FALLBACK),
            ]
            roots = _trusted_roots()
            for candidate in edge_paths:
                if candidate and os.path.isfile(candidate) and _is_under_trusted_root(candidate, roots):
                    return ("exe", [os.path.realpath(candidate)])
            return ("uri", ["https://www.bing.com"])
        return ("uri", [uri])

    from drivers.app_catalog import resolve_application
    application = resolve_application(key)
    if application is not None:
        return application

    # 3. Allowlisted system executables (realpath verified inside trusted Windows roots)
    rel_candidates = _ALLOWED_EXES.get(key)
    if rel_candidates is not None:
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
        roots = _trusted_roots()
        for rel in rel_candidates:
            if "*" in rel:
                continue
            candidate = os.path.join(windir, rel)
            if os.path.isfile(candidate) and _is_under_trusted_root(candidate, roots):
                return ("exe", [os.path.realpath(candidate)])
        return ("exe_name", [rel_candidates[0]])

    return None


def open_allowed_target(
    name: str,
    *,
    home_dir: Path | None = None,
    launcher: Callable[[list[str]], None] | None = None,
    uri_opener: Callable[[str], None] | None = None,
) -> OpenResult:
    """Safely launch an allowlisted Windows app, MSIX URI, or user folder without shell=True."""
    resolved = resolve_allowed_target(name, home_dir=home_dir)
    if resolved is None:
        return OpenResult(ok=False, target=name, error=f"'{name}' is not in Notch's allowed apps or folders.")

    kind, argv = resolved
    if kind == "exe_name":
        return OpenResult(ok=False, target=name, error=f"Could not find a verified install of '{name}'.")

    try:
        if kind == "folder":
            folder = argv[0]
            if not os.path.isdir(folder):
                return OpenResult(ok=False, target=name, error=f"Folder '{folder}' does not exist.")
            if launcher is not None:
                launcher(["explorer.exe", folder])
            elif sys.platform == "win32":
                os.startfile(folder)  # noqa: S606 - realpath verified inside home dir
            return OpenResult(ok=True, target=folder)

        if kind == "uri":
            uri = argv[0]
            if uri_opener is not None:
                uri_opener(uri)
            elif sys.platform == "win32":
                os.startfile(uri)  # noqa: S606 - strictly allowlisted ms-settings:/https URI
            return OpenResult(ok=True, target=uri)

        if launcher is not None:
            launcher(argv)
        else:
            subprocess.Popen(argv, shell=False, env=_minimal_launch_env())
        return OpenResult(ok=True, target=argv[0])
    except Exception as exc:
        return OpenResult(ok=False, target=name, error=f"Could not open '{name}': {exc}")


def _minimal_launch_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.upper().endswith("_API_KEY")}
