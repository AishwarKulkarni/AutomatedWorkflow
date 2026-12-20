from __future__ import annotations

import pytest

from core.commands import ActionValidationError, validate_batch, validate_step
from core.shortcuts import LocalCommands


def test_validate_batch_enforces_size_coords_and_step_effect():
    # Missing effect must FAIL CLOSED (fixes Opensky gap #4)
    with pytest.raises(ActionValidationError, match="effect"):
        validate_step({"action": "click", "x": 100, "y": 200})

    with pytest.raises(ActionValidationError, match="effect"):
        validate_step({"action": "click", "x": 100, "y": 200, "effect": "bogus"})

    # Empty or > 8 batch rejected
    with pytest.raises(ActionValidationError):
        validate_batch([])
    with pytest.raises(ActionValidationError):
        validate_batch([{"action": "wait", "wait_ms": 0, "effect": "none"}] * 9)

    # Out-of-range coords / scroll / modifiers rejected
    with pytest.raises(ActionValidationError):
        validate_step({"action": "click", "x": 1001, "y": 10, "effect": "unknown"})
    with pytest.raises(ActionValidationError):
        validate_step({"action": "scroll", "dy": 5000, "effect": "navigate"})
    with pytest.raises(ActionValidationError):
        validate_step({"action": "press", "modifiers": ["ctrl", "alt", "shift", "win", "meta"], "key": "a", "effect": "unknown"})

    # Valid batch passes
    steps = validate_batch([
        {"action": "open", "target": "downloads", "effect": "navigate"},
        {"action": "scroll", "dy": 480, "effect": "navigate"},
        {"action": "label", "x": 100, "y": 100, "text": "Hello", "effect": "none"},
    ])
    assert len(steps) == 3
    assert steps[0].target == "downloads"


def test_local_commands_and_15s_scroll_followup():
    now = [100.0]
    lc = LocalCommands(clock=lambda: now[0])

    s1 = lc.match("scroll down")
    assert s1 is not None and s1[0].action == "scroll" and s1[0].dy > 0

    now[0] = 105.0
    s2 = lc.match("a little more")
    assert s2 is not None and s2[0].action == "scroll" and s2[0].dy > 0

    # After 15 s window, follow-up no longer matches
    now[0] = 125.0
    assert lc.match("a little more") is None

    open_steps = lc.match("open downloads")
    assert open_steps is not None and open_steps[0].action == "open" and open_steps[0].target == "downloads"

    label_steps = lc.match("label Hello World")
    assert label_steps is not None and label_steps[0].action == "label" and label_steps[0].text == "Hello World"
