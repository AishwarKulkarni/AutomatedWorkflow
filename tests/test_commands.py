from __future__ import annotations

import pytest

from core.commands import ActionValidationError, validate_batch, validate_step, validation_reason_code
from core.shortcuts import LocalCommands, _OPEN_NAMES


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


def test_validation_diagnostics_identify_step_without_logging_model_content():
    with pytest.raises(ActionValidationError) as caught:
        validate_batch([
            {"action": "wait", "wait_ms": 0, "effect": "none"},
            {"action": "type", "text": "private message", "effect": "private message"},
        ])
    assert caught.value.step_index == 2
    assert validation_reason_code(caught.value) == "invalid_effect"
    assert "private message" not in validation_reason_code(caught.value)


def test_polite_open_aliases_remain_local_commands():
    commands = LocalCommands()
    assert commands.match("can you open file managegr?")[0].target == "file manager"
    assert commands.match("open brave browser")[0].target == "brave"


@pytest.mark.parametrize("phrase,target", [
    ("Can you open browser?", "browser"),
    ("Can you please launch browser Brave?", "brave"),
    ("Can you open Brave?", "brave"),
    ("Would you please start Microsoft Edge for me?", "microsoft edge"),
    ("Please open my Downloads folder", "downloads"),
    ("I want you to launch Visual Studio Code", "visual studio code"),
    ("Hey Notch, can you please open Firefox for me", "firefox"),
])
def test_natural_open_requests_choose_one_allowlisted_target(phrase, target):
    assert LocalCommands().match(phrase)[0].target == target


def test_natural_open_avoids_negations_and_combined_requests():
    commands = LocalCommands()
    assert commands.match("Don't open Brave") is None
    assert commands.match("How do I open Brave?") is None
    assert commands.match("Can you explain how to open Brave?") is None
    assert commands.match("label open Brave") is not None and commands.match("label open Brave")[0].action == "label"
    assert commands.match("Open Brave and delete my files") is None
    assert commands.match("Open Chrome or Firefox") is None


def test_natural_open_names_cover_windows_allowlist():
    from drivers.app_catalog import APPLICATIONS
    from drivers.apps import _ALLOWED_EXES, _ALLOWED_URIS, _FOLDER_ALIASES
    assert set(APPLICATIONS) | set(_ALLOWED_EXES) | set(_ALLOWED_URIS) | set(_FOLDER_ALIASES) <= _OPEN_NAMES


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
