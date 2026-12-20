"""14-action schema, strict batch validation (including step.effect), and Local Commands."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ACTIONS = frozenset({
    "move",
    "click",
    "double_click",
    "right_click",
    "scroll",
    "press",
    "type",
    "open",
    "copy_region",
    "record",
    "wait",
    "label",
    "box",
    "line",
})

EFFECTS = frozenset({
    "none",
    "read",
    "navigate",
    "edit",
    "send",
    "run",
    "delete",
    "pay",
    "agree",
    "record",
    "move",
    "unknown",
})

ALLOWED_MODIFIERS = frozenset({"ctrl", "alt", "shift", "win"})
ALLOWED_KEYS = frozenset({
    "enter",
    "return",
    "tab",
    "space",
    "esc",
    "escape",
    "backspace",
    "delete",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "pageup",
    "pagedown",
    "=", "-", ".", ",", "/", "[", "]",
    *[chr(c) for c in range(ord("a"), ord("z") + 1)],
    *[str(d) for d in range(10)],
    *[f"f{n}" for n in range(1, 13)],
})

MAX_BATCH_SIZE = 8
MAX_SCROLL_DY = 3000
MAX_TYPE_LEN = 5000
MAX_MODIFIERS = 4
MIN_RECORD_S = 1
MAX_RECORD_S = 15
MAX_WAIT_MS = 10_000


class ActionValidationError(ValueError):
    """Raised when an Action batch violates schema or safety rules."""


def validation_reason_code(error: Exception) -> str:
    """Classify a schema error without exposing model supplied values in logs."""
    message = str(error)
    if "missing or invalid effect" in message:
        return "invalid_effect"
    if message.startswith("Unsupported action:"):
        return "unsupported_action"
    if message.startswith("Invalid modifier:"):
        return "invalid_modifier"
    if message.startswith("Invalid key:"):
        return "invalid_key"
    if message.startswith("Action batch"):
        return "invalid_batch_size_or_type"
    if message.startswith("Each action step"):
        return "invalid_step_type"
    if message.startswith(("x ", "y ", "x2 ", "y2 ")):
        return "invalid_coordinates"
    for prefix in ("scroll.dy", "press.modifiers", "type.text", "open.target",
                   "record.duration_s", "wait.wait_ms", "label.text"):
        if message.startswith(prefix):
            return "invalid_" + prefix.replace(".", "_")
    return "other_validation_error"


@dataclass(frozen=True)
class ActionStep:
    """Validated discrete desktop Action."""

    action: str
    effect: str
    x: int = 0
    y: int = 0
    x2: int = 0
    y2: int = 0
    dy: int = 0
    modifiers: tuple[str, ...] = ()
    key: str = ""
    text: str = ""
    target: str = ""
    duration_s: int = 0
    wait_ms: int = 0
    control_id: str = ""


def _require_norm_coord(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ActionValidationError(f"{name} must be a number in 0..1000")
    iv = int(round(val))
    if iv < 0 or iv > 1000:
        raise ActionValidationError(f"{name} ({iv}) is outside normalized range 0..1000")
    return iv


def validate_step(raw: Any) -> ActionStep:
    """Strictly validate one Action dict including required runtime step.effect."""
    if not isinstance(raw, dict):
        raise ActionValidationError("Each action step must be an object")

    action = str(raw.get("action") or "").strip().lower()
    if action not in ACTIONS:
        raise ActionValidationError(f"Unsupported action: {action!r}")

    # Fixes Opensky gap #4: enforce runtime validation of step.effect on every step
    effect = str(raw.get("effect") or "").strip().lower()
    if not effect or effect not in EFFECTS:
        raise ActionValidationError(f"Step {action!r} has missing or invalid effect: {effect!r}")

    if action in ("move", "click", "double_click", "right_click"):
        x = _require_norm_coord(raw.get("x"), "x")
        y = _require_norm_coord(raw.get("y"), "y")
        control_id = str(raw.get("control_id") or "")
        return ActionStep(action=action, effect=effect, x=x, y=y, control_id=control_id)

    if action == "scroll":
        dy = raw.get("dy")
        if isinstance(dy, bool) or not isinstance(dy, (int, float)):
            raise ActionValidationError("scroll.dy must be a number")
        idy = int(round(dy))
        if idy == 0 or abs(idy) > MAX_SCROLL_DY:
            raise ActionValidationError(f"scroll.dy ({idy}) must be non-zero and |dy| <= {MAX_SCROLL_DY}")
        x = _require_norm_coord(raw.get("x", 500), "x")
        y = _require_norm_coord(raw.get("y", 500), "y")
        return ActionStep(action=action, effect=effect, x=x, y=y, dy=idy)

    if action == "press":
        raw_mods = raw.get("modifiers", ())
        if not isinstance(raw_mods, (list, tuple)) or len(raw_mods) > MAX_MODIFIERS:
            raise ActionValidationError(f"press.modifiers must be a list of at most {MAX_MODIFIERS} modifiers")
        mods: list[str] = []
        for m in raw_mods:
            ms = str(m).strip().lower()
            if ms not in ALLOWED_MODIFIERS:
                raise ActionValidationError(f"Invalid modifier: {ms!r}")
            if ms not in mods:
                mods.append(ms)
        key = str(raw.get("key") or "").strip().lower()
        if key not in ALLOWED_KEYS:
            raise ActionValidationError(f"Invalid key: {key!r}")
        if key == "return":
            key = "enter"
        elif key == "escape":
            key = "esc"
        return ActionStep(action=action, effect=effect, modifiers=tuple(mods), key=key)

    if action == "type":
        text = raw.get("text")
        if not isinstance(text, str) or len(text) < 1 or len(text) > MAX_TYPE_LEN:
            raise ActionValidationError(f"type.text must be a string of 1..{MAX_TYPE_LEN} characters")
        return ActionStep(action=action, effect=effect, text=text)

    if action == "open":
        target = str(raw.get("target") or "").strip()
        if not target or len(target) > 120:
            raise ActionValidationError("open.target must be a non-empty allowlisted name")
        return ActionStep(action=action, effect=effect, target=target)

    if action == "copy_region":
        x = _require_norm_coord(raw.get("x"), "x")
        y = _require_norm_coord(raw.get("y"), "y")
        x2 = _require_norm_coord(raw.get("x2"), "x2")
        y2 = _require_norm_coord(raw.get("y2"), "y2")
        return ActionStep(action=action, effect=effect, x=x, y=y, x2=x2, y2=y2)

    if action == "record":
        dur = raw.get("duration_s")
        if isinstance(dur, bool) or not isinstance(dur, (int, float)):
            raise ActionValidationError("record.duration_s must be an integer 1..15")
        idur = int(dur)
        if idur < MIN_RECORD_S or idur > MAX_RECORD_S:
            raise ActionValidationError(f"record.duration_s must be between {MIN_RECORD_S} and {MAX_RECORD_S}")
        return ActionStep(action=action, effect=effect, duration_s=idur)

    if action == "wait":
        ms = raw.get("wait_ms")
        if isinstance(ms, bool) or not isinstance(ms, (int, float)):
            raise ActionValidationError("wait.wait_ms must be a non-negative number")
        ims = int(ms)
        if ims < 0 or ims > MAX_WAIT_MS:
            raise ActionValidationError(f"wait.wait_ms must be 0..{MAX_WAIT_MS}")
        return ActionStep(action=action, effect=effect, wait_ms=ims)

    if action == "label":
        x = _require_norm_coord(raw.get("x", 500), "x")
        y = _require_norm_coord(raw.get("y", 500), "y")
        text = str(raw.get("text") or "").strip()
        if not text or len(text) > 120:
            raise ActionValidationError("label.text must be 1..120 characters")
        return ActionStep(action=action, effect=effect, x=x, y=y, text=text)

    if action in ("box", "line"):
        x = _require_norm_coord(raw.get("x"), "x")
        y = _require_norm_coord(raw.get("y"), "y")
        x2 = _require_norm_coord(raw.get("x2"), "x2")
        y2 = _require_norm_coord(raw.get("y2"), "y2")
        return ActionStep(action=action, effect=effect, x=x, y=y, x2=x2, y2=y2)

    raise ActionValidationError(f"Unhandled action: {action!r}")


def validate_batch(raw_steps: Any) -> list[ActionStep]:
    """Validate the entire Action batch (1–8 steps) before step 1 can execute."""
    if not isinstance(raw_steps, (list, tuple)):
        raise ActionValidationError("Action batch must be a list")
    if len(raw_steps) < 1 or len(raw_steps) > MAX_BATCH_SIZE:
        raise ActionValidationError(f"Action batch must contain 1..{MAX_BATCH_SIZE} steps (got {len(raw_steps)})")
    validated = []
    for index, item in enumerate(raw_steps, 1):
        try:
            validated.append(validate_step(item))
        except ActionValidationError as error:
            error.step_index = index
            raise
    return validated
