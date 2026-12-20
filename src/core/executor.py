"""Safe end-to-end executor for Notch's 14 validated desktop Actions."""

from __future__ import annotations

import base64
import io
import time
import threading
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable

from core.commands import ActionStep, ActionValidationError, validation_reason_code
from core.diagnostics import event
from core.safety import ApprovalRequest, Guard, GuardDecision
from drivers.base import same_window, OSDriver, ScreenFrame, UiaControl, WindowInfo
from core.safety.map import hit_test_control
from drivers.pointer import VirtualPointer

ApprovalCallback = Callable[[ApprovalRequest], tuple[bool, str]]


@dataclass
class ExecutionResult:
    ok: bool
    message: str = ""
    steps_executed: int = 0
    cancelled: bool = False
    marks: list[ActionStep] = field(default_factory=list)


def encode_frame_jpeg_b64(frame: ScreenFrame, *, max_dim: int = 1440, quality: int = 78) -> str:
    """Encode an RGB ScreenFrame to a resized JPEG base64 string (ephemeral in memory)."""
    if frame.width <= 0 or frame.height <= 0 or not frame.rgb:
        return ""
    try:
        from PIL import Image

        img = Image.frombytes("RGB", (frame.width, frame.height), frame.rgb)
        if max(img.width, img.height) > max_dim:
            img.thumbnail((max_dim, max_dim))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


def _copy_region_to_clipboard(frame: ScreenFrame, step: ActionStep) -> bool:
    """Crop normalized screen region and place image onto the system clipboard (no disk write)."""
    if frame.width <= 0 or frame.height <= 0 or not frame.rgb:
        return False
    try:
        from PyQt6.QtGui import QImage
        from PyQt6.QtWidgets import QApplication

        x0 = max(0, min(frame.width - 1, round((min(step.x, step.x2) / 1000.0) * frame.width)))
        y0 = max(0, min(frame.height - 1, round((min(step.y, step.y2) / 1000.0) * frame.height)))
        x1 = max(x0 + 1, min(frame.width, round((max(step.x, step.x2) / 1000.0) * frame.width)))
        y1 = max(y0 + 1, min(frame.height, round((max(step.y, step.y2) / 1000.0) * frame.height)))
        img = QImage(frame.rgb, frame.width, frame.height, frame.width * 3, QImage.Format.Format_RGB888)
        cropped = img.copy(x0, y0, x1 - x0, y1 - y0)
        cb = QApplication.clipboard()
        if cb is None:
            return False
        cb.setImage(cropped)
        return True
    except Exception:
        return False


def _record_silent_clip(driver, duration_s, is_cancelled):
    from core.video import record_video
    return record_video(driver, duration_s, is_cancelled)


class ActionExecutor:
    """Validates and executes Action batches through OSDriver + VirtualPointer + Guard."""

    def __init__(
        self,
        driver: OSDriver,
        guard: Guard,
        *,
        on_approval: ApprovalCallback | None = None,
        on_marks: Callable[[list[ActionStep]], None] | None = None,
        on_pointer: Callable[[float | None, float | None], None] | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._input_lock = threading.Lock()
        self._task_id = None
        self.slow_actions = lambda: False
        self._driver = driver
        self._guard = guard
        self._on_approval = on_approval
        self._on_marks = on_marks or (lambda _m: None)
        self._on_pointer = on_pointer or (lambda _x, _y: None)
        self._sleep = sleeper
        self._pointer = VirtualPointer(driver, on_visual_move=self._on_pointer, sleeper=sleeper)

    def execute_batch(
        self,
        raw_steps: list[dict] | list[ActionStep],
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
        target_label: str = "",
        is_numbered_control: bool = False,
        is_sensitive_workflow: bool = False,
        observation: tuple[WindowInfo, ScreenFrame, tuple[UiaControl, ...]] | None = None,
        task_id: int | None = None,
    ) -> ExecutionResult:
        with self._input_lock:
            event("actions", "batch_start", count=len(raw_steps), observed=observation is not None)
            if is_cancelled():
                event("actions", "batch_cancelled_before_start")
                return ExecutionResult(False, "Task stopped.", cancelled=True)
            if task_id is not None and task_id != self._task_id:
                self._guard.start_task()
                self._task_id = task_id
            try:
                result = self._execute(raw_steps, is_cancelled, target_label, is_numbered_control,
                                       is_sensitive_workflow, observation)
            except Exception:
                event("actions", "batch_exception")
                raise
            event("actions", "batch_end", ok=result.ok, cancelled=result.cancelled,
                  executed=result.steps_executed)
            return result

    def _execute(self, raw_steps, is_cancelled, target_label, is_numbered_control,
                 is_sensitive_workflow, observation) -> ExecutionResult:
        """Validate ALL steps first, then execute each step with live focus/patch/cancel checks."""
        if not raw_steps:
            return ExecutionResult(ok=False, message="Empty action batch.")

        # ACT-1: Validate entire batch before step 1 executes
        try:
            steps = self._guard.validate_action_batch([
                asdict(step) if isinstance(step, ActionStep) else step for step in raw_steps
            ])
        except (ActionValidationError, OverflowError, ValueError) as exc:
            event("actions", "batch_validation_blocked", reason=validation_reason_code(exc),
                  step=getattr(exc, "step_index", 0))
            return ExecutionResult(ok=False, message=f"Blocked invalid action batch: {exc}")

        baseline = observation[0] if observation else self._driver.foreground_window()
        click_actions = {"click", "double_click", "right_click"}
        initial_frame = observation[1] if observation else None
        if initial_frame is None and any(step.action in click_actions for step in steps):
            initial_frame = self._driver.capture_screen()

        def interrupted():
            state = self._driver.poll_user_input()
            return (is_cancelled() or state.key_down or state.mouse_down
                    or not same_window(self._driver.foreground_window(), baseline))


        executed = 0
        marks: list[ActionStep] = []

        try:
            for step in steps:
                event("actions", "step_start", action=step.action, index=executed + 1)
                if interrupted():
                    return ExecutionResult(ok=False, message="Task stopped or foreground changed.", steps_executed=executed, cancelled=True)

                if self.slow_actions() and step.action not in ("label", "box", "line", "wait"):
                    for _ in range(5):
                        self._sleep(0.05)
                        if interrupted():
                            return ExecutionResult(False, "Task stopped before input.", executed, True)

                # Overlay marks never need approval or OS input
                if step.action in ("label", "box", "line"):
                    marks.append(step)
                    self._on_marks(list(marks))
                    executed += 1
                    continue

                if step.action == "wait":
                    remaining = step.wait_ms / 1000.0
                    while remaining > 0:
                        if interrupted():
                            return ExecutionResult(ok=False, message="Task stopped.", steps_executed=executed, cancelled=True)
                        chunk = min(0.05, remaining)
                        self._sleep(chunk)
                        remaining -= chunk
                    if interrupted():
                        return ExecutionResult(False, "Task stopped during wait.", executed, True)
                    executed += 1
                    continue

                if observation:
                    if not observation[1].rgb or self._driver.capture_screen() != observation[1] or interrupted():
                        return ExecutionResult(False, "The observed screen changed. Task stopped.", executed)

                if step.action == "open":
                    res = self._driver.open_target(step.target)
                    if not res.ok:
                        return ExecutionResult(ok=False, message=res.error or f"Could not open '{step.target}'.", steps_executed=executed)
                    executed += 1
                    continue

                if step.action == "scroll":
                    self._driver.mouse_scroll(step.dy)
                    executed += 1
                    continue

                if step.action == "move":
                    sw, sh = self._driver.screen_size()
                    tx = max(0, min(sw - 1, round((step.x / 1000.0) * max(1, sw))))
                    ty = max(0, min(sh - 1, round((step.y / 1000.0) * max(1, sh))))
                    self._on_pointer(float(step.x), float(step.y))
                    self._driver.mouse_move(tx, ty)
                    executed += 1
                    continue

                # Actions touching foreground window / clipboard / screen recording
                win = self._driver.foreground_window()
                if step.action in click_actions and (not initial_frame or not initial_frame.rgb):
                    return ExecutionResult(False, "Click target could not be observed.", executed)
                observed_control = None
                if observation and step.action in click_actions:
                    observed_control = hit_test_control(observation[2], step.x, step.y)
                step_label = (observed_control.name if observed_control else "") if observation else target_label
                snapshot = self._guard.capture_focus(self._driver, step, frame=initial_frame)
                snapshot = replace(snapshot, hwnd=baseline.hwnd, pid=baseline.pid, exe_path=baseline.exe_path)

                def verify():
                    current_id = None
                    if step.control_id or (observation and step.action in click_actions):
                        target = hit_test_control(self._driver.list_controls(baseline.hwnd), step.x, step.y)
                        if observation and target != observed_control:
                            return GuardDecision(False, "Target control changed before input.")
                        current_id = target.control_id if target else ""
                    return self._guard.verify_before_input(self._driver, step, snapshot,
                                                           is_cancelled=interrupted, current_control_id=current_id)

                must_ask, risk = self._guard.needs_review(
                    step,
                    exe_name=win.exe_name,
                    target_label=step_label,
                    is_numbered_control=is_numbered_control,
                    is_sensitive_workflow=is_sensitive_workflow,
                )

                if must_ask:
                    event("actions", "approval_requested", action=step.action, risk=risk)
                    if self._on_approval is None:
                        return ExecutionResult(ok=False, message="Approval required but no approval window is available.", steps_executed=executed)
                    req = self._guard.make_approval_request(
                        step,
                        risk=risk,
                        exe_name=win.exe_name,
                        target_label=step_label,
                    )
                    approved, source = self._on_approval(req)
                    decision: GuardDecision = self._guard.consume_approval_decision(req, approved=approved, source=source)
                    event("actions", "approval_resolved", approved=decision.ok, source=source)
                    if not decision.ok:
                        return ExecutionResult(ok=False, message=decision.reason, steps_executed=executed)

                # ACT-2: Recheck cancellation, user takeover, focus, target identity, and pixel patch right before input
                if observation and self._driver.capture_screen() != observation[1]:
                    return ExecutionResult(False, "Screen changed before input.", executed)
                check = verify()
                if not check.ok:
                    event("actions", "pre_input_blocked", action=step.action)
                    self._guard.mark_failed(step, snapshot)
                    return ExecutionResult(ok=False, message=check.reason, steps_executed=executed, cancelled=is_cancelled())

                if step.action in ("click", "double_click", "right_click"):
                    if step.control_id:
                        inv = self._driver.invoke_control(step.control_id)
                        if inv.ok:
                            executed += 1
                            if observation and self._driver.capture_screen() == observation[1]:
                                return ExecutionResult(False, "No visible change after input. Task stopped.", executed)
                            continue
                        if inv.ambiguous:
                            # ACT-3: NEVER fall back to coordinate click after ambiguous timeout!
                            self._guard.mark_failed(step, snapshot)
                            return ExecutionResult(ok=False, message=inv.error or "Control action timed out; not retried.", steps_executed=executed)
                        if is_sensitive_workflow or target_label:
                            return ExecutionResult(False, "The named control could not be invoked.", executed)
                    button = "right" if step.action == "right_click" else "left"
                    clicks = 2 if step.action == "double_click" else 1
                    ok = self._pointer.execute_at(
                        step.x,
                        step.y,
                        lambda b=button, c=clicks: self._driver.mouse_click(button=b, clicks=c),
                        is_cancelled=lambda: not verify().ok,
                    )
                    if not ok:
                        return ExecutionResult(ok=False, message="Task stopped.", steps_executed=executed, cancelled=True)
                    executed += 1
                elif step.action == "press":
                    self._driver.send_key_chord(step.modifiers, step.key)
                    executed += 1
                elif step.action == "type":
                    for character in step.text:
                        if not verify().ok:
                            return ExecutionResult(False, "Typing interrupted.", executed, True)
                        self._driver.type_text(character)
                        self._guard.record_typed_chunk(character)
                    executed += 1
                elif step.action == "copy_region":
                    frame = self._driver.capture_screen()
                    if not _copy_region_to_clipboard(frame, step):
                        return ExecutionResult(ok=False, message="Could not copy screen region.", steps_executed=executed)
                    executed += 1
                elif step.action == "record":
                    ok, msg = _record_silent_clip(self._driver, step.duration_s, interrupted)
                    if not ok:
                        return ExecutionResult(ok=False, message=msg, steps_executed=executed)
                    executed += 1
                    return ExecutionResult(ok=True, message=msg, steps_executed=executed, marks=marks)

                if observation and step.action in ("click", "right_click", "double_click", "type", "press"):
                    if self._driver.capture_screen() == observation[1]:
                        return ExecutionResult(False, "No visible change after input. Task stopped.", executed)

            return ExecutionResult(ok=True, steps_executed=executed, marks=marks)
        finally:
            self._on_pointer(None, None)

