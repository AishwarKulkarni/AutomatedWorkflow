"""Runtime safety Guard: focus/patch binding, multi-chunk quoting, replay prevention."""

from __future__ import annotations

import hashlib
import math
import secrets
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from core.commands import ActionStep, validate_batch
from core.safety.cost import classify_risk, needs_hand
from core.safety.question import ApprovalFacts, build_approval_facts
from drivers.base import OSDriver, ScreenFrame, WindowInfo

PATCH_DIFF_THRESHOLD = 84  # |ΔR| + |ΔG| + |ΔB| > 84


class ApprovalPolicy(str, Enum):
    MATTERS = "matters"  # Only when it matters (default)
    ALL = "all"  # Every click and keystroke
    NEVER = "never"  # Never (except Numbered Controls & sensitive Workflow steps)


def patch_matches(patch_a: bytes, patch_b: bytes, *, has_area: bool = True) -> bool:
    """Compare two RGB patch crops using Opensky's per-pixel L1 color threshold."""
    if not patch_a or not patch_b or len(patch_a) != len(patch_b):
        return False
    pixels = len(patch_a) // 3
    if pixels == 0:
        return False
    budget = min(320, max(78 if has_area else 0, math.ceil(pixels * 0.003)))
    changed = 0
    for i in range(0, pixels * 3, 3):
        diff = abs(patch_a[i] - patch_b[i]) + abs(patch_a[i + 1] - patch_b[i + 1]) + abs(patch_a[i + 2] - patch_b[i + 2])
        if diff > PATCH_DIFF_THRESHOLD:
            changed += 1
            if changed > budget:
                return False
    return True


@dataclass(frozen=True)
class FocusSnapshot:
    """Captured target context verified after waits and immediately before input."""

    hwnd: int
    pid: int
    exe_path: str
    exe_name: str
    control_id: str
    patch: bytes


@dataclass(frozen=True)
class ApprovalRequest:
    token: str
    step: ActionStep
    risk: str
    facts: ApprovalFacts
    voice_allowed: bool
    used: bool = False


@dataclass(frozen=True)
class GuardDecision:
    ok: bool
    reason: str = ""
    approval_required: bool = False
    approval_request: ApprovalRequest | None = None


def _action_fingerprint(step: ActionStep, focus: FocusSnapshot) -> str:
    payload = f"{step.action}|{step.x}|{step.y}|{step.dy}|{step.modifiers}|{step.key}|{step.text}|{focus.hwnd}|{focus.control_id}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class Guard:
    """Enforces Notch's desktop safety invariants across every Action batch."""

    policy: ApprovalPolicy = ApprovalPolicy.MATTERS
    typed_chunks: list[str] = field(default_factory=list)
    _used_tokens: set[str] = field(default_factory=set)
    _failed_fingerprints: set[str] = field(default_factory=set)

    def start_task(self) -> None:
        self.typed_chunks.clear()
        self._failed_fingerprints.clear()

    def record_typed_chunk(self, text: str) -> None:
        """Record ALL typed chunks within the current Task (fixes Opensky gap #7)."""
        if text:
            self.typed_chunks.append(text)

    def reset_never_on_provider_change(self) -> bool:
        """Downgrade Never back to Only when it matters on provider/gateway change."""
        if self.policy == ApprovalPolicy.NEVER:
            self.policy = ApprovalPolicy.MATTERS
            return True
        return False

    def validate_action_batch(self, raw_steps: object) -> list[ActionStep]:
        """Validate the ENTIRE batch (1–8 steps incl. step.effect) before step 1."""
        return validate_batch(raw_steps)

    def capture_focus(
        self,
        driver: OSDriver,
        step: ActionStep,
        *,
        frame: ScreenFrame | None = None,
    ) -> FocusSnapshot:
        win: WindowInfo = driver.foreground_window()
        img = frame if frame is not None else driver.capture_screen()
        sw, sh = (img.width, img.height) if img.width > 0 else driver.screen_size()
        cx = round((step.x / 1000.0) * max(1, sw))
        cy = round((step.y / 1000.0) * max(1, sh))
        patch = img.crop_patch(cx, cy) if img.rgb else b""
        return FocusSnapshot(
            hwnd=win.hwnd,
            pid=win.pid,
            exe_path=win.exe_path,
            exe_name=win.exe_name,
            control_id=step.control_id,
            patch=patch,
        )

    def verify_before_input(
        self,
        driver: OSDriver,
        step: ActionStep,
        expected: FocusSnapshot,
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
        frame: ScreenFrame | None = None,
        current_control_id: str | None = None,
    ) -> GuardDecision:
        """Recheck cancellation, user takeover, focus, target identity, and pixel patch."""
        if is_cancelled():
            return GuardDecision(ok=False, reason="Task stopped.")

        user_input = driver.poll_user_input()
        if user_input.key_down:
            return GuardDecision(ok=False, reason="Paused because you started typing.")

        now_win = driver.foreground_window()
        if (
            now_win.hwnd != expected.hwnd
            or now_win.pid != expected.pid
            or now_win.exe_path != expected.exe_path
        ):
            return GuardDecision(ok=False, reason="Focused window changed before input.")

        if expected.control_id and current_control_id is not None and current_control_id != expected.control_id:
            return GuardDecision(ok=False, reason="Target control changed before input.")

        if step.action in ("click", "double_click", "right_click") and expected.patch:
            img = frame if frame is not None else driver.capture_screen()
            sw, sh = (img.width, img.height) if img.width > 0 else driver.screen_size()
            cx = round((step.x / 1000.0) * max(1, sw))
            cy = round((step.y / 1000.0) * max(1, sh))
            now_patch = img.crop_patch(cx, cy)
            if not patch_matches(expected.patch, now_patch):
                return GuardDecision(ok=False, reason="Screen changed under the target before clicking.")

        fp = _action_fingerprint(step, expected)
        if fp in self._failed_fingerprints:
            return GuardDecision(ok=False, reason="Refusing to repeat an unchanged failed action.")

        return GuardDecision(ok=True)

    def mark_failed(self, step: ActionStep, focus: FocusSnapshot) -> None:
        self._failed_fingerprints.add(_action_fingerprint(step, focus))

    def needs_review(
        self,
        step: ActionStep,
        *,
        exe_name: str = "",
        target_label: str = "",
        is_numbered_control: bool = False,
        is_sensitive_workflow: bool = False,
    ) -> tuple[bool, str]:
        """Return (requires_approval, risk_category)."""
        risk = classify_risk(
            step,
            target_label=target_label,
            exe_name=exe_name,
            is_numbered_control=is_numbered_control,
        )

        # Mandatory reviews regardless of Approval Policy (ASK-1 / NUM-2 / WF-3)
        if is_numbered_control:
            return (True, risk)
        if is_sensitive_workflow and risk != "none":
            return (True, risk)

        if self.policy == ApprovalPolicy.NEVER:
            return (False, risk)

        if self.policy == ApprovalPolicy.ALL:
            if step.action in ("open", "scroll", "move", "wait", "label", "box", "line"):
                return (False, risk)
            if step.action == "press" and risk == "none":
                return (False, risk)
            return (True, risk)

        # Default: ApprovalPolicy.MATTERS
        return (risk not in ("none", "navigate"), risk)

    def make_approval_request(
        self,
        step: ActionStep,
        *,
        risk: str,
        exe_name: str = "",
        target_label: str = "",
    ) -> ApprovalRequest:
        voice_allowed = not needs_hand(risk, target_label=target_label)
        facts = build_approval_facts(
            step,
            risk=risk,
            exe_name=exe_name,
            target_label=target_label,
            typed_chunks=list(self.typed_chunks),
            voice_allowed=voice_allowed,
        )
        return ApprovalRequest(
            token=secrets.token_hex(16),
            step=step,
            risk=risk,
            facts=facts,
            voice_allowed=voice_allowed,
        )

    def consume_approval_decision(
        self,
        request: ApprovalRequest,
        *,
        approved: bool,
        source: str,  # "mouse" | "keyboard" | "voice"
    ) -> GuardDecision:
        """Consume a single-use approval token and enforce hand/key-only rules."""
        if request.token in self._used_tokens:
            return GuardDecision(ok=False, reason="Approval prompt was already used.")
        self._used_tokens.add(request.token)

        if not approved:
            return GuardDecision(ok=False, reason="Action not approved.")
        if source == "voice" and not request.voice_allowed:
            return GuardDecision(ok=False, reason="This action requires a click or Ctrl+Shift+Enter.")
        if source not in ("mouse", "keyboard", "voice"):
            return GuardDecision(ok=False, reason="Unknown approval source.")
        return GuardDecision(ok=True)
