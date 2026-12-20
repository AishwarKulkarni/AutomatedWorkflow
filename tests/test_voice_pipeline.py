from __future__ import annotations

import array

import pytest

from core.shortcuts import LocalCommands
from voice.answer import VoiceApprovalGate
from voice.early import EarlyTranscriber
from voice.vad import EnergyVad
from voice.whisper_client import WhisperClient, WhisperError


def _pcm_block(amp: int, samples: int = 320) -> bytes:
    arr = array.array("h", [amp] * samples)
    return arr.tobytes()


def test_vad_onset_early_pause_and_utterance_with_fast_local_command():
    vad = EnergyVad(local_mode=True)
    early_hits: list[str] = []
    lc = LocalCommands()
    early = EarlyTranscriber(lambda _pcm: "scroll down", lc)

    # 4 loud frames trigger onset
    events = [vad.push_frame(_pcm_block(2000)) for _ in range(4)]
    assert events[-1].kind == "onset"

    # Continue speech then pause
    for _ in range(3):
        vad.push_frame(_pcm_block(2000))

    early_event = None
    final_event = None
    for _ in range(15):
        ev = vad.push_frame(_pcm_block(0))
        if ev.kind == "early_pause":
            early_event = ev
            res = early.try_early_command(ev.audio)
            assert res is not None
            early_hits.append(res[0])
        elif ev.kind == "utterance":
            final_event = ev
            break

    assert early_event is not None
    assert final_event is not None
    assert early_hits == ["scroll down"]
    assert early.already_fired is True


def test_whisper_client_refuses_non_loopback_and_no_silent_cloud_fallback():
    with pytest.raises(WhisperError):
        WhisperClient("https://cloud.example.com").transcribe(_pcm_block(1000))

    def boom(_url, _wav):
        raise RuntimeError("server down")

    client = WhisperClient("http://127.0.0.1:12345/secret", transport=boom)
    assert client.transcribe(_pcm_block(1000), is_cancelled=lambda: True) == ""


def test_voice_approval_gate_requires_quiet_frames_and_blocks_hand_only():
    gate = VoiceApprovalGate(required_quiet_frames=8)
    # Not armed yet
    assert gate.evaluate_transcript("allow", risk="send", target_label="Send") is None

    # 7 quiet frames still not armed; 8th arms
    for _ in range(7):
        assert gate.observe_frame(_pcm_block(0)) is False
    assert gate.observe_frame(_pcm_block(0)) is True

    # Hand-only risks fail closed on "allow", still accept "cancel"/"no"
    for risky in ("pay", "delete", "run", "unknown"):
        assert gate.evaluate_transcript("allow", risk=risky, target_label="Do it") is None
        assert gate.evaluate_transcript("cancel", risk=risky, target_label="Do it") == "deny"

    # Eligible prompts allow whole-word match
    assert gate.evaluate_transcript("allow", risk="send", target_label="Send") == "allow"
    assert gate.evaluate_transcript("disallow", risk="send", target_label="Send") is None
