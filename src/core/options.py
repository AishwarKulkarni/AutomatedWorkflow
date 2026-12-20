"""Strict allowlist validator for Notch preference mutations."""

from __future__ import annotations

from typing import Any

from drivers.hotkey import DEFAULT_HOTKEYS, parse_hotkey

ALLOWED_PROVIDERS = frozenset({"here", "chatgpt", "openai", "gemini", "openrouter", "custom",
                               "deepseek", "vercel", "trustedrouter"})
ALLOWED_REVIEW_MODES = frozenset({"matters", "all", "never"})
ALLOWED_POINTER_MODES = frozenset({"virtual"})
ALLOWED_SETUP_STEPS = frozenset({"welcome", "mic", "ai", "hotkey", "practice", "ready"})


def set_option(prefs: dict[str, Any], name: str, value: Any) -> dict[str, Any]:
    """Validate and apply a single preference mutation. Returns a new dict."""
    updated = dict(prefs)
    updated["hotkeys"] = dict(prefs.get("hotkeys") or DEFAULT_HOTKEYS)

    if name == "provider":
        val = str(value).strip().lower()
        if val not in ALLOWED_PROVIDERS:
            raise ValueError(f"Unsupported provider: {val!r}")
        if val != prefs.get("provider"):
            updated["live_audio_opt_in"] = False
            updated["share_controls"] = False
            updated["model"] = ""
            # ASK-8: switching provider automatically downgrades Never -> matters
            if updated.get("review_mode") == "never":
                updated["review_mode"] = "matters"
        updated["provider"] = val
        return updated

    if name in ("interface_language", "speech_language"):
        allowed = ("en", "ko", "zh-Hans", "zh-Hant") if name == "interface_language" else (
            "auto", "en", "ko", "zh", "ja", "hi", "fr", "de", "es", "pt", "it", "ar")
        if value not in allowed:
            raise ValueError("Unsupported language.")
        updated[name] = value
        return updated

    if name == "custom_instructions":
        if not isinstance(value, str) or len(value) > 3000:
            raise ValueError("Instructions must contain at most 3000 characters.")
        updated[name] = value.strip()
        return updated

    if name == "model":
        updated["model"] = str(value or "").strip()[:120]
        return updated

    if name == "custom_base_url":
        new_url = str(value or "").strip().rstrip("/")
        old_url = str(prefs.get("custom_base_url") or "").strip().rstrip("/")
        if new_url != old_url and updated.get("review_mode") == "never":
            updated["review_mode"] = "matters"
        updated["custom_base_url"] = new_url
        return updated

    if name == "review_mode":
        val = str(value).strip().lower()
        if val not in ALLOWED_REVIEW_MODES:
            raise ValueError(f"Invalid review mode: {val!r}")
        updated["review_mode"] = val
        return updated

    if name == "pointer_mode":
        val = str(value).strip().lower()
        if val not in ALLOWED_POINTER_MODES:
            raise ValueError(f"Unsupported pointer mode: {val!r}")
        updated["pointer_mode"] = val
        return updated

    if name == "speed":
        val = str(value or "").strip().lower()
        if val not in ("", "priority"):
            raise ValueError(f"Unsupported speed: {val!r}")
        updated["speed"] = val
        return updated

    if name in ("voice_enabled", "live_audio_opt_in", "reduced_motion", "onboarded",
                "share_controls", "start_at_login", "auto_listen", "slow_actions", "automatic_updates"):
        if not isinstance(value, bool):
            raise ValueError(f"Option {name!r} must be a boolean")
        updated[name] = value
        return updated

    if name == "setup_step":
        val = str(value).strip().lower()
        if val not in ALLOWED_SETUP_STEPS:
            raise ValueError(f"Invalid setup step: {val!r}")
        updated["setup_step"] = val
        return updated

    if name == "hotkeys":
        if not isinstance(value, dict):
            raise ValueError("hotkeys must be a mapping")
        for hk_name, hk_spec in value.items():
            if hk_name not in DEFAULT_HOTKEYS:
                raise ValueError(f"Unknown hotkey name: {hk_name!r}")
            parsed = parse_hotkey(str(hk_spec))
            updated["hotkeys"][hk_name] = parsed.raw
        bindings = [parse_hotkey(spec) for spec in updated["hotkeys"].values()]
        identities = [(spec.vk, spec.modifiers) for spec in bindings]
        if len(identities) != len(set(identities)):
            raise ValueError("Each action needs a different shortcut.")
        return updated

    raise ValueError(f"Option {name!r} is not allowed")
