from __future__ import annotations

import pytest

from drivers.hotkey import EscCoordinator, HotkeyMatcher, VK_ESCAPE, VK_OEM_3, VK_RETURN, VK_SPACE, parse_hotkey


def test_bare_backtick_suppressed_and_ctrl_space_toggles():
    matcher = HotkeyMatcher()
    d_voice = matcher.handle_keydown(VK_OEM_3, frozenset())
    assert d_voice.action == "voice"
    assert d_voice.suppress is True

    d_toggle = matcher.handle_keydown(VK_SPACE, frozenset({"ctrl"}))
    assert d_toggle.action == "toggle"
    assert d_toggle.suppress is True

    # Normal typing unaffected
    d_letter = matcher.handle_keydown(ord("A"), frozenset())
    assert d_letter.action is None
    assert d_letter.suppress is False


def test_injected_and_paused_events_are_ignored():
    matcher = HotkeyMatcher()
    assert matcher.handle_keydown(VK_OEM_3, frozenset(), injected=True).action is None

    matcher.set_paused(True)
    d = matcher.handle_keydown(VK_OEM_3, frozenset())
    assert d.action is None
    assert d.suppress is False


def test_rebind_and_approval_shortcut():
    matcher = HotkeyMatcher({"voice": "Alt+`"})
    assert matcher.handle_keydown(VK_OEM_3, frozenset()).action is None
    d = matcher.handle_keydown(VK_OEM_3, frozenset({"alt"}))
    assert d.action == "voice"
    assert d.suppress is True

    assert matcher.handle_keydown(VK_RETURN, frozenset({"ctrl", "shift"}), approval_open=False).action is None
    d_app = matcher.handle_keydown(VK_RETURN, frozenset({"ctrl", "shift"}), approval_open=True)
    assert d_app.action == "approve"
    assert d_app.suppress is True

    with pytest.raises(ValueError):
        parse_hotkey("InvalidMod+Space")


def test_esc_stops_first_then_collapses():
    now = [10.0]
    esc = EscCoordinator(double_press_window_s=1.0, clock=lambda: now[0])

    assert esc.handle_escape(task_active=True, listening=False, expanded=True) == "stop"
    now[0] = 10.5
    assert esc.handle_escape(task_active=False, listening=False, expanded=True) == "collapse"
    assert esc.handle_escape(task_active=False, listening=False, expanded=False) == "ignore"
    assert esc.handle_escape(task_active=False, listening=True, expanded=False) == "stop"
    assert esc.handle_escape(task_active=False, listening=False, expanded=True) == "collapse"

    # Non-escape key constant sanity
    assert VK_ESCAPE == 0x1B


def test_global_hotkey_hook_installs_cleanly_on_windows():
    import sys

    from drivers.hotkey import GlobalHotkeyHook

    if sys.platform != "win32":
        return
    hook = GlobalHotkeyHook(HotkeyMatcher(), lambda _a: None)
    try:
        assert hook.start() is True
        assert hook.last_error is None
    finally:
        hook.stop()
