"""Speculative early transcription 120 ms into a pause for fast Local Commands."""

from __future__ import annotations

from typing import Callable

from core.commands import ActionStep
from core.shortcuts import LocalCommands

MAX_EARLY_ATTEMPTS = 2
MAX_EARLY_SECONDS = 3.0


class EarlyTranscriber:
    """Runs at most 2 speculative Whisper passes on clips <= 3 s to fire Local Commands fast."""

    def __init__(
        self,
        transcribe_fn: Callable[[bytes], str],
        local_commands: LocalCommands,
        *,
        sample_rate: int = 16_000,
    ) -> None:
        self._transcribe = transcribe_fn
        self._local = local_commands
        self._max_bytes = int(MAX_EARLY_SECONDS * sample_rate * 2)
        self._attempts = 0
        self._fired = False

    def reset(self) -> None:
        self._attempts = 0
        self._fired = False

    @property
    def already_fired(self) -> bool:
        return self._fired

    def try_early_command(self, pcm_int16: bytes) -> tuple[str, list[ActionStep]] | None:
        """Return (transcript, steps) immediately if a complete Local Command matches."""
        if self._fired or self._attempts >= MAX_EARLY_ATTEMPTS:
            return None
        if len(pcm_int16) == 0 or len(pcm_int16) > self._max_bytes:
            return None
        self._attempts += 1
        text = (self._transcribe(pcm_int16) or "").strip()
        if not text:
            return None
        try:
            steps = self._local.match(text)
        except ValueError:
            return None
        if steps and all(step.action in ("open", "scroll") for step in steps):
            self._fired = True
            return (text, steps)
        return None
