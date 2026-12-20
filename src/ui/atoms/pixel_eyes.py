"""Atom: Cozmo-style glowing cyan OLED pixel eyes widget."""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from enum import Enum

from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtGui import QColor, QCursor, QPaintEvent, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from ui.tokens import (
    AGENT_EYE_COLOR_MAP,
    EYES_COLOR,
    EYES_DONE_REVERT_MS,
    EYES_ERROR_REVERT_MS,
    EYES_SIZE,
)


class EyeExpression(str, Enum):
    """Expressive eye states inspired by Cozmo's OLED face."""

    NEUTRAL = "neutral"
    BLINK = "blink"
    HAPPY = "happy"
    GLEE = "glee"
    SAD = "sad"
    WORRIED = "worried"
    FOCUSED = "focused"
    ANNOYED = "annoyed"
    SURPRISED = "surprised"
    SKEPTIC = "skeptic"
    BORED = "bored"
    UNIMPRESSED = "unimpressed"
    SLEEPY = "sleepy"
    SUSPICIOUS = "suspicious"
    SQUINT = "squint"
    ANGRY = "angry"
    FURIOUS = "furious"
    SCARED = "scared"
    AWE = "awe"
    CONFUSED = "confused"


@dataclass(frozen=True)
class EyeShape:
    """Continuous geometric parameters for a single expressive pixel eye."""

    w: float = 1.0
    h: float = 1.0
    dx: float = 0.0
    dy: float = 0.0
    radius: float = 0.38
    top_inner: float = 0.0
    top_outer: float = 0.0
    bot_inner: float = 0.0
    bot_outer: float = 0.0
    arch: float = 0.0

    def lerp(self, target: EyeShape, t: float) -> EyeShape:
        """Linearly interpolate toward `target` by factor `t` in [0, 1]."""
        inv = 1.0 - t
        return EyeShape(
            w=self.w * inv + target.w * t,
            h=self.h * inv + target.h * t,
            dx=self.dx * inv + target.dx * t,
            dy=self.dy * inv + target.dy * t,
            radius=self.radius * inv + target.radius * t,
            top_inner=self.top_inner * inv + target.top_inner * t,
            top_outer=self.top_outer * inv + target.top_outer * t,
            bot_inner=self.bot_inner * inv + target.bot_inner * t,
            bot_outer=self.bot_outer * inv + target.bot_outer * t,
            arch=self.arch * inv + target.arch * t,
        )

    def distance_to(self, other: EyeShape) -> float:
        return max(
            abs(self.w - other.w),
            abs(self.h - other.h),
            abs(self.dx - other.dx) * 0.1,
            abs(self.dy - other.dy) * 0.1,
            abs(self.radius - other.radius),
            abs(self.top_inner - other.top_inner),
            abs(self.top_outer - other.top_outer),
            abs(self.bot_inner - other.bot_inner),
            abs(self.bot_outer - other.bot_outer),
            abs(self.arch - other.arch),
        )


EyePair = tuple[EyeShape, EyeShape]


def _sym(shape: EyeShape) -> EyePair:
    return (shape, shape)


EXPRESSION_PRESETS: dict[EyeExpression, EyePair] = {
    EyeExpression.NEUTRAL: _sym(EyeShape(w=1.0, h=1.0, radius=0.38)),
    EyeExpression.BLINK: _sym(EyeShape(w=1.06, h=0.13, radius=0.5)),
    EyeExpression.HAPPY: _sym(
        EyeShape(w=1.12, h=0.90, radius=0.42, top_inner=0.36, top_outer=0.36, arch=0.88)
    ),
    EyeExpression.GLEE: _sym(
        EyeShape(w=1.20, h=0.96, dy=-0.4, radius=0.44, top_inner=0.38, top_outer=0.38, arch=1.0)
    ),
    EyeExpression.SAD: _sym(
        EyeShape(w=0.98, h=0.86, dy=1.2, radius=0.36, top_inner=0.04, top_outer=0.42)
    ),
    EyeExpression.WORRIED: _sym(
        EyeShape(w=0.98, h=0.98, dy=-0.3, radius=0.38, top_inner=0.04, top_outer=0.36)
    ),
    EyeExpression.FOCUSED: _sym(
        EyeShape(w=1.04, h=0.78, radius=0.34, top_inner=0.24, top_outer=0.06)
    ),
    EyeExpression.ANNOYED: _sym(
        EyeShape(w=1.02, h=0.84, dy=0.6, radius=0.32, top_inner=0.48, top_outer=0.34)
    ),
    EyeExpression.SURPRISED: _sym(EyeShape(w=1.16, h=1.18, radius=0.42)),
    EyeExpression.SKEPTIC: (
        EyeShape(w=0.96, h=0.78, dy=0.5, radius=0.34, top_inner=0.30, top_outer=0.38),
        EyeShape(w=1.08, h=1.06, dy=-0.8, radius=0.40),
    ),
    EyeExpression.BORED: _sym(
        EyeShape(w=1.02, h=0.76, dy=1.0, radius=0.32, top_inner=0.46, top_outer=0.52)
    ),
    EyeExpression.UNIMPRESSED: _sym(
        EyeShape(w=1.04, h=0.86, dy=0.6, radius=0.28, top_inner=0.54, top_outer=0.54)
    ),
    EyeExpression.SLEEPY: _sym(
        EyeShape(w=1.04, h=0.28, dy=1.4, radius=0.44, top_inner=0.14, top_outer=0.26)
    ),
    EyeExpression.SUSPICIOUS: _sym(
        EyeShape(w=1.04, h=0.54, dx=2.5, radius=0.34, top_inner=0.22, top_outer=0.22)
    ),
    EyeExpression.SQUINT: _sym(EyeShape(w=1.08, h=0.34, radius=0.42)),
    EyeExpression.ANGRY: _sym(
        EyeShape(w=1.02, h=0.76, radius=0.30, top_inner=0.46, top_outer=0.05)
    ),
    EyeExpression.FURIOUS: _sym(
        EyeShape(w=1.06, h=0.74, radius=0.28, top_inner=0.54, top_outer=0.04, bot_inner=0.10)
    ),
    EyeExpression.SCARED: _sym(
        EyeShape(w=1.08, h=1.16, dy=-0.4, radius=0.40, top_inner=0.04, top_outer=0.30)
    ),
    EyeExpression.AWE: _sym(EyeShape(w=1.22, h=1.24, radius=0.44)),
    EyeExpression.CONFUSED: (
        EyeShape(w=1.06, h=1.10, dy=-1.0, radius=0.40, top_inner=0.04, top_outer=0.26),
        EyeShape(w=0.94, h=0.72, dy=0.9, radius=0.32, top_inner=0.34, top_outer=0.10),
    ),
}

_CONTINUOUS_BEHAVIORS = frozenset(
    {"listen", "think", "scan", "active", "speak", "happy", "confused", "irritated"}
)
_IDLE_SLEEP_TIMEOUT_MS = 45_000

AGENT_EYE_STATES: dict[str, tuple[EyeExpression, str, str]] = {
    "idle": (EyeExpression.NEUTRAL, "idle", AGENT_EYE_COLOR_MAP["idle"]),
    "sleep": (EyeExpression.SLEEPY, "idle", AGENT_EYE_COLOR_MAP["sleep"]),
    "listen": (EyeExpression.SURPRISED, "listen", AGENT_EYE_COLOR_MAP["listen"]),
    "think": (EyeExpression.FOCUSED, "think", AGENT_EYE_COLOR_MAP["think"]),
    "scan": (EyeExpression.FOCUSED, "scan", AGENT_EYE_COLOR_MAP["scan"]),
    "approval": (EyeExpression.FOCUSED, "idle", AGENT_EYE_COLOR_MAP["approval"]),
    "done": (EyeExpression.HAPPY, "happy", AGENT_EYE_COLOR_MAP["done"]),
    "error": (EyeExpression.WORRIED, "confused", AGENT_EYE_COLOR_MAP["error"]),
}


def _unit_vec(a: QPointF, b: QPointF) -> tuple[QPointF, float]:
    dx = b.x() - a.x()
    dy = b.y() - a.y()
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return QPointF(0.0, 0.0), 0.0
    return QPointF(dx / length, dy / length), length


def _build_eye_path(
    cx: float,
    cy: float,
    base_w: float,
    base_h: float,
    shape: EyeShape,
    *,
    is_left: bool,
) -> QPainterPath:
    """Build a smooth rounded polygon/crescent QPainterPath for one eye."""
    ew = max(4.0, base_w * shape.w)
    eh = max(2.2, base_h * shape.h)
    left = cx + shape.dx - ew / 2.0
    right = cx + shape.dx + ew / 2.0
    top = cy + shape.dy - eh / 2.0
    bottom = cy + shape.dy + eh / 2.0

    top_l = shape.top_outer if is_left else shape.top_inner
    top_r = shape.top_inner if is_left else shape.top_outer
    bot_l = shape.bot_outer if is_left else shape.bot_inner
    bot_r = shape.bot_inner if is_left else shape.bot_outer

    tl = QPointF(left, top + top_l * eh)
    tr = QPointF(right, top + top_r * eh)
    br = QPointF(right, bottom - bot_r * eh)
    bl = QPointF(left, bottom - bot_l * eh)

    corners = [tl, tr, br, bl]
    r = max(0.5, shape.radius * min(ew, eh))

    starts: list[QPointF] = []
    ends: list[QPointF] = []
    for i in range(4):
        prev_pt = corners[(i - 1) % 4]
        curr_pt = corners[i]
        next_pt = corners[(i + 1) % 4]
        u_prev, len_prev = _unit_vec(curr_pt, prev_pt)
        u_next, len_next = _unit_vec(curr_pt, next_pt)
        ri = min(r, 0.44 * len_prev, 0.44 * len_next)
        starts.append(QPointF(curr_pt.x() + u_prev.x() * ri, curr_pt.y() + u_prev.y() * ri))
        ends.append(QPointF(curr_pt.x() + u_next.x() * ri, curr_pt.y() + u_next.y() * ri))

    path = QPainterPath()
    if shape.arch > 0.01:
        # Smooth upward crescent arch (Cozmo Happy/Glee) without corner kinks
        arch_top = top + (top_l + top_r) * 0.5 * eh
        top_peak = top - shape.arch * eh * 0.42
        bot_y = bottom - (bot_l + bot_r) * 0.5 * eh
        bot_peak = bottom - shape.arch * eh * 0.88
        tip_r = max(1.5, min(ew * 0.16, eh * 0.22))

        path.moveTo(left, arch_top)
        path.quadTo((left + right) / 2.0, top_peak, right, arch_top)
        path.quadTo(right + tip_r * 0.2, (arch_top + bot_y) / 2.0, right - tip_r * 0.35, bot_y)
        path.quadTo((left + right) / 2.0, bot_peak, left + tip_r * 0.35, bot_y)
        path.quadTo(left - tip_r * 0.2, (arch_top + bot_y) / 2.0, left, arch_top)
        path.closeSubpath()
        return path

    path.moveTo(starts[0])
    # TL corner
    path.quadTo(corners[0], ends[0])
    # Top edge
    path.lineTo(starts[1])
    # TR corner
    path.quadTo(corners[1], ends[1])
    # Right edge
    path.lineTo(starts[2])
    # BR corner
    path.quadTo(corners[2], ends[2])
    # Bottom edge
    path.lineTo(starts[3])
    # BL corner
    path.quadTo(corners[3], ends[3])
    path.closeSubpath()
    return path


class PixelEyesWidget(QWidget):
    """Animated Cozmo-style glowing cyan OLED pixel eyes for the collapsed Notch."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(*EYES_SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet("background: transparent; border: none;")
        self._color = QColor(EYES_COLOR)
        self._agent_state = "idle"
        self._reduced_motion = False
        self._expression = EyeExpression.NEUTRAL
        self._behavior = "idle"
        self._reaction_expression: EyeExpression | None = None
        self._reaction_behavior: str | None = None
        self._active = True
        self._sleeping = False
        self._falling_asleep = False

        preset = EXPRESSION_PRESETS[EyeExpression.NEUTRAL]
        self._current_pair: list[EyeShape] = [preset[0], preset[1]]
        self._target_pair: EyePair = preset

        self._phase = 0.0
        self._cur_gaze_dx = 0.0
        self._cur_gaze_dy = 0.0
        self._target_gaze_dx = 0.0
        self._target_gaze_dy = 0.0
        self._gaze_mode = "auto"  # "auto" | "mouse" | "target"
        self._last_cursor_pos: tuple[int, int] | None = None
        self._mouse_cooldown_until = 0.0
        self._cursor_moves: list[tuple[float, float, float]] = []
        self._poke_times: list[float] = []
        self._blinking = False
        self._blink_phase = 0.0
        self._blink_speed = 0.22
        self._glow_boost = 0.0

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._tick_animation)

        self._blink_timer = QTimer(self)
        self._blink_timer.setSingleShot(True)
        self._blink_timer.timeout.connect(self.trigger_blink)

        self._idle_gaze_timer = QTimer(self)
        self._idle_gaze_timer.setSingleShot(True)
        self._idle_gaze_timer.timeout.connect(self._step_idle_gaze)

        self._gaze_hold_timer = QTimer(self)
        self._gaze_hold_timer.setSingleShot(True)
        self._gaze_hold_timer.timeout.connect(self._release_gaze_hold)

        self._reaction_timer = QTimer(self)
        self._reaction_timer.setSingleShot(True)
        self._reaction_timer.timeout.connect(self._clear_reaction)

        self._cursor_poll_timer = QTimer(self)
        self._cursor_poll_timer.setInterval(120)
        self._cursor_poll_timer.timeout.connect(self._poll_cursor)

        self._sleep_timer = QTimer(self)
        self._sleep_timer.setSingleShot(True)
        self._sleep_timer.timeout.connect(self._begin_sleep_sequence)

        self._state_revert_timer = QTimer(self)
        self._state_revert_timer.setSingleShot(True)
        self._state_revert_timer.timeout.connect(lambda: self.set_agent_state("idle"))

        self._schedule_next_blink()
        self._schedule_idle_gaze()
        self._schedule_sleep_timer()
        self._cursor_poll_timer.start()

    @property
    def expression(self) -> EyeExpression:
        return self._reaction_expression if self._reaction_expression is not None else self._expression

    @property
    def behavior(self) -> str:
        return self._reaction_behavior if self._reaction_behavior is not None else self._behavior

    @property
    def is_idle(self) -> bool:
        return self._behavior == "idle"

    @property
    def is_sleeping(self) -> bool:
        return self._sleeping and self._reaction_expression is None

    @property
    def is_falling_asleep(self) -> bool:
        return self._falling_asleep

    @property
    def agent_state(self) -> str:
        return self._agent_state

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        if self._reduced_motion:
            self._anim_timer.stop()
            self._current_pair = [self._target_pair[0], self._target_pair[1]]
            self._cur_gaze_dx = self._target_gaze_dx
            self._cur_gaze_dy = self._target_gaze_dy
        elif self._active and self._needs_animation_tick():
            self._ensure_anim_timer()
        self.update()

    def set_agent_state(self, state: str, *, animate: bool = True) -> None:
        """Map high-level agent state to expression, behavior, and OLED tint."""
        key = state if state in AGENT_EYE_STATES else "idle"
        expr, behavior, color = AGENT_EYE_STATES[key]
        self._agent_state = key
        self._state_revert_timer.stop()
        self.set_color(color)
        use_anim = animate and not self._reduced_motion
        self.set_state(expr, behavior, animate=use_anim)
        if key == "done":
            self._state_revert_timer.start(EYES_DONE_REVERT_MS)
        elif key == "error":
            self._state_revert_timer.start(EYES_ERROR_REVERT_MS)

    def set_color(self, color: str | QColor) -> None:
        self._color = QColor(color)
        self.update()

    def set_active(self, active: bool) -> None:
        """Pause background timers when collapsed pill is hidden (expanded mode)."""
        self._active = active
        if not active:
            self._anim_timer.stop()
            self._blink_timer.stop()
            self._idle_gaze_timer.stop()
            self._gaze_hold_timer.stop()
            self._reaction_timer.stop()
            self._cursor_poll_timer.stop()
            self._sleep_timer.stop()
            self._state_revert_timer.stop()
            return
        self._schedule_next_blink()
        if self._behavior == "idle":
            self._schedule_idle_gaze()
            self._schedule_sleep_timer()
            if not self._cursor_poll_timer.isActive():
                self._cursor_poll_timer.start()
        if self._needs_animation_tick():
            self._ensure_anim_timer()
        self.update()

    def set_state(
        self,
        expression: EyeExpression,
        behavior: str = "idle",
        *,
        animate: bool = True,
    ) -> None:
        """Set target facial expression and behavioral animation mode."""
        changed = (expression != self._expression) or (behavior != self._behavior)
        self._expression = expression
        self._behavior = behavior
        self._sleeping = expression == EyeExpression.SLEEPY
        self._falling_asleep = False
        if not self._blinking:
            self._blink_speed = 0.22

        if behavior != "idle":
            self._reaction_timer.stop()
            self._reaction_expression = None
            self._reaction_behavior = None
            self._poke_times.clear()
            self._cursor_moves.clear()
            self._gaze_mode = "auto"
            self._target_gaze_dx = 0.0
            self._target_gaze_dy = 0.0
            self._gaze_hold_timer.stop()
            self._idle_gaze_timer.stop()
            self._cursor_poll_timer.stop()
            self._sleep_timer.stop()
        elif self._active:
            if changed or not self._sleep_timer.isActive():
                self._schedule_idle_gaze()
                self._schedule_sleep_timer()
            if not self._cursor_poll_timer.isActive():
                self._cursor_poll_timer.start()

        active_expr = self.expression
        self._target_pair = EXPRESSION_PRESETS[active_expr]

        if not animate:
            self._current_pair = [self._target_pair[0], self._target_pair[1]]
            if behavior != "idle":
                self._cur_gaze_dx = 0.0
                self._cur_gaze_dy = 0.0
            self._blinking = False
            self._blink_phase = 0.0
        elif self._active:
            self._ensure_anim_timer()

        if self._active and not self._blink_timer.isActive():
            self._schedule_next_blink()
        self.update()

    def _trigger_reaction(self, expression: EyeExpression, behavior: str, duration_ms: int = 2200) -> None:
        if not self._active or self._behavior != "idle":
            return
        self._wake_from_sleep()
        self._reaction_expression = expression
        self._reaction_behavior = behavior
        self._target_pair = EXPRESSION_PRESETS[expression]
        self._gaze_mode = "auto"
        self._target_gaze_dx = 0.0
        self._target_gaze_dy = 0.0
        self._gaze_hold_timer.stop()
        self._cursor_poll_timer.setInterval(120)
        self._reaction_timer.start(duration_ms)
        self._ensure_anim_timer()
        self.update()

    def _clear_reaction(self) -> None:
        self._reaction_timer.stop()
        if self._reaction_expression is None and self._reaction_behavior is None:
            return
        self._reaction_expression = None
        self._reaction_behavior = None
        self._target_pair = EXPRESSION_PRESETS[self._expression]
        self._ensure_anim_timer()
        if self._active and self._behavior == "idle" and not self._sleeping:
            self._schedule_idle_gaze()
        self.update()

    def poke(self) -> None:
        """React to repeated clicks on the collapsed Notch pill with patient escalation."""
        if not self._active or self._behavior != "idle":
            return
        if self._sleeping or self._falling_asleep:
            self._poke_times.clear()
            self._wake_from_sleep()
            self.trigger_blink()
            return

        now = time.monotonic()
        self._poke_times = [t for t in self._poke_times if (now - t) <= 3.2]
        self._poke_times.append(now)
        self._wake_from_sleep()

        count = len(self._poke_times)
        if count <= 2:
            self.trigger_blink()
            return
        if count == 3:
            self._trigger_reaction(EyeExpression.UNIMPRESSED, "irritated", duration_ms=1800)
        elif count <= 5:
            self._trigger_reaction(EyeExpression.ANNOYED, "irritated", duration_ms=2200)
        elif count <= 7:
            self._trigger_reaction(EyeExpression.ANGRY, "irritated", duration_ms=2400)
        else:
            self._trigger_reaction(EyeExpression.FURIOUS, "irritated", duration_ms=2600)

    def _wake_from_sleep(self) -> None:
        if self._falling_asleep:
            self._falling_asleep = False
            self._blinking = False
            self._blink_phase = 0.0
            self._blink_speed = 0.22
        if self._sleeping or self._expression == EyeExpression.SLEEPY:
            self._sleeping = False
            self._expression = EyeExpression.NEUTRAL
            if self._reaction_expression is None:
                self._target_pair = EXPRESSION_PRESETS[EyeExpression.NEUTRAL]
            self._schedule_idle_gaze()
        elif self._reaction_expression is None:
            self._target_pair = EXPRESSION_PRESETS[self._expression]
        if self._active and self._behavior == "idle":
            self._sleep_timer.start(_IDLE_SLEEP_TIMEOUT_MS)

    def _compute_gaze_for_screen_point(self, global_x: int, global_y: int) -> tuple[float, float]:
        center = self.mapToGlobal(self.rect().center())
        dx_px = float(global_x - center.x())
        dy_px = float(global_y - center.y())
        dx = max(-6.0, min(6.0, (dx_px / 300.0) * 6.0))
        dy = max(-2.2, min(2.2, (dy_px / 260.0) * 2.2))
        return dx, dy

    def look_at_point(
        self,
        global_x: int,
        global_y: int,
        *,
        hold_ms: int = 1800,
        source: str = "target",
    ) -> None:
        """Smoothly aim the eyes toward a global screen coordinate while idle and awake."""
        if not self._active or self._behavior != "idle":
            return
        if self._sleeping or self._falling_asleep or self._reaction_expression is not None:
            return
        if self._active and self._behavior == "idle":
            self._sleep_timer.start(_IDLE_SLEEP_TIMEOUT_MS)
        self._gaze_mode = source
        self._cursor_poll_timer.setInterval(60 if source == "mouse" else 120)
        self._target_gaze_dx, self._target_gaze_dy = self._compute_gaze_for_screen_point(global_x, global_y)
        self._gaze_hold_timer.start(hold_ms)
        self._ensure_anim_timer()

    def _release_gaze_hold(self) -> None:
        if self._gaze_mode == "mouse":
            self._mouse_cooldown_until = time.monotonic() + 4.5
            self._cursor_moves.clear()
        self._gaze_mode = "auto"
        self._cursor_poll_timer.setInterval(120)
        self._target_gaze_dx = 0.0
        self._target_gaze_dy = 0.0
        self._ensure_anim_timer()
        if self._active and self._behavior == "idle" and not self._sleeping:
            self._schedule_idle_gaze()

    def _record_cursor_shake(self, dx: float, dy: float, now: float) -> bool:
        step = math.hypot(dx, dy)
        if step >= 20.0:
            self._cursor_moves.append((now, dx, dy))
        self._cursor_moves = [(ts, vx, vy) for ts, vx, vy in self._cursor_moves if (now - ts) <= 1.8]
        if len(self._cursor_moves) < 7:
            return False
        if (now - self._cursor_moves[0][0]) < 0.65:
            return False

        reversals = 0
        total_dist = 0.0
        for idx, (_ts, vx, vy) in enumerate(self._cursor_moves):
            total_dist += math.hypot(vx, vy)
            if idx > 0:
                _, pvx, pvy = self._cursor_moves[idx - 1]
                if (vx * pvx + vy * pvy) < 0.0:
                    reversals += 1
        return reversals >= 6 and total_dist >= 520.0

    def _poll_cursor(self) -> None:
        if not self._active or self._behavior != "idle":
            return
        if self._sleeping or self._falling_asleep:
            return
        pos = QCursor.pos()
        pt = (pos.x(), pos.y())
        if self._last_cursor_pos is None:
            self._last_cursor_pos = pt
            return
        dx = float(pt[0] - self._last_cursor_pos[0])
        dy = float(pt[1] - self._last_cursor_pos[1])
        moved = math.hypot(dx, dy)
        self._last_cursor_pos = pt

        if self._reaction_expression is not None or self._gaze_mode == "target":
            return

        now = time.monotonic()
        if self._gaze_mode == "mouse":
            if self._record_cursor_shake(dx, dy, now):
                self._cursor_moves.clear()
                self._mouse_cooldown_until = now + 4.5
                self._trigger_reaction(EyeExpression.CONFUSED, "confused", duration_ms=2400)
                return
            if moved > 4.0:
                self.look_at_point(pt[0], pt[1], hold_ms=2200, source="mouse")
            return

        if moved > 24.0 and now >= self._mouse_cooldown_until:
            self._cursor_moves.clear()
            self.look_at_point(pt[0], pt[1], hold_ms=2400, source="mouse")

    def trigger_blink(self) -> None:
        """Start a quick natural blink cycle if active."""
        if not self._active:
            return
        if self.expression in (EyeExpression.HAPPY, EyeExpression.GLEE, EyeExpression.BLINK):
            self._schedule_next_blink()
            return
        self._blinking = True
        self._blink_phase = 0.0
        self._blink_speed = 0.22
        self._ensure_anim_timer()
        self._schedule_next_blink()

    def _begin_sleep_sequence(self) -> None:
        """Blink slowly with heavy eyelids before settling into SLEEPY idle."""
        if not self._active or self._behavior != "idle" or self._sleeping:
            return
        self._falling_asleep = True
        self._gaze_mode = "auto"
        self._target_gaze_dx = 0.0
        self._target_gaze_dy = 0.0
        self._gaze_hold_timer.stop()
        self._idle_gaze_timer.stop()
        self._target_pair = EXPRESSION_PRESETS[EyeExpression.BORED]
        self._blinking = True
        self._blink_phase = 0.0
        self._blink_speed = 0.055
        self._ensure_anim_timer()

    def _enter_sleepy_idle(self) -> None:
        if not self._active or self._behavior != "idle":
            return
        self._falling_asleep = False
        self._sleeping = True
        self._expression = EyeExpression.SLEEPY
        self._target_pair = EXPRESSION_PRESETS[EyeExpression.SLEEPY]
        self._gaze_mode = "auto"
        self._target_gaze_dx = 0.0
        self._target_gaze_dy = 0.0
        self._gaze_hold_timer.stop()
        self._ensure_anim_timer()

    def _step_idle_gaze(self) -> None:
        if not self._active or self._behavior != "idle" or self._sleeping:
            return
        if self._gaze_mode == "auto":
            choices = [
                (-5.5, 0.0),
                (5.5, 0.0),
                (-4.0, -0.9),
                (4.0, -0.9),
                (0.0, 0.0),
            ]
            current = (round(self._target_gaze_dx, 1), round(self._target_gaze_dy, 1))
            options = [c for c in choices if c != current] or choices
            self._target_gaze_dx, self._target_gaze_dy = random.choice(options)
            self._ensure_anim_timer()
        self._schedule_idle_gaze()

    def _schedule_next_blink(self) -> None:
        if not self._active:
            return
        delay = random.randint(3600, 6200) if self._sleeping else random.randint(2400, 5000)
        self._blink_timer.start(delay)

    def _schedule_idle_gaze(self) -> None:
        if not self._active or self._behavior != "idle" or self._sleeping:
            return
        self._idle_gaze_timer.start(random.randint(2200, 4200))

    def _schedule_sleep_timer(self) -> None:
        if not self._active or self._behavior != "idle" or self._sleeping:
            return
        self._sleep_timer.start(_IDLE_SLEEP_TIMEOUT_MS)

    def _ensure_anim_timer(self) -> None:
        if self._active and not self._reduced_motion and not self._anim_timer.isActive():
            self._anim_timer.start(16)

    def _needs_animation_tick(self) -> bool:
        if self._blinking or self.behavior in _CONTINUOUS_BEHAVIORS:
            return True
        if abs(self._cur_gaze_dx - self._target_gaze_dx) > 0.03:
            return True
        if abs(self._cur_gaze_dy - self._target_gaze_dy) > 0.03:
            return True
        if self._current_pair[0].distance_to(self._target_pair[0]) > 0.005:
            return True
        if self._current_pair[1].distance_to(self._target_pair[1]) > 0.005:
            return True
        return False

    def _tick_animation(self) -> None:
        self._phase += 0.045
        for idx in (0, 1):
            self._current_pair[idx] = self._current_pair[idx].lerp(self._target_pair[idx], 0.24)
        self._cur_gaze_dx = self._cur_gaze_dx * 0.82 + self._target_gaze_dx * 0.18
        self._cur_gaze_dy = self._cur_gaze_dy * 0.82 + self._target_gaze_dy * 0.18

        if self._blinking:
            self._blink_phase += self._blink_speed
            if self._blink_phase >= 1.0:
                self._blinking = False
                self._blink_phase = 0.0
                self._blink_speed = 0.22
                if self._falling_asleep:
                    self._enter_sleepy_idle()

        if not self._needs_animation_tick():
            self._current_pair = [self._target_pair[0], self._target_pair[1]]
            self._cur_gaze_dx = self._target_gaze_dx
            self._cur_gaze_dy = self._target_gaze_dy
            self._anim_timer.stop()

        self.update()

    def _effective_shape(self, idx: int) -> EyeShape:
        s = self._current_pair[idx]
        active_behavior = self.behavior
        dx = s.dx + (self._cur_gaze_dx if active_behavior == "idle" and not self._sleeping else 0.0)
        dy = s.dy + (self._cur_gaze_dy if active_behavior == "idle" and not self._sleeping else 0.0)
        w = s.w
        h = s.h

        if active_behavior == "listen":
            pulse = math.sin(self._phase * 4.5) * 0.05
            w += pulse
            h += pulse
        elif active_behavior == "think":
            dx += math.sin(self._phase * 1.9) * 2.4
            dy -= 0.6
        elif active_behavior == "scan":
            dx += math.sin(self._phase * 3.1) * 4.0
        elif active_behavior == "active":
            dx += math.sin(self._phase * 2.4) * 1.6
        elif active_behavior == "speak":
            wave_offset = 0.0 if idx == 0 else math.pi
            dy += math.sin(self._phase * 4.5 + wave_offset) * 0.55
        elif active_behavior == "happy":
            dy -= abs(math.sin(self._phase * 4.5)) * 1.2
        elif active_behavior == "confused":
            dx += math.sin(self._phase * 5.2 + (0.0 if idx == 0 else 1.2)) * 1.4
            dy += math.cos(self._phase * 4.4 + (0.0 if idx == 0 else 1.6)) * 1.0
        elif active_behavior == "irritated":
            dx += math.sin(self._phase * 14.0) * 0.7

        if self._blinking:
            # Smooth sin-bell close -> open blink
            closure = math.sin(self._blink_phase * math.pi)
            h = max(0.13, h * (1.0 - 0.87 * closure))
            w = w * (1.0 + 0.06 * closure)

        return EyeShape(
            w=w,
            h=h,
            dx=dx,
            dy=dy,
            radius=s.radius,
            top_inner=s.top_inner,
            top_outer=s.top_outer,
            bot_inner=s.bot_inner,
            bot_outer=s.bot_outer,
            arch=s.arch,
        )

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pixmap = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)

        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        eye_offset = 14.5
        base_w = 18.5
        base_h = 16.5

        left_shape = self._effective_shape(0)
        right_shape = self._effective_shape(1)

        left_path = _build_eye_path(cx - eye_offset, cy, base_w, base_h, left_shape, is_left=True)
        right_path = _build_eye_path(cx + eye_offset, cy, base_w, base_h, right_shape, is_left=False)

        base_color = QColor(self._color)
        if self.is_sleeping:
            base_color.setAlpha(180)

        # Soft Cozmo OLED cyan outer bloom
        for stroke_w, alpha in ((5.0, 36), (2.4, 72)):
            glow = QColor(base_color)
            glow.setAlpha(alpha)
            p.setPen(QPen(glow, stroke_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(left_path)
            p.drawPath(right_path)

        # Crisp glowing eye core
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(base_color)
        p.drawPath(left_path)
        p.drawPath(right_path)

        # Subtle OLED pixel-matrix grid masked strictly over the cyan eyes
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        grid_pen = QPen(QColor(0, 0, 0, 48), 0.75)
        p.setPen(grid_pen)
        step = 3.0
        x = step
        while x < self.width():
            p.drawLine(QPointF(x, 0.0), QPointF(x, float(self.height())))
            x += step
        y = step
        while y < self.height():
            p.drawLine(QPointF(0.0, y), QPointF(float(self.width()), y))
            y += step
        p.end()

        painter = QPainter(self)
        painter.drawPixmap(0, 0, pixmap)
