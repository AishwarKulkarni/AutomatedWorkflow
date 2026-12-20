from __future__ import annotations

from drivers.apps import open_allowed_target, resolve_allowed_target
from drivers.pointer import VirtualPointer
from drivers.uia_worker import filter_and_normalize_control, make_opaque_control_id
from tests.fakes import FakeDriver


def test_apps_allowlist_blocks_injection_and_opens_folder_without_shell(tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    launched: list[list[str]] = []

    res = open_allowed_target("downloads", home_dir=tmp_path, launcher=launched.append)
    assert res.ok is True
    assert launched == [["explorer.exe", str(downloads.resolve())]]

    # Reject shell injection / arbitrary commands
    assert resolve_allowed_target("notepad; whoami") is None
    assert resolve_allowed_target("../../windows/system32/cmd.exe") is None
    assert resolve_allowed_target("curl http://evil.example") is None
    assert open_allowed_target("evil.exe", home_dir=tmp_path).ok is False
    assert resolve_allowed_target("file managegr") == resolve_allowed_target("file manager")
    assert resolve_allowed_target("brave browser") == resolve_allowed_target("brave")


def test_uia_filter_excludes_password_and_edit_and_hashes_runtime_id():
    salt = b"unit-test-salt-1234"
    cid = make_opaque_control_id("42,999", salt)
    assert len(cid) == 64
    assert "42,999" not in cid

    assert filter_and_normalize_control(
        {"role": "button", "name": "Secret", "is_password": True, "runtime_id": "1", "rect": (0, 0, 100, 40)},
        screen_w=1000,
        screen_h=1000,
        salt=salt,
    ) is None
    assert filter_and_normalize_control(
        {"role": "edit", "name": "Password field", "runtime_id": "2", "rect": (0, 0, 100, 40)},
        screen_w=1000,
        screen_h=1000,
        salt=salt,
    ) is None
    assert filter_and_normalize_control(
        {"role": "button", "name": "Hidden", "is_offscreen": True, "runtime_id": "3", "rect": (0, 0, 100, 40)},
        screen_w=1000,
        screen_h=1000,
        salt=salt,
    ) is None

    ok = filter_and_normalize_control(
        {"role": "button", "name": "Save", "runtime_id": "4", "rect": (100, 200, 300, 260)},
        screen_w=1000,
        screen_h=1000,
        salt=salt,
    )
    assert ok is not None
    assert ok.name == "Save"
    assert (ok.x, ok.y, ok.w, ok.h) == (100, 200, 200, 60)


def test_virtual_pointer_pins_and_restores_cursor():
    driver = FakeDriver(cursor=(400, 300))
    visuals: list[tuple[float | None, float | None]] = []
    vp = VirtualPointer(driver, on_visual_move=lambda x, y: visuals.append((x, y)), sleeper=lambda _s: None)

    clicked: list[bool] = []
    ok = vp.execute_at(500, 500, lambda: clicked.append(True))
    assert ok is True
    assert clicked == [True]
    assert driver.pinned_rect is None
    assert driver.cursor == (400, 300)
    assert visuals == [(500.0, 500.0)]
