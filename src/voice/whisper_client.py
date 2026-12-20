"""Loopback HTTP client for local whisper-server.exe (never falls back to cloud)."""

from __future__ import annotations

import io
import json
import urllib.request
import wave
from typing import Callable


def pcm_to_wav(pcm_int16: bytes, sample_rate: int = 16_000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_int16)
    return buf.getvalue()


def inference_request(url: str, wav: bytes, language: str = "auto"):
    boundary = "NotchAudioBoundary"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.wav\"\r\n"
        "Content-Type: audio/wav\r\n\r\n"
    ).encode() + wav + (
        f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\njson"
        f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{language}"
        f"\r\n--{boundary}--\r\n"
    ).encode()
    return urllib.request.Request(url, data=body, method="POST",
                                  headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})


class WhisperError(RuntimeError):
    """Raised when local Whisper fails (never triggers silent cloud fallback)."""


class WhisperClient:
    """Posts PCM audio exclusively to 127.0.0.1 whisper-server secret endpoint."""

    def __init__(
        self,
        base_url: str,
        *,
        sample_rate: int = 16_000,
        language: str = "auto",
        timeout_s: float = 10.0,
        transport: Callable[[str, bytes], str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.sample_rate = sample_rate
        self.language = language
        self.timeout_s = timeout_s
        self._transport = transport

    def transcribe(
        self,
        pcm_int16: bytes,
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
    ) -> str:
        if is_cancelled():
            return ""
        if not self.base_url.startswith("http://127.0.0.1:"):
            raise WhisperError("Local Whisper endpoint must stay on 127.0.0.1.")
        wav_bytes = pcm_to_wav(pcm_int16, self.sample_rate)
        url = f"{self.base_url}/inference"

        if self._transport is not None:
            text = self._transport(url, wav_bytes)
            return "" if is_cancelled() else text.strip()

        req = inference_request(url, wav_bytes, self.language)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read().decode("utf-8", errors="strict")
                data = json.loads(raw)
                if is_cancelled():
                    return ""
                return str(data.get("text") or "").strip()
        except Exception as exc:
            # Never silently fall back to cloud audio.
            raise WhisperError(f"Local Whisper stopped: {exc}") from exc
