"""Unit tests for Freefall-ported Windows automation patterns."""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

from automation.capture import ChangeGate, black_out_image, fit_size
from automation.elements import (
    CTRL_BUTTON,
    CTRL_EDIT,
    CTRL_TEXT,
    CTRL_WINDOW,
    DIALOG_CLASS,
    SECURE_BACKGROUND_FOCUS,
    Patterns,
    UiaNode,
    build_element_table,
    clean_text,
    locate_element,
    plan_uia_act,
    to_ax,
)
from automation.input_bg import (
    ChildWindow,
    FieldSnapshot,
    ThreadFocus,
    background_key_target,
    verify_typed,
)
from automation.input_drive import (
    TypingWatch,
    absolute_coord,
    layout_vk,
    modifier_guard,
    wheel_units,
)
from automation.safety import (
    Decision,
    InputArbiter,
    KillSwitch,
    UserEvent,
    parse_keyboard_hook,
)
from automation.win32 import (
    CORE_WINDOW_CLASS,
    FRAME_HOST_CLASS,
    OUR_TAG,
    RawWindow,
    TargetBinding,
    ax_windows,
    is_password_manager,
    password_manager_rects,
    refuse_private_target,
    resolve_window_owner,
)


def test_store_owner_attribution_and_refusals():
    store_frame = RawWindow(
        hwnd=1,
        pid=500,
        visible=True,
        window_class=FRAME_HOST_CLASS,
        frame_host=True,
        hosted=((CORE_WINDOW_CLASS, 42, 99),),
    )
    assert resolve_window_owner(store_frame) == (42, 99)

    spoofed = RawWindow(
        hwnd=2,
        pid=600,
        visible=True,
        window_class=FRAME_HOST_CLASS,
        frame_host=False,
        hosted=((CORE_WINDOW_CLASS, 42, 99),),
    )
    assert resolve_window_owner(spoofed) == (600, 2)
    assert refuse_private_target("WindowsTerminal.exe") is not None
    assert refuse_private_target("ApplicationFrameHost") is not None
    assert refuse_private_target("notepad.exe") is None


def test_explorer_shell_filtering_when_folder_open():
    wins = [(1, "CabinetWClass"), (2, "Progman"), (3, "Shell_TrayWnd"), (4, "WorkerW")]
    assert ax_windows(wins) == [1]
    assert ax_windows([(2, "Progman"), (3, "Shell_TrayWnd")]) == [2, 3]


def test_password_manager_detection_and_occlusion_subtraction():
    assert is_password_manager(r"C:\Apps\1Password.exe", "Vault")
    assert is_password_manager(r"C:\Windows\explorer.exe", "Credential Manager")
    assert not is_password_manager(r"C:\Apps\chrome.exe", "Credential Manager")

    raws = [
        RawWindow(hwnd=1, pid=20, visible=True, see_through=True, bounds=(0, 0, 500, 500)),
        RawWindow(hwnd=2, pid=11, visible=True, bounds=(200, 0, 600, 400)),
        RawWindow(hwnd=3, pid=10, visible=True, bounds=(0, 0, 400, 300)),
    ]
    exes = {20: "overlay.exe", 11: "chrome.exe", 10: "1Password.exe"}
    hidden = password_manager_rects(raws, exe_fn=lambda pid: exes.get(pid))
    assert hidden == [(0.0, 0.0, 200.0, 300.0)]


def test_kill_switch_and_input_arbiter_ignore_our_tag():
    ks = KillSwitch(window_s=1.0)
    assert not ks.on_escape(0.0)
    assert not ks.on_escape(1.5)
    assert ks.on_escape(2.1)
    assert ks.stopped

    arbiter = InputArbiter()
    ours = parse_keyboard_hook(0x0100, 0x1B, OUR_TAG, 0.0)
    assert ours is not None
    assert arbiter.observe(ours, agent_busy=True) == Decision.IGNORE

    user_click = UserEvent(kind="mouse_down", tag=0, t=0.5)
    assert arbiter.observe(user_click, agent_busy=True) == Decision.INTERRUPT
    assert arbiter.observe(user_click, agent_busy=False) == Decision.IGNORE

    user_esc1 = UserEvent(kind="key_down", tag=0, t=1.0, escape=True)
    user_esc2 = UserEvent(kind="key_down", tag=0, t=1.4, escape=True)
    assert arbiter.observe(user_esc1, agent_busy=True) == Decision.INTERRUPT
    assert arbiter.observe(user_esc2, agent_busy=True) == Decision.KILL_ALL


def test_element_table_masks_passwords_keeps_dialog_context_and_relocates():
    binding = TargetBinding(pid=10, start_time=99)
    start_fn = lambda pid: 99 if pid == 10 else 1

    pw = UiaNode(
        handle=1,
        control_type=CTRL_EDIT,
        name="Password",
        value="hunter2",
        is_password=True,
        process_id=10,
        rect=(10, 40, 120, 24),
    )
    ok_btn = UiaNode(
        handle=2,
        control_type=CTRL_BUTTON,
        name="OK\u200b",
        process_id=10,
        rect=(10, 100, 60, 28),
        patterns=Patterns(invoke=True),
    )
    dlg = UiaNode(
        handle=3,
        control_type=CTRL_WINDOW,
        name="Delete item?",
        class_name=DIALOG_CLASS,
        process_id=10,
        rect=(0, 0, 300, 200),
        children=[
            UiaNode(handle=4, control_type=CTRL_TEXT, name="Cannot undo.", process_id=10, rect=(10, 10, 100, 20)),
            ok_btn,
        ],
    )
    root = UiaNode(handle=0, control_type=CTRL_WINDOW, name="App", process_id=10, rect=(0, 0, 400, 300), children=[pw, dlg])

    assert clean_text("Se\u200bnd") == "Send"

    table = build_element_table([to_ax(root, start_fn)], binding=binding, table_id="t1", window_title="App")
    pw_row = next(e for e in table.elements.values() if e.role == "password")
    assert pw_row.title is None and pw_row.value is None

    ok_row = next(e for e in table.elements.values() if e.role == "button")
    assert ok_row.title == "OK"
    assert ok_row.dialog == "Delete item? Cannot undo."

    relocated = locate_element([root], ok_row, start_fn, binding)
    assert relocated is not None and relocated.handle == 2

    # Background mode refuses password focus and chooses Invoke for buttons.
    act, err = plan_uia_act(pw, "press", background=True)
    assert act is None and err == SECURE_BACKGROUND_FOCUS
    act, err = plan_uia_act(ok_btn, "press", background=True)
    assert act is not None and act.kind == "invoke" and err is None


def test_background_key_target_and_verify_typed():
    # Foreign focus refuses with off_target_window.
    t, err = background_key_target(ThreadFocus(focus=(50, False)), None, False, [], 10)
    assert t is None and err == "off_target_window"

    editor = ChildWindow(hwnd=20, text_control=True, visible=True, enabled=True, has_area=True, password=False, read_only=False)
    t, err = background_key_target(ThreadFocus(), None, False, [editor], 10)
    assert err is None and t is not None and t.kind == "unique_text" and t.hwnd == 20

    # Password child fails closed.
    pw_child = ChildWindow(hwnd=30, text_control=True, visible=True, enabled=True, has_area=True, password=True, read_only=False)
    t, err = background_key_target(ThreadFocus(), 30, False, [pw_child], 10)
    assert t is None and "password" in (err or "").lower()

    # verify_typed catches silent drop without leaking secret text.
    ok, msg = verify_typed(FieldSnapshot(text=""), "my-secret", lambda: "", lambda: True, lambda _s: None)
    assert not ok and msg is not None and "my-secret" not in msg

    # Autocomplete change counts as delivered.
    ok, msg = verify_typed(FieldSnapshot(text=""), "new y", lambda: "new york", lambda: True, lambda _s: None)
    assert ok and msg is None


def test_drive_helpers_coordinates_layout_modifiers_and_watch():
    assert wheel_units(-2) == -80
    assert wheel_units(1000) is None
    assert absolute_coord(0, 0, 1920) == 17
    assert absolute_coord(1920, 0, 1920) is None
    assert layout_vk("a", 0x0041) == (0x41, None)
    assert layout_vk("@", 0x0132)[0] is None

    # Agent-held Ctrl (0xA2) is ignored; user Shift (0xA0) blocks input.
    assert modifier_guard(lambda vk: vk == 0xA2, agent_holds=[0xA2]) is None
    assert modifier_guard(lambda vk: vk == 0xA0, agent_holds=[0xA2]) is not None

    counts = [0]
    fronts = [100]
    watch = TypingWatch(lambda: counts[0], lambda _h: None, lambda: fronts[0])
    assert watch.check() is None
    fronts[0] = 200
    assert "off_target_window" in (watch.check() or "")


def test_capture_fit_blackout_and_change_gate():
    assert fit_size(2160, 3840, 1920) == (1080, 1920)
    assert fit_size(800, 600, 1280) == (800, 600)

    img = Image.new("RGB", (100, 100), (255, 255, 255))
    black_out_image(img, (0.0, 0.0, 100.0, 100.0), [(10.0, 10.0, 20.0, 20.0)])
    assert img.getpixel((15, 15)) == (0, 0, 0)
    assert img.getpixel((5, 5)) == (255, 255, 255)

    gate = ChangeGate(threshold=1.5, heartbeat_s=2.0)
    base = Image.new("RGB", (200, 120), (40, 40, 40))
    keep, changed, _ = gate.check(base, t=0.0)
    assert keep and changed

    keep2, changed2, _ = gate.check(base, t=0.5)
    assert not keep2 and not changed2

    # Tiny blinking caret (2x20) is ignored.
    caret = base.copy()
    ImageDraw.Draw(caret).rectangle((100, 50, 101, 69), fill=(255, 255, 255))
    _, changed_caret, _ = gate.check(caret, t=0.6)
    assert not changed_caret

    # Bigger local change (typing characters) is detected even if thumbnail mean is tiny.
    typed = base.copy()
    ImageDraw.Draw(typed).rectangle((80, 50, 120, 62), fill=(255, 255, 255))
    keep3, changed3, _ = gate.check(typed, t=0.7)
    assert keep3 and changed3
