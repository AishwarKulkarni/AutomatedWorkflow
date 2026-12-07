"""
app_locator.py — Dynamic desktop application executable locator.

Discovers desktop application executables at runtime using Windows `where.exe`
and standard environment variables (%LOCALAPPDATA%, %PROGRAMFILES%, %PROGRAMFILES(X86)%, etc.)
instead of relying on machine-specific hardcoded file system paths.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


class ApplicationNotFoundError(FileNotFoundError):
    """Raised when an application executable cannot be resolved dynamically."""
    pass


@dataclass(frozen=True)
class AppTarget:
    """Specification for an application target."""
    name: str
    friendly_name: str
    binary_names: list[str]
    fallback_subpaths: list[tuple[str, str]] = field(default_factory=list)
    uwp_app_id: str | None = None
    uwp_package_prefix: str | None = None
    window_title: str | None = None


# Pre-defined known application targets and fallback definitions
KNOWN_APP_TARGETS: dict[str, AppTarget] = {
    "App_Antigravity": AppTarget(
        name="App_Antigravity",
        friendly_name="Google Antigravity IDE",
        binary_names=["Antigravity IDE.exe", "antigravity-ide.exe"],
        fallback_subpaths=[
            ("LOCALAPPDATA", os.path.join("Programs", "Antigravity IDE", "Antigravity IDE.exe")),
            ("PROGRAMFILES", os.path.join("Antigravity IDE", "Antigravity IDE.exe")),
            ("PROGRAMFILES(X86)", os.path.join("Antigravity IDE", "Antigravity IDE.exe")),
        ],
        window_title="ahk_exe Antigravity IDE.exe",
    ),
    "App_AntigravityApp": AppTarget(
        name="App_AntigravityApp",
        friendly_name="Google Antigravity App",
        binary_names=["Antigravity.exe", "antigravity.exe"],
        fallback_subpaths=[
            ("LOCALAPPDATA", os.path.join("Programs", "antigravity", "Antigravity.exe")),
            ("PROGRAMFILES", os.path.join("antigravity", "Antigravity.exe")),
            ("PROGRAMFILES(X86)", os.path.join("antigravity", "Antigravity.exe")),
        ],
        window_title="ahk_exe Antigravity.exe",
    ),
    "App_Notepad": AppTarget(
        name="App_Notepad",
        friendly_name="Windows Notepad",
        binary_names=["notepad.exe", "notepad"],
        fallback_subpaths=[
            ("WINDIR", os.path.join("System32", "notepad.exe")),
            ("SYSTEMROOT", os.path.join("System32", "notepad.exe")),
            ("WINDIR", "notepad.exe"),
            ("LOCALAPPDATA", os.path.join("Microsoft", "WindowsApps", "notepad.exe")),
        ],
        window_title="ahk_exe Notepad.exe",
    ),
    "App_Brave": AppTarget(
        name="App_Brave",
        friendly_name="Brave Browser",
        binary_names=["brave.exe", "brave"],
        fallback_subpaths=[
            ("PROGRAMFILES", os.path.join("BraveSoftware", "Brave-Browser", "Application", "brave.exe")),
            ("PROGRAMFILES(X86)", os.path.join("BraveSoftware", "Brave-Browser", "Application", "brave.exe")),
            ("LOCALAPPDATA", os.path.join("BraveSoftware", "Brave-Browser", "Application", "brave.exe")),
        ],
        window_title="ahk_exe brave.exe",
    ),
    "App_ChatGPT": AppTarget(
        name="App_ChatGPT",
        friendly_name="ChatGPT Desktop",
        binary_names=["ChatGPT.exe", "chatgpt.exe"],
        fallback_subpaths=[
            ("LOCALAPPDATA", os.path.join("Programs", "ChatGPT", "ChatGPT.exe")),
            ("PROGRAMFILES", os.path.join("ChatGPT", "ChatGPT.exe")),
            ("PROGRAMFILES(X86)", os.path.join("ChatGPT", "ChatGPT.exe")),
        ],
        uwp_app_id="OpenAI.Codex_2p2nqsd0c76g0!App",
        uwp_package_prefix="OpenAI.Codex",
        window_title="ChatGPT",
    ),
}

# System tool target used internally by AHKBridge (not exposed as a user app in manifest)
AUTOHOTKEY_TARGET = AppTarget(
    name="AutoHotkey",
    friendly_name="AutoHotkey v2",
    binary_names=["AutoHotkey64.exe", "AutoHotkey.exe", "AutoHotkey32.exe"],
    fallback_subpaths=[
        ("PROGRAMFILES", os.path.join("AutoHotkey", "v2", "AutoHotkey64.exe")),
        ("PROGRAMFILES", os.path.join("AutoHotkey", "v2", "AutoHotkey.exe")),
        ("PROGRAMFILES", os.path.join("AutoHotkey", "AutoHotkey64.exe")),
        ("PROGRAMFILES", os.path.join("AutoHotkey", "AutoHotkey.exe")),
        ("PROGRAMFILES(X86)", os.path.join("AutoHotkey", "v2", "AutoHotkey32.exe")),
        ("PROGRAMFILES(X86)", os.path.join("AutoHotkey", "AutoHotkey.exe")),
        ("LOCALAPPDATA", os.path.join("Programs", "AutoHotkey", "v2", "AutoHotkey64.exe")),
    ],
)

ACTIVE_WINDOW_ALIASES = frozenset({"a", "active", "foreground"})


def is_active_window_target(app_identifier: str | None) -> bool:
    """Returns True when app_identifier refers to the current foreground window."""
    return bool(app_identifier and app_identifier.strip().lower() in ACTIVE_WINDOW_ALIASES)

# Alias mapping to canonical target names
_TARGET_ALIASES: dict[str, str] = {
    # Antigravity IDE
    "app_antigravity": "App_Antigravity",
    "antigravity_ide": "App_Antigravity",
    "antigravity ide": "App_Antigravity",
    "antigravityide": "App_Antigravity",
    "antigravity ide.exe": "App_Antigravity",
    # Antigravity Standalone App
    "app_antigravityapp": "App_AntigravityApp",
    "antigravityapp": "App_AntigravityApp",
    "antigravity": "App_AntigravityApp",
    "antigravity.exe": "App_AntigravityApp",
    # Notepad
    "app_notepad": "App_Notepad",
    "notepad": "App_Notepad",
    "notepad.exe": "App_Notepad",
    # Brave Browser
    "app_brave": "App_Brave",
    "brave": "App_Brave",
    "brave.exe": "App_Brave",
    "brave browser": "App_Brave",
    "brave-browser": "App_Brave",
    # ChatGPT
    "app_chatgpt": "App_ChatGPT",
    "chatgpt": "App_ChatGPT",
    "chatgpt.exe": "App_ChatGPT",
    "chatgpt desktop": "App_ChatGPT",
}


def _get_env_dir(var_name: str, env: dict[str, str] | None = None) -> str | None:
    """Retrieve an environment variable value ignoring case."""
    source = env if env is not None else os.environ
    target_key = var_name.upper()
    for k, v in source.items():
        if k.upper() == target_key and v:
            return v
    return None


class AppLocator:
    """
    Locates application executables dynamically using `where.exe` and fallback scanning.
    """

    def __init__(
        self,
        targets: dict[str, AppTarget] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.targets = dict(targets if targets is not None else KNOWN_APP_TARGETS)
        self._env = env  # None defaults to os.environ

    def _get_env(self, var_name: str) -> str | None:
        return _get_env_dir(var_name, self._env)

    def query_where(self, binary_name: str) -> list[str]:
        """
        Executes Windows `where.exe <binary_name>` to find executables in the system PATH.
        Returns all matching existing absolute file paths.
        """
        if not binary_name:
            return []

        # If already an existing full path, return it directly
        if os.path.isabs(binary_name) and os.path.isfile(binary_name):
            return [os.path.abspath(binary_name)]

        candidates_to_try = [binary_name]
        if not binary_name.lower().endswith(".exe"):
            candidates_to_try.append(f"{binary_name}.exe")

        found_paths: list[str] = []
        for query in candidates_to_try:
            try:
                # Use Windows where.exe directly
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
                        if candidate and os.path.isfile(candidate):
                            if candidate not in found_paths:
                                found_paths.append(candidate)
            except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
                logger.debug("where.exe failed for query '%s': %s", query, exc)

            # Fallback to shutil.which if where.exe returned nothing or failed
            if not found_paths:
                which_match = shutil.which(query)
                if which_match and os.path.isfile(which_match) and which_match not in found_paths:
                    found_paths.append(os.path.abspath(which_match))

            if found_paths:
                break

        return found_paths

    def _resolve_uwp_package(self, target: AppTarget) -> str | None:
        """
        Checks if a UWP package is installed and returns its launch command.
        """
        if not target.uwp_app_id:
            return None

        # Check standard %LOCALAPPDATA%\Packages directory for the package
        local_app_data = self._get_env("LOCALAPPDATA")
        if local_app_data:
            packages_dir = os.path.join(local_app_data, "Packages")
            if os.path.isdir(packages_dir):
                # 1. Exact package family check from uwp_app_id
                if "!" in target.uwp_app_id:
                    expected_family, app_part = target.uwp_app_id.split("!", 1)
                    if os.path.isdir(os.path.join(packages_dir, expected_family)):
                        return f"explorer.exe shell:AppsFolder\\{target.uwp_app_id}"

                # 2. Search for packages matching prefix, preferring non-runtime packages
                prefix = target.uwp_package_prefix or target.name
                try:
                    candidates = []
                    for entry in os.listdir(packages_dir):
                        if entry.lower().startswith(prefix.lower()):
                            candidates.append(entry)
                    # Filter out runtime/dependency packages if a main package exists
                    main_candidates = [c for c in candidates if "runtime" not in c.lower() and "framework" not in c.lower()]
                    chosen = main_candidates[0] if main_candidates else (candidates[0] if candidates else None)
                    if chosen:
                        app_part = target.uwp_app_id.split("!", 1)[1] if "!" in target.uwp_app_id else "App"
                        return f"explorer.exe shell:AppsFolder\\{chosen}!{app_part}"
                except OSError:
                    pass

        # Also check Program Files\WindowsApps if accessible
        prog_files = self._get_env("ProgramFiles")
        if prog_files:
            windows_apps = os.path.join(prog_files, "WindowsApps")
            if os.path.isdir(windows_apps):
                prefix = target.uwp_package_prefix or target.name
                try:
                    candidates = [e for e in os.listdir(windows_apps) if e.lower().startswith(prefix.lower())]
                    main_candidates = [c for c in candidates if "runtime" not in c.lower()]
                    if main_candidates or candidates:
                        return f"explorer.exe shell:AppsFolder\\{target.uwp_app_id}"
                except OSError:
                    pass

        return None

    def scan_fallback_paths(
        self,
        target: AppTarget | None,
        binary_name: str | None = None,
    ) -> str | None:
        """
        Scans standard environment directories (%LOCALAPPDATA%, %PROGRAMFILES%, %PROGRAMFILES(X86)%, %WINDIR%)
        for known fallback subpaths or generic binary locations.
        """
        # 1. Target-specific fallback subpaths
        if target:
            for env_var, subpath in target.fallback_subpaths:
                base_dir = self._get_env(env_var)
                if base_dir:
                    candidate = os.path.join(base_dir, subpath)
                    if os.path.isfile(candidate):
                        return os.path.abspath(candidate)

            # 2. Target UWP package check
            uwp_cmd = self._resolve_uwp_package(target)
            if uwp_cmd:
                return uwp_cmd

        # 3. Generic scanning for binary_name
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
                # Direct check root/bin_name
                candidate = os.path.join(root, bin_name)
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate)

                # Check root/Programs/clean_name/bin_name
                candidate = os.path.join(root, "Programs", clean_name, bin_name)
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate)

                # Check root/clean_name/bin_name
                candidate = os.path.join(root, clean_name, bin_name)
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate)

                # Check root/System32/bin_name
                candidate = os.path.join(root, "System32", bin_name)
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate)

        return None

    def find_target(self, app_identifier: str) -> AppTarget | None:
        """Finds an AppTarget by exact name, canonical key, or alias."""
        if not app_identifier:
            return None

        # Direct match in targets
        if app_identifier in self.targets:
            return self.targets[app_identifier]

        # Normalized alias lookup
        key = app_identifier.strip().lower()
        if key in _TARGET_ALIASES:
            canonical = _TARGET_ALIASES[key]
            if canonical in self.targets:
                return self.targets[canonical]

        # Match by binary names in targets
        for target in self.targets.values():
            if any(b.lower() == key for b in target.binary_names):
                return target

        return None

    def locate(self, app_identifier: str) -> str | None:
        """
        Locates an application executable dynamically:
        1. If a full existing file path is supplied, returns it.
        2. Tries Windows `where.exe` for the binary name(s).
        3. If `where.exe` returns no match, scans standard environment directories.
        4. Returns None if the application cannot be found.
        """
        if not app_identifier:
            return None

        # Check if already a valid path
        if os.path.isabs(app_identifier) and os.path.isfile(app_identifier):
            return os.path.abspath(app_identifier)

        target = self.find_target(app_identifier)

        # Determine binary names to search with where.exe
        binaries_to_query: list[str] = []
        if target:
            binaries_to_query.extend(target.binary_names)
        else:
            binaries_to_query.append(app_identifier)

        # 1. Query where.exe
        for binary in binaries_to_query:
            matches = self.query_where(binary)
            if matches:
                return matches[0]

        # 2. Query fallback paths
        fallback_match = self.scan_fallback_paths(target, binary_name=app_identifier if not target else None)
        if fallback_match:
            return fallback_match

        return None

    def locate_target(self, target: AppTarget) -> str | None:
        """Locate an explicit AppTarget specification using where.exe and fallback paths."""
        for binary in target.binary_names:
            matches = self.query_where(binary)
            if matches:
                return matches[0]
        return self.scan_fallback_paths(target)

    def resolve(self, app_identifier: str) -> str:
        """
        Resolves the application executable path dynamically.
        Raises ApplicationNotFoundError with a user-friendly message if not found.
        """
        path = self.locate(app_identifier)
        if not path:
            target = self.find_target(app_identifier)
            app_name = target.friendly_name if target else app_identifier
            raise ApplicationNotFoundError(
                f"Application '{app_identifier}' ({app_name}) is not installed or could not be found on your system. "
                f"Please ensure it is installed in a standard location or added to your system PATH."
            )
        return path


# Default module-level locator singleton
_default_locator = AppLocator()


def locate_app(app_identifier: str) -> str | None:
    """Convenience function to locate an application executable or return None."""
    return _default_locator.locate(app_identifier)


def resolve_app_executable(app_identifier: str) -> str:
    """Convenience function to resolve an application executable or raise ApplicationNotFoundError."""
    return _default_locator.resolve(app_identifier)
