"""Energy VAD and turn-taking (260 ms local pause, 360 ms remote, 900 ms think max)."""

from __future__ import annotations

import array
from collections import deque
from dataclasses import dataclass

RMS_THRESHOLD_SQ = 380 * 380
ONSET_BLOCKS = 4  # 80 ms
PREROLL_BLOCKS = 14  # 280 ms
LOCAL_PAUSE_BLOCKS = 13  # 260 ms
REMOTE_PAUSE_BLOCKS = 18  # 360 ms
THINK_MAX_BLOCKS = 45  # 900 ms
HARD_CAP_BLOCKS = 1500  # 30 s


def frame_rms_sq(pcm_int16: bytes) -> float:
    """Compute mean squared amplitude of one Int16 little-endian PCM block."""
    if len(pcm_int16) < 2:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm_int16[: len(pcm_int16) - (len(pcm_int16) % 2)])
    if not samples:
        return 0.0
    total = sum(s * s for s in samples)
    return total / len(samples)


@dataclass(frozen=True)
class VadEvent:
    kind: str  # "none" | "onset" | "early_pause" | "utterance"
    audio: bytes = b""
    silent_blocks: int = 0


class EnergyVad:
    """Local energy-based voice activity detector with speculative early-pause trigger."""

    def __init__(self, *, local_mode: bool = True, early_lead_blocks: int = 7) -> None:
        self.pause_blocks = LOCAL_PAUSE_BLOCKS if local_mode else REMOTE_PAUSE_BLOCKS
        self.early_trigger_blocks = max(1, self.pause_blocks - early_lead_blocks)  # 120 ms into local pause
        self._preroll: deque[bytes] = deque(maxlen=PREROLL_BLOCKS)
        self._buffer: list[bytes] = []
        self._in_speech = False
        self._loud_run = 0
        self._silent_run = 0

    def reset(self) -> None:
        self._preroll.clear()
        self._buffer.clear()
        self._in_speech = False
        self._loud_run = 0
        self._silent_run = 0

    def push_frame(self, pcm_int16: bytes) -> VadEvent:
        loud = frame_rms_sq(pcm_int16) > RMS_THRESHOLD_SQ
        if not self._in_speech:
            self._preroll.append(pcm_int16)
            if loud:
                self._loud_run += 1
                if self._loud_run >= ONSET_BLOCKS:
                    self._in_speech = True
                    self._buffer = list(self._preroll)
                    self._preroll.clear()
                    self._silent_run = 0
                    return VadEvent(kind="onset")
            else:
                self._loud_run = 0
            return VadEvent(kind="none")

        self._buffer.append(pcm_int16)
        if loud:
            self._silent_run = 0
        else:
            self._silent_run += 1

        if len(self._buffer) >= HARD_CAP_BLOCKS:
            audio = b"".join(self._buffer)
            self.reset()
            return VadEvent(kind="utterance", audio=audio)

        if self._silent_run == self.early_trigger_blocks:
            return VadEvent(kind="early_pause", audio=b"".join(self._buffer), silent_blocks=self._silent_run)

        if self._silent_run >= self.pause_blocks:
            audio = b"".join(self._buffer)
            self.reset()
            return VadEvent(kind="utterance", audio=audio, silent_blocks=self.pause_blocks)

        return VadEvent(kind="none", silent_blocks=self._silent_run)
