"""Managed loopback llama-server.exe for on-device Qwen3-VL 2B (~1.93 GB)."""

from __future__ import annotations

import atexit
import secrets
import subprocess
from pathlib import Path
from typing import Callable

from core.secrets import scrubbed_child_env
from drivers.processes import attach_child_job
from runtime.whisper_server import find_free_loopback_port

QWEN3_VL_BASE_URL = (
    "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/"
    "52d6c8ffea26cc873ac5ad116f8631268d7eb503/"
)
QWEN3_VL_FILES = (
    {
        "name": "Qwen3VL-2B-Instruct-Q4_K_M.gguf",
        "size": 1107409952,
        "sha256": "089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae",
    },
    {
        "name": "mmproj-Qwen3VL-2B-Instruct-F16.gguf",
        "size": 819394848,
        "sha256": "c3d5afbef5287953acd57b4043d2269456e5761a4eaccb3b71b062996970aea5",
    },
)


class LlamaServer:
    """Runs llama-server.exe strictly on 127.0.0.1 with --offline --no-webui and secret prefix."""

    def __init__(self, vendor_dir: Path, models_dir: Path, *, spawner: Callable[..., object] | None = None) -> None:
        self.vendor_dir = Path(vendor_dir)
        self.models_dir = Path(models_dir)
        self._spawner = spawner
        self._proc = None
        self._job = None
        self.port: int = 0
        self.secret_prefix: str = ""

    def binary_path(self) -> Path:
        return self.vendor_dir / "llama-server.exe"

    def available(self) -> bool:
        return self.binary_path().is_file() and all(
            (self.models_dir / f["name"]).is_file() for f in QWEN3_VL_FILES
        )

    def base_url(self) -> str:
        if not self.port or not self.secret_prefix:
            return ""
        return f"http://127.0.0.1:{self.port}/{self.secret_prefix}/v1"

    def build_args(self, port: int, prefix: str) -> list[str]:
        return [
            str(self.binary_path()),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--api-prefix",
            prefix,
            "--model",
            QWEN3_VL_FILES[0]["name"],
            "--mmproj",
            QWEN3_VL_FILES[1]["name"],
            "--ctx-size",
            "8192",
            "--parallel",
            "1",
            "--offline",
            "--no-webui",
            "--jinja",
        ]

    def start(self) -> bool:
        if not self.available():
            return False
        self.port = find_free_loopback_port()
        self.secret_prefix = secrets.token_hex(16)
        spawn = self._spawner or subprocess.Popen
        self._proc = spawn(
            self.build_args(self.port, self.secret_prefix),
            cwd=str(self.models_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            env=scrubbed_child_env(),
        )
        self._job = attach_child_job(self._proc)
        atexit.register(self.stop)
        return True

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        if self._job is not None:
            self._job.close()
            self._job = None
        self.port = 0
        self.secret_prefix = ""
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
