from unittest.mock import MagicMock

from automation.app_locator import AppLocator
from automation.desktop import DesktopAutomation
from automation.perception import capture_screen
from automation.system_tools import read_file, run_command, write_file
from config import normalize_region, parse_region_crop


def test_parse_region_crop_and_aliases():
    assert normalize_region("chat_panel") == "right:35%"
    assert parse_region_crop("right:1%", 1000, 500) == (990, 0, 1000, 500)
    assert parse_region_crop("left:0.25", 400, 200) == (0, 0, 100, 200)
    assert parse_region_crop("[10, 20, 100, 50]", 400, 200) == (10, 20, 110, 70)


def test_app_locator_finds_known_aliases():
    locator = AppLocator()
    assert locator.find_target("brave").name == "brave"
    assert locator.find_target("Notepad").name == "notepad"
    assert locator.find_target("vs code").name == "vscode"


def test_open_url_validates_scheme_and_opens_browser(monkeypatch):
    desktop = DesktopAutomation()
    opened = []
    monkeypatch.setattr("automation.desktop.webbrowser.open", lambda url, new=2: opened.append(url) or True)
    monkeypatch.setattr("automation.desktop.time.sleep", lambda _s: None)

    bad = desktop.open_url("file:///C:/Windows/System32/calc.exe")
    assert bad["success"] is False

    bad_js = desktop.open_url("javascript:alert(1)")
    assert bad_js["success"] is False

    ok = desktop.open_url("google.com/search?q=notch")
    assert ok["success"] is True
    assert ok["url"] == "https://google.com/search?q=notch"
    assert opened == ["https://google.com/search?q=notch"]


def test_press_keys_rejects_unknown_key():
    desktop = DesktopAutomation()
    res = desktop.press_keys("ctrl+notakey")
    assert res["success"] is False
    assert "unsupported key" in res["error"].lower()


def test_system_file_tools_round_trip(tmp_path):
    target = tmp_path / "sub" / "notes.txt"
    w1 = write_file(str(target), "line1\nline2\n")
    assert w1["success"] is True

    w2 = write_file(str(target), "line3\n", append=True)
    assert w2["success"] is True

    r = read_file(str(target), start_line=2, max_lines=2)
    assert r["success"] is True
    assert r["total_lines"] == 3
    assert "2: line2" in r["content"]
    assert "3: line3" in r["content"]

    missing = read_file(str(tmp_path / "missing.txt"))
    assert missing["success"] is False


def test_run_command_executes_powershell(tmp_path):
    res = run_command("Write-Output 'hello-jarvis'", cwd=str(tmp_path))
    assert res["success"] is True
    assert "hello-jarvis" in res["stdout"]


def test_capture_screen_reports_missing_target_window():
    res = capture_screen(target="__definitely_not_an_open_window_12345__")
    assert res["success"] is False
    assert "not currently open" in res["error"].lower()
