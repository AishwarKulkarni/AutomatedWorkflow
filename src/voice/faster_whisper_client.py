"""Local in-process faster-whisper fallback (100% on-device, ephemeral in-memory audio)."""

from __future__ import annotations

import importlib.util
from typing import Callable

from voice.whisper_client import WhisperError


def faster_whisper_available() -> bool:
    """Return True if faster_whisper is installed in the active Python environment."""
    return importlib.util.find_spec("faster_whisper") is not None


class FasterWhisperClient:
    """Transcribes 16 kHz Int16 PCM strictly locally using faster-whisper (no disk writes)."""

    def __init__(
        self,
        *,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self._model = None

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-untyped]

            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
            return self._model
        except Exception as exc:
            raise WhisperError(f"Could not load local faster-whisper model: {exc}") from exc

    def transcribe(
        self,
        pcm_int16: bytes,
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
    ) -> str:
        if is_cancelled() or not pcm_int16:
            return ""
        try:
            import numpy as np

            samples = np.frombuffer(pcm_int16, dtype=np.int16).astype(np.float32) / 32768.0
            if samples.size == 0:
                return ""
            model = self._ensure_model()
            language = getattr(self, "language", "auto")
            segments, _info = model.transcribe(samples, beam_size=1, vad_filter=False,
                                               language=None if language == "auto" else language)
            if is_cancelled():
                return ""
            parts = [seg.text.strip() for seg in segments if seg.text and seg.text.strip()]
            return " ".join(parts).strip()
        except WhisperError:
            raise
        except Exception as exc:
            raise WhisperError(f"Local Whisper stopped: {exc}") from exc
