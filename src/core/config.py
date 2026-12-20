"""Atomic local persistence for Notch preferences and chat history."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from drivers.hotkey import DEFAULT_HOTKEYS

MAX_CHAT_MESSAGES = 500
_FORBIDDEN_KEY_FRAGMENTS = ("api_key", "apikey", "secret", "token", "password")

DEFAULT_PREFERENCES: dict[str, Any] = {
    "provider": "custom",
    "model": "",
    "custom_base_url": "http://127.0.0.1:11434/v1",
    "review_mode": "matters",  # "matters" | "all" | "never"
    "hotkeys": dict(DEFAULT_HOTKEYS),
    "pointer_mode": "virtual",
    "voice_enabled": True,
    "custom_instructions": "",
    "interface_language": "en",
    "speech_language": "auto",
    "share_controls": False,
    "start_at_login": False,
    "auto_listen": False,
    "automatic_updates": False,
    "slow_actions": False,
    "live_audio_opt_in": False,
    "speed": "",  # "" (Normal) | "priority" (Fast)
    "reduced_motion": False,
    "onboarded": False,
    "setup_step": "welcome",
}


def default_data_dir() -> Path:
    """Return %LOCALAPPDATA%\\Notch on Windows, or ~/.local/share/notch elsewhere."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Notch"
    return Path.home() / ".local" / "share" / "notch"


def atomic_write_json(path: Path, data: Any) -> None:
    """Atomically write JSON using a sibling temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _contains_forbidden_secret_field(obj: Any) -> bool:
    if isinstance(obj, dict):
        for key, value in obj.items():
            low = str(key).lower()
            if any(frag in low for frag in _FORBIDDEN_KEY_FRAGMENTS):
                return True
            if _contains_forbidden_secret_field(value):
                return True
    elif isinstance(obj, list):
        return any(_contains_forbidden_secret_field(item) for item in obj)
    return False


def _strip_forbidden_secret_fields(obj: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in obj.items():
        low = str(key).lower()
        if any(frag in low for frag in _FORBIDDEN_KEY_FRAGMENTS):
            continue
        cleaned[key] = _strip_forbidden_secret_fields(value) if isinstance(value, dict) else value
    return cleaned


def _read_json_safe(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        # Preserve corrupt file for inspection without crashing startup.
        try:
            backup = path.with_suffix(path.suffix + ".corrupt")
            os.replace(path, backup)
        except OSError:
            pass
        return default


class ConfigStore:
    """Manages atomic preferences.json and chats.json persistence (zero plaintext secrets)."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self.prefs_path = self.data_dir / "preferences.json"
        self.chats_path = self.data_dir / "chats.json"

    def load_preferences(self) -> dict[str, Any]:
        raw = _read_json_safe(self.prefs_path, {})
        prefs = json.loads(json.dumps(DEFAULT_PREFERENCES))
        if isinstance(raw, dict):
            sanitized = _strip_forbidden_secret_fields(raw)
            for key, value in sanitized.items():
                if key == "hotkeys" and isinstance(value, dict):
                    merged_hk = dict(DEFAULT_HOTKEYS)
                    for hk_name, hk_val in value.items():
                        if hk_name in DEFAULT_HOTKEYS and isinstance(hk_val, str) and hk_val.strip():
                            merged_hk[hk_name] = hk_val.strip()
                    prefs["hotkeys"] = merged_hk
                elif key in prefs:
                    prefs[key] = value
        if prefs.get("review_mode") not in ("matters", "all", "never"):
            prefs["review_mode"] = "matters"
        return prefs

    def save_preferences(self, prefs: dict[str, Any]) -> None:
        if _contains_forbidden_secret_field(prefs):
            raise ValueError("API keys and secrets must not be stored in preferences.json")
        merged = json.loads(json.dumps(DEFAULT_PREFERENCES))
        for key, value in prefs.items():
            if key in merged:
                merged[key] = value
        atomic_write_json(self.prefs_path, merged)

    def load_chats(self) -> list[dict[str, str]]:
        raw = _read_json_safe(self.chats_path, [])
        if not isinstance(raw, list):
            return []
        messages: list[dict[str, str]] = []
        for entry in raw[-MAX_CHAT_MESSAGES:]:
            if not isinstance(entry, dict):
                continue
            role = entry.get("role")
            content = entry.get("content")
            if role in ("user", "assistant") and isinstance(content, str):
                messages.append({"role": role, "content": content})
        return messages

    def save_chats(self, messages: list[dict[str, Any]]) -> None:
        cleaned: list[dict[str, str]] = []
        for entry in messages[-MAX_CHAT_MESSAGES:]:
            if not isinstance(entry, dict):
                continue
            role = entry.get("role")
            content = str(entry.get("content") or "")
            if role in ("user", "assistant") and content.strip():
                cleaned.append({"role": role, "content": content})
        atomic_write_json(self.chats_path, cleaned)

    def clear_chats(self) -> None:
        atomic_write_json(self.chats_path, [])
