from dataclasses import dataclass
import asyncio
import io
import logging
import os
import re
import threading
from typing import Optional

import av
import edge_tts
import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal

from .audio_utils import (
    AUDIO_SAMPLE_RATE,
    AEC_FRAME_SAMPLES,
    EchoReferenceBuffer,
    create_output_stream,
)

logger = logging.getLogger(__name__)
timing = logging.getLogger("notch.timing")

DEFAULT_TTS_VOICE = "en-US-ChristopherNeural"
DEFAULT_TTS_PITCH = "+0Hz"
DEFAULT_TTS_RATE = "+0%"
DEFAULT_TTS_VOLUME = "+0%"

_HTML_TAG_RE = re.compile(r"<.*?>")
_SHORT_VOICE_RE = re.compile(r"^([a-z]{2,})-([A-Z]{2,})-(.+Neural)$")
_FULL_VOICE_RE = re.compile(r"^Microsoft Server Speech Text to Speech Voice \(.+,.+\)$")


def strip_html(text: str) -> str:
    """Remove simple HTML tags from text before speech synthesis."""
    return _HTML_TAG_RE.sub("", text)


def _normalize_voice(raw: Optional[str]) -> str:
    """Validate an edge-tts voice name, falling back to DEFAULT_TTS_VOICE."""
    if raw is None:
        return DEFAULT_TTS_VOICE
    value = raw.strip()
    if not value:
        return DEFAULT_TTS_VOICE
    if _SHORT_VOICE_RE.match(value) or _FULL_VOICE_RE.match(value):
        return value
    logger.warning("Invalid TTS_VOICE '%s'; falling back to '%s'", raw, DEFAULT_TTS_VOICE)
    return DEFAULT_TTS_VOICE


def _normalize_signed_setting(
    raw: Optional[str],
    unit: str,
    default: str,
    setting_name: str,
) -> str:
    """Normalize an env prosody setting (e.g. '-10Hz' or '-4%') to edge-tts format."""
    if raw is None:
        return default
    value = raw.strip()
    if not value:
        return default

    match = re.match(rf"^([+-]?)(\d+)(?:{re.escape(unit)})?$", value, flags=re.IGNORECASE)
    if not match:
        logger.warning("Invalid %s '%s'; falling back to '%s'", setting_name, raw, default)
        return default

    sign = match.group(1) or "+"
    number = match.group(2)
    return f"{sign}{number}{unit}"


def decode_mp3_to_pcm(mp3_bytes: bytes, target_rate: int = AUDIO_SAMPLE_RATE) -> np.ndarray:
    """Decode in-memory MP3 audio bytes into 1D float32 mono PCM at target_rate."""
    if not mp3_bytes:
        return np.empty(0, dtype=np.float32)

    chunks: list[np.ndarray] = []
    resampler = av.AudioResampler(format="flt", layout="mono", rate=target_rate)
    with av.open(io.BytesIO(mp3_bytes), mode="r", format="mp3") as container:
        for frame in container.decode(audio=0):
            for out_frame in resampler.resample(frame):
                arr = out_frame.to_ndarray()
                chunks.append(np.asarray(arr, dtype=np.float32).reshape(-1))
        for out_frame in resampler.resample(None):
            arr = out_frame.to_ndarray()
            chunks.append(np.asarray(arr, dtype=np.float32).reshape(-1))

    if not chunks:
        return np.empty(0, dtype=np.float32)
    return np.clip(np.concatenate(chunks), -1.0, 1.0).astype(np.float32, copy=False)


@dataclass
class TTSConfig:
    """Configuration settings for Notch Text-to-Speech synthesis."""

    voice: str = DEFAULT_TTS_VOICE
    pitch: str = DEFAULT_TTS_PITCH
    rate: str = DEFAULT_TTS_RATE
    volume: str = DEFAULT_TTS_VOLUME

    @classmethod
    def from_env(cls) -> "TTSConfig":
        """Load TTS configuration from environment variables with safe defaults."""
        return cls(
            voice=_normalize_voice(os.getenv("TTS_VOICE")),
            pitch=_normalize_signed_setting(
                os.getenv("TTS_PITCH"), "Hz", DEFAULT_TTS_PITCH, "TTS_PITCH"
            ),
            rate=_normalize_signed_setting(
                os.getenv("TTS_RATE"), "%", DEFAULT_TTS_RATE, "TTS_RATE"
            ),
            volume=_normalize_signed_setting(
                os.getenv("TTS_VOLUME"), "%", DEFAULT_TTS_VOLUME, "TTS_VOLUME"
            ),
        )


class TTSWorker(QThread):
    synthesized = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        text: str,
        voice: str = DEFAULT_TTS_VOICE,
        rate: str = DEFAULT_TTS_RATE,
        pitch: str = DEFAULT_TTS_PITCH,
        volume: str = DEFAULT_TTS_VOLUME,
    ):
        super().__init__()
        self.text = strip_html(text)
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.volume = volume

    def run(self):
        loop = None
        try:
            communicate = edge_tts.Communicate(
                self.text,
                self.voice,
                rate=self.rate,
                volume=self.volume,
                pitch=self.pitch,
            )

            async def _collect_mp3() -> bytes:
                buf = bytearray()
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio":
                        data = chunk.get("data")
                        if data:
                            buf.extend(data)
                return bytes(buf)

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            mp3_bytes = loop.run_until_complete(_collect_mp3())
            pcm = decode_mp3_to_pcm(mp3_bytes, target_rate=AUDIO_SAMPLE_RATE)
            if pcm.size == 0:
                raise RuntimeError("TTS synthesis produced empty audio.")

            self.synthesized.emit(pcm)
        except Exception as e:
            self.failed.emit(str(e))
        finally:
            if loop is not None:
                loop.close()


class TTSManager(QObject):
    """Synthesizes speech via edge-tts and plays PCM via sounddevice with AEC reference."""

    playback_started = pyqtSignal()
    playback_finished = pyqtSignal()
    _pcm_drained = pyqtSignal(int)

    def __init__(
        self,
        config: Optional[TTSConfig] = None,
        echo_ref: Optional[EchoReferenceBuffer] = None,
    ):
        super().__init__()
        self.config = config or TTSConfig.from_env()
        self.echo_ref = echo_ref or EchoReferenceBuffer()
        self._lock = threading.Lock()
        self._stream = None
        self._pcm_data: Optional[np.ndarray] = None
        self._pcm_pos = 0
        self._playback_id = 0
        self._request_id = 0
        self._active_workers: set[TTSWorker] = set()
        self._is_active = False
        self.worker: Optional[TTSWorker] = None
        self._pcm_drained.connect(self._on_pcm_drained)

    @property
    def is_speaking(self) -> bool:
        return self._is_active

    def speak(self, text: str):
        clean_text = strip_html(text).strip()
        if not clean_text:
            return

        self.stop()
        self._request_id += 1
        req_id = self._request_id
        self._is_active = True

        worker = TTSWorker(
            clean_text,
            voice=self.config.voice,
            rate=self.config.rate,
            pitch=self.config.pitch,
            volume=self.config.volume,
        )
        self.worker = worker
        self._active_workers.add(worker)
        worker.synthesized.connect(
            lambda pcm, rid=req_id, w=worker: self._on_synthesized(pcm, rid, w)
        )
        worker.failed.connect(
            lambda err, rid=req_id, w=worker: self._on_worker_failed(err, rid, w)
        )
        timing.info("Speech synthesis requested")
        worker.start()

    def stop(self):
        was_active = self._is_active or self._stream is not None
        self._request_id += 1
        self._is_active = False
        self._close_stream()
        self.echo_ref.clear()
        if was_active:
            self.playback_finished.emit()

    def shutdown(self, timeout_ms: int = 1000):
        """Stop playback and wait briefly for any running TTS worker threads."""
        self.stop()
        for worker in list(self._active_workers):
            if worker.isRunning():
                worker.wait(timeout_ms)
            self._active_workers.discard(worker)

    def _close_stream(self):
        with self._lock:
            stream = self._stream
            self._stream = None
            self._pcm_data = None
            self._pcm_pos = 0
            self._playback_id += 1

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def _output_callback(self, outdata, frames, _time_info, _status):
        block = np.zeros(frames, dtype=np.float32)
        finished = False
        playback_id = 0

        with self._lock:
            playback_id = self._playback_id
            data = self._pcm_data
            if data is None or self._pcm_pos >= data.size:
                finished = True
            else:
                remaining = data.size - self._pcm_pos
                take = min(frames, remaining)
                block[:take] = data[self._pcm_pos : self._pcm_pos + take]
                self._pcm_pos += take
                if self._pcm_pos >= data.size:
                    finished = True

        outdata[:, 0] = block
        self.echo_ref.push(block)

        if finished:
            self._pcm_drained.emit(playback_id)
            raise sd.CallbackStop()

    def _on_pcm_drained(self, playback_id: int):
        with self._lock:
            if playback_id != self._playback_id:
                return
        self._close_stream()
        self.echo_ref.clear()
        if self._is_active:
            self._is_active = False
            self.playback_finished.emit()

    def _on_synthesized(self, pcm: np.ndarray, request_id: int, worker: TTSWorker):
        self._cleanup_worker(worker)
        if request_id != self._request_id:
            return

        self._close_stream()
        self.echo_ref.clear()

        pcm_1d = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if pcm_1d.size == 0:
            self._is_active = False
            self.playback_finished.emit()
            return

        try:
            with self._lock:
                self._pcm_data = pcm_1d
                self._pcm_pos = 0
                self._playback_id += 1
            stream = create_output_stream(
                callback=self._output_callback,
                samplerate=AUDIO_SAMPLE_RATE,
                blocksize=AEC_FRAME_SAMPLES * 3,
            )
            with self._lock:
                self._stream = stream
            stream.start()
            timing.info("Speech playback started")
            self.playback_started.emit()
        except Exception as exc:
            logger.warning("TTS audio output error: %s", exc)
            self._close_stream()
            self.echo_ref.clear()
            self._is_active = False
            self.playback_finished.emit()

    def _on_worker_failed(self, error: str, request_id: int, worker: TTSWorker):
        self._cleanup_worker(worker)
        if request_id == self._request_id:
            self._is_active = False
            logger.warning("TTS Error: %s", error)
            self.playback_finished.emit()

    def _cleanup_worker(self, worker: TTSWorker):
        if worker.isRunning():
            QTimer.singleShot(50, lambda w=worker: self._cleanup_worker(w))
            return
        self._active_workers.discard(worker)
