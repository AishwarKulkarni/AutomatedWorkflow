"""Simplified ReAct AgentManager for Notch Jarvis."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
from time import perf_counter
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

from agent.app_notes import AppNotes
from agent.context import build_context_messages, preview_text
from agent.llm_client import LLMClient, ProviderRateLimitError, ProviderRequestError
from agent.memory_manager import extract_and_update_memory, get_memory_prompt
from agent.prompts import build_system_prompt
from agent.transcript import save_transcript as write_transcript_file
from automation.engine import DesktopEngine, capture_screen
from automation.system_tools import read_file, run_command, write_file
from capabilities.base import CapabilityContext
from capabilities.registry import CapabilityRegistry, get_default_registry
from config import DEFAULT_APP_NOTES_PATH, DEFAULT_COMPLETION_TEXT, DEFAULT_MEMORY_PATH

logger = logging.getLogger(__name__)
timing = logging.getLogger("notch.timing")

_APPROVAL_YES = frozenset({
    "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "go ahead", "do it",
    "approve", "approved", "confirm", "confirmed", "run it", "proceed",
    "yes please", "yes boss", "go for it",
})
_APPROVAL_NO = frozenset({
    "no", "nope", "nah", "cancel", "stop", "abort", "dont", "do not",
    "never mind", "nevermind", "no thanks", "decline", "reject",
})


def _classify_approval_reply(text: str) -> bool | None:
    norm = re.sub(r"[^\w\s]", "", (text or "").lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    if norm in _APPROVAL_YES:
        return True
    if norm in _APPROVAL_NO:
        return False
    return None


class AgentManager(QThread):
    """QThread running Notch's single-model ReAct conversation and capability loop."""

    chunk = pyqtSignal(str)
    history_updated = pyqtSignal(list)
    finished_ok = pyqtSignal()
    finished_incomplete = pyqtSignal()
    failed = pyqtSignal(str)
    status_updated = pyqtSignal(str, str)
    approval_requested = pyqtSignal(dict)

    DEFAULT_MAX_CONTEXT_TURNS = 6
    MAX_TOOL_CALLS_PER_TURN = 16

    @classmethod
    def _resolve_max_context_turns(cls, max_context_turns: int | None) -> int:
        if max_context_turns is not None:
            return max(1, int(max_context_turns))
        raw = os.getenv("MAX_CONTEXT_TURNS", "").strip()
        if raw:
            try:
                return max(1, int(raw))
            except ValueError:
                pass
        return cls.DEFAULT_MAX_CONTEXT_TURNS

    def __init__(
        self,
        desktop: DesktopEngine | None = None,
        max_context_turns: int | None = None,
        memory_path: str | None = None,
        app_notes_path: str | None = None,
        client: LLMClient | None = None,
        perception_fn: Any = None,
        system_tools: dict[str, Any] | None = None,
        registry: CapabilityRegistry | None = None,
    ):
        super().__init__()
        self._state_lock = threading.RLock()
        self.max_context_turns = self._resolve_max_context_turns(max_context_turns)
        self.memory_path = memory_path or DEFAULT_MEMORY_PATH
        self.app_notes_path = app_notes_path or DEFAULT_APP_NOTES_PATH
        self.history: list[dict] = []
        self.session_history: list[dict] = []
        self._is_cancelled = False
        self.client = client if client is not None else LLMClient()
        self.desktop = desktop if desktop is not None else DesktopEngine()
        if perception_fn is not None:
            self._capture_screen = perception_fn
        elif hasattr(self.desktop, "capture_screen") and isinstance(self.desktop, DesktopEngine):
            self._capture_screen = self.desktop.capture_screen
        else:
            self._capture_screen = capture_screen
        self._system_tools = system_tools or {
            "read_file": read_file,
            "write_file": write_file,
            "run_command": run_command,
        }
        self.registry = registry if registry is not None else get_default_registry()
        self._capability_ctx = CapabilityContext(
            desktop=self.desktop,
            capture_screen_fn=self._capture_screen,
            system_tools=self._system_tools,
        )
        self._pending_approval: dict[str, Any] | None = None
        self._approval_decision: bool | None = None
        self._memory_threads: list[threading.Thread] = []

    @property
    def is_cancelled(self) -> bool:
        return self._is_cancelled

    @is_cancelled.setter
    def is_cancelled(self, value: bool) -> None:
        self._is_cancelled = bool(value)

    def emergency_stop(self, reason: str = "Esc pressed twice") -> None:
        """Immediately halt the active turn and release any held Drive keys/buttons."""
        self._is_cancelled = True
        if isinstance(self.desktop, DesktopEngine):
            try:
                self.desktop.release_all()
            except Exception:
                pass
        self.status_updated.emit(f"Stopped ({reason})", "Stopped")

    def has_pending_approval(self) -> bool:
        with self._state_lock:
            return self._pending_approval is not None

    def _emit_history_updated(self) -> None:
        with self._state_lock:
            snapshot = [dict(m) for m in self.session_history]
        self.history_updated.emit(snapshot)

    def set_model_client(self, client: LLMClient) -> bool:
        """Switch the active model client between turns, preserving conversational text."""
        with self._state_lock:
            if self.isRunning():
                return False
            changed = (self.client.provider_id, self.client.model) != (client.provider_id, client.model)
            if changed:
                self.history[:] = [
                    {"role": m["role"], "content": m["content"]}
                    for m in self.history
                    if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"]
                ]
            self.client = client
        return True

    def update_memory_from_session(
        self,
        session_history: list[dict] | None = None,
        background: bool = False,
    ) -> bool:
        with self._state_lock:
            source = session_history if session_history is not None else self.session_history
            snapshot = [dict(m) for m in source]
            client = self.client
        if not snapshot:
            return False

        if background:
            def _worker():
                extract_and_update_memory(snapshot, client, memory_path=self.memory_path)

            thread = threading.Thread(target=_worker, daemon=False)
            with self._state_lock:
                self._memory_threads = [t for t in self._memory_threads if t.is_alive()]
                self._memory_threads.append(thread)
            thread.start()
            return True

        return extract_and_update_memory(snapshot, client, memory_path=self.memory_path)

    def wait_for_memory_updates(self, timeout: float = 5.0) -> None:
        with self._state_lock:
            threads = list(self._memory_threads)
        for thread in threads:
            if thread.is_alive():
                thread.join(timeout=timeout)
        with self._state_lock:
            self._memory_threads = [t for t in self._memory_threads if t.is_alive()]

    def add_user_message(self, text: str) -> None:
        logger.info("User message added: %s", preview_text(text))
        user_msg = {"role": "user", "content": text}
        with self._state_lock:
            if self._pending_approval is not None:
                decision = _classify_approval_reply(text)
                if decision is not None:
                    self._approval_decision = decision
                else:
                    # User changed topic; drop the pending guarded action cleanly.
                    self._pending_approval = None
                    self._approval_decision = None
                    self.approval_requested.emit({})
            self.history.append(user_msg)
            self.session_history.append(dict(user_msg))
        self._emit_history_updated()

    def submit_approval(self, approved: bool) -> None:
        """Record an explicit UI button approval or cancellation for a pending Guarded Action."""
        label = "Approve" if approved else "Cancel"
        user_msg = {"role": "user", "content": label}
        with self._state_lock:
            if self._pending_approval is not None:
                self._approval_decision = bool(approved)
            self.history.append(user_msg)
            self.session_history.append(dict(user_msg))
        self._emit_history_updated()

    def clear_history(self) -> None:
        with self._state_lock:
            self.history.clear()
            self.session_history.clear()
            self._pending_approval = None
            self._approval_decision = None
        self.approval_requested.emit({})
        self._emit_history_updated()

    def save_transcript(self, filepath: str | None = None) -> str:
        with self._state_lock:
            source = self.session_history if self.session_history else self.history
            snapshot = [dict(m) for m in source]
        return write_transcript_file(snapshot, filepath=filepath)

    def _build_context_messages(self) -> list[dict]:
        with self._state_lock:
            history_snapshot = [dict(m) for m in self.history]
        return build_context_messages(history_snapshot, self.max_context_turns)

    @staticmethod
    def _extract_tool_calls(tool_calls_accumulator: dict[int, dict]) -> tuple[list[dict], Any]:
        parsed_calls: list[dict] = []
        reasoning_details = None
        for _idx, tc in sorted(tool_calls_accumulator.items()):
            if tc.get("reasoning_details"):
                reasoning_details = tc["reasoning_details"]
            if tc.get("id") and tc.get("name"):
                call: dict[str, Any] = {
                    "id": tc["id"],
                    "type": "function",
                    "function": {
                        "name": tc["name"],
                        "arguments": tc.get("arguments") or "{}",
                    },
                }
                if tc.get("extra_content"):
                    call["extra_content"] = tc["extra_content"]
                parsed_calls.append(call)
        return parsed_calls, reasoning_details

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        """Execute a registered capability tool and return (payload, optional_b64_image)."""
        return self.registry.execute(name, args, self._capability_ctx)

    def _complete_turn(self, assistant_msg: dict, fallback: str = DEFAULT_COMPLETION_TEXT) -> None:
        if self.is_cancelled:
            return
        if not assistant_msg.get("content") or not str(assistant_msg["content"]).strip():
            assistant_msg["content"] = fallback
            self.chunk.emit(fallback)
            self._emit_history_updated()
        self.status_updated.emit("Done", "Done")
        self.finished_ok.emit()

    @staticmethod
    def _format_rate_limit_message(exc: ProviderRateLimitError, actions_executed: bool) -> str:
        minutes, seconds = divmod(math.ceil(exc.delay), 60)
        wait = " and ".join(
            f"{value} {unit}{'s' if value != 1 else ''}"
            for value, unit in ((minutes, "minute"), (seconds, "second"))
            if value
        )
        msg = f"{exc.provider_name} is rate-limiting this request."
        msg += f" Try again in about {wait}." if wait else " Try again shortly."
        if actions_executed:
            msg += " Some actions already ran."
        return msg

    @staticmethod
    def _format_request_error_message(exc: ProviderRequestError, actions_executed: bool) -> str:
        msg = str(exc).strip()
        if msg and not msg.endswith("."):
            msg += "."
        if actions_executed:
            msg += " Some actions already ran."
        else:
            msg += " Please try again."
        return msg

    def _handle_pending_approval(self) -> bool:
        """
        Execute or cancel a pending Guarded Action if the user responded to one.
        Returns True if the Turn should end immediately (e.g., declined), False to continue to LLM.
        """
        with self._state_lock:
            if self._pending_approval is None or self._approval_decision is None:
                return False
            pending = self._pending_approval
            approved = self._approval_decision
            self._pending_approval = None
            self._approval_decision = None

        self.approval_requested.emit({})
        if not approved:
            reply_msg = {"role": "assistant", "content": "Cancelled, Boss."}
            with self._state_lock:
                self.history.append(reply_msg)
                self.session_history.append(dict(reply_msg))
            self.chunk.emit("Cancelled, Boss.")
            self._emit_history_updated()
            self.status_updated.emit("Done", "Done")
            self.finished_ok.emit()
            return True

        expanded_status, collapsed_word = self.registry.format_status(pending["name"], pending["args"])
        self.status_updated.emit(expanded_status, collapsed_word)
        result, _ = self._dispatch_tool(pending["name"], pending["args"])
        with self._state_lock:
            if self.history and self.history[-1]["role"] == "user":
                self.history[-1]["content"] = (
                    f"{self.history[-1]['content']}\n\n"
                    f"[Approved {pending['name']} executed. Result: {json.dumps(result)}]"
                )
        return False

    def _pause_for_guarded_action(
        self,
        assistant_msg: dict[str, Any],
        call: dict[str, Any],
        trailing_calls: list[dict[str, Any]],
        name: str,
        args: dict[str, Any],
    ) -> None:
        desc = self.registry.describe_guarded_action(name, args)
        with self._state_lock:
            self._pending_approval = {
                "name": name,
                "args": args,
                "description": desc,
            }
            self._approval_decision = None
            # Satisfy OpenAI/Gemini tool_call pairing before pausing.
            self.history.append({
                "role": "tool",
                "content": json.dumps({
                    "status": "awaiting_user_approval",
                    "description": desc,
                }),
                "tool_call_id": call["id"],
                "name": name,
            })
            for trailing in trailing_calls:
                self.history.append({
                    "role": "tool",
                    "content": json.dumps({"status": "skipped_pending_approval"}),
                    "tool_call_id": trailing["id"],
                    "name": trailing.get("function", {}).get("name", ""),
                })

        question = f"Should I {desc}?"
        if assistant_msg["content"]:
            question = f"\n{question}"
            assistant_msg["content"] += question
        else:
            assistant_msg["content"] = question
        self.chunk.emit(question)
        self._emit_history_updated()
        self.approval_requested.emit({"tool": name, "summary": desc})
        self.status_updated.emit("Waiting for approval...", "Waiting")
        self.finished_ok.emit()

    def run(self) -> None:
        if not self.client.is_configured():
            if not self.is_cancelled:
                self.failed.emit(self.client.configuration_error())
            return

        if self._handle_pending_approval():
            return

        try:
            self._run_loop()
        finally:
            if isinstance(self.desktop, DesktopEngine):
                try:
                    self.desktop.release_all()
                except Exception:
                    pass

    def _active_app_notes_prompt(self) -> str:
        """Load sanitized per-app notes for the currently active foreground window only."""
        try:
            res = self.desktop.list_windows()
            if not isinstance(res, dict) or not res.get("success"):
                return ""
            active = next((w for w in res.get("windows", []) if isinstance(w, dict) and w.get("active")), None)
            if not active:
                return ""
            proc = str(active.get("process") or "").strip()
            if not proc:
                return ""
            return AppNotes(self.app_notes_path).format_prompt_for_app(proc, windows=True)
        except Exception:
            return ""

    def _run_loop(self) -> None:
        memory_prompt = get_memory_prompt(self.memory_path)
        app_notes_prompt = self._active_app_notes_prompt()
        system_content = build_system_prompt(
            self.registry,
            memory_prompt=memory_prompt,
            app_notes_prompt=app_notes_prompt,
        )
        active_tools = self.registry.get_tool_schemas()

        actions_executed = False
        remaining_calls = self.MAX_TOOL_CALLS_PER_TURN

        while not self.is_cancelled:
            with self._state_lock:
                if not self.history or self.history[-1]["role"] == "assistant":
                    break

            turn_messages = self._build_context_messages()
            if not turn_messages:
                break

            messages = [{"role": "system", "content": system_content}] + turn_messages
            assistant_msg: dict[str, Any] = {"role": "assistant", "content": ""}
            self.status_updated.emit("Thinking...", "Thinking")

            try:
                tool_calls_acc: dict[int, dict] = {}
                with self._state_lock:
                    self.history.append(assistant_msg)
                    self.session_history.append(assistant_msg)
                self._emit_history_updated()

                stream_started = perf_counter()
                for content_chunk, current_tool_calls in self.client.stream_chat(
                    messages, active_tools, lambda: self.is_cancelled
                ):
                    if self.is_cancelled:
                        break
                    if content_chunk:
                        assistant_msg["content"] += content_chunk
                        self.chunk.emit(content_chunk)
                    if current_tool_calls:
                        tool_calls_acc.update(current_tool_calls)
                timing.info("Model stream returned in %.0f ms", (perf_counter() - stream_started) * 1000)

                if self.is_cancelled:
                    break

                if tool_calls_acc:
                    parsed_calls, reasoning_details = self._extract_tool_calls(tool_calls_acc)
                    if reasoning_details:
                        assistant_msg["reasoning_details"] = reasoning_details

                    if parsed_calls:
                        assistant_msg["tool_calls"] = parsed_calls
                        self._emit_history_updated()
                        paused_for_approval = False

                        for idx, call in enumerate(parsed_calls):
                            if self.is_cancelled:
                                break
                            fn = call.get("function", {})
                            name = str(fn.get("name") or "")
                            try:
                                args = json.loads(fn.get("arguments") or "{}")
                                if not isinstance(args, dict):
                                    args = {}
                            except ValueError:
                                args = {}

                            if self.registry.is_guarded(name):
                                self._pause_for_guarded_action(
                                    assistant_msg, call, parsed_calls[idx + 1 :], name, args
                                )
                                paused_for_approval = True
                                break

                            if remaining_calls <= 0:
                                payload: dict[str, Any] = {"success": False, "error": "Tool-call limit reached for this turn."}
                                b64_img = None
                            else:
                                remaining_calls -= 1
                                expanded_status, collapsed_word = self.registry.format_status(name, args)
                                self.status_updated.emit(expanded_status, collapsed_word)
                                payload, b64_img = self._dispatch_tool(name, args)
                                actions_executed = True

                            if self.is_cancelled:
                                break

                            tool_msg = {
                                "role": "tool",
                                "content": json.dumps(payload),
                                "tool_call_id": call["id"],
                                "name": name,
                            }
                            with self._state_lock:
                                self.history.append(tool_msg)
                                self.session_history.append(tool_msg)
                                if b64_img:
                                    self.history.append({
                                        "role": "user",
                                        "content": [
                                            {"type": "text", "text": f"Screenshot ({payload.get('target')}, {payload.get('width')}x{payload.get('height')}):"},
                                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}},
                                        ],
                                        "_ephemeral_image": True,
                                    })
                            self._emit_history_updated()

                        if paused_for_approval or self.is_cancelled:
                            break
                        continue

                self._complete_turn(assistant_msg)
                break

            except ProviderRateLimitError as exc:
                logger.warning("Rate limited by %s: %s", exc.provider_name, exc)
                if not self.is_cancelled:
                    msg = self._format_rate_limit_message(exc, actions_executed)
                    assistant_msg["content"] = msg
                    self.chunk.emit(msg)
                    self._emit_history_updated()
                    self.status_updated.emit("", "")
                    self.finished_incomplete.emit()
                break

            except ProviderRequestError as exc:
                logger.warning("%s request failed: %s", exc.provider_name, exc)
                if not self.is_cancelled:
                    msg = self._format_request_error_message(exc, actions_executed)
                    assistant_msg["content"] = msg
                    self.chunk.emit(msg)
                    self._emit_history_updated()
                    self.status_updated.emit("", "")
                    self.finished_incomplete.emit()
                break

            except Exception as exc:
                logger.exception("Agent turn failed: %s", exc)
                if not self.is_cancelled:
                    if not assistant_msg.get("content"):
                        with self._state_lock:
                            if assistant_msg in self.history:
                                self.history.remove(assistant_msg)
                            if assistant_msg in self.session_history:
                                self.session_history.remove(assistant_msg)
                    self.failed.emit(str(exc))
                break
