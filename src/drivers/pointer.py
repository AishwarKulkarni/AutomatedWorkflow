"""Virtual Pointer borrow/restore manager with relative hand-delta."""

from __future__ import annotations

import time
from typing import Callable

from drivers.base import OSDriver, Rect

MAX_HAND_DELTA_PX = 200
MOUSE_RELEASE_TIMEOUT_S = 5.0
PIN_SETTLE_S = 0.015


class VirtualPointer:
    """Borrows physical cursor only for the click instant, then restores with hand-delta."""

    def __init__(
        self,
        driver: OSDriver,
        *,
        on_visual_move: Callable[[float | None, float | None], None] | None = None,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        self._driver = driver
        self._on_visual_move = on_visual_move or (lambda _x, _y: None)
        self._clock = clock or time.monotonic
        self._sleep = sleeper or time.sleep

    def execute_at(
        self,
        norm_x: int,
        norm_y: int,
        action_fn: Callable[[], None],
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
    ) -> bool:
        """Wait for mouse release, move/pin/act/restore with relative hand-delta."""
        sw, sh = self._driver.screen_size()
        tx = max(0, min(sw - 1, round((norm_x / 1000.0) * max(1, sw))))
        ty = max(0, min(sh - 1, round((norm_y / 1000.0) * max(1, sh))))

        self._on_visual_move(float(norm_x), float(norm_y))

        deadline = self._clock() + MOUSE_RELEASE_TIMEOUT_S
        while self._driver.poll_user_input().mouse_down:
            if is_cancelled() or self._clock() >= deadline:
                return False
            self._sleep(0.01)

        if is_cancelled():
            return False

        origin_x, origin_y = self._driver.cursor_pos()
        pin_rect = Rect(x=tx, y=ty, w=1, h=1)
        try:
            self._driver.set_cursor_pos(tx, ty)
            self._driver.pin_cursor(pin_rect)
            self._sleep(PIN_SETTLE_S)
            if is_cancelled():
                return False
            post_move_x, post_move_y = self._driver.cursor_pos()
            action_fn()
            return True
        finally:
            self._driver.pin_cursor(None)
            after_x, after_y = self._driver.cursor_pos()
            dx = after_x - post_move_x if "post_move_x" in locals() else 0
            dy = after_y - post_move_y if "post_move_y" in locals() else 0
            if abs(dx) > MAX_HAND_DELTA_PX or abs(dy) > MAX_HAND_DELTA_PX:
                dx, dy = 0, 0
            restored_x = max(0, min(sw - 1, origin_x + dx))
            restored_y = max(0, min(sh - 1, origin_y + dy))
            self._driver.set_cursor_pos(restored_x, restored_y)
