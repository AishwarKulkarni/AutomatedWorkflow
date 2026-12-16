"""Dynamic Windows application executable and UWP/Start-Menu locator."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


class ApplicationNotFoundError(FileNotFoundError):
    """Raised when an application executable cannot be resolved dynamically."""


@dataclass(frozen=True)
class AppTarget:
    """Specification for a common desktop application."""

    name: str
    friendly_name: str
    binary_names: list[str]
    fallback_subpaths: list[tuple[str, str]] = field(default_factory=list)
    uwp_app_id: str | None = None
    uwp_package_prefix: str | None = None
    process_name: str | None = None
    window_title: str | None = None


KNOWN_APP_TARGETS: dict[str, AppTarget] = {
    "notepad": AppTarget(
        name="notepad",
        friendly_name="Windows Notepad",
        binary_names=["notepad.exe", "notepad"],
        fallback_subpaths=[
            ("WINDIR", os.path.join("System32", "notepad.exe")),
            ("SYSTEMROOT", os.path.join("System32", "notepad.exe")),
            ("LOCALAPPDATA", os.path.join("Microsoft", "WindowsApps", "notepad.exe")),
        ],
        process_name="notepad.exe",
    ),
    "brave": AppTarget(
        name="brave",
        friendly_name="Brave Browser",
        binary_names=["brave.exe", "brave"],
        fallback_subpaths=[
            ("PROGRAMFILES", os.path.join("BraveSoftware", "Brave-Browser", "Application", "brave.exe")),
            ("PROGRAMFILES(X86)", os.path.join("BraveSoftware", "Brave-Browser", "Application", "brave.exe")),
            ("LOCALAPPDATA", os.path.join("BraveSoftware", "Brave-Browser", "Application", "brave.exe")),
        ],
        process_name="brave.exe",
    ),
    "chrome": AppTarget(
        name="chrome",
        friendly_name="Google Chrome",
        binary_names=["chrome.exe", "chrome"],
        fallback_subpaths=[
            ("PROGRAMFILES", os.path.join("Google", "Chrome", "Application", "chrome.exe")),
            ("PROGRAMFILES(X86)", os.path.join("Google", "Chrome", "Application", "chrome.exe")),
            ("LOCALAPPDATA", os.path.join("Google", "Chrome", "Application", "chrome.exe")),
        ],
        process_name="chrome.exe",
    ),
    "edge": AppTarget(
        name="edge",
        friendly_name="Microsoft Edge",
        binary_names=["msedge.exe", "msedge"],
        fallback_subpaths=[
            ("PROGRAMFILES(X86)", os.path.join("Microsoft", "Edge", "Application", "msedge.exe")),
            ("PROGRAMFILES", os.path.join("Microsoft", "Edge", "Application", "msedge.exe")),
        ],
        process_name="msedge.exe",
    ),
    "vscode": AppTarget(
        name="vscode",
        friendly_name="Visual Studio Code",
        binary_names=["Code.exe", "code"],
        fallback_subpaths=[
            ("LOCALAPPDATA", os.path.join("Programs", "Microsoft VS Code", "Code.exe")),
            ("PROGRAMFILES", os.path.join("Microsoft VS Code", "Code.exe")),
        ],
        process_name="code.exe",
    ),
    "antigravity_ide": AppTarget(
        name="antigravity_ide",
        friendly_name="Google Antigravity IDE",
        binary_names=["Antigravity IDE.exe", "antigravity-ide.exe"],
        fallback_subpaths=[
            ("LOCALAPPDATA", os.path.join("Programs", "Antigravity IDE", "Antigravity IDE.exe")),
            ("PROGRAMFILES", os.path.join("Antigravity IDE", "Antigravity IDE.exe")),
        ],
        process_name="antigravity ide.exe",
    ),
    "antigravity_app": AppTarget(
        name="antigravity_app",
        friendly_name="Google Antigravity App",
        binary_names=["Antigravity.exe", "antigravity.exe"],
        fallback_subpaths=[
            ("LOCALAPPDATA", os.path.join("Programs", "antigravity", "Antigravity.exe")),
            ("PROGRAMFILES", os.path.join("antigravity", "Antigravity.exe")),
        ],
        process_name="antigravity.exe",
    ),
    "chatgpt": AppTarget(
        name="chatgpt",
        friendly_name="ChatGPT Desktop",
        binary_names=["ChatGPT.exe", "chatgpt.exe"],
        fallback_subpaths=[
            ("LOCALAPPDATA", os.path.join("Programs", "ChatGPT", "ChatGPT.exe")),
            ("PROGRAMFILES", os.path.join("ChatGPT", "ChatGPT.exe")),
        ],
        uwp_app_id="OpenAI.Codex_2p2nqsd0c76g0!App",
        uwp_package_prefix="OpenAI.Codex",
        window_title="ChatGPT",
    ),
    "calculator": AppTarget(
        name="calculator",
        friendly_name="Windows Calculator",
        binary_names=["calc.exe", "calc"],
        process_name="calculatorapp.exe",
        window_title="Calculator",
    ),
    "explorer": AppTarget(
        name="explorer",
        friendly_name="File Explorer",
        binary_names=["explorer.exe", "explorer"],
        process_name="explorer.exe",
    ),
    "terminal": AppTarget(
        name="terminal",
        friendly_name="Windows Terminal",
        binary_names=["wt.exe", "wt"],
        process_name="windowsterminal.exe",
    ),
}

ACTIVE_WINDOW_ALIASES = frozenset({"a", "active", "foreground", "current"})

_TARGET_ALIASES: dict[str, str] = {
    "notepad": "notepad",
    "notepad.exe": "notepad",
    "windows notepad": "notepad",
    "brave": "brave",
    "brave.exe": "brave",
    "brave browser": "brave",
    "chrome": "chrome",
    "chrome.exe": "chrome",
    "google chrome": "chrome",
    "edge": "edge",
    "msedge": "edge",
    "msedge.exe": "edge",
    "microsoft edge": "edge",
    "vscode": "vscode",
    "vs code": "vscode",
    "code": "vscode",
    "code.exe": "vscode",
    "visual studio code": "vscode",
    "antigravity ide": "antigravity_ide",
    "antigravity_ide": "antigravity_ide",
    "antigravity": "antigravity_app",
    "antigravity app": "antigravity_app",
    "antigravity_app": "antigravity_app",
    "chatgpt": "chatgpt",
    "chatgpt.exe": "chatgpt",
    "chatgpt desktop": "chatgpt",
    "calc": "calculator",
    "calc.exe": "calculator",
    "calculator": "calculator",
    "explorer": "explorer",
    "file explorer": "explorer",
    "terminal": "terminal",
    "windows terminal": "terminal",
    "wt": "terminal",
}


def is_active_window_target(app_identifier: str | None) -> bool:
    """Returns True when app_identifier refers to the current foreground window."""
    return bool(app_identifier and app_identifier.strip().lower() in ACTIVE_WINDOW_ALIASES)


def _get_env_dir(var_name: str, env: dict[str, str] | None = None) -> str | None:
    source = env if env is not None else os.environ
    target_key = var_name.upper()
    for k, v in source.items():
        if k.upper() == target_key and v:
            return v
    return None


class AppLocator:
    """Locates desktop application executables and UWP/Start-Menu launch commands."""

    def __init__(
        self,
        targets: dict[str, AppTarget] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.targets = dict(targets if targets is not None else KNOWN_APP_TARGETS)
        self._env = env

    def _get_env(self, var_name: str) -> str | None:
        return _get_env_dir(var_name, self._env)

    def query_where(self, binary_name: str) -> list[str]:
        """Find matching executable paths via Windows `where.exe` or `shutil.which`."""
        if not binary_name:
            return []
        if os.path.isabs(binary_name) and os.path.isfile(binary_name):
            return [os.path.abspath(binary_name)]

        candidates_to_try = [binary_name]
        if not binary_name.lower().endswith(".exe"):
            candidates_to_try.append(f"{binary_name}.exe")

        found_paths: list[str] = []
        for query in candidates_to_try:
            try:
                proc = subprocess.run(
                    ["where.exe", query],
                    capture_output=True,
                    text=True,
                    check=False,
                    shell=False,
                )
                if proc.returncode == 0 and proc.stdout:
                    for line in proc.stdout.splitlines():
                        candidate = line.strip()
                        if candidate and os.path.isfile(candidate) and candidate not in found_paths:
                            found_paths.append(candidate)
            except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
                logger.debug("where.exe failed for '%s': %s", query, exc)

            if not found_paths:
                which_match = shutil.which(query)
                if which_match and os.path.isfile(which_match) and which_match not in found_paths:
                    found_paths.append(os.path.abspath(which_match))

            if found_paths:
                break

        return found_paths

    def _resolve_uwp_package(self, target: AppTarget) -> str | None:
        if not target.uwp_app_id:
            return None
        local_app_data = self._get_env("LOCALAPPDATA")
        if local_app_data:
            packages_dir = os.path.join(local_app_data, "Packages")
            if os.path.isdir(packages_dir):
                if "!" in target.uwp_app_id:
                    expected_family, _ = target.uwp_app_id.split("!", 1)
                    if os.path.isdir(os.path.join(packages_dir, expected_family)):
                        return f"explorer.exe shell:AppsFolder\\{target.uwp_app_id}"
                prefix = target.uwp_package_prefix or target.name
                try:
                    candidates = [e for e in os.listdir(packages_dir) if e.lower().startswith(prefix.lower())]
                    main_candidates = [c for c in candidates if "runtime" not in c.lower() and "framework" not in c.lower()]
                    chosen = main_candidates[0] if main_candidates else (candidates[0] if candidates else None)
                    if chosen:
                        app_part = target.uwp_app_id.split("!", 1)[1] if "!" in target.uwp_app_id else "App"
                        return f"explorer.exe shell:AppsFolder\\{chosen}!{app_part}"
                except OSError:
                    pass
        return None

    def scan_fallback_paths(self, target: AppTarget | None, binary_name: str | None = None) -> str | None:
        if target:
            for env_var, subpath in target.fallback_subpaths:
                base_dir = self._get_env(env_var)
                if base_dir:
                    candidate = os.path.join(base_dir, subpath)
                    if os.path.isfile(candidate):
                        return os.path.abspath(candidate)
            uwp_cmd = self._resolve_uwp_package(target)
            if uwp_cmd:
                return uwp_cmd

        search_names: list[str] = []
        if binary_name:
            search_names.append(binary_name)
            if not binary_name.lower().endswith(".exe"):
                search_names.append(f"{binary_name}.exe")
        elif target:
            search_names.extend(target.binary_names)

        standard_roots = [
            self._get_env("LOCALAPPDATA"),
            self._get_env("ProgramFiles"),
            self._get_env("ProgramFiles(x86)"),
            self._get_env("WINDIR"),
            self._get_env("SYSTEMROOT"),
        ]
        valid_roots = [r for r in standard_roots if r and os.path.isdir(r)]

        for bin_name in search_names:
            clean_name = bin_name[:-4] if bin_name.lower().endswith(".exe") else bin_name
            for root in valid_roots:
                for sub in (
                    bin_name,
                    os.path.join("Programs", clean_name, bin_name),
                    os.path.join(clean_name, bin_name),
                    os.path.join("System32", bin_name),
                ):
                    candidate = os.path.join(root, sub)
                    if os.path.isfile(candidate):
                        return os.path.abspath(candidate)
        return None

    def find_target(self, app_identifier: str) -> AppTarget | None:
        if not app_identifier:
            return None
        if app_identifier in self.targets:
            return self.targets[app_identifier]
        key = app_identifier.strip().lower()
        if key in _TARGET_ALIASES:
            canonical = _TARGET_ALIASES[key]
            if canonical in self.targets:
                return self.targets[canonical]
        for target in self.targets.values():
            if any(b.lower() == key for b in target.binary_names):
                return target
        return None

    def resolve_start_menu_app(self, app_name: str) -> str | None:
        """Looks up installed Windows Start Menu / UWP apps by display name."""
        clean = (app_name or "").strip().replace("'", "''")
        if not clean:
            return None
        script = (
            f"$q = '{clean}'; "
            "$apps = Get-StartApps | Where-Object { $_.Name -like \"*$q*\" }; "
            "$exact = $apps | Where-Object { $_.Name -ieq $q } | Select-Object -First 1; "
            "$pick = if ($exact) { $exact } else { $apps | Select-Object -First 1 }; "
            "if ($pick) { $pick.AppID }"
        )
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
                shell=False,
            )
            app_id = (proc.stdout or "").strip().splitlines()
            if proc.returncode == 0 and app_id and app_id[0].strip():
                return f"explorer.exe shell:AppsFolder\\{app_id[0].strip()}"
        except Exception as exc:
            logger.debug("Get-StartApps lookup failed for '%s': %s", app_name, exc)
        return None

    def locate(self, app_identifier: str) -> str | None:
        if not app_identifier:
            return None
        if os.path.isabs(app_identifier) and os.path.isfile(app_identifier):
            return os.path.abspath(app_identifier)

        target = self.find_target(app_identifier)
        binaries_to_query = list(target.binary_names) if target else [app_identifier]
        for binary in binaries_to_query:
            matches = self.query_where(binary)
            if matches:
                return matches[0]

        fallback_match = self.scan_fallback_paths(target, binary_name=app_identifier if not target else None)
        if fallback_match:
            return fallback_match

        if not target:
            return self.resolve_start_menu_app(app_identifier)
        return None


_default_locator = AppLocator()


def locate_app(app_identifier: str) -> str | None:
    return _default_locator.locate(app_identifier)
