"""
test_app_locator.py — Unit tests for dynamic executable resolution via where.exe and fallbacks.
"""

import os
import shutil
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from automation.action_controller import ActionController
from automation.app_locator import (
    AppLocator,
    AppTarget,
    ApplicationNotFoundError,
    locate_app,
    resolve_app_executable,
)


class TestAppLocatorWhere:
    """Tests for where.exe executable discovery."""

    def test_query_where_real_notepad(self):
        locator = AppLocator()
        paths = locator.query_where("notepad.exe")
        assert len(paths) > 0
        assert all(os.path.isfile(p) for p in paths)
        assert any("notepad.exe" in p.lower() for p in paths)

    def test_query_where_non_existent(self):
        locator = AppLocator()
        paths = locator.query_where("non_existent_binary_xyz_12345.exe")
        assert paths == []

    def test_query_where_mocked_success(self, tmp_path):
        fake_bin = tmp_path / "mockapp.exe"
        fake_bin.write_text("binary content")

        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = f"{fake_bin}\n"

        with patch("subprocess.run", return_value=mock_proc):
            locator = AppLocator()
            result = locator.query_where("mockapp.exe")
            assert str(fake_bin) in result


class TestAppLocatorFallback:
    """Tests for fallback environment directory scanning."""

    def test_fallback_scan_with_temp_environment(self, tmp_path):
        # Create simulated environment root directories
        fake_local = tmp_path / "LocalAppData"
        fake_prog = tmp_path / "ProgramFiles"
        fake_prog86 = tmp_path / "ProgramFilesX86"
        fake_windir = tmp_path / "Windows"

        fake_local.mkdir()
        fake_prog.mkdir()
        fake_prog86.mkdir()
        fake_windir.mkdir()

        # Create a test app in fake ProgramFiles
        app_dir = fake_prog / "CustomSoftware" / "App"
        app_dir.mkdir(parents=True)
        exe_path = app_dir / "custom.exe"
        exe_path.write_text("exe")

        env = {
            "LOCALAPPDATA": str(fake_local),
            "PROGRAMFILES": str(fake_prog),
            "PROGRAMFILES(X86)": str(fake_prog86),
            "WINDIR": str(fake_windir),
        }

        test_targets = {
            "App_Custom": AppTarget(
                name="App_Custom",
                friendly_name="Custom App",
                binary_names=["custom.exe"],
                fallback_subpaths=[
                    ("PROGRAMFILES", os.path.join("CustomSoftware", "App", "custom.exe")),
                ],
            )
        }

        # Locator with mocked where.exe returning empty
        locator = AppLocator(targets=test_targets, env=env)
        with patch.object(locator, "query_where", return_value=[]):
            resolved = locator.locate("App_Custom")
            assert resolved == str(exe_path)

    def test_fallback_generic_binary_scanning(self, tmp_path):
        fake_local = tmp_path / "LocalAppData"
        fake_prog = tmp_path / "ProgramFiles"
        fake_local.mkdir()
        fake_prog.mkdir()

        # Place binary in Programs/MyTool/MyTool.exe
        tool_dir = fake_local / "Programs" / "MyTool"
        tool_dir.mkdir(parents=True)
        tool_exe = tool_dir / "MyTool.exe"
        tool_exe.write_text("exe")

        env = {
            "LOCALAPPDATA": str(fake_local),
            "PROGRAMFILES": str(fake_prog),
        }

        locator = AppLocator(targets={}, env=env)
        with patch.object(locator, "query_where", return_value=[]):
            resolved = locator.locate("MyTool.exe")
            assert resolved == str(tool_exe)


class TestAppLocatorRealKnownApps:
    """Tests resolution of the 5 standard Notch target applications."""

    def test_locate_notepad(self):
        locator = AppLocator()
        path = locator.locate("App_Notepad")
        assert path is not None
        assert os.path.isfile(path)
        assert "notepad" in path.lower()

    def test_locate_brave(self):
        locator = AppLocator()
        path = locator.locate("App_Brave")
        # On this Windows machine, Brave is installed in Program Files
        if os.path.exists(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"):
            assert path is not None
            assert "brave.exe" in path.lower()
            assert os.path.isfile(path)

    def test_locate_antigravity(self):
        locator = AppLocator()
        path = locator.locate("App_Antigravity")
        # Check that it resolves when Antigravity IDE is present
        if path:
            assert os.path.isfile(path)
            assert "antigravity" in path.lower()

    def test_locate_antigravity_app(self):
        locator = AppLocator()
        path = locator.locate("App_AntigravityApp")
        if path:
            assert os.path.isfile(path)
            assert "antigravity.exe" in path.lower()

    def test_locate_chatgpt(self):
        locator = AppLocator()
        path = locator.locate("App_ChatGPT")
        if path:
            assert "chatgpt" in path.lower() or "shell:appsfolder" in path.lower() or "openai" in path.lower()


class TestAppLocatorAliasesAndErrors:
    """Tests alias resolution, case-insensitivity, and error handling."""

    def test_aliases_resolution(self):
        locator = AppLocator()
        assert locator.find_target("App_Brave") == locator.find_target("brave")
        assert locator.find_target("App_Brave") == locator.find_target("brave.exe")
        assert locator.find_target("App_Notepad") == locator.find_target("notepad")
        assert locator.find_target("App_Antigravity") == locator.find_target("antigravity_ide")
        assert locator.find_target("App_AntigravityApp") == locator.find_target("antigravity")

    def test_resolve_missing_app_raises_error(self):
        locator = AppLocator()
        with pytest.raises(ApplicationNotFoundError) as exc_info:
            locator.resolve("DefinitiveNonExistentApp12345")
        error_msg = str(exc_info.value)
        assert "DefinitiveNonExistentApp12345" in error_msg
        assert "not installed or could not be found" in error_msg

    def test_locate_missing_app_returns_none(self):
        locator = AppLocator()
        assert locator.locate("DefinitiveNonExistentApp12345") is None

    def test_module_level_helpers(self):
        assert locate_app("notepad") is not None
        assert resolve_app_executable("notepad") is not None
        with pytest.raises(ApplicationNotFoundError):
            resolve_app_executable("NonExistentApp_99999")


class TestActionControllerIntegration:
    """Tests ActionController integration with AppLocator."""

    def test_focus_app_missing_returns_clean_error(self):
        controller = ActionController()
        result = controller.execute_action("FocusApp", target_app="NonExistentApp_99999")
        assert result["success"] is False
        assert "not installed or could not be found" in result["error"]
        assert "NonExistentApp_99999" in result["error"]

    def test_focus_app_valid_passes_resolved_target_exec(self):
        mock_locator = MagicMock()
        mock_locator.locate.return_value = r"C:\Windows\System32\notepad.exe"

        controller = ActionController(locator=mock_locator)
        controller._ahk.call = MagicMock(return_value={"success": True, "output": "", "error": "", "duration_ms": 10})

        res = controller.execute_action("FocusApp", target_app="App_Notepad")
        assert res["success"] is True
        controller._ahk.call.assert_called_once_with(
            "FocusApp",
            [],
            target_app="App_Notepad",
            target_exec=r"C:\Windows\System32\notepad.exe",
        )

    def test_action_other_than_focus_app_passes_target_exec_if_found(self):
        mock_locator = MagicMock()
        mock_locator.locate.return_value = r"C:\Windows\System32\notepad.exe"

        controller = ActionController(locator=mock_locator)
        controller._ahk.call = MagicMock(return_value={"success": True, "output": "", "error": "", "duration_ms": 15})

        res = controller.execute_action("TypeText", args=["Hello World"], target_app="App_Notepad")
        assert res["success"] is True
        controller._ahk.call.assert_called_once_with(
            "TypeText",
            ["Hello World"],
            target_app="App_Notepad",
            target_exec=r"C:\Windows\System32\notepad.exe",
        )
