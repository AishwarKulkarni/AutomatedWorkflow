"""Temporary Numbered Controls registry (max 48, 20 s TTL, consume-before-review)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Sequence

from drivers.base import UiaControl

MAX_NUMBERED_CONTROLS = 48
NUMBERS_TTL_S = 20.0


@dataclass(frozen=True)
class NumberedControlEntry:
    number: int
    control: UiaControl


class NumberedControls:
    """Stores numbered foreground controls locally and enforces consume-before-review."""

    def __init__(
        self,
        *,
        ttl_s: float = NUMBERS_TTL_S,
        max_items: int = MAX_NUMBERED_CONTROLS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._ttl_s = ttl_s
        self._max_items = max_items
        self._clock = clock or time.monotonic
        self._entries: dict[int, UiaControl] = {}
        self._expires_at: float = 0.0

    def show(self, controls: Sequence[UiaControl]) -> list[NumberedControlEntry]:
        self._entries.clear()
        items: list[NumberedControlEntry] = []
        for idx, ctrl in enumerate(controls[: self._max_items], start=1):
            self._entries[idx] = ctrl
            items.append(NumberedControlEntry(number=idx, control=ctrl))
        self._expires_at = self._clock() + self._ttl_s if items else 0.0
        return items

    def is_active(self) -> bool:
        if not self._entries:
            return False
        if self._clock() > self._expires_at:
            self.clear()
            return False
        return True

    def current(self) -> list[NumberedControlEntry]:
        if not self.is_active():
            return []
        return [NumberedControlEntry(number=n, control=c) for n, c in sorted(self._entries.items())]

    def consume_for_review(self, number: int) -> UiaControl | None:
        """Consume the entire active list immediately BEFORE opening the Approval Sheet."""
        if not self.is_active():
            return None
        target = self._entries.get(int(number))
        # Always clear so stale numbers can never be double-clicked or replayed.
        self.clear()
        return target

    def clear(self) -> None:
        self._entries.clear()
        self._expires_at = 0.0
