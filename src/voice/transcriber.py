from collections import deque
import logging
import os
import queue
import re
import threading
import time
from typing import Callable, Optional

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal
from faster_whisper import WhisperModel

from .audio_utils import (
    AEC_FRAME_SAMPLES,
    AUDIO_SAMPLE_RATE,
    VAD_CHUNK_SAMPLES,
    AudioEchoProcessor,
    EchoReferenceBuffer,
    StreamingSileroVAD,
    compute_rms,
    create_input_stream,
)

logger = logging.getLogger(__name__)
timing = logging.getLogger("notch.timing")

DEFAULT_SILENCE_TIMEOUT_S = 1.2
DEFAULT_INACTIVITY_TIMEOUT_S = 120.0
DEFAULT_BARGE_IN_MS = 300
DEFAULT_VAD_THRESHOLD = 0.50
DEFAULT_TTS_VAD_THRESHOLD = 0.68
DEFAULT_VAD_NEG_THRESHOLD = 0.35
DEFAULT_PRE_ROLL_S = 0.32
DEFAULT_MIN_UTTERANCE_S = 0.35
DEFAULT_MIN_SPEECH_RMS = 0.005
DEFAULT_TTS_MIN_SPEECH_RMS = 0.012


def _env_float(name: str, default: float, min_val: float = 0.0) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(min_val, float(raw))
    except ValueError:
        logger.warning("Invalid %s '%s'; using default %.2f", name, raw, default)
        return default


def _env_int(name: str, default: int, min_val: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(min_val, int(raw))
    except ValueError:
        logger.warning("Invalid %s '%s'; using default %d", name, raw, default)
        return default


class VoiceTranscriber(QObject):
    """Continuous hands-free voice listener with WebRTC AEC, Silero VAD, and Whisper STT."""

    transcription_ready = pyqtSignal(str)
    barge_in_detected = pyqtSignal()
    mic_state_changed = pyqtSignal(str)  # "off" | "idle" | "listening"
    status_changed = pyqtSignal(str)

    def __init__(
        self,
        model_size: Optional[str] = None,
        silence_timeout: Optional[float] = None,
        inactivity_timeout: Optional[float] = None,
        barge_in_ms: Optional[int] = None,
        vad_threshold: Optional[float] = None,
        tts_vad_threshold: Optional[float] = None,
        init_model: bool = True,
        echo_ref: Optional[EchoReferenceBuffer] = None,
        echo_processor: Optional[AudioEchoProcessor] = None,
        vad: Optional[StreamingSileroVAD] = None,
        is_tts_active_fn: Optional[Callable[[], bool]] = None,
        is_agent_busy_fn: Optional[Callable[[], bool]] = None,
        time_fn: Callable[[], float] = time.monotonic,
    ):
        super().__init__()
        self.model_size = model_size or os.getenv("WHISPER_MODEL", "base").strip() or "base"
        self.sample_rate = AUDIO_SAMPLE_RATE
        self.silence_timeout = (
            silence_timeout
            if silence_timeout is not None
            else _env_float("VOICE_SILENCE_TIMEOUT", DEFAULT_SILENCE_TIMEOUT_S, min_val=0.3)
        )
        self.inactivity_timeout = (
            inactivity_timeout
            if inactivity_timeout is not None
            else _env_float("VOICE_INACTIVITY_TIMEOUT", DEFAULT_INACTIVITY_TIMEOUT_S, min_val=5.0)
        )
        self.barge_in_ms = (
            barge_in_ms
            if barge_in_ms is not None
            else _env_int("VOICE_BARGE_IN_MS", DEFAULT_BARGE_IN_MS, min_val=64)
        )
        self.vad_threshold = (
            vad_threshold
            if vad_threshold is not None
            else _env_float("VOICE_VAD_THRESHOLD", DEFAULT_VAD_THRESHOLD, min_val=0.1)
        )
        self.tts_vad_threshold = (
            tts_vad_threshold
            if tts_vad_threshold is not None
            else _env_float("VOICE_TTS_VAD_THRESHOLD", DEFAULT_TTS_VAD_THRESHOLD, min_val=0.1)
        )
        self.vad_neg_threshold = max(0.05, min(self.vad_threshold - 0.15, DEFAULT_VAD_NEG_THRESHOLD))
        self.min_speech_rms = DEFAULT_MIN_SPEECH_RMS
        self.tts_min_speech_rms = DEFAULT_TTS_MIN_SPEECH_RMS

        self.echo_ref = echo_ref or EchoReferenceBuffer()
        self.echo_processor = echo_processor or AudioEchoProcessor(
            echo_ref=self.echo_ref,
            sample_rate=self.sample_rate,
        )
        self.vad = vad or StreamingSileroVAD(chunk_size=VAD_CHUNK_SAMPLES)
        self._is_tts_active_fn = is_tts_active_fn or (lambda: False)
        self._is_agent_busy_fn = is_agent_busy_fn or (lambda: False)
        self._time_fn = time_fn

        self.model = None
        self._model_ready = threading.Event()
        self._model_failed = False

        self._lock = threading.RLock()
        self._mic_enabled = False
        self._mic_state = "off"
        self._stream = None
        self._audio_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=128)
        self._stop_event = threading.Event()
        self._proc_thread: Optional[threading.Thread] = None

        # Streaming VAD / utterance state
        chunk_ms = (VAD_CHUNK_SAMPLES / self.sample_rate) * 1000.0
        self._normal_onset_frames = 2  # ~64ms
        self._barge_in_frames = max(2, int(round(self.barge_in_ms / chunk_ms)))
        pre_roll_chunks = max(1, int(round((DEFAULT_PRE_ROLL_S * self.sample_rate) / VAD_CHUNK_SAMPLES)))
        self._pre_roll: deque[np.ndarray] = deque(maxlen=pre_roll_chunks)
        self._vad_buffer = np.empty(0, dtype=np.float32)
        self._utterance_chunks: list[np.ndarray] = []
        self._in_speech = False
        self._onset_frames = 0
        self._silence_samples = 0
        self._last_activity_time = self._time_fn()

        if init_model:
            threading.Thread(target=self._init_model, daemon=True).start()

    @property
    def mic_enabled(self) -> bool:
        with self._lock:
            return self._mic_enabled

    @property
    def is_recording(self) -> bool:
        """Backward-compatible alias indicating active mic listening."""
        return self.mic_enabled

    @property
    def mic_state(self) -> str:
        with self._lock:
            return self._mic_state

    def _init_model(self) -> None:
        try:
            self.status_changed.emit("Loading Voice Model...")
            self.model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
            self._model_failed = False
            self._model_ready.set()
            self.status_changed.emit("Ready")
        except Exception as exc:
            logger.warning("Error loading whisper model: %s", exc)
            self._model_failed = True
            self._model_ready.set()
            self.status_changed.emit("Error loading model")

    def toggle_mic(self) -> bool:
        """Toggle continuous listening ON or OFF and return the new state."""
        new_state = not self.mic_enabled
        self.set_mic_enabled(new_state)
        return self.mic_enabled

    def start_recording(self, auto_stop_silence: Optional[bool] = None) -> None:
        """Enable continuous listening (compatibility wrapper)."""
        if auto_stop_silence is False:
            # Kept only for API compatibility if called externally.
            pass
        self.set_mic_enabled(True)

    def stop_recording(self) -> None:
        """Disable continuous listening (compatibility wrapper)."""
        self.set_mic_enabled(False)

    def set_mic_enabled(self, enabled: bool) -> None:
        """Turn continuous microphone listening ON or OFF."""
        if enabled:
            self._enable_mic()
        else:
            self._disable_mic()

    def _set_mic_state(self, state: str) -> None:
        changed = False
        with self._lock:
            if self._mic_state != state:
                self._mic_state = state
                changed = True
        if changed:
            self.mic_state_changed.emit(state)

    def _reset_stream_state(self) -> None:
        self._pre_roll.clear()
        self._vad_buffer = np.empty(0, dtype=np.float32)
        self._utterance_chunks.clear()
        self._in_speech = False
        self._onset_frames = 0
        self._silence_samples = 0
        self._last_activity_time = self._time_fn()
        self.echo_processor.reset()
        self.vad.reset()
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

    def _enable_mic(self) -> None:
        with self._lock:
            if self._mic_enabled:
                return
            self._reset_stream_state()
            self._stop_event.clear()
            self._mic_enabled = True

        stream = None
        try:
            stream = create_input_stream(
                callback=self._audio_callback,
                samplerate=self.sample_rate,
                blocksize=AEC_FRAME_SAMPLES * 3,
            )
            stream.start()
            with self._lock:
                if not self._mic_enabled:
                    stream.stop()
                    stream.close()
                    return
                self._stream = stream
                proc_thread = threading.Thread(target=self._processing_loop, daemon=True)
                self._proc_thread = proc_thread
            proc_thread.start()
            self._set_mic_state("idle")
            self.status_changed.emit("Idle")
        except Exception as exc:
            logger.warning("Error starting audio stream: %s", exc)
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            with self._lock:
                self._mic_enabled = False
                self._stream = None
            self._set_mic_state("off")
            self.status_changed.emit("Audio Error")

    def _disable_mic(self) -> None:
        with self._lock:
            if not self._mic_enabled and self._stream is None:
                self._set_mic_state("off")
                return
            self._mic_enabled = False
            self._stop_event.set()
            stream = self._stream
            self._stream = None
            proc_thread = self._proc_thread
            self._proc_thread = None

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if proc_thread is not None and proc_thread.is_alive() and threading.current_thread() is not proc_thread:
            proc_thread.join(timeout=1.0)

        with self._lock:
            self._reset_stream_state()
        self._set_mic_state("off")
        self.status_changed.emit("Ready")

    def shutdown(self) -> None:
        """Close audio streams and stop worker threads on application exit."""
        self._disable_mic()

    def _audio_callback(self, indata, _frames, _time_info, status) -> None:
        if status:
            logger.debug("sounddevice input status: %s", status)
        if not self._mic_enabled or self._stop_event.is_set():
            return
        chunk = indata[:, 0].copy() if indata.ndim > 1 else indata.flatten().copy()
        try:
            self._audio_queue.put_nowait(chunk)
        except queue.Full:
            try:
                self._audio_queue.get_nowait()
                self._audio_queue.put_nowait(chunk)
            except queue.Empty:
                pass

    def _processing_loop(self) -> None:
        while not self._stop_event.is_set() and self.mic_enabled:
            try:
                raw_chunk = self._audio_queue.get(timeout=0.05)
            except queue.Empty:
                if self._check_inactivity_timeout():
                    break
                continue

            if self._stop_event.is_set() or not self.mic_enabled:
                break

            self.process_audio_chunk(raw_chunk)
            if self._check_inactivity_timeout():
                break

    def process_audio_chunk(self, raw_chunk: np.ndarray) -> None:
        """Run AEC and streaming Silero VAD over an incoming raw mic chunk."""
        if not self.mic_enabled or raw_chunk is None or raw_chunk.size == 0:
            return

        cleaned = self.echo_processor.process(raw_chunk)
        if cleaned.size == 0:
            return

        if self._vad_buffer.size > 0:
            combined = np.concatenate([self._vad_buffer, cleaned])
        else:
            combined = cleaned

        usable = (combined.size // VAD_CHUNK_SAMPLES) * VAD_CHUNK_SAMPLES
        for offset in range(0, usable, VAD_CHUNK_SAMPLES):
            frame = combined[offset : offset + VAD_CHUNK_SAMPLES]
            prob = self.vad.process_chunk(frame)
            rms = compute_rms(frame)
            self._handle_vad_frame(frame, prob, rms)

        self._vad_buffer = combined[usable:].copy() if usable < combined.size else np.empty(0, dtype=np.float32)

    def _handle_vad_frame(self, frame: np.ndarray, speech_prob: float, rms: float) -> None:
        now = self._time_fn()
        tts_active = bool(self._is_tts_active_fn())
        agent_busy = bool(self._is_agent_busy_fn())

        if not self._in_speech:
            onset_prob = self.tts_vad_threshold if tts_active else self.vad_threshold
            onset_rms = self.tts_min_speech_rms if tts_active else self.min_speech_rms
            required_frames = self._barge_in_frames if tts_active else self._normal_onset_frames

            if speech_prob >= onset_prob and rms >= onset_rms:
                self._onset_frames += 1
                self._pre_roll.append(frame.copy())
                self._last_activity_time = now
                if self._onset_frames >= required_frames:
                    if tts_active:
                        self.barge_in_detected.emit()
                    self._in_speech = True
                    self._silence_samples = 0
                    self._utterance_chunks = list(self._pre_roll)
                    self._pre_roll.clear()
                    self._set_mic_state("listening")
            else:
                self._onset_frames = 0
                self._pre_roll.append(frame.copy())
                if tts_active or agent_busy:
                    self._last_activity_time = now
            return

        # Currently inside an active spoken utterance
        self._utterance_chunks.append(frame.copy())
        self._last_activity_time = now

        if speech_prob >= self.vad_neg_threshold and rms >= self.min_speech_rms:
            self._silence_samples = 0
        else:
            self._silence_samples += frame.size
            if self._silence_samples >= int(self.sample_rate * self.silence_timeout):
                self._finalize_utterance()

    def _finalize_utterance(self) -> None:
        chunks = list(self._utterance_chunks)
        self._utterance_chunks.clear()
        self._in_speech = False
        self._onset_frames = 0

        # Trim excess trailing silence while keeping ~250ms tail padding.
        keep_tail = int(self.sample_rate * 0.25)
        silence_samples = self._silence_samples
        trim_samples = max(0, silence_samples - keep_tail)
        self._silence_samples = 0

        if self.mic_enabled:
            self._set_mic_state("idle")

        if not chunks:
            return

        audio_np = np.concatenate(chunks, axis=0).reshape(-1)
        if trim_samples > 0 and audio_np.size > trim_samples:
            audio_np = audio_np[:-trim_samples]

        if audio_np.size < int(self.sample_rate * DEFAULT_MIN_UTTERANCE_S):
            return
        if float(np.max(np.abs(audio_np))) < self.min_speech_rms:
            return

        timing.info("Utterance finalized after %.0f ms of silence", silence_samples * 1000 / self.sample_rate)
        threading.Thread(target=self._transcribe_audio, args=(audio_np,), daemon=True).start()

    def _check_inactivity_timeout(self) -> bool:
        if not self.mic_enabled or self._in_speech:
            return False
        if self._is_tts_active_fn() or self._is_agent_busy_fn():
            self._last_activity_time = self._time_fn()
            return False
        if (self._time_fn() - self._last_activity_time) >= self.inactivity_timeout:
            logger.info("Mic inactivity timeout (%.1fs); turning mic off.", self.inactivity_timeout)
            self._disable_mic()
            return True
        return False

    def _transcribe_audio(self, audio_np: np.ndarray) -> None:
        started = time.perf_counter()
        try:
            if self.model is None and not self._model_failed:
                self._model_ready.wait(timeout=15.0)
            if self.model is None:
                return

            segments, _info = self.model.transcribe(
                audio_np,
                beam_size=5,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            parts: list[str] = []
            for segment in segments:
                no_speech = getattr(segment, "no_speech_prob", 0.0)
                avg_logprob = getattr(segment, "avg_logprob", 0.0)
                if no_speech > 0.8 and avg_logprob < -1.0:
                    continue
                seg_text = (segment.text or "").strip()
                if seg_text:
                    parts.append(seg_text)

            text = " ".join(parts).strip()
            # Discard punctuation-only artifacts.
            if text and re.search(r"[A-Za-z0-9]", text):
                self.transcription_ready.emit(text)
        except Exception as exc:
            logger.warning("Transcription error: %s", exc)
            self.status_changed.emit("Error transcribing")
        finally:
            timing.info("Transcription took %.0f ms", (time.perf_counter() - started) * 1000)
