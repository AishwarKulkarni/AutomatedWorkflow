"""
test_python_driver.py — Unit and integration tests for pure-Python UI automation.

Verifies:
1. Shortcut parsing (AHK syntax, compound sequences, human-readable).
2. Strict foreground window focus verification and safety gates.
3. FocusApp activation, dynamic launching, and timeout fail-fast.
4. Input simulation (shortcuts, literal unicode text, mouse clicks, voice typing).
5. Clipboard manipulation and restoration.
6. ActionController integration, manifest validation, and batch fail-fast abort mechanics.
"""

from unittest.mock import MagicMock, patch
import pytest

from automation.action_controller import ActionController
from automation.app_locator import AppLocator, AppTarget
from automation.python_driver import (
    PythonDriver,
    ShortcutStep,
    Win32ClipboardBackend,
    parse_shortcut_sequence,
    parse_single_shortcut,
)


# ── Helpers & Mocks ───────────────────────────────────────────────────────────

class FakeWindowManager:
    """Simulated window manager for deterministic unit tests."""

    def __init__(
        self,
        foreground_info: dict | None = None,
        existing_windows: list[int] | None = None,
        match_map: dict[tuple[int, str], bool] | None = None,
    ) -> None:
        self.foreground_info = foreground_info
        self.existing_windows = existing_windows if existing_windows is not None else []
        self.match_map = match_map if match_map is not None else {}
        self.activated_hwnds: list[int] = []

    def get_foreground_hwnd(self) -> int:
        return self.foreground_info.get("hwnd", 0) if self.foreground_info else 0

    def get_window_title(self, hwnd: int) -> str:
        if self.foreground_info and self.foreground_info.get("hwnd") == hwnd:
            return self.foreground_info.get("title", "")
        return f"Window {hwnd}"

    def get_window_exe_name(self, hwnd: int) -> str:
        if self.foreground_info and self.foreground_info.get("hwnd") == hwnd:
            return self.foreground_info.get("exe_name", "")
        return "fake.exe"

    def get_foreground_window_info(self) -> dict | None:
        return self.foreground_info

    def window_matches(self, hwnd: int, target_identifier: str, target: AppTarget | None = None) -> bool:
        if (hwnd, target_identifier) in self.match_map:
            return self.match_map[(hwnd, target_identifier)]
        # Default simple matching
        if self.foreground_info and self.foreground_info.get("hwnd") == hwnd:
            exe = self.foreground_info.get("exe_name", "").lower()
            title = self.foreground_info.get("title", "").lower()
            tid = target_identifier.lower()
            return tid in exe or tid in title or (target and any(b.lower() in exe for b in target.binary_names))
        return False

    def find_windows_for_target(self, target_identifier: str, target: AppTarget | None = None) -> list[int]:
        return list(self.existing_windows)

    def activate_window(self, hwnd: int) -> bool:
        self.activated_hwnds.append(hwnd)
        return True


class FakeInputBackend:
    """Captures simulated keyboard and mouse inputs."""

    def __init__(self) -> None:
        self.sent_steps: list[ShortcutStep] = []
        self.sent_text: list[str] = []
        self.sent_clicks: list[tuple[int, int]] = []

    def send_shortcut_step(self, step: ShortcutStep, key_delay: float = 0.0) -> None:
        self.sent_steps.append(step)

    def send_unicode_text(self, text: str, char_delay: float = 0.0) -> None:
        self.sent_text.append(text)

    def click_at(self, x: int, y: int, click_delay: float = 0.0) -> None:
        self.sent_clicks.append((x, y))


class FakeClipboardBackend:
    """Simulated clipboard with read/write tracking."""

    def __init__(self, initial_text: str = "") -> None:
        self.text = initial_text
        self.fail_set = False

    def set_text(self, text: str, max_retries: int = 5, retry_delay: float = 0.0) -> bool:
        if self.fail_set:
            return False
        self.text = text
        return True

    def get_text(self, max_retries: int = 5, retry_delay: float = 0.0) -> str:
        return self.text


# ── Shortcut Parsing Tests ───────────────────────────────────────────────────

class TestShortcutParser:
    """Tests for parsing AHK shortcuts and human-readable key combinations."""

    def test_ahk_single_modifiers(self):
        # ^n -> Ctrl+N
        step = parse_single_shortcut("^n")
        assert step.modifiers == [0x11]
        assert step.base_vk == ord("N")
        assert not step.is_extended

        # !f -> Alt+F
        step = parse_single_shortcut("!f")
        assert step.modifiers == [0x12]
        assert step.base_vk == ord("F")

        # #h -> Win+H
        step = parse_single_shortcut("#h")
        assert step.modifiers == [0x5B]
        assert step.base_vk == ord("H")

    def test_ahk_compound_modifiers(self):
        # ^+n -> Ctrl+Shift+N
        step = parse_single_shortcut("^+n")
        assert step.modifiers == [0x11, 0x10]
        assert step.base_vk == ord("N")

        # !{F4} -> Alt+F4
        step = parse_single_shortcut("!{F4}")
        assert step.modifiers == [0x12]
        assert step.base_vk == 0x73  # VK_F4

    def test_ahk_special_keys(self):
        step_enter = parse_single_shortcut("{Enter}")
        assert step_enter.modifiers == []
        assert step_enter.base_vk == 0x0D

        step_tab = parse_single_shortcut("{Tab}")
        assert step_tab.base_vk == 0x09

        step_del = parse_single_shortcut("{Delete}")
        assert step_del.base_vk == 0x2E
        assert step_del.is_extended

    def test_human_readable_shortcuts(self):
        step = parse_single_shortcut("Ctrl+Shift+N")
        assert step.modifiers == [0x11, 0x10]
        assert step.base_vk == ord("N")

        step_alt_f4 = parse_single_shortcut("Alt+F4")
        assert step_alt_f4.modifiers == [0x12]
        assert step_alt_f4.base_vk == 0x73

        step_win_h = parse_single_shortcut("Win+H")
        assert step_win_h.modifiers == [0x5B]
        assert step_win_h.base_vk == ord("H")

    def test_chained_shortcut_sequence(self):
        steps = parse_shortcut_sequence("^a^c")
        assert len(steps) == 2
        assert steps[0].modifiers == [0x11]
        assert steps[0].base_vk == ord("A")
        assert steps[1].modifiers == [0x11]
        assert steps[1].base_vk == ord("C")

    def test_invalid_shortcut_raises(self):
        with pytest.raises(ValueError):
            parse_single_shortcut("")
        with pytest.raises(ValueError):
            parse_single_shortcut("^")
        with pytest.raises(ValueError):
            parse_single_shortcut("{UnknownSpecialKeyX}")


# ── Focus Verification & Safety Gate Tests ────────────────────────────────────

class TestFocusVerificationAndSafetyGate:
    """Tests for strict foreground window verification and safety gating."""

    def test_verify_focus_matches_target(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Untitled - Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        driver = PythonDriver(window_manager=win_mgr)

        ok, msg = driver.verify_focus("App_Notepad")
        assert ok is True
        assert "Verified focus" in msg

    def test_verify_focus_fails_when_mismatched(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 9999, "title": "Brave Browser", "exe_name": "brave.exe", "pid": 200},
            match_map={(9999, "App_Notepad"): False},
        )
        driver = PythonDriver(window_manager=win_mgr)

        ok, msg = driver.verify_focus("App_Notepad")
        assert ok is False
        assert "Focus verification failed" in msg
        assert "brave.exe" in msg

    def test_verify_focus_fails_when_no_foreground_window(self):
        win_mgr = FakeWindowManager(foreground_info=None)
        driver = PythonDriver(window_manager=win_mgr)

        ok, msg = driver.verify_focus("App_Notepad")
        assert ok is False
        assert "No foreground window is currently active" in msg

    def test_safety_gate_blocks_keystrokes_when_focus_lost(self):
        # Foreground window is Brave, but target is Notepad
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 9999, "title": "Brave Browser", "exe_name": "brave.exe", "pid": 200},
            match_map={(9999, "App_Notepad"): False},
        )
        input_backend = FakeInputBackend()
        driver = PythonDriver(window_manager=win_mgr, input_backend=input_backend)

        # Attempt to send shortcut to Notepad
        res = driver.send_shortcut("^s", target_app="App_Notepad")
        assert res["success"] is False
        assert "Focus verification failed" in res["error"]
        # Verify no inputs were dispatched
        assert len(input_backend.sent_steps) == 0

    def test_safety_gate_blocks_typing_when_focus_lost(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 9999, "title": "Brave Browser", "exe_name": "brave.exe", "pid": 200},
            match_map={(9999, "App_Notepad"): False},
        )
        input_backend = FakeInputBackend()
        driver = PythonDriver(window_manager=win_mgr, input_backend=input_backend)

        res = driver.type_text("Critical Data", target_app="App_Notepad")
        assert res["success"] is False
        assert "Focus verification failed" in res["error"]
        assert len(input_backend.sent_text) == 0

    def test_safety_gate_blocks_click_when_focus_lost(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 9999, "title": "Brave Browser", "exe_name": "brave.exe", "pid": 200},
            match_map={(9999, "App_Notepad"): False},
        )
        input_backend = FakeInputBackend()
        driver = PythonDriver(window_manager=win_mgr, input_backend=input_backend)

        res = driver.click_at(100, 200, target_app="App_Notepad")
        assert res["success"] is False
        assert "Focus verification failed" in res["error"]
        assert len(input_backend.sent_clicks) == 0


# ── FocusApp Activation & Launch Tests ────────────────────────────────────────

class TestFocusApp:
    """Tests for FocusApp window activation and dynamic launching."""

    def test_focus_app_already_focused(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        driver = PythonDriver(window_manager=win_mgr)

        res = driver.focus_app("App_Notepad")
        assert res["success"] is True
        assert "Already focused" in res["output"]

    def test_focus_app_activates_existing_window(self):
        # Foreground is initially 5555, but window 1234 exists
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 5555, "title": "Other", "exe_name": "other.exe", "pid": 50},
            existing_windows=[1234],
            match_map={(1234, "App_Notepad"): True, (5555, "App_Notepad"): False},
        )
        driver = PythonDriver(window_manager=win_mgr, focus_timeout=0.2)

        # In mock, simulate window becoming foreground upon activation
        def activate_and_set_fg(hwnd):
            win_mgr.activated_hwnds.append(hwnd)
            win_mgr.foreground_info = {"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100}
            return True

        win_mgr.activate_window = activate_and_set_fg

        res = driver.focus_app("App_Notepad")
        assert res["success"] is True
        assert 1234 in win_mgr.activated_hwnds

    def test_focus_app_activation_timeout_fails_fast(self):
        # Foreground remains 5555 despite activation call
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 5555, "title": "Other", "exe_name": "other.exe", "pid": 50},
            existing_windows=[1234],
            match_map={(1234, "App_Notepad"): True, (5555, "App_Notepad"): False},
        )
        driver = PythonDriver(window_manager=win_mgr, focus_timeout=0.1)

        res = driver.focus_app("App_Notepad")
        assert res["success"] is False
        assert "focus verification timed out" in res["error"]

    def test_focus_app_launches_unopened_app(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 5555, "title": "Desktop", "exe_name": "explorer.exe", "pid": 10},
            existing_windows=[],
            match_map={(7777, "App_Notepad"): True, (5555, "App_Notepad"): False},
        )
        mock_locator = MagicMock(spec=AppLocator)
        mock_locator.find_target.return_value = None
        mock_locator.locate.return_value = r"C:\Windows\System32\notepad.exe"

        driver = PythonDriver(locator=mock_locator, window_manager=win_mgr, launch_timeout=0.3)

        # Simulate launched process window appearing
        def fake_popen(*args, **kwargs):
            win_mgr.foreground_info = {"hwnd": 7777, "title": "Untitled - Notepad", "exe_name": "notepad.exe", "pid": 300}
            return MagicMock()

        with patch("subprocess.Popen", side_effect=fake_popen):
            res = driver.focus_app("App_Notepad")
            assert res["success"] is True
            assert "Launched and focused" in res["output"]

    def test_focus_app_missing_executable_fails_fast(self):
        win_mgr = FakeWindowManager(existing_windows=[])
        mock_locator = MagicMock(spec=AppLocator)
        mock_locator.find_target.return_value = None
        mock_locator.locate.return_value = None  # App not found

        driver = PythonDriver(locator=mock_locator, window_manager=win_mgr)

        res = driver.focus_app("NonExistentApp")
        assert res["success"] is False
        assert "not installed or could not be found" in res["error"]


# ── Action Parity Tests (Keyboard, Mouse, Clipboard) ──────────────────────────

class TestActionsExecution:
    """Tests for all actions defined in ahk_manifest.md."""

    def test_send_shortcut_success(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        input_backend = FakeInputBackend()
        driver = PythonDriver(window_manager=win_mgr, input_backend=input_backend)

        res = driver.send_shortcut("^s", target_app="App_Notepad")
        assert res["success"] is True
        assert len(input_backend.sent_steps) == 1
        assert input_backend.sent_steps[0].modifiers == [0x11]
        assert input_backend.sent_steps[0].base_vk == ord("S")

    def test_type_text_unicode_literal(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        input_backend = FakeInputBackend()
        driver = PythonDriver(window_manager=win_mgr, input_backend=input_backend)

        # Test characters that in AHK would be modifiers like ^ or {
        sample_text = "Formula: ^x + {y} = 100%!"
        res = driver.type_text(sample_text, target_app="App_Notepad")
        assert res["success"] is True
        assert input_backend.sent_text == [sample_text]

    def test_copy_to_clipboard_and_paste(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        input_backend = FakeInputBackend()
        clipboard = FakeClipboardBackend()
        driver = PythonDriver(
            window_manager=win_mgr,
            input_backend=input_backend,
            clipboard_backend=clipboard,
        )

        copy_res = driver.copy_to_clipboard("Clipboard Sample Data")
        assert copy_res["success"] is True
        assert clipboard.text == "Clipboard Sample Data"

        paste_res = driver.paste(target_app="App_Notepad")
        assert paste_res["success"] is True
        assert len(input_backend.sent_steps) == 1
        assert input_backend.sent_steps[0].modifiers == [0x11]
        assert input_backend.sent_steps[0].base_vk == ord("V")

    def test_click_at_valid_and_invalid(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        input_backend = FakeInputBackend()
        driver = PythonDriver(window_manager=win_mgr, input_backend=input_backend)

        res = driver.click_at(450, 320, target_app="App_Notepad")
        assert res["success"] is True
        assert input_backend.sent_clicks == [(450, 320)]

        # Invalid non-integer coordinates
        res_bad = driver.click_at("bad_x", "bad_y", target_app="App_Notepad")
        assert res_bad["success"] is False
        assert "integer coordinates" in res_bad["error"]

    def test_toggle_voice_typing(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        input_backend = FakeInputBackend()
        driver = PythonDriver(window_manager=win_mgr, input_backend=input_backend)

        res = driver.toggle_voice_typing(target_app="App_Notepad")
        assert res["success"] is True
        assert len(input_backend.sent_steps) == 1
        assert input_backend.sent_steps[0].modifiers == [0x5B]  # Win
        assert input_backend.sent_steps[0].base_vk == ord("H")

    def test_clear_text_field(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        input_backend = FakeInputBackend()
        clipboard = FakeClipboardBackend(initial_text="Existing User Clipboard")
        driver = PythonDriver(
            window_manager=win_mgr,
            input_backend=input_backend,
            clipboard_backend=clipboard,
        )

        # Clear text field should preserve initial clipboard at end
        res = driver.clear_text_field(target_app="App_Notepad")
        assert res["success"] is True
        # Restored original clipboard
        assert clipboard.text == "Existing User Clipboard"
        # Dispatched Ctrl+A, Ctrl+C, and Backspace/Right
        sent_base_keys = [s.base_vk for s in input_backend.sent_steps]
        assert ord("A") in sent_base_keys
        assert ord("C") in sent_base_keys

    def test_show_and_clear_message(self):
        driver = PythonDriver()
        res_show = driver.show_message("Working on automation")
        assert res_show["success"] is True
        assert driver._last_message == "Working on automation"

        res_clear = driver.clear_message()
        assert res_clear["success"] is True
        assert driver._last_message == ""


# ── ActionController Integration & Fail-Fast Batch Tests ──────────────────────

class TestActionControllerPythonIntegration:
    """Tests for ActionController wired to PythonDriver with fail-fast guarantees."""

    def test_controller_defaults_to_python_backend(self):
        controller = ActionController()
        assert controller.backend == "python"
        assert isinstance(controller.driver, PythonDriver)

    def test_controller_validates_action_against_manifest(self):
        controller = ActionController()
        # Invalid action name
        bad_res = controller.execute_action("HarmfulUnknownCommand")
        assert bad_res["success"] is False
        assert "Unknown action 'HarmfulUnknownCommand'" in bad_res["error"]

    def test_controller_executes_valid_action_via_python_driver(self):
        fake_driver = MagicMock(spec=PythonDriver)
        fake_driver.call.return_value = {"success": True, "output": "ok", "error": "", "duration_ms": 5}

        controller = ActionController(driver=fake_driver)
        res = controller.execute_action("CopyToClipboard", args=["hello"])

        assert res["success"] is True
        fake_driver.call.assert_called_once_with("CopyToClipboard", ["hello"], target_app=None, target_exec=None)

    def test_execute_batch_success_all_steps(self):
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 1234, "title": "Notepad", "exe_name": "notepad.exe", "pid": 100},
            match_map={(1234, "App_Notepad"): True},
        )
        input_backend = FakeInputBackend()
        clipboard = FakeClipboardBackend()
        driver = PythonDriver(
            window_manager=win_mgr,
            input_backend=input_backend,
            clipboard_backend=clipboard,
        )
        controller = ActionController(driver=driver)

        actions = [
            {"action_name": "FocusApp", "args": [], "target_app": "App_Notepad"},
            {"action_name": "CopyToClipboard", "args": ["Hello World"]},
            {"action_name": "Paste", "args": [], "target_app": "App_Notepad"},
        ]

        results = controller.execute_batch(actions)
        assert len(results) == 3
        assert all(r["success"] is True for r in results)
        assert clipboard.text == "Hello World"
        assert len(input_backend.sent_steps) == 1

    def test_execute_batch_fail_fast_aborts_immediately_on_failure(self):
        # Foreground is NOT Notepad, so FocusApp will fail
        win_mgr = FakeWindowManager(
            foreground_info={"hwnd": 9999, "title": "Other", "exe_name": "other.exe", "pid": 50},
            existing_windows=[],
        )
        mock_locator = MagicMock(spec=AppLocator)
        mock_locator.find_target.return_value = None
        mock_locator.locate.return_value = None  # App does not exist

        driver = PythonDriver(locator=mock_locator, window_manager=win_mgr)
        controller = ActionController(driver=driver)

        # Batch of 3 actions: step 1 fails
        actions = [
            {"action_name": "FocusApp", "args": [], "target_app": "App_NonExistent"},
            {"action_name": "TypeText", "args": ["Should Never Type This"]},
            {"action_name": "SendShortcut", "args": ["^s"]},
        ]

        results = controller.execute_batch(actions)

        # Strict fail-fast: only step 1 executed; steps 2 and 3 were NEVER attempted
        assert len(results) == 1
        assert results[0]["success"] is False
        assert "not installed or could not be found" in results[0]["error"]


# ── Real Win32 Clipboard Verification ─────────────────────────────────────────

class TestRealWin32Clipboard:
    """Verifies that the real Win32 clipboard backend operates safely on Windows."""

    def test_real_win32_clipboard_round_trip(self):
        backend = Win32ClipboardBackend()
        test_payload = "Notch_Pure_Python_Clipboard_Test_Unicode_🚀_12345"
        ok = backend.set_text(test_payload)
        assert ok is True

        retrieved = backend.get_text()
        assert retrieved == test_payload
