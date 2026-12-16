import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
from faster_whisper.vad import get_vad_model
from voice.audio_utils import (
    AEC_FRAME_SAMPLES,
    AUDIO_SAMPLE_RATE,
    VAD_CHUNK_SAMPLES,
    AudioEchoProcessor,
    EchoReferenceBuffer,
    StreamingSileroVAD,
)
from voice.transcriber import VoiceTranscriber
from voice.tts import TTSManager


def test_echo_reference_buffer_splits_frames_and_clears():
    buf = EchoReferenceBuffer()
    samples = np.arange(400, dtype=np.float32)
    buf.push(samples)

    f1 = buf.pop_frame()
    f2 = buf.pop_frame()
    f3 = buf.pop_frame()  # 80 remaining samples are buffered until next push

    assert f1.shape == (AEC_FRAME_SAMPLES,)
    assert np.allclose(f1, np.arange(160, dtype=np.float32))
    assert np.allclose(f2, np.arange(160, 320, dtype=np.float32))
    assert np.allclose(f3, np.zeros(AEC_FRAME_SAMPLES, dtype=np.float32))

    buf.push(np.arange(400, 480, dtype=np.float32))
    f4 = buf.pop_frame()
    assert np.allclose(f4, np.arange(320, 480, dtype=np.float32))

    buf.push(np.ones(160, dtype=np.float32))
    buf.clear()
    assert np.allclose(buf.pop_frame(), np.zeros(AEC_FRAME_SAMPLES, dtype=np.float32))


def test_audio_echo_processor_cancels_delayed_speaker_echo():
    echo_ref = EchoReferenceBuffer()
    aec = AudioEchoProcessor(echo_ref=echo_ref, sample_rate=AUDIO_SAMPLE_RATE, stream_delay_ms=40)
    assert aec.is_aec_active is True

    rng = np.random.default_rng(7)
    n = AEC_FRAME_SAMPLES * 150
    t = np.arange(n, dtype=np.float32) / AUDIO_SAMPLE_RATE
    far = (0.25 * np.sin(2 * np.pi * 320 * t + 3.0 * np.sin(2 * np.pi * 5 * t))).astype(np.float32)
    far += 0.04 * rng.normal(size=n).astype(np.float32)

    delay = 640
    near = np.zeros_like(far)
    near[delay:] = 0.6 * far[:-delay]

    cleaned_parts = []
    block = AEC_FRAME_SAMPLES * 3
    for offset in range(0, n, block):
        echo_ref.push(far[offset : offset + block])
        cleaned_parts.append(aec.process(near[offset : offset + block]))
    cleaned = np.concatenate(cleaned_parts)

    tail_in_rms = float(np.sqrt(np.mean(near[-AEC_FRAME_SAMPLES * 30 :] ** 2)))
    tail_out_rms = float(np.sqrt(np.mean(cleaned[-AEC_FRAME_SAMPLES * 30 :] ** 2)))
    reduction_db = 20.0 * np.log10((tail_out_rms + 1e-9) / (tail_in_rms + 1e-9))
    assert reduction_db < -15.0


def test_streaming_silero_vad_matches_batch_model():
    vad = StreamingSileroVAD()
    assert vad.is_available is True

    t = np.arange(VAD_CHUNK_SAMPLES * 5, dtype=np.float32) / AUDIO_SAMPLE_RATE
    speech_like = (0.2 * np.sin(2 * np.pi * 280 * t + 4.0 * np.sin(2 * np.pi * 6 * t))).astype(np.float32)
    audio = np.concatenate([np.zeros(VAD_CHUNK_SAMPLES * 5, dtype=np.float32), speech_like])

    batch_probs = get_vad_model()(audio).flatten()
    stream_probs = np.array([
        vad.process_chunk(audio[i : i + VAD_CHUNK_SAMPLES])
        for i in range(0, audio.size, VAD_CHUNK_SAMPLES)
    ])

    assert np.max(np.abs(batch_probs - stream_probs)) < 1e-5
    assert np.all(stream_probs[:5] < 0.2)
    assert np.max(stream_probs[5:]) > 0.5


def test_tts_manager_streams_pcm_and_feeds_echo_reference(qapp, monkeypatch):
    echo_ref = EchoReferenceBuffer()
    fake_stream = MagicMock()
    monkeypatch.setattr("voice.tts.create_output_stream", lambda **kw: fake_stream)

    tts = TTSManager(echo_ref=echo_ref)
    started = []
    finished = []
    tts.playback_started.connect(lambda: started.append(True))
    tts.playback_finished.connect(lambda: finished.append(True))

    worker = MagicMock()
    tts._request_id = 1
    tts._is_active = True
    tts._on_synthesized(np.full(800, 0.25, dtype=np.float32), 1, worker)

    assert started == [True]
    assert tts.is_speaking is True
    fake_stream.start.assert_called_once()

    # First 480-sample block plays audio without draining
    out1 = np.zeros((480, 1), dtype=np.float32)
    tts._output_callback(out1, 480, None, None)
    assert np.allclose(out1[:, 0], 0.25)
    assert np.allclose(echo_ref.pop_frame(), 0.25)

    # Second block drains remaining 320 samples + pads 160 zeros, then stops
    out2 = np.zeros((480, 1), dtype=np.float32)
    try:
        tts._output_callback(out2, 480, None, None)
    except Exception:
        pass
    assert np.allclose(out2[:320, 0], 0.25)
    assert np.allclose(out2[320:, 0], 0.0)

    tts.stop()
    assert tts.is_speaking is False
    assert finished == [True]


def test_transcriber_continuous_utterance_and_barge_in_and_inactivity(qapp, monkeypatch):
    now = [100.0]
    tts_active = [False]
    agent_busy = [False]

    fake_stream = MagicMock()
    monkeypatch.setattr("voice.transcriber.create_input_stream", lambda **kw: fake_stream)

    vt = VoiceTranscriber(
        silence_timeout=0.32,  # 10 chunks of 32ms
        inactivity_timeout=120.0,
        barge_in_ms=256,       # 8 chunks of 32ms
        init_model=False,
        is_tts_active_fn=lambda: tts_active[0],
        is_agent_busy_fn=lambda: agent_busy[0],
        time_fn=lambda: now[0],
    )
    vt.model = MagicMock()
    vt.model.transcribe.return_value = (
        [SimpleNamespace(text="open brave", no_speech_prob=0.05, avg_logprob=-0.2)],
        None,
    )
    vt._model_ready.set()

    transcribed_event = threading.Event()
    states = []
    transcripts = []
    barge_ins = []
    vt.mic_state_changed.connect(states.append)
    vt.transcription_ready.connect(lambda txt: (transcripts.append(txt), transcribed_event.set()))
    vt.barge_in_detected.connect(lambda: barge_ins.append(True))

    assert vt.mic_enabled is False
    vt.set_mic_enabled(True)
    assert vt.mic_enabled is True
    assert states[-1] == "idle"

    speech_frame = np.full(VAD_CHUNK_SAMPLES, 0.1, dtype=np.float32)
    silence_frame = np.zeros(VAD_CHUNK_SAMPLES, dtype=np.float32)

    # 1. Normal speech -> silence -> transcribe -> back to idle (mic remains ON)
    for _ in range(15):
        now[0] += 0.032
        vt._handle_vad_frame(speech_frame, 0.9, 0.1)
    assert states[-1] == "listening"

    for _ in range(12):
        now[0] += 0.032
        vt._handle_vad_frame(silence_frame, 0.05, 0.0)

    deadline = 200
    while not transcribed_event.is_set() and deadline > 0:
        qapp.processEvents()
        transcribed_event.wait(timeout=0.01)
        deadline -= 1

    assert transcribed_event.is_set()
    assert transcripts == ["open brave"]
    assert states[-1] == "idle"
    assert vt.mic_enabled is True

    # 2. Brief noise during TTS (< barge_in_ms) must NOT trigger barge-in
    tts_active[0] = True
    for _ in range(4):
        now[0] += 0.032
        vt._handle_vad_frame(speech_frame, 0.9, 0.1)
    vt._handle_vad_frame(silence_frame, 0.05, 0.0)
    assert barge_ins == []

    # 3. Sustained speech during TTS (>= barge_in_ms) DOES trigger barge-in
    for _ in range(9):
        now[0] += 0.032
        vt._handle_vad_frame(speech_frame, 0.9, 0.1)
    assert barge_ins == [True]
    assert states[-1] == "listening"

    # End utterance cleanly
    tts_active[0] = False
    for _ in range(12):
        now[0] += 0.032
        vt._handle_vad_frame(silence_frame, 0.05, 0.0)

    # 4. Inactivity timeout does NOT fire while agent is busy
    agent_busy[0] = True
    now[0] += 130.0
    assert vt._check_inactivity_timeout() is False
    assert vt.mic_enabled is True

    # 5. Once idle for >= 120s, mic auto-turns OFF
    agent_busy[0] = False
    now[0] += 121.0
    vt._check_inactivity_timeout()
    assert vt.mic_enabled is False
    assert states[-1] == "off"
    vt.shutdown()


def test_notch_ui_mic_states_stop_phrases_and_ctrl_space_behavior(qapp, monkeypatch):
    from PyQt6.QtGui import QColor

    from ui.ui import ACCENT, Notch

    monkeypatch.setattr("ui.ui.HotkeyThread", lambda *a, **kw: MagicMock())

    fake_tts = MagicMock()
    monkeypatch.setattr("ui.ui.TTSManager", lambda *a, **kw: fake_tts)

    fake_stream = MagicMock()
    monkeypatch.setattr("voice.transcriber.create_input_stream", lambda **kw: fake_stream)
    monkeypatch.setattr("ui.ui.VoiceTranscriber", lambda *a, **kw: VoiceTranscriber(init_model=False, **kw))

    win = Notch()
    win.show()

    # Starts Mic OFF with blank collapsed pill
    assert win._is_mic_enabled() is False
    assert win.status_label.text() == ""
    assert not win.wave_widget.isVisible()

    # Toggle Mic ON -> flat white line in WaveWidget
    win.toggle_mic()
    assert win._is_mic_enabled() is True
    assert win.status_label.text() == ""
    assert win.wave_widget.isVisible()
    assert win.wave_widget._animated is False
    assert win.wave_widget._color == QColor("#FFFFFF")
    assert not win.wave_widget.timer.isActive()

    # Hearing user speech -> animated white WaveWidget
    win.voice._set_mic_state("listening")
    win._on_mic_state_changed("listening")
    assert win.status_label.text() == ""
    assert win.wave_widget.isVisible()
    assert win.wave_widget._animated is True
    assert win.wave_widget._color == QColor("#FFFFFF")
    assert win.wave_widget.timer.isActive()

    # Agent status text hides WaveWidget cleanly without spiking collapsed minimum width
    win._update_collapsed_state(animated=False)
    win._on_status_updated("Thinking...", "Thinking")
    qapp.processEvents()
    assert win.status_label.text() == "Thinking"
    assert not win.wave_widget.isVisible()
    assert win.minimumWidth() < 200
    win._dismiss_status()
    assert win.status_label.text() == ""
    assert win.wave_widget.isVisible()
    assert win.wave_widget._animated is True
    assert win.wave_widget._color == QColor("#FFFFFF")

    # AI speaking -> green WaveWidget animates when collapsed; returns to white flat line after
    win.voice._set_mic_state("idle")
    win._on_tts_started()
    assert win._tts_active is True
    assert win.status_label.text() == ""
    assert win.wave_widget.isVisible()
    assert win.wave_widget._animated is True
    assert win.wave_widget._color == QColor(ACCENT)
    assert win.wave_widget.timer.isActive()

    win._on_tts_finished()
    assert win._tts_active is False
    assert win.wave_widget.isVisible()
    assert win.wave_widget._animated is False
    assert win.wave_widget._color == QColor("#FFFFFF")
    assert not win.wave_widget.timer.isActive()
    assert win.status_label.text() == ""

    # Painting both flat line and animated waveform succeeds cleanly
    assert not win.wave_widget.grab().isNull()
    win.voice._set_mic_state("listening")
    win._on_mic_state_changed("listening")
    assert not win.wave_widget.grab().isNull()
    win.voice._set_mic_state("idle")
    win._on_mic_state_changed("idle")

    # Ctrl+Space toggle must NOT cancel active agent/TTS or change mic state; hides wave when expanded
    fake_tts.stop.reset_mock()
    win.agent.is_cancelled = False
    win.toggle()
    assert win.expanded is True
    assert not win.wave_widget.isVisible()
    assert win.agent.is_cancelled is False
    fake_tts.stop.assert_not_called()
    assert win._is_mic_enabled() is True

    # Turning Mic OFF must NOT cancel active agent/TTS
    win.toggle_mic()
    assert win._is_mic_enabled() is False
    assert win.agent.is_cancelled is False
    fake_tts.stop.assert_not_called()

    # Local stop phrase halts active turn & TTS without sending to LLM
    win.toggle_mic()
    win.collapse()
    win.send = MagicMock()
    win._on_transcription_ready("Stop.")
    win.send.assert_not_called()
    assert win.agent.is_cancelled is True
    fake_tts.stop.assert_called()
    assert win.status_label.text() == ""
    assert win.wave_widget.isVisible()
    assert win.wave_widget._animated is False
    assert win.wave_widget._color == QColor("#FFFFFF")

    # Non-stop phrase sends normally
    win._on_transcription_ready("what time is it")
    win.send.assert_called_once()

    win.voice.shutdown()
    win.close()
    win.deleteLater()
