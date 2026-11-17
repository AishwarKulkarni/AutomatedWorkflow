import os
import re
from typing import Any
from automation.ahk_bridge import AHKBridge
from automation.app_locator import AppLocator, ApplicationNotFoundError

class ActionController:
    """
    A deep module that encapsulates all AutoHotkey interactions.
    Handles manifest parsing, dynamic app resolution, system prompt generation, and action execution.
    """
    _MANIFEST_PATH = os.path.join(".agents", "context", "ahk_manifest.md")
    
    def __init__(self, locator: AppLocator | None = None):
        self._ahk = AHKBridge()
        self._locator = locator if locator is not None else AppLocator()
        self._manifest = self._load_manifest()

    def start(self):
        self._ahk.start()
        
    def stop(self):
        self._ahk.stop()

    def _load_manifest(self) -> dict:
        try:
            with open(self._MANIFEST_PATH, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError:
            return {"action_names": [], "prompt_block": ""}

        action_names = []
        actions_match = re.search(r"## Actions\s*\n([\s\S]*?)(?=\n## |\Z)", content)
        if actions_match:
            actions_section = actions_match.group(1)
            found = re.findall(r"-\s*\*\*\`?([A-Za-z][A-Za-z0-9_]*)", actions_section)
            seen = set()
            for name in found:
                if name not in ['Action', 'Signature', 'Description'] and name not in seen:
                    seen.add(name)
                    action_names.append(name)

        body = re.sub(r"^---[\s\S]*?---\n", "", content, count=1).strip()
        return {"action_names": action_names, "prompt_block": body}

    def get_system_prompt_additions(self) -> str:
        """Returns the system prompt block and available apps."""
        self._manifest = self._load_manifest()
        prompt_block = self._manifest.get("prompt_block", "")
        if prompt_block:
            return prompt_block
            
        # Fallback to registered targets if no manifest block
        app_list_str = "Available apps you can control (pass the exact variable name to target_app):\n"
        for name, target in self._locator.targets.items():
            app_list_str += f"- {name}: '{target.window_title or target.name}'\n"
            
        return app_list_str

    def execute_action(self, action_name: str, args: list[str] | None = None, target_app: str | None = None) -> dict[str, Any]:
        """Validates the action name, dynamically resolves the target app executable, and delegates to AHKBridge."""
        valid_actions = self._manifest.get("action_names", [])
        if valid_actions and action_name not in valid_actions:
            return {
                "success": False,
                "output": "",
                "error": f"Unknown action '{action_name}'. Valid actions: {', '.join(valid_actions)}",
                "duration_ms": 0,
            }
        
        args = args if args is not None else []
        target_exec = None
        if target_app:
            target_exec = self._locator.locate(target_app)
            if not target_exec and action_name == "FocusApp":
                return {
                    "success": False,
                    "output": "",
                    "error": f"Application '{target_app}' is not installed or could not be found on your system.",
                    "duration_ms": 0,
                }

        return self._ahk.call(action_name, args, target_app=target_app, target_exec=target_exec)

