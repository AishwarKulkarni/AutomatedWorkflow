"""Strict 5-stage request router (PRODUCT.md §3).

Order:
1. Numbered Controls (show numbers / click N / hide numbers)
2. Local Commands (exact phrase table + 15 s scroll follow-up)
3. Workflows (save / list / run / delete — wired in Phase 5)
4. Local pointing ('point to <label>' via UIA first, then offline WinRT OCR)
5. Active AI provider
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from core.commands import ActionStep
from core.numbers import NumberedControlEntry, NumberedControls
from core.shortcuts import CLEAR_MARKS, CURSOR_CLICKS, LocalCommands, normalize_phrase
from drivers.base import same_window, OSDriver, UiaControl, WindowInfo


@dataclass(frozen=True)
class RouteResult:
    route: str  # "numbers" | "local_command" | "workflow" | "point" | "ai"
    steps: list[ActionStep] = field(default_factory=list)
    message: str = ""
    number_action: str = ""  # "show" | "hide" | "click"
    numbered_entries: list[NumberedControlEntry] = field(default_factory=list)
    target_control: UiaControl | None = None
    requires_mandatory_approval: bool = False
    ai_prompt: str = ""
    ocr_label: str = ""
    used_ai: bool = False
    failed: bool = False
    workflow_name: str = ""
    workflow_steps: tuple[str, ...] = ()
    window: WindowInfo | None = None


class RequestRouter:
    """Routes spoken or typed requests locally before ever calling an AI provider."""

    def __init__(
        self,
        *,
        local_commands: LocalCommands | None = None,
        numbers: NumberedControls | None = None,
        workflow_handler: Callable[[str, str], RouteResult | None] | None = None,
        ocr_finder: Callable[[str], UiaControl | None] | None = None,
    ) -> None:
        self.local_commands = local_commands or LocalCommands()
        self.numbers = numbers or NumberedControls()
        self._workflow_handler = workflow_handler
        self._ocr_finder = ocr_finder

    def set_workflow_handler(self, handler: Callable[[str, str], RouteResult | None] | None) -> None:
        self._workflow_handler = handler

    def set_ocr_finder(self, finder: Callable[[str], UiaControl | None] | None) -> None:
        self._ocr_finder = finder

    def route(
        self,
        text: str,
        *,
        driver: OSDriver | None = None,
        source: str = "typed",  # "typed" | "voice"
        is_cancelled: Callable[[], bool] = lambda: False,
    ) -> RouteResult:
        raw = (text or "").strip()
        if not raw:
            return RouteResult(route="local_command", message="")

        # 1. Numbered Controls
        num_cmd = self.local_commands.match_number_command(raw)
        if num_cmd is not None:
            action, num = num_cmd
            if action == "show":
                controls = driver.list_controls(driver.foreground_window().hwnd) if driver is not None else []
                entries = self.numbers.show(controls)
                msg = f"Showing {len(entries)} numbered controls." if entries else "No interactive controls found."
                return RouteResult(route="numbers", number_action="show", numbered_entries=entries, message=msg)
            if action == "hide":
                self.numbers.clear()
                return RouteResult(route="numbers", number_action="hide", message="Numbers hidden.")
            if action == "click" and num is not None:
                # NUM-2: Consume list immediately BEFORE review; always requires approval
                target = self.numbers.consume_for_review(num)
                if target is None:
                    return RouteResult(
                        route="numbers",
                        number_action="click",
                        message=f"Number {num} is not available. Say 'show numbers' again.",
                    )
                step = ActionStep(
                    action="click",
                    effect="unknown",
                    x=target.cx,
                    y=target.cy,
                    control_id=target.control_id,
                )
                return RouteResult(
                    route="numbers",
                    number_action="click",
                    steps=[step],
                    target_control=target,
                    requires_mandatory_approval=True,
                    message=f"Review click on '{target.name or target.role}'?",
                )

        # 2. Built-in Local Commands (zero screenshot, zero AI call)
        norm = normalize_phrase(raw)
        if norm in CLEAR_MARKS:
            return RouteResult(route="clear_marks")
        if norm in CURSOR_CLICKS:
            if driver is None:
                return RouteResult(route="local_command", failed=True, message="Pointer unavailable.")
            window = driver.foreground_window()
            x, y = driver.cursor_pos()
            w, h = driver.screen_size()
            if not (0 <= x < w and 0 <= y < h):
                return RouteResult(route="local_command", failed=True, message="Pointer is outside the primary display.")
            step = ActionStep(CURSOR_CLICKS[norm], "unknown", x=round(1000*x/w), y=round(1000*y/h))
            return RouteResult(route="local_command", steps=[step], window=window)
        named = re.fullmatch(r"(click|wait for|expect)\s+(.+)", raw, re.I)
        if named:
            return self._named_control(named[1].lower(), named[2], driver, is_cancelled)
        try:
            local_steps = self.local_commands.match(raw)
        except ValueError as exc:
            return RouteResult(route="local_command", failed=True, message=str(exc))
        if local_steps is not None:
            return RouteResult(route="local_command", steps=local_steps)

        # 3. Workflows
        if self._workflow_handler is not None:
            wf_res = self._workflow_handler(raw, source)
            if wf_res is not None:
                return wf_res

        # 4. Local pointing (UIA first, then offline WinRT OCR point/label-only)
        label_query = self.local_commands.match_point_command(raw)
        if label_query:
            match = self._find_uia_label(driver, label_query)
            if match is not None:
                mark = ActionStep(
                    action="box",
                    effect="none",
                    x=match.x,
                    y=match.y,
                    x2=min(1000, match.x + match.w),
                    y2=min(1000, match.y + match.h),
                )
                return RouteResult(
                    route="point",
                    steps=[mark],
                    target_control=match,
                    message=f"Highlighted '{match.name}'.",
                )
            if self._ocr_finder is not None:
                ocr_hit = self._ocr_finder(label_query)
                if ocr_hit is not None:
                    mark = ActionStep(
                        action="box",
                        effect="none",
                        x=ocr_hit.x,
                        y=ocr_hit.y,
                        x2=min(1000, ocr_hit.x + ocr_hit.w),
                        y2=min(1000, ocr_hit.y + ocr_hit.h),
                    )
                    return RouteResult(
                        route="point",
                        steps=[mark],
                        ocr_label=ocr_hit.name,
                        message=f"Highlighted '{ocr_hit.name}' using on-device OCR.",
                    )

        # 5. Active AI provider
        return RouteResult(route="ai", ai_prompt=raw, used_ai=True)

    @staticmethod
    def _named_control(verb, label, driver, is_cancelled):
        def failure(message):
            return RouteResult(route="local_command", failed=True, message=message)

        if not driver or len(label) > 96:
            return failure("Expected a foreground control name of at most 96 characters.")
        needle = " ".join(label.casefold().split())
        window = driver.foreground_window()
        deadline = time.monotonic() + 4
        while True:
            controls = driver.list_controls(window.hwnd)
            state = driver.poll_user_input()
            if is_cancelled() or state.key_down or state.mouse_down or not same_window(driver.foreground_window(), window):
                return failure("Task stopped or focused window changed.")
            hits = [c for c in controls if " ".join(c.name.casefold().split()) == needle]
            if len(hits) > 1:
                return failure("Multiple controls match the requested name.")
            if hits:
                target = hits[0]
                if not (target.w > 0 and target.h > 0 and 0 <= target.cx <= 1000 and 0 <= target.cy <= 1000):
                    return failure("Control is outside the visible display.")
                if not target.control_id:
                    return failure("Control identity could not be verified.")
                if verb == "click":
                    step = ActionStep("click", "unknown", x=target.cx, y=target.cy, control_id=target.control_id)
                    return RouteResult(route="local_command", steps=[step], target_control=target, window=window)
                return RouteResult(route="assertion", message="Found the requested control.", window=window)
            if verb != "wait for" or time.monotonic() >= deadline:
                return failure("No matching control appeared." if verb == "wait for" else "No matching control found.")
            time.sleep(0.05)

    @staticmethod
    def _find_uia_label(driver: OSDriver | None, query: str) -> UiaControl | None:
        if driver is None:
            return None
        needle = " ".join(query.lower().split())
        if not needle:
            return None
        controls = driver.list_controls(driver.foreground_window().hwnd)
        matches = [c for c in controls if " ".join(c.name.lower().split()) == needle]
        if len(matches) == 1:
            return matches[0]
        partial = [c for c in controls if needle in " ".join(c.name.lower().split())]
        if len(partial) == 1:
            return partial[0]
        return None
