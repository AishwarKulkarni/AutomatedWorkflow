from dataclasses import dataclass
import asyncio
import logging
import os
import re
import tempfile
from typing import Optional

import edge_tts
from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal, QUrl
from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput

logger = logging.getLogger(__name__)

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


def _remove_file(file_path: Optional[str]) -> None:
    """Delete a temporary audio file if it exists, ignoring OS cleanup errors."""
    if file_path and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass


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
    finished = pyqtSignal(str)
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
        temp_file = None
        loop = None
        try:
            fd, temp_file = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)

            communicate = edge_tts.Communicate(
                self.text,
                self.voice,
                rate=self.rate,
                volume=self.volume,
                pitch=self.pitch,
            )

            # Create a new event loop for this thread
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(communicate.save(temp_file))

            self.finished.emit(temp_file)
        except Exception as e:
            _remove_file(temp_file)
            self.failed.emit(str(e))
        finally:
            if loop is not None:
                loop.close()


class TTSManager(QObject):
    playback_started = pyqtSignal()
    playback_finished = pyqtSignal()

    def __init__(self, config: Optional[TTSConfig] = None):
        super().__init__()
        self.config = config or TTSConfig.from_env()
        self.player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.player.setAudioOutput(self.audio_output)
        self.player.mediaStatusChanged.connect(self._on_media_status)
        self._current_file: Optional[str] = None
        self._request_id = 0
        self._active_workers: set[TTSWorker] = set()
        self.worker: Optional[TTSWorker] = None

    def speak(self, text: str):
        clean_text = strip_html(text).strip()
        if not clean_text:
            return

        self.stop()
        self._request_id += 1
        req_id = self._request_id

        worker = TTSWorker(
            clean_text,
            voice=self.config.voice,
            rate=self.config.rate,
            pitch=self.config.pitch,
            volume=self.config.volume,
        )
        self.worker = worker
        self._active_workers.add(worker)
        worker.finished.connect(
            lambda path, rid=req_id, w=worker: self._on_synthesized(path, rid, w)
        )
        worker.failed.connect(
            lambda err, rid=req_id, w=worker: self._on_worker_failed(err, rid, w)
        )
        worker.start()

    def stop(self):
        self._request_id += 1
        self.player.stop()
        _remove_file(self._current_file)
        self._current_file = None
        self.playback_finished.emit()

    def _on_synthesized(self, file_path: str, request_id: int, worker: TTSWorker):
        self._cleanup_worker(worker)
        if request_id != self._request_id:
            _remove_file(file_path)
            return

        _remove_file(self._current_file)
        self._current_file = file_path
        url = QUrl.fromLocalFile(file_path)
        self.player.setSource(url)
        self.player.play()
        self.playback_started.emit()

    def _on_worker_failed(self, error: str, request_id: int, worker: TTSWorker):
        self._cleanup_worker(worker)
        if request_id == self._request_id:
            print(f"TTS Error: {error}")

    def _cleanup_worker(self, worker: TTSWorker):
        if worker.isRunning() is True:
            QTimer.singleShot(50, lambda w=worker: self._cleanup_worker(w))
            return
        self._active_workers.discard(worker)

    def _on_media_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.playback_finished.emit()
            _remove_file(self._current_file)
            self._current_file = None
