"""Release metadata, preference wiring, multilingual UI, and cancellation regressions."""
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.agent import NotchAgent
from core.config import ConfigStore
from core.options import set_option
from core.shortcuts import LocalCommands
from runtime.downloader import DownloadError
from runtime.updates import REPOSITORY, check_release
from tests.fakes import FakeDriver
from ui.ui import Notch


def manifest(url=None, digest=None):
    return {
        "tag_name": "v1.1.0", "draft": False, "prerelease": False,
        "assets": [{"name": "Notch-Setup.exe", "size": 123,
                    "digest": digest or "sha256:" + "a"*64,
                    "browser_download_url": url or f"https://github.com/{REPOSITORY}/releases/download/v1.1.0/Notch-Setup.exe"}],
    }


def test_release_check_only_accepts_expected_repo_installer():
    release = check_release(lambda *a, **k: io.BytesIO(json.dumps(manifest()).encode()))
    assert release["sha256"] == "a"*64 and release["version"] == "v1.1.0"
    with pytest.raises(DownloadError):
        check_release(lambda *a, **k: io.BytesIO(json.dumps(manifest("https://other.example/evil.exe")).encode()))
    with pytest.raises(DownloadError):
        check_release(lambda *a, **k: io.BytesIO(json.dumps(manifest(digest="sha256:not-a-hash")).encode()))


def test_provider_change_resets_live_consent_and_control_sharing():
    prefs = {"provider": "openai", "live_audio_opt_in": True, "share_controls": True,
             "review_mode": "never", "model": "old-model"}
    changed = set_option(prefs, "provider", "gemini")
    assert not changed["live_audio_opt_in"] and not changed["share_controls"]
    assert changed["review_mode"] == "matters" and changed["model"] == ""


@pytest.mark.parametrize("phrase,direction", [("向下滚动", 1), ("아래로 스크롤", 1), ("向上滚动", -1)])
def test_multilingual_commands_are_local(phrase, direction):
    step, = LocalCommands().match(phrase)
    assert step.action == "scroll" and step.dy * direction > 0


def test_interface_language_and_restart_preference(qapp, tmp_path):
    from ui.tokens import translate_interface, set_interface_language
    store = ConfigStore(tmp_path)
    prefs = store.load_preferences()
    prefs["interface_language"] = "ko"
    store.save_preferences(prefs)
    notch = Notch(config_store=store)
    try:
        assert translate_interface("Settings") == "설정"
        assert notch.setup_page.back_btn.text() == "뒤로"
        assert translate_interface("Unknown future message") == "Unknown future message"
    finally:
        notch.close()
        set_interface_language("en")


def test_startup_preference_uses_driver_without_real_registry_write(qapp, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("drivers.startup.set_launch_at_login", calls.append)
    notch = Notch(config_store=ConfigStore(tmp_path))
    try:
        notch.settings_page.extra_toggles["start_at_login"].setChecked(True, emit=True)
        assert calls == [True]
        assert notch.config_store.load_preferences()["start_at_login"]
    finally:
        notch.close()


def test_cancelled_transcription_cannot_start_local_action(qapp, tmp_path):
    notch = Notch(config_store=ConfigStore(tmp_path))
    driver = FakeDriver()
    agent = NotchAgent(notch, driver, async_turns=False)
    class Client:
        def transcribe(self, pcm):
            agent.stop_voice()
            return "open downloads"
    agent._voice_active = True
    agent._whisper_client = Client()
    agent._vad.push_frame = lambda _: SimpleNamespace(kind="utterance", audio=bytes(640))
    try:
        agent._on_pcm_frame(bytes(640))
        assert not driver.events
    finally:
        agent.shutdown()
        notch.close()


def test_connection_probe_png_is_decodable():
    from providers.custom import encode_test_png_b64
    import base64
    from PIL import Image
    image = Image.open(io.BytesIO(base64.b64decode(encode_test_png_b64())))
    image.load()
    assert image.size == (64, 32)


@pytest.mark.parametrize("provider", ["deepseek", "vercel", "trustedrouter"])
def test_gateway_requests_use_fixed_endpoints(provider):
    from providers.gateways import GATEWAYS, GatewayProvider
    requests = []
    class Response(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
    def open_request(request, timeout):
        requests.append(request)
        return Response(json.dumps({"choices": [{"message": {"content": "Hello"}}]}).encode())
    gateway = GatewayProvider(provider, "test-key", opener=open_request)
    assert gateway.ask([{"role": "user", "content": "Hello"}]).text == "Hello"
    assert requests[0].full_url == GATEWAYS[provider][1]
    if provider == "deepseek":
        assert json.loads(requests[0].data)["thinking"] == {"type": "disabled"}

def test_microphone_callback_does_not_run_transcription_on_audio_thread(monkeypatch):
    import sys
    import threading
    import time
    from voice.capture import MicCapture
    calls = []
    processed = threading.Event()
    class Stream:
        def __init__(self, **kwargs):
            self.callback = kwargs["callback"]
            calls.append(self)
        def start(self):
            pass
        def stop(self):
            pass
        def close(self):
            pass
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=Stream))
    threads = []
    capture = MicCapture(lambda frame: (threads.append(threading.get_ident()), processed.set()))
    try:
        assert capture.start()
        caller = threading.get_ident()
        calls[0].callback(bytes(640), 320, None, None)
        assert processed.wait(1)
        assert threads[0] != caller
    finally:
        capture.stop()


def test_setup_ai_choice_updates_settings_and_clears_pending_key(qapp, tmp_path):
    notch = Notch(config_store=ConfigStore(tmp_path))
    try:
        setup = notch.setup_page.ai_setup
        setup.key.setText("key-for-old-provider")
        setup.provider.setCurrentIndex(setup.provider.findData("openai"))
        assert setup.key.text() == ""
        assert notch.preferences["provider"] == "openai"
        assert notch.settings_page.provider_combo.currentData() == "openai"
    finally:
        notch.close()


def test_update_install_refuses_modified_download(qapp, tmp_path, monkeypatch):
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, FakeDriver(), async_turns=False)
    file = tmp_path / "Notch-Setup.exe"
    file.write_bytes(b"changed")
    controller = agent.preparation
    controller.release = {"sha256": "a"*64}
    controller.update_file = file
    launched = []
    monkeypatch.setattr("subprocess.Popen", lambda *args, **kwargs: launched.append(args))
    try:
        controller.install_update()
        assert not launched
        assert "Could not verify" in notch.settings_page.runtime_controls.status.text()
    finally:
        agent.shutdown()
        notch.close()

def test_all_hotkeys_can_be_rebound_from_settings(qapp, tmp_path):
    from drivers.hotkey import VK_SPACE
    notch = Notch(config_store=ConfigStore(tmp_path))
    try:
        for name, chord in (("voice", "Alt+F1"), ("toggle", "Alt+F2"),
                            ("stop", "Alt+F3"), ("approve", "Alt+F4")):
            notch.settings_page.hotkey_editors[name].shortcut_changed.emit(chord)
            assert notch.preferences["hotkeys"][name] == chord
        previous = dict(notch.preferences["hotkeys"])
        notch.settings_page.hotkey_editors["voice"].shortcut_changed.emit("Alt+F2")
        assert notch.preferences["hotkeys"] == previous
        assert "unique shortcut" in notch.settings_page.status_label.text()
    finally:
        notch.close()

def test_capture_protection_is_applied_before_desktop_shell_is_shown(qapp, tmp_path, monkeypatch):
    protected = []
    monkeypatch.setattr("ui.ui.apply_window_exclusion", lambda window, **kwargs: protected.append(window) or True)
    monkeypatch.setattr("ui.ui.apply_click_through", lambda window: True)
    monkeypatch.setattr("ui.ui.apply_no_activate", lambda window: True)
    notch = Notch(config_store=ConfigStore(tmp_path))
    try:
        assert not notch.isVisible()
        assert len(protected) >= 2
    finally:
        notch.close()
