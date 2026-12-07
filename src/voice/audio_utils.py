"""Shared audio stream, echo-cancellation, and streaming VAD helpers."""

from __future__ import annotations

from collections import deque
import logging
import threading
from typing import Any, Callable, Optional

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)

AUDIO_SAMPLE_RATE = 16000
AEC_FRAME_SAMPLES = 160   # 10ms @ 16kHz (required by WebRTC AudioProcessor)
VAD_CHUNK_SAMPLES = 512   # 32ms @ 16kHz (required by Silero VAD v6)
VAD_CONTEXT_SAMPLES = 64  # Context prepended to each 512-sample Silero VAD chunk


def compute_rms(chunk: np.ndarray) -> float:
    """Compute root-mean-square energy of an audio chunk, returning 0.0 if empty."""
    if chunk is None or chunk.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(chunk, dtype=np.float64))))


def create_input_stream(
    callback: Callable[..., Any],
    samplerate: int = AUDIO_SAMPLE_RATE,
    blocksize: Optional[int] = None,
) -> sd.InputStream:
    """Create a 16kHz mono float32 sounddevice InputStream."""
    kwargs: dict[str, Any] = {
        "samplerate": samplerate,
        "channels": 1,
        "dtype": "float32",
        "callback": callback,
    }
    if blocksize is not None:
        kwargs["blocksize"] = blocksize
    return sd.InputStream(**kwargs)


def create_output_stream(
    callback: Callable[..., Any],
    samplerate: int = AUDIO_SAMPLE_RATE,
    blocksize: Optional[int] = AEC_FRAME_SAMPLES * 3,
) -> sd.OutputStream:
    """Create a 16kHz mono float32 sounddevice OutputStream."""
    kwargs: dict[str, Any] = {
        "samplerate": samplerate,
        "channels": 1,
        "dtype": "float32",
        "callback": callback,
    }
    if blocksize is not None:
        kwargs["blocksize"] = blocksize
    return sd.OutputStream(**kwargs)


class EchoReferenceBuffer:
    """Thread-safe 10ms frame ring buffer linking TTS playback to mic AEC."""

    def __init__(self, frame_size: int = AEC_FRAME_SAMPLES, max_frames: int = 50):
        self.frame_size = frame_size
        self._frames: deque[np.ndarray] = deque(maxlen=max_frames)
        self._remainder = np.empty(0, dtype=np.float32)
        self._lock = threading.Lock()

    def push(self, samples: np.ndarray) -> None:
        """Split outgoing speaker PCM into exact 10ms reference frames."""
        if samples is None or samples.size == 0:
            return
        flat = np.asarray(samples, dtype=np.float32).reshape(-1)
        with self._lock:
            if self._remainder.size > 0:
                flat = np.concatenate([self._remainder, flat])
                self._remainder = np.empty(0, dtype=np.float32)

            total = flat.size
            usable = (total // self.frame_size) * self.frame_size
            for offset in range(0, usable, self.frame_size):
                self._frames.append(flat[offset : offset + self.frame_size].copy())
            if usable < total:
                self._remainder = flat[usable:].copy()

    def pop_frame(self) -> np.ndarray:
        """Pop the next 10ms speaker reference frame, or zeros if silent."""
        with self._lock:
            if self._frames:
                return self._frames.popleft()
        return np.zeros(self.frame_size, dtype=np.float32)

    def clear(self) -> None:
        """Discard queued reference frames (e.g. when TTS stops)."""
        with self._lock:
            self._frames.clear()
            self._remainder = np.empty(0, dtype=np.float32)


class AudioEchoProcessor:
    """Applies WebRTC AEC3 + noise suppression in 10ms frames over mic audio."""

    def __init__(
        self,
        echo_ref: Optional[EchoReferenceBuffer] = None,
        sample_rate: int = AUDIO_SAMPLE_RATE,
        stream_delay_ms: int = 50,
    ):
        self.echo_ref = echo_ref or EchoReferenceBuffer()
        self.sample_rate = sample_rate
        self.frame_size = AEC_FRAME_SAMPLES
        self.stream_delay_ms = stream_delay_ms
        self._pending_near = np.empty(0, dtype=np.float32)
        self._processor = None
        self._init_processor()

    def _init_processor(self) -> None:
        try:
            from pywebrtc_audio import AudioProcessor

            self._processor = AudioProcessor(
                sample_rate=self.sample_rate,
                num_channels=1,
                echo_cancellation=True,
                noise_suppression=True,
                high_pass_filter=True,
                auto_gain_control=False,
                ns_level=1,
                stream_delay_ms=self.stream_delay_ms,
            )
        except Exception as exc:
            logger.warning("pywebrtc_audio unavailable (%s); running without AEC.", exc)
            self._processor = None

    @property
    def is_aec_active(self) -> bool:
        return self._processor is not None

    def process(self, near_samples: np.ndarray) -> np.ndarray:
        """Process arbitrary-length 16kHz mono float32 mic samples through AEC."""
        if near_samples is None or near_samples.size == 0:
            return np.empty(0, dtype=np.float32)

        flat = np.asarray(near_samples, dtype=np.float32).reshape(-1)
        if self._processor is None:
            return flat

        if self._pending_near.size > 0:
            flat = np.concatenate([self._pending_near, flat])
            self._pending_near = np.empty(0, dtype=np.float32)

        usable = (flat.size // self.frame_size) * self.frame_size
        if usable == 0:
            self._pending_near = flat.copy()
            return np.empty(0, dtype=np.float32)

        out_frames: list[np.ndarray] = []
        for offset in range(0, usable, self.frame_size):
            near_frame = flat[offset : offset + self.frame_size]
            far_frame = self.echo_ref.pop_frame()
            try:
                clean = self._processor.process(near_frame, far_frame)
                out_frames.append(np.asarray(clean, dtype=np.float32))
            except Exception as exc:
                logger.debug("AEC frame error: %s", exc)
                out_frames.append(near_frame)

        if usable < flat.size:
            self._pending_near = flat[usable:].copy()

        return np.concatenate(out_frames) if out_frames else np.empty(0, dtype=np.float32)

    def reset(self) -> None:
        self._pending_near = np.empty(0, dtype=np.float32)
        if self._processor is not None:
            try:
                self._processor.reset()
            except Exception:
                pass


class StreamingSileroVAD:
    """Stateful streaming Silero VAD v6 over 512-sample (32ms) chunks at 16kHz."""

    def __init__(self, chunk_size: int = VAD_CHUNK_SAMPLES):
        self.chunk_size = chunk_size
        self._model = None
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, VAD_CONTEXT_SAMPLES), dtype=np.float32)
        self._init_model()

    def _init_model(self) -> None:
        try:
            from faster_whisper.vad import get_vad_model

            self._model = get_vad_model()
        except Exception as exc:
            logger.warning("Silero VAD unavailable (%s); falling back to RMS energy.", exc)
            self._model = None

    @property
    def is_available(self) -> bool:
        return self._model is not None

    def process_chunk(self, chunk: np.ndarray) -> float:
        """Compute speech probability [0.0, 1.0] for one 512-sample float32 chunk."""
        flat = np.asarray(chunk, dtype=np.float32).reshape(-1)
        if flat.size != self.chunk_size:
            if flat.size < self.chunk_size:
                flat = np.pad(flat, (0, self.chunk_size - flat.size))
            else:
                flat = flat[: self.chunk_size]

        if self._model is None:
            rms = compute_rms(flat)
            return min(1.0, rms / 0.03)

        try:
            frame = flat.reshape(1, self.chunk_size)
            inp = np.concatenate([self._context, frame], axis=1)
            prob, self._h, self._c = self._model.session.run(
                None,
                {"input": inp, "h": self._h, "c": self._c},
            )
            self._context = frame[:, -VAD_CONTEXT_SAMPLES:].copy()
            return float(np.asarray(prob).squeeze())
        except Exception as exc:
            logger.debug("Silero VAD inference failed: %s", exc)
            rms = compute_rms(flat)
            return min(1.0, rms / 0.03)

    def reset(self) -> None:
        self._h.fill(0.0)
        self._c.fill(0.0)
        self._context.fill(0.0)
