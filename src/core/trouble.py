"""Friendly error-to-recovery mapping adhering to DESIGN.md §6."""

from __future__ import annotations

from core.secrets import scrub_text


def friendly_error(provider_label: str, raw_error: str | int) -> str:
    """Map HTTP status codes or raw errors to calm, actionable Notch copy."""
    if isinstance(raw_error, int):
        code = raw_error
        if code in (401, 403):
            return f"{provider_label} didn't accept your key. Check Settings > Your AI."
        if code == 429:
            return f"{provider_label} reached a rate limit. Wait a moment and try again."
        if code == 404:
            return f"{provider_label} could not find the selected model. Check the model name in Settings."
        if 500 <= code < 600:
            return f"{provider_label} is having trouble right now. Try again shortly."
        return f"{provider_label} returned an unexpected response."

    low = str(raw_error or "").lower()
    if "400" in low or "bad request" in low:
        return f"{provider_label} rejected the request. Pick a supported model in Settings > Your AI > More models."
    if "401" in low or "unauthorized" in low or "invalid api key" in low:
        return f"{provider_label} didn't accept your key. Check Settings > Your AI."
    if "429" in low or "rate limit" in low:
        return f"{provider_label} reached a rate limit. Wait a moment and try again."
    if "timeout" in low or "timed out" in low:
        return f"{provider_label} took too long to reply. Check your connection and try again."
    if "connection refused" in low or "offline" in low or "name or service not known" in low:
        return f"Could not reach {provider_label}. Make sure the server is running."
    if "microphone" in low:
        return "Microphone is unavailable. Check Windows Settings > Privacy > Microphone."
    if "whisper" in low:
        return "Local speech recognition stopped. Notch did not switch to a cloud service."
    cleaned = scrub_text(str(raw_error or "").strip())
    return cleaned[:200] if cleaned else f"{provider_label} could not finish that request."
