import hashlib
import io
import threading
import time
import zipfile
import pytest
from core.agent import NotchAgent
from core.config import ConfigStore
from drivers.base import UiaControl
from runtime.downloader import DownloadError, DownloadSpec, download_verified
from runtime.installer import RuntimeInstaller
from tests.fakes import FakeDriver
from ui.ui import Notch

def test_cancelled_download_keeps_partial_for_retry(tmp_path):
    cancelled = threading.Event()
    class Response(io.BytesIO):
        status = 200
        headers = {}
    payload = b"x" * 200000
    spec = DownloadSpec("https://example.org/test", tmp_path / "test", sha256=hashlib.sha256(payload).hexdigest())
    with pytest.raises(DownloadError, match="cancelled"):
        download_verified(spec, opener=lambda *a, **k: Response(payload),
                          on_progress=lambda *_: cancelled.set(), is_cancelled=cancelled.is_set, headroom_bytes=0)
    assert not spec.dest.exists()
    assert spec.dest.with_suffix(".part").is_file()

def test_whisper_installer_extracts_only_runtime_files(tmp_path):
    def download(spec, **kwargs):
        spec.dest.parent.mkdir(parents=True, exist_ok=True)
        if spec.dest.suffix == ".zip":
            with zipfile.ZipFile(spec.dest, "w") as archive:
                for name in ("Release/whisper-server.exe", "Release/ggml.dll",
                             "Release/../../bad.exe", "Release/whisper-cli.exe"):
                    archive.writestr(name, b"fixture")
        else:
            spec.dest.write_bytes(b"model")
        kwargs["on_progress"](10, 10)
        return spec.dest
    updates = []
    folder = RuntimeInstaller(tmp_path, download).install("whisper", lambda *p: updates.append(p), lambda: False)
    assert {f.name for f in folder.iterdir()} == {"whisper-server.exe", "ggml.dll", "ggml-base-q5_1.bin"}
    assert updates and not (tmp_path / "bad.exe").exists()

def pump(qapp, until):
    deadline = time.monotonic() + 4
    while not until() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(.01)
    qapp.processEvents()
    assert until()

def test_ui_install_progress_cancel_retry_and_readiness(qapp, tmp_path, monkeypatch):
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, FakeDriver(), async_turns=False)
    controller = agent.preparation
    release = threading.Event()
    class Installer:
        calls = 0
        def install(self, kind, progress, cancelled):
            self.calls += 1
            progress(10, 100)
            if self.calls == 1:
                release.set()
                while not cancelled():
                    time.sleep(.01)
                raise DownloadError("Cancelled.")
            return tmp_path
    controller.installer = Installer()
    ready = []
    monkeypatch.setattr("core.preparation.probe_codex", lambda path, cancelled: ready.append(path))
    try:
        controls = notch.settings_page.runtime_controls
        controls.buttons[1].click()
        pump(qapp, release.is_set)
        assert controls.cancel_button.isEnabled()
        controls.cancel_button.click()
        pump(qapp, lambda: not controller.busy)
        assert "Cancelled" in controls.status.text()
        controls.buttons[1].click()
        pump(qapp, lambda: not controller.busy)
        assert "ready" in controls.status.text() and ready == [tmp_path / "codex.exe"]
    finally:
        agent.shutdown()
        notch.close()

def test_setup_practice_counts_only_successful_actions(qapp, tmp_path):
    driver = FakeDriver(controls=[UiaControl("c", "button", "Save", 100, 100, 40, 40)])
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, async_turns=False)
    try:
        notch.setup_page.set_step("practice")
        for command in ("scroll down", "open downloads", "show numbers"):
            agent.preparation.practice(command)
            pump(qapp, lambda: agent.preparation.pending_practice is None)
        assert notch.setup_page.next_btn.isEnabled()
        assert driver.events[:2] == [("scroll", 480), ("open", "downloads")]
        assert "show numbers" in notch.setup_page._practiced
    finally:
        agent.shutdown()
        notch.close()

def test_mic_test_transcribes_locally_and_releases_capture(qapp, tmp_path):
    import array
    notch = Notch(config_store=ConfigStore(tmp_path))
    class Server:
        def base_url(self):
            return "http://127.0.0.1:4444/secret"
        def stop(self):
            pass
    seen = []
    class Client:
        def transcribe(self, pcm, **kwargs):
            seen.append(pcm)
            return "hello"
    class Mic:
        stopped = False
        def __init__(self, callback):
            self.callback = callback
        def start(self):
            for _ in range(250):
                self.callback(array.array("h", [1000] * 320).tobytes())
            return True
        def stop(self):
            self.stopped = True
    captures = []
    def make_mic(callback):
        mic = Mic(callback)
        captures.append(mic)
        return mic
    agent = NotchAgent(notch, FakeDriver(), whisper_server=Server(), mic_factory=make_mic,
                       whisper_client_factory=lambda _: Client(), async_turns=False)
    try:
        notch.settings_page.runtime_controls.mic_button.click()
        pump(qapp, lambda: not agent.preparation.busy)
        assert "local transcription work" in notch.settings_page.runtime_controls.status.text()
        assert len(seen[0]) == 160000 and captures[0].stopped
        assert agent.driver.events == []
        assert not notch.config_store.load_chats()
    finally:
        agent.shutdown()
        notch.close()


def test_whisper_audio_uses_multipart():
    from voice.whisper_client import inference_request
    req = inference_request("http://127.0.0.1:1/secret/inference", b"RIFFaudio")
    assert "multipart/form-data" in req.get_header("Content-type")
    assert b'name="file"' in req.data and b"RIFFaudio" in req.data


def test_connector_tar_extraction_uses_only_expected_executable(tmp_path):
    import tarfile
    def download(spec, **kwargs):
        with tarfile.open(spec.dest, "w:gz") as archive:
            for name in ("package/vendor/x86_64-pc-windows-msvc/bin/codex.exe", "../../bad.exe"):
                member = tarfile.TarInfo(name)
                member.size = 7
                archive.addfile(member, io.BytesIO(b"fixture"))
        return spec.dest
    folder = RuntimeInstaller(tmp_path, download).install("codex", lambda *_: None, lambda: False)
    assert (folder / "codex.exe").read_bytes() == b"fixture"
    assert list(folder.iterdir()) == [folder / "codex.exe"]
