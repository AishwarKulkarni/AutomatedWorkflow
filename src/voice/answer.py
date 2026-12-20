"""Local-only voice approval gate (8 quiet frames, whole-word match, hand-only enforcement)."""

from __future__ import annotations

import re

from core.safety.cost import needs_hand
from voice.vad import RMS_THRESHOLD_SQ, frame_rms_sq

QUIET_FRAMES_REQUIRED = 8

_ALLOW_RE = re.compile(r"\b(?:allow|yes|approve)\b", re.IGNORECASE)
_DENY_RE = re.compile(r"\b(?:no|cancel|stop|deny|reject|don't)\b", re.IGNORECASE)


class VoiceApprovalGate:
    """Routes approval audio strictly through local Whisper after 8 quiet PCM frames."""

    def __init__(self, *, required_quiet_frames: int = QUIET_FRAMES_REQUIRED) -> None:
        self._required_quiet = required_quiet_frames
        self._quiet_seen = 0
        self._armed = False

    def reset(self) -> None:
        self._quiet_seen = 0
        self._armed = False

    @property
    def armed(self) -> bool:
        return self._armed

    def observe_frame(self, pcm_int16: bytes) -> bool:
        """Feed 20 ms PCM frames after Approval Sheet opens; returns True once armed."""
        if self._armed:
            return True
        if frame_rms_sq(pcm_int16) <= RMS_THRESHOLD_SQ:
            self._quiet_seen += 1
            if self._quiet_seen >= self._required_quiet:
                self._armed = True
        else:
            self._quiet_seen = 0
        return self._armed

    def evaluate_transcript(
        self,
        transcript: str,
        *,
        risk: str,
        target_label: str = "",
    ) -> str | None:
        """Return 'allow' | 'deny' | None. Fails closed for pay/delete/run/unknown/unnamed."""
        if not self._armed:
            return None
        cleaned = (transcript or "").strip()
        if not cleaned:
            return None

        # Always permit spoken stop/cancel/no even on hand-only prompts.
        if _DENY_RE.search(cleaned):
            return "deny"

        if _ALLOW_RE.search(cleaned):
            # Refuse ambiguous utterances containing both allow and deny words
            if needs_hand(risk, target_label=target_label):
                return None
            return "allow"
        return None
