import re
from typing import Any
from automation.ahk_bridge import AHKBridge
from automation.app_locator import AppLocator, is_active_window_target
from config import MANIFEST_PATH, action_result

_PERCEPTION_ACTIONS = frozenset({"ReadWindowText", "WaitForText"})


class ActionController:
    """
    A deep module that encapsulates all AutoHotkey interactions.
    Handles manifest parsing, dynamic app resolution, system prompt generation, and action execution.
    """

    _MANIFEST_PATH = MANIFEST_PATH

    def __init__(self, locator: AppLocator | None = None):
        self._ahk = AHKBridge(locator=locator)
        self._locator = locator if locator is not None else AppLocator()
        self._manifest = self._load_manifest()

    def start(self):
        self._ahk.start()

    def stop(self):
        self._ahk.stop()

    def _load_manifest(self) -> dict[str, Any]:
        try:
            with open(self._MANIFEST_PATH, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError:
            return {"action_names": [], "app_names": [], "prompt_block": ""}

        action_names: list[str] = []
        actions_match = re.search(r"## Actions\s*\n([\s\S]*?)(?=\n## |\Z)", content)
        if actions_match:
            actions_section = actions_match.group(1)
            found = re.findall(r"-\s*\*\*`?([A-Za-z][A-Za-z0-9_]*)", actions_section)
            seen: set[str] = set()
            for name in found:
                if name not in ("Action", "Signature", "Description") and name not in seen:
                    seen.add(name)
                    action_names.append(name)

        app_names: list[str] = []
        apps_match = re.search(r"## Apps\s*\n([\s\S]*?)(?=\n## |\Z)", content)
        if apps_match:
            apps_section = apps_match.group(1)
            found_apps = re.findall(r"\|\s*`([A-Za-z][A-Za-z0-9_]*)`\s*\|", apps_section)
            seen_apps: set[str] = set()
            for app_name in found_apps:
                if app_name not in seen_apps:
                    seen_apps.add(app_name)
                    app_names.append(app_name)

        body = re.sub(r"^---[\s\S]*?---\n", "", content, count=1).strip()
        return {"action_names": action_names, "app_names": app_names, "prompt_block": body}

    def get_system_prompt_additions(self) -> str:
        """Returns the system prompt block and available apps."""
        self._manifest = self._load_manifest()
        prompt_block = self._manifest.get("prompt_block", "")
        if prompt_block:
            return prompt_block

        app_list_str = "Available apps you can control (pass the exact variable name to target_app):\n"
        for name, target in self._locator.targets.items():
            app_list_str += f"- {name}: '{target.window_title or target.name}'\n"
        return app_list_str

    def execute_action(
        self,
        action_name: str,
        args: list[str] | None = None,
        target_app: str | None = None,
    ) -> dict[str, Any]:
        """Validates action and target app against the manifest, resolves executables, and delegates to AHKBridge."""
        valid_actions = self._manifest.get("action_names", [])
        if not valid_actions:
            return action_result(
                False,
                error="AHK action manifest is unavailable or empty; refusing desktop automation.",
            )

        if action_name not in valid_actions:
            return action_result(
                False,
                error=f"Unknown action '{action_name}'. Valid actions: {', '.join(valid_actions)}",
            )

        args = list(args) if args is not None else []
        target_win: str | None = None
        target_exec: str | None = None
        canonical_target: str | None = target_app

        if target_app:
            if is_active_window_target(target_app) and action_name in _PERCEPTION_ACTIONS:
                canonical_target = "A"
                target_win = "A"
            else:
                target_spec = self._locator.find_target(target_app)
                allowed_apps = self._manifest.get("app_names", [])
                if target_spec is None or (allowed_apps and target_spec.name not in allowed_apps):
                    allowed_str = ", ".join(allowed_apps) if allowed_apps else "none"
                    return action_result(
                        False,
                        error=f"Unsupported target_app '{target_app}'. Allowed apps: {allowed_str}",
                    )

                canonical_target = target_spec.name
                target_win = target_spec.window_title
                target_exec = self._locator.locate(target_spec.name)
                if not target_exec and action_name == "FocusApp":
                    return action_result(
                        False,
                        error=f"Application '{target_app}' is not installed or could not be found on your system.",
                    )

        return self._ahk.call(
            action_name,
            args,
            target_app=canonical_target,
            target_exec=target_exec,
            target_win=target_win,
        )
