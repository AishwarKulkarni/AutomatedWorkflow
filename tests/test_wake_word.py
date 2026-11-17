"""
Unit tests for the Dedicated Notch Wake-Word Engine and its UI integration.
"""

import os
import sys
import numpy as np
import pytest
from unittest.mock import MagicMock, patch

# Ensure src is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from PyQt6.QtWidgets import QApplication
from voice.wake_word import (
    WakeWordConfig,
    BaseWakeWordEngine,
    OpenWakeWordEngine,
    AcousticWakeWordEngine,
    WakeWordListener,
)
from voice.transcriber import VoiceTranscriber


@pytest.fixture(scope="session")
def qapp():
    """Ensure a QCoreApplication or QApplication exists for PyQt signals."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def generate_synthetic_notch(sample_rate: int = 16000, duration: float = 0.6) -> np.ndarray:
    """
    Generate synthetic audio mimicking the phonetic structure of 'Notch':
    - /n/: Low nasal fundamental (~200 Hz)
    - /ɑ/: Strong mid-frequency vowel formants (750 Hz + 1200 Hz)
    - /tʃ/: High-frequency affricate burst (4500 Hz + noise)
    """
    total_samples = int(sample_rate * duration)
    t = np.linspace(0, duration, total_samples, endpoint=False)
    sig = np.zeros_like(t, dtype=np.float32)

    # 0.0 to 0.1s: Nasal /n/
    idx_n = (t < 0.1)
    sig[idx_n] = 0.15 * np.sin(2 * np.pi * 200 * t[idx_n])

    # 0.1 to 0.35s: Vowel /ah/
    idx_v = (t >= 0.1) & (t < 0.35)
    sig[idx_v] = 0.35 * np.sin(2 * np.pi * 750 * t[idx_v]) + 0.25 * np.sin(2 * np.pi * 1200 * t[idx_v])

    # 0.35 to 0.55s: Affricate /tch/ burst
    idx_c = (t >= 0.35) & (t < 0.55)
    noise = np.random.RandomState(42).normal(0, 0.2, int(np.sum(idx_c)))
    sig[idx_c] = 0.35 * np.sin(2 * np.pi * 4500 * t[idx_c]) + noise.astype(np.float32)

    return sig.astype(np.float32)


# ---------------------------------------------------------------------------
# Configuration Tests
# ---------------------------------------------------------------------------

def test_config_defaults():
    cfg = WakeWordConfig()
    assert cfg.enabled is True
    assert cfg.phrase == "notch"
    assert cfg.model_path is None
    assert cfg.threshold == 0.5
    assert cfg.energy_threshold == 0.012
    assert cfg.cooldown_seconds == 2.0
    assert cfg.sample_rate == 16000
    assert cfg.chunk_size == 1280


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("ENABLE_WAKE_WORD", "false")
    monkeypatch.setenv("WAKE_WORD_PHRASE", "hey notch")
    monkeypatch.setenv("WAKE_WORD_MODEL_PATH", "models/custom.onnx")
    monkeypatch.setenv("WAKE_WORD_THRESHOLD", "0.75")
    monkeypatch.setenv("WAKE_WORD_ENERGY_THRESHOLD", "0.02")
    monkeypatch.setenv("WAKE_WORD_COOLDOWN", "3.5")

    cfg = WakeWordConfig.from_env()
    assert cfg.enabled is False
    assert cfg.phrase == "hey notch"
    assert cfg.model_path == "models/custom.onnx"
    assert cfg.threshold == 0.75
    assert cfg.energy_threshold == 0.02
    assert cfg.cooldown_seconds == 3.5


# ---------------------------------------------------------------------------
# Engine Fallback & Graceful Degradation Tests
# ---------------------------------------------------------------------------

def test_openwakeword_fallback_missing_model():
    engine = OpenWakeWordEngine(model_path="nonexistent_path/model.onnx")
    # Should not crash; if openwakeword package is not installed or model missing,
    # is_available returns False or handles it gracefully
    assert isinstance(engine.is_available, bool)
    detected, score = engine.process_chunk(np.zeros(1280, dtype=np.float32))
    assert detected is False
    assert score == 0.0


def test_acoustic_engine_idle_silence_rejection():
    engine = AcousticWakeWordEngine(threshold=0.5, energy_threshold=0.012)
    silence_chunk = np.zeros(1280, dtype=np.float32)

    # 10 chunks of silence
    for _ in range(10):
        detected, score = engine.process_chunk(silence_chunk)
        assert detected is False
        assert score == 0.0


def test_acoustic_engine_synthetic_notch_detection():
    engine = AcousticWakeWordEngine(threshold=0.45, energy_threshold=0.012)
    audio = generate_synthetic_notch()
    chunk_size = 1280
    chunks = [audio[i:i + chunk_size] for i in range(0, len(audio), chunk_size) if len(audio[i:i + chunk_size]) == chunk_size]

    detected = False
    max_score = 0.0
    for chunk in chunks:
        d, s = engine.process_chunk(chunk)
        if d:
            detected = True
            max_score = max(max_score, s)

    assert detected is True
    assert max_score >= 0.45


def test_acoustic_engine_pure_tone_rejection():
    engine = AcousticWakeWordEngine(threshold=0.45, energy_threshold=0.012)
    t = np.linspace(0, 0.6, 16000 * 6 // 10, endpoint=False)
    tone = (0.3 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    chunk_size = 1280
    chunks = [tone[i:i + chunk_size] for i in range(0, len(tone), chunk_size) if len(tone[i:i + chunk_size]) == chunk_size]

    detected = any(engine.process_chunk(c)[0] for c in chunks)
    assert detected is False


def test_acoustic_engine_verifier_fn():
    verifier_called = []

    def mock_verifier(audio: np.ndarray) -> bool:
        verifier_called.append(len(audio))
        return True

    engine = AcousticWakeWordEngine(threshold=0.45, energy_threshold=0.012, verifier_fn=mock_verifier)
    audio = generate_synthetic_notch()
    chunk_size = 1280
    chunks = [audio[i:i + chunk_size] for i in range(0, len(audio), chunk_size) if len(audio[i:i + chunk_size]) == chunk_size]

    detected = any(engine.process_chunk(c)[0] for c in chunks)
    assert detected is True
    assert len(verifier_called) > 0


# ---------------------------------------------------------------------------
# WakeWordListener Lifecycle & State Transitions
# ---------------------------------------------------------------------------

def test_listener_lifecycle(qapp):
    config = WakeWordConfig(enabled=True)
    mock_engine = MagicMock(spec=BaseWakeWordEngine)
    mock_engine.process_chunk.return_value = (False, 0.0)

    listener = WakeWordListener(config=config, engine=mock_engine)

    statuses = []
    listener.status_changed.connect(statuses.append)

    assert not listener.is_listening
    assert not listener.is_paused

    # Start listening
    with patch("sounddevice.InputStream"):
        listener.start_listening()
        assert listener.is_listening
        assert not listener.is_paused
        assert "Listening" in statuses

        # Pause listening
        listener.pause_listening()
        assert listener.is_paused
        assert "Paused" in statuses

        # Resume listening
        listener.resume_listening()
        assert not listener.is_paused
        assert statuses[-1] == "Listening"

        # Stop listening
        listener.stop_listening()
        assert not listener.is_listening
        assert not listener.is_paused
        assert statuses[-1] == "Stopped"


def test_listener_toggle_controls(qapp):
    config = WakeWordConfig(enabled=True)
    mock_engine = MagicMock(spec=BaseWakeWordEngine)
    mock_engine.process_chunk.return_value = (False, 0.0)

    listener = WakeWordListener(config=config, engine=mock_engine)

    statuses = []
    listener.status_changed.connect(statuses.append)

    with patch("sounddevice.InputStream"):
        listener.start_listening()
        assert listener.is_enabled
        assert listener.is_listening

        # Disable
        listener.disable()
        assert not listener.is_enabled
        assert not listener.is_listening
        assert "Disabled" in statuses

        # Try starting while disabled
        listener.start_listening()
        assert not listener.is_listening

        # Enable
        listener.enable()
        assert listener.is_enabled
        assert listener.is_listening


def test_listener_detection_and_cooldown(qapp):
    config = WakeWordConfig(enabled=True, cooldown_seconds=1.0, energy_threshold=0.01)
    mock_engine = MagicMock(spec=BaseWakeWordEngine)
    mock_engine.process_chunk.return_value = (True, 0.95)

    listener = WakeWordListener(config=config, engine=mock_engine)
    listener.is_listening = True

    detections = []
    listener.wake_word_detected.connect(detections.append)

    chunk = np.ones(1280, dtype=np.float32) * 0.1  # RMS > energy_threshold

    # 1st trigger should succeed
    res1 = listener.process_audio(chunk)
    assert res1 is True
    assert len(detections) == 1
    assert detections[0] == "notch"

    # Immediate 2nd trigger should be blocked by cooldown
    res2 = listener.process_audio(chunk)
    assert res2 is False
    assert len(detections) == 1

    # While paused, processing should be ignored
    listener.is_paused = True
    assert listener.process_audio(chunk) is False


# ---------------------------------------------------------------------------
# UI Coordination Tests
# ---------------------------------------------------------------------------

def test_ui_coordination_simulation(qapp):
    """
    Test the interaction contract between WakeWordListener and VoiceTranscriber:
    - Wake word detection triggers start_recording()
    - VoiceTranscriber status 'Recording...' pauses wake-word
    - VoiceTranscriber status 'Ready' resumes wake-word
    """
    transcriber = VoiceTranscriber(init_model=False)
    # Mock whisper model to avoid loading weights during test
    transcriber.model = MagicMock()

    mock_engine = MagicMock(spec=BaseWakeWordEngine)
    mock_engine.process_chunk.return_value = (True, 0.9)

    listener = WakeWordListener(engine=mock_engine)
    listener.is_listening = True

    # Connect signals as done in ui.py
    def on_wake_word_detected(phrase):
        if not transcriber.is_recording:
            listener.pause_listening()
            with patch("sounddevice.InputStream"):
                transcriber.start_recording()

    def on_voice_status(status):
        if status == "Recording...":
            listener.pause_listening()
        elif status == "Ready":
            listener.resume_listening()

    listener.wake_word_detected.connect(on_wake_word_detected)
    transcriber.status_changed.connect(on_voice_status)

    # 1. Trigger wake word
    chunk = np.ones(1280, dtype=np.float32) * 0.1
    listener.process_audio(chunk)

    assert transcriber.is_recording is True
    assert listener.is_paused is True

    # 2. Transcriber completes
    transcriber.is_recording = False
    transcriber.status_changed.emit("Ready")

    assert listener.is_paused is False


def test_transcriber_silence_auto_stop(qapp):
    """Verify VoiceTranscriber auto_stop_silence logic triggers stop_recording."""
    transcriber = VoiceTranscriber(auto_stop_silence=True, silence_timeout=0.1, init_model=False)
    transcriber.is_recording = True
    transcriber.model = MagicMock()

    stopped = []
    transcriber.stop_recording = lambda: stopped.append(True)

    # 1. Feed speech chunk (RMS > speech_energy_threshold)
    speech_chunk = np.ones(1600, dtype=np.float32) * 0.1
    transcriber._audio_callback(speech_chunk, 1600, None, None)
    assert transcriber._has_speech is True

    # 2. Feed silence chunk (RMS < 0.02) exceeding silence_timeout (0.1s * 16000 = 1600 samples)
    silence_chunk = np.zeros(2000, dtype=np.float32)
    with patch("threading.Thread") as mock_thread:
        transcriber._audio_callback(silence_chunk, 2000, None, None)
        assert mock_thread.called
