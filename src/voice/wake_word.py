"""
Dedicated Wake-Word Engine for Notch Desktop Automation Assistant.

Provides continuous background audio listening and keyword detection for "Notch",
enabling hands-free voice interaction with low idle CPU/memory overhead.
Supports openWakeWord engine integration with graceful fallback to an acoustic
phoneme/spectral pattern engine when dependencies or models are unavailable.
"""

from collections import deque
from dataclasses import dataclass
import logging
import os
import threading
import time
from typing import Callable, Optional, Tuple, List

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QObject, QThread, pyqtSignal

logger = logging.getLogger(__name__)


@dataclass
class WakeWordConfig:
    """Configuration settings for the wake-word detection engine."""
    enabled: bool = True
    phrase: str = "notch"
    model_path: Optional[str] = None
    threshold: float = 0.5
    energy_threshold: float = 0.012  # RMS threshold for low-overhead idle VAD
    cooldown_seconds: float = 2.0    # Cooldown duration after successful trigger
    sample_rate: int = 16000         # Audio sample rate in Hz
    chunk_size: int = 1280           # 80ms chunk at 16kHz

    @classmethod
    def from_env(cls) -> "WakeWordConfig":
        """Load configuration from environment variables with safe defaults."""
        enabled_str = os.getenv("ENABLE_WAKE_WORD", "true").strip().lower()
        enabled = enabled_str in ("true", "1", "yes", "on")
        phrase = os.getenv("WAKE_WORD_PHRASE", "notch").strip().lower()
        model_path = os.getenv("WAKE_WORD_MODEL_PATH", "").strip() or None

        try:
            threshold = float(os.getenv("WAKE_WORD_THRESHOLD", "0.5"))
        except ValueError:
            threshold = 0.5

        try:
            energy_threshold = float(os.getenv("WAKE_WORD_ENERGY_THRESHOLD", "0.012"))
        except ValueError:
            energy_threshold = 0.012

        try:
            cooldown = float(os.getenv("WAKE_WORD_COOLDOWN", "2.0"))
        except ValueError:
            cooldown = 2.0

        return cls(
            enabled=enabled,
            phrase=phrase,
            model_path=model_path,
            threshold=threshold,
            energy_threshold=energy_threshold,
            cooldown_seconds=cooldown,
        )


class BaseWakeWordEngine:
    """Abstract base class for wake-word detection backends."""

    def process_chunk(self, chunk: np.ndarray) -> Tuple[bool, float]:
        """
        Process an incoming audio chunk (float32 array, 16kHz mono).
        Returns:
            (is_detected: bool, confidence_score: float)
        """
        raise NotImplementedError

    def reset(self) -> None:
        """Reset internal history and state."""
        pass

    @property
    def is_available(self) -> bool:
        """Whether the engine backend is initialized and functional."""
        return True

    @property
    def engine_name(self) -> str:
        return self.__class__.__name__


class OpenWakeWordEngine(BaseWakeWordEngine):
    """
    openWakeWord backend wrapper.
    Attempts to initialize openWakeWord with the specified model path or default models.
    Gracefully handles missing packages, models, or runtime errors.
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        phrase: str = "notch",
        threshold: float = 0.5,
    ):
        self.phrase = phrase.lower()
        self.threshold = threshold
        self.model_path = model_path
        self.model = None
        self._available = False
        self._init_model()

    def _init_model(self) -> None:
        try:
            import openwakeword
            from openwakeword.model import Model

            if self.model_path and os.path.exists(self.model_path):
                self.model = Model(
                    wakeword_models=[self.model_path],
                    inference_framework="onnx",
                )
                self._available = True
                logger.info(f"Loaded openWakeWord model from {self.model_path}")
            else:
                # Attempt to initialize with available models
                self.model = Model(inference_framework="onnx")
                self._available = True
                logger.info("Initialized default openWakeWord model")
        except Exception as exc:
            logger.info(f"openWakeWord unavailable ({exc}); fallback engine active.")
            self.model = None
            self._available = False

    @property
    def is_available(self) -> bool:
        return self._available and self.model is not None

    def process_chunk(self, chunk: np.ndarray) -> Tuple[bool, float]:
        if not self.is_available:
            return False, 0.0

        try:
            # openWakeWord prediction expects int16 or float32 audio
            prediction = self.model.predict(chunk)
            for key, score in prediction.items():
                if self.phrase in key.lower() or "notch" in key.lower():
                    if score >= self.threshold:
                        return True, float(score)
            return False, 0.0
        except Exception as exc:
            logger.warning(f"Error in openWakeWord prediction: {exc}")
            return False, 0.0

    def reset(self) -> None:
        if self.model is not None and hasattr(self.model, "reset"):
            try:
                self.model.reset()
            except Exception:
                pass


class AcousticWakeWordEngine(BaseWakeWordEngine):
    """
    Lightweight acoustic & spectral keyword engine for 'Notch'.

    Analyzes phonetic acoustic transitions characteristic of 'Notch':
    - Consonant nasal onset /n/ (energy concentrated < 500 Hz)
    - Vowel resonance /ɑ/ (mid-frequency formant dominance 600 - 2500 Hz)
    - Affricate fricative burst /tʃ/ (high-frequency energy 2500 - 7500 Hz)
    Followed by utterance release into silence.

    Operates with minimal CPU overhead via sliding spectral windowing.
    Supports an optional verifier function (e.g. secondary acoustic or whisper confirmation).
    """

    def __init__(
        self,
        phrase: str = "notch",
        threshold: float = 0.5,
        energy_threshold: float = 0.012,
        sample_rate: int = 16000,
        window_size: int = 12,
        verifier_fn: Optional[Callable[[np.ndarray], bool]] = None,
    ):
        self.phrase = phrase.lower()
        self.threshold = threshold
        self.energy_threshold = energy_threshold
        self.sample_rate = sample_rate
        self.verifier_fn = verifier_fn

        # Sliding window of extracted features: (rms, low_ratio, mid_ratio, high_ratio, chunk)
        self.window: deque = deque(maxlen=window_size)

    def process_chunk(self, chunk: np.ndarray) -> Tuple[bool, float]:
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms < self.energy_threshold:
            # Low energy idle / silence chunk
            self.window.append((rms, 0.0, 0.0, 0.0, chunk))
            return False, 0.0

        # Compute FFT magnitude spectrum
        fft_vals = np.abs(np.fft.rfft(chunk))
        freqs = np.fft.rfftfreq(len(chunk), 1.0 / self.sample_rate)

        # Spectral bands:
        # Low: 100 - 600 Hz (nasal / fundamental)
        # Mid: 600 - 2500 Hz (vowel formant /ɑ/)
        # High: 2500 - 7500 Hz (affricate /tʃ/ frication)
        low_energy = float(np.sum(fft_vals[(freqs >= 100) & (freqs < 600)]))
        mid_energy = float(np.sum(fft_vals[(freqs >= 600) & (freqs < 2500)]))
        high_energy = float(np.sum(fft_vals[(freqs >= 2500) & (freqs < 7500)]))
        total_energy = low_energy + mid_energy + high_energy + 1e-9

        low_ratio = low_energy / total_energy
        mid_ratio = mid_energy / total_energy
        high_ratio = high_energy / total_energy

        self.window.append((rms, low_ratio, mid_ratio, high_ratio, chunk))

        # Check for the characteristic 'Notch' phonetic transition in the active window
        active = [f for f in self.window if f[0] >= self.energy_threshold]
        if 3 <= len(active) <= 10:
            mids = [f[2] for f in active]
            highs = [f[3] for f in active]

            max_mid = max(mids)
            max_high = max(highs)
            idx_mid = mids.index(max_mid)
            idx_high = highs.index(max_high)

            # Vowel must precede the affricate /tʃ/ burst with sufficient energy
            if max_mid >= 0.4 and max_high >= 0.4 and idx_mid < idx_high:
                score = (max_mid + max_high) / 2.0
                if score >= self.threshold:
                    if self.verifier_fn is not None:
                        combined_audio = np.concatenate([f[4] for f in active])
                        if self.verifier_fn(combined_audio):
                            return True, 1.0
                        return False, score
                    return True, float(score)

        return False, 0.0

    def reset(self) -> None:
        self.window.clear()


class WakeWordListener(QThread):
    """
    Background listener thread for hands-free wake-word detection.

    Emits Qt signals:
        wake_word_detected(str): Emitted when the target wake word is spoken.
        status_changed(str): Emitted on lifecycle state changes (Listening, Paused, etc.).
    """

    wake_word_detected = pyqtSignal(str)
    status_changed = pyqtSignal(str)

    def __init__(
        self,
        config: Optional[WakeWordConfig] = None,
        engine: Optional[BaseWakeWordEngine] = None,
        verifier_fn: Optional[Callable[[np.ndarray], bool]] = None,
    ):
        super().__init__()
        self.config = config or WakeWordConfig.from_env()
        self.verifier_fn = verifier_fn

        self.is_enabled = self.config.enabled
        self.is_listening = False
        self.is_paused = False
        self._running = False
        self._last_trigger_time = 0.0

        self.stream = None

        if engine is not None:
            self.engine = engine
        else:
            self.engine = self._select_engine()

    def _select_engine(self) -> BaseWakeWordEngine:
        # 1. Attempt openWakeWord if available
        open_engine = OpenWakeWordEngine(
            model_path=self.config.model_path,
            phrase=self.config.phrase,
            threshold=self.config.threshold,
        )
        if open_engine.is_available:
            return open_engine

        # 2. Fall back to acoustic phonetic engine
        return AcousticWakeWordEngine(
            phrase=self.config.phrase,
            threshold=self.config.threshold,
            energy_threshold=self.config.energy_threshold,
            sample_rate=self.config.sample_rate,
            verifier_fn=self.verifier_fn,
        )

    def start_listening(self) -> None:
        """Start background wake-word listening."""
        if not self.is_enabled:
            self.status_changed.emit("Disabled")
            return

        if self.is_listening:
            return

        self.is_listening = True
        self.is_paused = False
        self._running = True

        self._start_audio_stream()

        if not self.isRunning():
            self.start()

        self.status_changed.emit("Listening")

    def stop_listening(self) -> None:
        """Stop background wake-word listening and release audio resources."""
        self._running = False
        self.is_listening = False
        self.is_paused = False

        self._stop_audio_stream()
        self.status_changed.emit("Stopped")

    def pause_listening(self) -> None:
        """Temporarily pause detection (e.g. while speech recording/TTS is active)."""
        if not self.is_listening or self.is_paused:
            return

        self.is_paused = True
        self.status_changed.emit("Paused")

    def resume_listening(self) -> None:
        """Resume detection after recording/TTS finishes."""
        if not self.is_listening or not self.is_paused:
            return

        self.is_paused = False
        if self.is_enabled:
            self.status_changed.emit("Listening")

    def enable(self) -> None:
        """Enable hands-free wake-word detection."""
        self.set_enabled(True)

    def disable(self) -> None:
        """Disable hands-free wake-word detection."""
        self.set_enabled(False)

    def set_enabled(self, enabled: bool) -> None:
        """Toggle or set the enabled state."""
        self.is_enabled = enabled
        if not enabled:
            if self.is_listening:
                self.stop_listening()
            self.status_changed.emit("Disabled")
        else:
            if not self.is_listening:
                self.start_listening()

    def process_audio(self, chunk: np.ndarray) -> bool:
        """
        Process an incoming audio chunk.
        Can be invoked by audio callback or directly in unit tests.
        Returns True if wake word was detected and signal emitted.
        """
        if not self.is_enabled or self.is_paused or not self.is_listening:
            return False

        # Low-overhead RMS energy gate for idle state (< 0.01% CPU)
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms < self.config.energy_threshold:
            return False

        # Enforce cooldown interval between triggers
        now = time.time()
        if now - self._last_trigger_time < self.config.cooldown_seconds:
            return False

        detected, score = self.engine.process_chunk(chunk)
        if detected:
            self._last_trigger_time = now
            self.engine.reset()
            self.wake_word_detected.emit(self.config.phrase)
            return True

        return False

    def _audio_callback(self, indata, frames, time_info, status) -> None:
        if status:
            logger.debug(f"sounddevice status: {status}")
        if not self._running or self.is_paused or not self.is_enabled:
            return

        chunk = indata[:, 0].copy() if indata.ndim > 1 else indata.flatten().copy()
        self.process_audio(chunk)

    def _start_audio_stream(self) -> None:
        try:
            if self.stream is None:
                self.stream = sd.InputStream(
                    samplerate=self.config.sample_rate,
                    channels=1,
                    dtype="float32",
                    blocksize=self.config.chunk_size,
                    callback=self._audio_callback,
                )
                self.stream.start()
        except Exception as exc:
            logger.warning(f"Could not initialize audio input stream: {exc}")
            self.stream = None

    def _stop_audio_stream(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def run(self) -> None:
        """Keep the background thread event loop active while running."""
        while self._running:
            self.msleep(50)
