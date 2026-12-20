"""Managed loopback whisper-server.exe with secret prefix, compat fallback, and warm-up."""

from __future__ import annotations

import atexit
import io
import os
import secrets
import socket
import time
from voice.whisper_client import inference_request
from drivers.processes import attach_child_job
import subprocess
import urllib.request
import wave
from pathlib import Path
from typing import Callable

WHISPER_MODEL_NAME = "ggml-base-q5_1.bin"
WHISPER_MODEL_SHA256 = "422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898"
WHISPER_MODEL_URL = (
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/"
    "5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base-q5_1.bin"
)
ILLEGAL_INSTRUCTION_EXIT = 0xC000001D


def find_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def make_silence_wav(duration_s: float = 1.0, sample_rate: int = 16000) -> bytes:
    """Build a 1 s mono 16-bit PCM silence WAV used for shader/runtime warm-up."""
    frames = int(duration_s * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


def scrubbed_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.upper().endswith("_API_KEY")}


class WhisperServer:
    """Runs whisper-server.exe strictly on 127.0.0.1 with an ephemeral port and hex secret prefix."""

    def __init__(
        self,
        vendor_dir: Path,
        *,
        model_name: str = WHISPER_MODEL_NAME,
        spawner: Callable[..., object] | None = None,
        warm_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.vendor_dir = Path(vendor_dir)
        self.model_name = model_name
        self._spawner = spawner
        self._warm_fn = warm_fn
        self._proc = None
        self._job = None
        self.port: int = 0
        self.secret_prefix: str = ""
        self.use_compat = False
        self._registered_atexit = False

    def binary_path(self) -> Path:
        name = "whisper-server-compat.exe" if self.use_compat else "whisper-server.exe"
        return self.vendor_dir / name

    def model_path(self) -> Path:
        return self.vendor_dir / self.model_name

    def base_url(self) -> str:
        if not self.port or not self.secret_prefix:
            return ""
        return f"http://127.0.0.1:{self.port}/{self.secret_prefix}"

    def available(self) -> bool:
        return self.binary_path().is_file() and self.model_path().is_file()

    def build_args(self, port: int, prefix: str) -> list[str]:
        return [
            str(self.binary_path()),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--request-path",
            f"/{prefix}",
            "--model",
            self.model_name,  # Relative to cwd=vendor_dir for Windows code-page safety
        ]

    def start(self, *, max_attempts: int = 3, is_cancelled=lambda: False) -> bool:
        """Launch Whisper server, warm up with 1 s silence, and switch to -compat on 0xc000001d."""
        if self._proc is not None:
            self.stop()
        for _attempt in range(max_attempts):
            if is_cancelled():
                return False
            if not self.available():
                return False
            self.port = find_free_loopback_port()
            self.secret_prefix = secrets.token_hex(16)
            args = self.build_args(self.port, self.secret_prefix)
            spawn = self._spawner or subprocess.Popen
            try:
                self._proc = spawn(
                    args,
                    cwd=str(self.vendor_dir),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    env=scrubbed_env(),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if self._job is not None:
                    self._job.close()
                self._job = attach_child_job(self._proc)
            except OSError:
                self.stop()
                return False

            if not self._registered_atexit:
                atexit.register(self.stop)
                self._registered_atexit = True

            rc = self._proc.poll() if hasattr(self._proc, "poll") else None
            if rc is not None:
                unsigned = rc & 0xFFFFFFFF
                if unsigned == ILLEGAL_INSTRUCTION_EXIT and not self.use_compat:
                    self.use_compat = True
                    self._proc = None
                    continue
                self._proc = None
                return False

            deadline = time.monotonic() + 30
            warm_ok = self.warm()
            while not warm_ok and self._warm_fn is None and time.monotonic() < deadline:
                if is_cancelled() or self._proc.poll() is not None:
                    break
                time.sleep(0.1)
                warm_ok = self.warm()
            if is_cancelled():
                self.stop()
                return False
            if warm_ok:
                return True
            rc_after = self._proc.poll() if hasattr(self._proc, "poll") else None
            self.stop()
            if rc_after is not None and (rc_after & 0xFFFFFFFF) == ILLEGAL_INSTRUCTION_EXIT and not self.use_compat:
                self.use_compat = True
                continue
            return False
        return False

    def warm(self) -> bool:
        url = f"{self.base_url()}/inference"
        if self._warm_fn is not None:
            return bool(self._warm_fn(url))
        wav = make_silence_wav(1.0)
        try:
            req = inference_request(url, wav)
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return 200 <= getattr(resp, "status", 200) < 300
        except Exception:
            return False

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
            if getattr(proc, "stdin", None) is not None:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
