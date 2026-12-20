"""Pinned Windows x64 runtime installers with staged, cancellable extraction."""
import base64
import os
from pathlib import Path
import platform
import subprocess
import tarfile
import tempfile
import zipfile

from core.secrets import scrubbed_child_env
from runtime.downloader import DownloadError, DownloadSpec, download_verified
from runtime.whisper_server import WHISPER_MODEL_URL, WHISPER_MODEL_NAME, WHISPER_MODEL_SHA256

CODEX_VERSION = "0.178.0"
CODEX_DIGEST = base64.b64decode("/U9I4O4fMDw6NHxvFhgtWnE0LVnQHIOz/dE8ktVFCH/K6dE/3AeDTa2/02KJ9/Itle7zxIyTjYepypJJmLnzAg==").hex()


class RuntimeInstaller:
    def __init__(self, data_dir, download=download_verified):
        self.root = Path(data_dir)
        self.download = download

    def install(self, kind, progress, cancelled):
        if platform.machine().lower() not in ("amd64", "x86_64"):
            raise DownloadError("These runtime downloads require Windows x64.")
        cache = self.root / "downloads"
        cache.mkdir(parents=True, exist_ok=True)
        def fetch(spec):
            return self.download(spec, is_cancelled=cancelled, on_progress=progress)
        if kind == "codex":
            archive = fetch(DownloadSpec(
                f"https://registry.npmjs.org/@openai/codex/-/codex-{CODEX_VERSION}-win32-x64.tgz",
                cache / "codex.tgz", sha512=CODEX_DIGEST, expected_size=169649929))
            folder = self.root / "connector"
        elif kind == "whisper":
            archive = fetch(DownloadSpec(
                "https://github.com/ggml-org/whisper.cpp/releases/download/v1.9.2/whisper-bin-x64.zip",
                cache / "whisper.zip", sha256="49dcc16de826f20bd53d44f947a1ae49dfa81f86cad67a64d80820cb192d674a",
                expected_size=8194445))
            folder = self.root / "vendor" / "whisper-1.9.2"
        else:
            raise DownloadError("Unknown runtime.")
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as staging:
            stage = Path(staging)
            if kind == "codex":
                with tarfile.open(archive, "r:gz") as tar:
                    entry = tar.getmember("package/vendor/x86_64-pc-windows-msvc/bin/codex.exe")
                    if not entry.isfile() or entry.size > 600_000_000:
                        raise DownloadError("Invalid connector archive.")
                    with tar.extractfile(entry) as source, (stage / "codex.exe").open("wb") as output:
                        self._copy(source, output, cancelled)
            else:
                with zipfile.ZipFile(archive) as zip:
                    for entry in zip.infolist():
                        name = entry.filename
                        if not name.startswith("Release/") or "/" in name[len("Release/"):]:
                            continue
                        basename = name[len("Release/"):]
                        if basename != "whisper-server.exe" and not basename.lower().endswith(".dll"):
                            continue
                        if entry.file_size > 200_000_000:
                            raise DownloadError("Invalid voice runtime archive.")
                        with zip.open(entry) as source, (stage / basename).open("wb") as output:
                            self._copy(source, output, cancelled)
                if not (stage / "whisper-server.exe").is_file():
                    raise DownloadError("Voice server is missing from the archive.")
                model = fetch(DownloadSpec(WHISPER_MODEL_URL, cache / WHISPER_MODEL_NAME, sha256=WHISPER_MODEL_SHA256))
                with model.open("rb") as source, (stage / WHISPER_MODEL_NAME).open("wb") as output:
                    self._copy(source, output, cancelled)
            if cancelled():
                raise DownloadError("Download cancelled.")
            folder.mkdir(exist_ok=True)
            # Only fixed basenames selected above can reach this destination.
            for item in stage.iterdir():
                os.replace(item, folder / item.name)
        return folder

    @staticmethod
    def _copy(source, output, cancelled):
        while chunk := source.read(65536):
            if cancelled():
                raise DownloadError("Download cancelled.")
            output.write(chunk)


def probe_codex(path, cancelled):
    proc = subprocess.Popen([str(path), "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=scrubbed_child_env(), shell=False,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        for _ in range(100):
            if cancelled():
                raise DownloadError("Readiness check cancelled.")
            try:
                output, _ = proc.communicate(timeout=0.1)
                if proc.returncode != 0 or b"codex" not in output.lower():
                    raise DownloadError("Codex could not start. Reinstall the connector.")
                return
            except subprocess.TimeoutExpired:
                continue
        raise DownloadError("Codex readiness check timed out.")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
