"""End-to-end live NotchAgent controller connecting UI, router, executor, voice, and AI."""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QObject, pyqtSignal

from core.commands import ActionStep
from core.diagnostics import event
from core.conversation import bounded_history, conversation_only
from core.executor import ActionExecutor, encode_frame_jpeg_b64
from core.router import RequestRouter, RouteResult
from core.safety import ApprovalRequest, Guard, format_untrusted_controls
from core.secrets import SecretVault
from core.trouble import friendly_error
from core.workflows import WorkflowStore, WorkflowValidationError, render_workflow_steps, validate_workflow
from drivers.base import same_window, OSDriver
from drivers.ocr import WinRtOcr
from providers.base import AIProvider, MAX_TOOL_ROUNDS, ProviderError
from providers.factory import build_provider
from providers.codex import CodexProvider
from providers.live import LiveVoiceProvider
from providers.desktop_tool import append_result
from runtime.llama_server import LlamaServer
from runtime.whisper_server import WhisperServer
from ui.templates.screen_overlay import NumberBadge, OverlayMark
from ui.ui import Notch
from voice.answer import VoiceApprovalGate
from voice.capture import MicCapture
from voice.early import EarlyTranscriber
from voice.faster_whisper_client import FasterWhisperClient, faster_whisper_available
from voice.vad import EnergyVad
from voice.whisper_client import WhisperClient, WhisperError

ProviderFactory = Callable[[dict[str, Any], SecretVault], AIProvider]


class _PendingApproval:
    """Thread-safe bridge between worker ActionExecutor and Qt ApprovalOverlay."""

    def __init__(self, request: ApprovalRequest) -> None:
        self.request = request
        self.event = threading.Event()
        self.approved = False
        self.source = "timeout"

    def resolve(self, approved: bool, source: str) -> None:
        self.approved = bool(approved)
        self.source = source
        self.event.set()


class NotchAgent(QObject):
    """Live background turn-runner keeping the Qt Dynamic Island responsive."""

    local_completed = pyqtSignal(str, bool, str)
    _ui_transcript = pyqtSignal(int, str)
    _ui_reply = pyqtSignal(str)
    _ui_final_reply = pyqtSignal(int, str)
    _ui_preview = pyqtSignal(int, str)
    _account_status = pyqtSignal(str)
    _workflows_changed = pyqtSignal()
    _ui_state = pyqtSignal(str)
    _ui_task_active = pyqtSignal(bool)
    _ui_marks = pyqtSignal(object)
    _ui_numbers = pyqtSignal(object)
    _ui_pointer = pyqtSignal(object)
    _ui_approval_open = pyqtSignal(object)
    _ui_approval_close = pyqtSignal()
    _ui_voice_state = pyqtSignal(bool)
    _ui_models_loaded = pyqtSignal(object, str)  # (list[ModelOption], error)

    def __init__(
        self,
        notch: Notch,
        driver: OSDriver,
        *,
        vault: SecretVault | None = None,
        provider_factory: ProviderFactory | None = None,
        whisper_server: WhisperServer | None = None,
        llama_server: LlamaServer | None = None,
        ocr: WinRtOcr | None = None,
        mic_factory: Callable[[Callable[[bytes], None]], MicCapture] | None = None,
        whisper_client_factory: Callable[[str], WhisperClient] | None = None,
        model_fetcher: Callable[[str, str | None, str], list[Any]] | None = None,
        use_faster_whisper_fallback: bool = True,
        async_turns: bool = True,
    ) -> None:
        super().__init__(notch)
        self.notch = notch
        self.driver = driver
        self.vault = vault or notch.secret_vault or SecretVault()
        self.data_dir: Path = notch.config_store.data_dir
        vendor = self.data_dir / "vendor"
        voice_dir = vendor / "whisper-1.9.2"
        self.whisper_server = whisper_server or WhisperServer(voice_dir if voice_dir.is_dir() else vendor)
        self.llama_server = llama_server or LlamaServer(self.data_dir / "vendor", self.data_dir / "models")
        self.ocr = ocr or WinRtOcr(frame_provider=self.driver.capture_screen)
        self._provider_factory = provider_factory or (
            lambda prefs, v: build_provider(prefs, v, data_dir=self.data_dir, llama_server=self.llama_server)
        )
        self._mic_factory = mic_factory or (lambda on_frame: MicCapture(on_frame, on_stall=self._on_mic_stall))
        self._whisper_client_factory = whisper_client_factory or (lambda url: WhisperClient(url))
        self._model_fetcher = model_fetcher
        self._use_faster_whisper_fallback = bool(use_faster_whisper_fallback)
        self._async_turns = async_turns

        self._epoch = 0
        self._epoch_lock = threading.Lock()
        self._active_provider: AIProvider | None = None
        self._auth_provider: CodexProvider | None = None
        self._voice_audio: dict[int, bytes] = {}
        self._pending_approval: _PendingApproval | None = None
        self._pending_lock = threading.Lock()

        # Voice runtime state
        self._vad = EnergyVad(local_mode=True)
        self._voice_gate = VoiceApprovalGate()
        self._mic: MicCapture | None = None
        self._early: EarlyTranscriber | None = None
        self._early_pending: threading.Event | None = None
        self._voice_inference_lock = threading.Lock()
        self._whisper_client: WhisperClient | FasterWhisperClient | None = None
        self._voice_active = False
        self._voice_starting = False
        self._voice_generation = 0

        self.router = notch.router
        self.router.set_ocr_finder(self.ocr.find_label if self.ocr.available else None)
        self.router.set_workflow_handler(self._match_workflow_command)

        self.executor = ActionExecutor(
            self.driver,
            self.notch.guard,
            on_approval=self._request_approval_blocking,
            on_marks=lambda marks: self._ui_marks.emit(marks),
            on_pointer=lambda x, y: self._ui_pointer.emit((x, y)),
        )

        self.executor.slow_actions = lambda: bool(self.notch.preferences.get("slow_actions"))

        # Wire UI thread updates
        self._ui_reply.connect(self.notch.append_assistant_reply)
        self._ui_final_reply.connect(self._final_reply)
        self._ui_transcript.connect(self._append_transcript)
        self.notch.chat_reset.connect(self.cancel_active_task)
        self._ui_preview.connect(self._preview)
        self._account_status.connect(self.notch.settings_page.show_status)
        self._workflows_changed.connect(self.notch._refresh_workflows)
        self.notch.settings_page.chatgpt_sign_in_requested.connect(self.sign_in_chatgpt)
        self.notch.setup_page.ai_setup.sign_in_requested.connect(self.sign_in_chatgpt)
        self._account_status.connect(self.notch.setup_page.ai_setup.status.setText)
        self._ui_state.connect(self.notch.set_agent_state)
        self._ui_task_active.connect(self.notch.set_task_active)
        self._ui_marks.connect(self._apply_marks)
        self._ui_numbers.connect(self._apply_numbers)
        self._ui_pointer.connect(self._apply_pointer)
        self._ui_approval_open.connect(self._show_approval_overlay)
        self._ui_approval_close.connect(self._close_approval_overlay)
        self._ui_voice_state.connect(self._sync_voice_ui)
        self._ui_models_loaded.connect(lambda models, err: self.notch.settings_page.set_browsed_models(models, error=err))

        # Wire Notch UI intents
        self.notch.message_submitted.connect(lambda text: self.submit_request(text, source="typed"))
        self.notch.voice_toggle_requested.connect(self._handle_voice_toggle_signal)
        self.notch.workflow_run_requested.connect(lambda name, vals: self.run_workflow(name, vals, source="ui"))
        self.notch.test_connection_requested.connect(self.test_active_connection)
        self.notch.settings_page.models_browse_requested.connect(self.fetch_models_for_ui)
        self.notch.settings_page.option_changed.connect(self._connection_changed)
        self.notch.setup_page.ai_setup.option_changed.connect(self._connection_changed)
        self.notch.stop_requested.connect(self.cancel_active_task)
        self.notch.approval_overlay.decided.connect(self._on_approval_decided)
        from core.preparation import PreparationController
        self.preparation = PreparationController(self)

    def _connection_changed(self, name, value):
        if name in ("provider", "model", "custom_base_url", "live_audio_opt_in"):
            self.cancel_active_task()

    def _append_transcript(self, epoch, text):
        if not self._is_cancelled(epoch):
            self.notch.append_user_transcript(text)

    def _final_reply(self, epoch, text):
        if not self._is_cancelled(epoch):
            self.notch.append_assistant_reply(text)

    def _preview(self, epoch, text):
        if not self._is_cancelled(epoch):
            self.notch.preview_reply(text)

    def sign_in_chatgpt(self):
        if self._auth_provider is not None or self.notch.preferences.get("provider") != "chatgpt":
            return
        try:
            provider = self._provider_factory(dict(self.notch.preferences), self.vault)
        except ProviderError as exc:
            self._account_status.emit(str(exc))
            return
        if not isinstance(provider, CodexProvider):
            return
        self._auth_provider = provider
        self._account_status.emit("Checking your ChatGPT account…")
        def login():
            try:
                provider.sign_in()
                self._account_status.emit("Signed in with ChatGPT.")
            except (ProviderError, OSError, ValueError):
                self._account_status.emit("ChatGPT sign-in did not complete. Check the connector and try again.")
            finally:
                self._auth_provider = None
        if self._async_turns:
            threading.Thread(target=login, daemon=True).start()
        else:
            login()

    # ---- Cancellation / Epoch -----------------------------------------
    def _next_epoch(self) -> int:
        with self._epoch_lock:
            self._epoch += 1
            epoch = self._epoch
            provider = self._active_provider
            self._active_provider = None
            self._voice_audio.clear()
        if provider is not None:
            try:
                provider.cancel()
            except Exception:
                pass
        return epoch

    def _is_cancelled(self, epoch: int) -> bool:
        with self._epoch_lock:
            return epoch != self._epoch

    def cancel_active_task(self) -> None:
        event("task", "cancel_requested")
        if hasattr(self, "preparation"):
            self.preparation.cancel()
        self._next_epoch()
        self.notch.preview_reply("")
        self.stop_voice()
        with self._pending_lock:
            pending = self._pending_approval
            self._pending_approval = None
        if pending is not None:
            pending.resolve(False, "cancel")
        self._ui_approval_close.emit()
        self._ui_pointer.emit((None, None))
        self._ui_task_active.emit(False)
        self._ui_state.emit("idle")

    # ---- Request Entry -------------------------------------------------
    def submit_request(self, text: str, *, source: str = "typed", audio: bytes = b"") -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        event("task", "request_submitted", source=source, characters=len(cleaned), has_audio=bool(audio))
        history = self.notch.config_store.load_chats()
        if source == "typed" and history and history[-1] == {"role": "user", "content": cleaned}:
            history = history[:-1]
        history = bounded_history(history)
        epoch = self._next_epoch()
        if source == "voice":
            self._ui_transcript.emit(epoch, cleaned)
            with self._epoch_lock:
                if epoch == self._epoch and self.notch.preferences.get("live_audio_opt_in"):
                    self._voice_audio[epoch] = audio
        if self._async_turns:
            t = threading.Thread(
                target=self._run_turn,
                args=(epoch, cleaned, source, history),
                name="NotchAgentTurn",
                daemon=True,
            )
            t.start()
        else:
            self._run_turn(epoch, cleaned, source, history)

    def run_workflow(self, name: str, values: dict[str, str] | None = None, *, source: str = "ui") -> None:
        """Execute a saved Workflow template with mandatory approval on sensitive steps."""
        event("workflow", "run_requested", source=source)
        wf = self.notch.workflow_store.load_all().get(name)
        if wf is None:
            event("workflow", "missing")
            self._ui_reply.emit(f"Could not find workflow '{name}'.")
            return
        try:
            rendered = render_workflow_steps(list(wf.steps), values or {})
        except ValueError as exc:
            index = exc.index if isinstance(exc, WorkflowValidationError) else 1
            self._ui_reply.emit(f"Workflow '{name}' stopped at step {index} of {len(wf.steps)}. {exc}")
            return

        epoch = self._next_epoch()
        if self._async_turns:
            t = threading.Thread(
                target=self._run_workflow_steps,
                args=(epoch, name, rendered, source),
                name="NotchWorkflowTurn",
                daemon=True,
            )
            t.start()
        else:
            self._run_workflow_steps(epoch, name, rendered, source)

    # ---- Turn Execution ------------------------------------------------
    def _run_workflow_steps(
        self,
        epoch: int,
        name: str,
        steps: list[str],
        source: str,
    ) -> None:
        event("workflow", "run_started", steps=len(steps), source=source)
        self._ui_task_active.emit(True)
        self._ui_state.emit("think")
        index = 1
        bound_window = None
        try:
            validate_workflow(steps)
            for index, raw_step in enumerate(steps, 1):
                event("workflow", "step_started", index=index)
                def stopped():
                    return self._is_cancelled(epoch) or (
                        bound_window is not None and not same_window(self.driver.foreground_window(), bound_window))
                if stopped():
                    raise ValueError("Task stopped or focused window changed.")
                res = self.router.route(raw_step, driver=self.driver, source=source, is_cancelled=stopped)
                if res.failed or res.used_ai or res.route == "workflow":
                    raise ValueError(res.message or "Unsupported local step.")
                if res.window is not None:
                    if bound_window is not None and not same_window(res.window, bound_window):
                        raise ValueError("Focused window changed.")
                    bound_window = res.window
                if stopped():
                    raise ValueError("Task stopped or focused window changed.")
                if res.steps:
                    ex = self.executor.execute_batch(
                        res.steps,
                        task_id=epoch,
                        is_cancelled=stopped,
                        target_label=res.target_control.name if res.target_control else "",
                        is_numbered_control=res.requires_mandatory_approval,
                        is_sensitive_workflow=True,
                    )
                    if not ex.ok:
                        raise ValueError(ex.message or "Action did not complete.")
                    if res.steps[-1].action == "open":
                        bound_window = None
                elif res.route == "clear_marks":
                    self._ui_marks.emit([])
                elif res.route == "numbers" and res.number_action in ("show", "hide"):
                    self._ui_numbers.emit(res.numbered_entries)
                elif res.route != "assertion":
                    raise ValueError(res.message or "Step did not complete.")
            if stopped():
                raise ValueError("Task stopped or focused window changed.")
            self._ui_state.emit("done")
            event("workflow", "run_completed", steps=len(steps))
            self._ui_reply.emit(f"Finished workflow '{name}'.")
        except ValueError as exc:
            event("workflow", "run_blocked", index=index)
            if isinstance(exc, WorkflowValidationError):
                index = exc.index
            self._ui_state.emit("error")
            self._ui_reply.emit(f"Workflow '{name}' stopped at step {index} of {len(steps)}. {exc}")
        except Exception:
            event("workflow", "run_exception", index=index)
            self._ui_state.emit("error")
            self._ui_reply.emit(f"Workflow '{name}' stopped at step {index} of {len(steps)}. Desktop check failed.")
        finally:
            if not self._is_cancelled(epoch):
                self._ui_task_active.emit(False)

    def _run_turn(self, epoch: int, text: str, source: str, history=None) -> None:
        event("task", "turn_started", source=source)
        self._ui_task_active.emit(True)
        self._ui_state.emit("think")
        try:
            result = self.router.route(text, driver=self.driver, source=source, is_cancelled=lambda: self._is_cancelled(epoch))
            event("task", "routed", route=result.route, failed=result.failed, uses_ai=result.used_ai)
            if self._is_cancelled(epoch):
                return
            if result.failed:
                self._ui_state.emit("error")
                self._ui_reply.emit(result.message)
                return
            if result.route == "clear_marks":
                self._ui_marks.emit([])
                self._ui_state.emit("done")
                return
            if self._is_cancelled(epoch):
                return

            # 1. Numbered Controls show/hide
            if result.route == "numbers" and result.number_action in ("show", "hide"):
                if result.number_action == "show":
                    self._ui_numbers.emit(result.numbered_entries)
                    self.local_completed.emit(text, bool(result.numbered_entries), result.message)
                else:
                    self._ui_numbers.emit([])
                self._ui_state.emit("done")
                if result.message:
                    self._ui_reply.emit(result.message)
                return

            # 2. Local Commands / Numbers click / Workflow / Local Pointing (zero AI call)
            if not result.used_ai:
                if result.workflow_name:
                    self._run_workflow_steps(epoch, result.workflow_name, list(result.workflow_steps), source)
                    return
                if result.route == "numbers" and result.number_action == "click":
                    self._ui_numbers.emit([])
                if result.steps:
                    ex = self.executor.execute_batch(
                        result.steps,
                        task_id=epoch,
                        is_cancelled=lambda: self._is_cancelled(epoch) or (
                            result.window is not None and not same_window(self.driver.foreground_window(), result.window)),
                        target_label=result.target_control.name if result.target_control else "",
                        is_numbered_control=result.requires_mandatory_approval,
                    )
                    self.local_completed.emit(text, ex.ok, ex.message)
                    if not ex.ok:
                        self._ui_state.emit("error" if not ex.cancelled else "idle")
                        if ex.message:
                            self._ui_reply.emit(ex.message)
                        return
                    self._ui_state.emit("done")
                    if result.message:
                        self._ui_reply.emit(result.message)
                    elif ex.message:
                        self._ui_reply.emit(ex.message)
                elif result.message:
                    self._ui_state.emit("done")
                    self._ui_reply.emit(result.message)
                return

            # 3. Active AI provider tool loop (up to MAX_TOOL_ROUNDS = 20)
            self._run_ai_loop(epoch, result.ai_prompt, history or [])
        except ProviderError as exc:
            event("task", "provider_error")
            if not self._is_cancelled(epoch):
                self._ui_state.emit("error")
                self._ui_reply.emit(str(exc))
        except Exception as exc:
            event("task", "turn_exception")
            if not self._is_cancelled(epoch):
                self._ui_state.emit("error")
                self._ui_reply.emit(friendly_error("Notch", str(exc)))
        finally:
            event("task", "turn_finished", cancelled=self._is_cancelled(epoch))
            with self._epoch_lock:
                self._voice_audio.pop(epoch, None)
            if not self._is_cancelled(epoch):
                self._ui_task_active.emit(False)

    def _run_ai_loop(self, epoch: int, prompt: str, history) -> None:
        prefs = dict(self.notch.preferences)
        provider = self._provider_factory(prefs, self.vault)
        event("provider", "session_started", provider=type(provider).__name__)
        with self._epoch_lock:
            if epoch != self._epoch:
                return
            self._active_provider = provider
        try:
            provider.custom_instructions = str(prefs.get("custom_instructions") or "")
            provider.on_preview = lambda text: self._ui_preview.emit(epoch, text)
            provider.tools_enabled = not conversation_only(prompt, history)
            if isinstance(provider, LiveVoiceProvider):
                with self._epoch_lock:
                    provider.audio_pcm = self._voice_audio.pop(epoch, b"")
                def frame_source():
                    if self._is_cancelled(epoch):
                        raise ProviderError("Task stopped.")
                    window = self.driver.foreground_window()
                    frame = self.driver.capture_screen()
                    controls = self.driver.list_controls(window.hwnd)
                    if not same_window(self.driver.foreground_window(), window):
                        raise ProviderError("Focused window changed during Live capture.")
                    provider.observation = (window, frame, tuple(controls))
                    return encode_frame_jpeg_b64(frame)
                provider.frame_source = frame_source
            self._run_provider_rounds(epoch, prompt, provider, history)
        finally:
            event("provider", "session_finished", provider=type(provider).__name__)
            if isinstance(provider, (CodexProvider, LiveVoiceProvider)):
                provider.cancel()
            with self._epoch_lock:
                if self._active_provider is provider:
                    self._active_provider = None

    def _run_provider_rounds(self, epoch, prompt, provider, history):
        convo: list[dict[str, Any]] = [*history, {"role": "user", "content": prompt}]

        seen_call_ids = set()
        for _round in range(MAX_TOOL_ROUNDS):
            event("provider", "round_started", number=_round + 1, tools=provider.tools_enabled)
            if self._is_cancelled(epoch):
                return
            self._ui_state.emit("scan")
            shot_b64, controls_text = None, ""
            if provider.tools_enabled:
                window = self.driver.foreground_window()
                frame = self.driver.capture_screen()
                shot_b64 = encode_frame_jpeg_b64(frame) or None
                controls = self.driver.list_controls(window.hwnd)
                if not same_window(self.driver.foreground_window(), window):
                    self._ui_reply.emit("Foreground changed during capture. Request stopped.")
                    return
                controls_text = format_untrusted_controls(controls) if controls and self.notch.preferences.get("share_controls") else ""

            self._ui_state.emit("think")
            if isinstance(provider, LiveVoiceProvider) and provider.tools_enabled:
                provider.observation = (window, frame, tuple(controls))
            request_started = time.monotonic()
            event("provider", "request_started", round=_round + 1)
            try:
                resp = provider.ask(convo, screenshot_b64=shot_b64, controls_text=controls_text)
            except Exception:
                event("provider", "request_failed", round=_round + 1,
                      elapsed_ms=round((time.monotonic() - request_started) * 1000))
                raise
            event("provider", "round_received", has_action=resp.tool_call is not None,
                  has_reply=bool(resp.text.strip()),
                  elapsed_ms=round((time.monotonic() - request_started) * 1000))
            if self._is_cancelled(epoch):
                return

            if resp.leaked_tool_markup:
                self._ui_state.emit("error")
                self._ui_reply.emit("The AI wrote raw action markup instead of a safe tool call, so Notch did not run it.")
                return

            if resp.tool_call is None:
                self._ui_state.emit("done")
                if resp.text.strip():
                    self._ui_final_reply.emit(epoch, resp.text.strip())
                return

            if not provider.tools_enabled:
                raise ProviderError("Desktop actions are unavailable for this conversation reply.")
            if resp.tool_call.name != "desktop":
                self._ui_state.emit("error")
                self._ui_reply.emit(f"Blocked unknown tool request: {resp.tool_call.name}.")
                return

            if not resp.tool_call.id or resp.tool_call.id in seen_call_ids:
                self._ui_reply.emit("Duplicate or unidentified desktop call. Task stopped.")
                return
            seen_call_ids.add(resp.tool_call.id)
            raw_actions = resp.tool_call.arguments.get("actions")
            if not isinstance(raw_actions, list):
                self._ui_state.emit("error")
                self._ui_reply.emit("The AI sent an invalid action batch.")
                return

            ex = self.executor.execute_batch(
                raw_actions,
                task_id=epoch,
                observation=provider.observation if isinstance(provider, LiveVoiceProvider) else (window, frame, tuple(controls)),
                is_cancelled=lambda: self._is_cancelled(epoch),
            )
            event("provider", "action_result", ok=ex.ok, executed=ex.steps_executed)
            if not ex.ok:
                self._ui_state.emit("error" if not ex.cancelled else "idle")
                if ex.message:
                    self._ui_reply.emit(ex.message)
                return

            append_result(convo, resp.tool_call, f"Executed {ex.steps_executed} step(s). Inspect the current screen.")

        self._ui_state.emit("done")
        self._ui_reply.emit("Stopped after 20 action rounds to stay safe.")

    # ---- Workflow voice/text routing -----------------------------------
    def _match_workflow_command(self, text: str, source: str) -> RouteResult | None:
        low = text.strip().lower()
        if low.startswith("list workflows"):
            names = sorted(self.notch.workflow_store.load_all().keys())
            msg = f"Saved workflows: {', '.join(names)}." if names else "No saved workflows yet."
            return RouteResult(route="workflow", message=msg)
        if low.startswith("save workflow") or low.startswith("delete workflow"):
            if source == "voice":
                return RouteResult(route="workflow", message="Voice cannot save or delete workflows. Use the Workflows tab.")
            store = self.notch.workflow_store
            if low.startswith("save workflow"):
                match = re.fullmatch(r"save workflow\s+(.+?)\s+(\[.*\])", text, re.I | re.S)
                if not match:
                    return RouteResult("workflow", failed=True, message="Use save workflow NAME followed by a JSON list of commands.")
                try:
                    lines = json.loads(match[2])
                    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
                        raise ValueError("Expected a list of commands.")
                    if match[1] in store.load_all():
                        raise ValueError("Workflow already exists. Edit it in Workflows.")
                    store.save(match[1], lines, source=source)
                except ValueError as exc:
                    return RouteResult("workflow", failed=True, message=str(exc))
                message = "Workflow saved."
            else:
                if not store.delete(text[len("delete workflow"):].strip(), source=source):
                    return RouteResult("workflow", failed=True, message="Workflow not found.")
                message = "Workflow deleted."
            self._workflows_changed.emit()
            return RouteResult("workflow", message=message)
        if low.startswith("run workflow"):
            argument = text[len("run workflow"):].strip()
            match = re.fullmatch(r"(.+?)(?:\s+with\s+(.+)|\s+(\{.*\}))?", argument, re.I | re.S)
            if not match:
                return RouteResult("workflow", failed=True, message="Specify a workflow name.")
            name = match[1]
            wf = self.notch.workflow_store.load_all().get(name)
            if wf is None:
                return RouteResult(route="workflow", message=f"No workflow named '{name}'.")
            try:
                if match[2] and len(wf.placeholders) == 1:
                    values = {wf.placeholders[0]: match[2]}
                else:
                    values = json.loads(match[3]) if match[3] else {}
                if not isinstance(values, dict) or set(values) != set(wf.placeholders) or not all(
                    isinstance(v, str) for v in values.values()
                ):
                    raise ValueError("Supply the workflow fields or fill them in the Workflows tab.")
                steps = render_workflow_steps(list(wf.steps), values)
            except ValueError as exc:
                return RouteResult("workflow", failed=True, message=str(exc))
            return RouteResult("workflow", workflow_name=name, workflow_steps=tuple(steps))
        return None

    # ---- Approval Bridge -----------------------------------------------
    def _request_approval_blocking(self, request: ApprovalRequest) -> tuple[bool, str]:
        event("approval", "opened", risk=request.risk, voice_allowed=request.voice_allowed)
        pending = _PendingApproval(request)
        with self._pending_lock:
            self._pending_approval = pending
        self._voice_gate.reset()
        self._ui_state.emit("approval")
        self._ui_approval_open.emit(request)
        pending.event.wait(timeout=26.0)
        with self._pending_lock:
            if self._pending_approval is pending:
                self._pending_approval = None
        self._ui_state.emit("think")
        event("approval", "closed", approved=pending.approved, source=pending.source)
        return (pending.approved, pending.source)

    def _show_approval_overlay(self, request: ApprovalRequest) -> None:
        self.notch.approval_overlay.open_request(
            token=request.token,
            title=request.facts.title,
            detail_text=request.facts.detail_text,
            risk=request.risk,
            needs_scroll=request.facts.needs_scroll,
            voice_allowed=request.voice_allowed,
        )

    def _close_approval_overlay(self) -> None:
        if self.notch.approval_overlay.is_open:
            self.notch.approval_overlay.dismiss()

    def _on_approval_decided(self, token: str, approved: bool, source: str) -> None:
        with self._pending_lock:
            pending = self._pending_approval
        if pending is not None and pending.request.token == token:
            pending.resolve(approved, source)

    # ---- Overlay Slot Handlers (Qt main thread) ------------------------
    def _apply_marks(self, steps: list[ActionStep]) -> None:
        marks = [
            OverlayMark(kind=s.action, x=s.x, y=s.y, x2=s.x2, y2=s.y2, text=s.text)
            for s in steps
            if s.action in ("label", "box", "line")
        ]
        self.notch.overlay.set_marks(marks)

    def _apply_numbers(self, entries: list) -> None:
        badges = [NumberBadge(e.number, e.control.x, e.control.y, e.control.w, e.control.h) for e in entries]
        self.notch.overlay.set_numbers(badges)

    def _apply_pointer(self, coords: tuple[float | None, float | None]) -> None:
        self.notch.overlay.set_virtual_pointer(coords[0], coords[1])

    # ---- Voice Pipeline ------------------------------------------------
    def _handle_voice_toggle_signal(self) -> None:
        if self._voice_active or self._voice_starting:
            self.stop_voice()
        else:
            self.request_voice_start()

    def request_voice_start(self):
        event("voice", "start_requested")
        if self._voice_active or self._voice_starting:
            return
        if not self._async_turns:
            return self.start_voice()
        self._voice_starting = True
        generation = self._voice_generation
        def start():
            try:
                self.start_voice(generation=generation)
            except Exception:
                event("voice", "start_exception")
                if generation == self._voice_generation:
                    self._ui_voice_state.emit(False)
                    self._ui_reply.emit("Voice could not start. Check voice installation and microphone access.")
            finally:
                self._voice_starting = False
        threading.Thread(target=start, name="NotchVoiceStart", daemon=True).start()

    def start_voice(self, *, generation=None) -> bool:
        generation = self._voice_generation if generation is None else generation
        if self.preparation.busy:
            event("voice", "start_blocked", reason="preparation_busy")
            self._ui_reply.emit("Finish or cancel runtime preparation before starting voice control.")
            self._ui_voice_state.emit(False)
            return False
        if not self.notch.preferences.get("voice_enabled", True):
            event("voice", "start_blocked", reason="disabled")
            self._ui_voice_state.emit(False)
            self._ui_reply.emit("Voice control is turned off in Settings > Voice.")
            return False

        # Never silently fall back to cloud audio if local Whisper is unavailable!
        if self.whisper_server.base_url():
            self._whisper_client = self._whisper_client_factory(self.whisper_server.base_url())
        elif self.whisper_server.available() and self.whisper_server.start():
            self._whisper_client = self._whisper_client_factory(self.whisper_server.base_url())
        elif self._use_faster_whisper_fallback and faster_whisper_available():
            event("voice", "local_backend_selected", backend="faster_whisper")
            if not isinstance(self._whisper_client, FasterWhisperClient):
                self._whisper_client = FasterWhisperClient()
        else:
            event("voice", "start_blocked", reason="local_model_unavailable")
            self._ui_voice_state.emit(False)
            self._ui_reply.emit(
                "Local Whisper isn't installed in %LOCALAPPDATA%\\Notch\\vendor yet. "
                "Notch did not switch to a cloud audio service."
            )
            return False

        if generation != self._voice_generation:
            return False
        self._vad.reset()
        self._early = EarlyTranscriber(self._transcribe_safe, self.router.local_commands)
        self._early_pending = None
        self._mic = self._mic_factory(self._on_pcm_frame)
        if not self._mic.start():
            event("voice", "start_blocked", reason="microphone_unavailable")
            self._ui_voice_state.emit(False)
            self._ui_reply.emit(friendly_error("Microphone", "microphone unavailable"))
            return False

        if generation != self._voice_generation:
            self._mic.stop()
            self._mic = None
            return False
        self._voice_active = True
        event("voice", "started")
        self._ui_voice_state.emit(True)
        return True

    def stop_voice(self) -> None:
        if self._voice_active:
            event("voice", "stopped")
        self._voice_generation += 1
        self._voice_active = False
        mic = self._mic
        self._mic = None
        if mic is not None:
            mic.stop()
        self._vad.reset()
        if self._early is not None:
            self._early.reset()
        self._early_pending = None
        self._ui_voice_state.emit(False)

    def _on_mic_stall(self) -> None:
        event("voice", "microphone_stalled")
        self.stop_voice()
        self._ui_reply.emit("Microphone stopped sending audio. Try pressing ` again.")

    def _sync_voice_ui(self, active: bool) -> None:
        self.notch._listening = active
        self.notch.ptt_btn.set_active(active)
        if not active and not self._pending_approval:
            self.notch.set_task_active(False)
            self.notch.set_agent_state("idle")

    def _transcribe_safe(self, pcm: bytes) -> str:
        if self._whisper_client is None:
            return ""
        try:
            self._whisper_client.language = str(self.notch.preferences.get("speech_language") or "auto")
            return self._whisper_client.transcribe(pcm)
        except WhisperError as exc:
            self.stop_voice()
            self._ui_reply.emit(friendly_error("Whisper", str(exc)))
            return ""

    def _on_pcm_frame(self, pcm: bytes) -> None:
        generation = self._voice_generation
        if not self._voice_active:
            return
        # Local-only voice approval gate while Approval Sheet is open
        with self._pending_lock:
            pending = self._pending_approval
        if pending is not None:
            self._voice_gate.observe_frame(pcm)

        ev = self._vad.push_frame(pcm)
        if ev.kind in ("onset", "early_pause", "utterance"):
            event("voice", "vad_event", kind=ev.kind,
                  audio_ms=len(ev.audio) // 32)
        if ev.kind == "early_pause" and pending is None and self._early is not None:
            early = self._early
            def run_early(completion=None):
                try:
                    with self._voice_inference_lock:
                        hit = early.try_early_command(ev.audio)
                    event("voice", "early_transcription_finished", matched=hit is not None)
                    if hit is not None and generation == self._voice_generation and self._voice_active:
                        transcript, _steps = hit
                        self.submit_request(transcript, source="voice")
                except Exception:
                    event("voice", "early_transcription_failed")
                finally:
                    if completion is not None:
                        completion.set()
            if self._async_turns:
                completion = threading.Event()
                self._early_pending = completion
                threading.Thread(target=run_early, args=(completion,), name="NotchVoiceEarly", daemon=True).start()
            else:
                run_early()
        elif ev.kind == "utterance":
            early, early_pending = self._early, self._early_pending
            self._early = EarlyTranscriber(self._transcribe_safe, self.router.local_commands)
            self._early_pending = None
            def run_utterance():
                if early_pending is not None:
                    early_pending.wait()
                if generation != self._voice_generation or not self._voice_active:
                    return
                if pending is None and early is not None and early.already_fired:
                    return
                with self._voice_inference_lock:
                    text = self._transcribe_safe(ev.audio)
                event("voice", "transcription_finished", has_text=bool(text))
                if generation != self._voice_generation or not self._voice_active:
                    return
                if pending is not None:
                    decision = self._voice_gate.evaluate_transcript(
                        text, risk=pending.request.risk,
                        target_label=("ok" if pending.request.voice_allowed else ""),
                    )
                    if decision == "deny":
                        pending.resolve(False, "voice")
                        self._ui_approval_close.emit()
                    elif decision == "allow" and pending.request.voice_allowed:
                        pending.resolve(True, "voice")
                        self._ui_approval_close.emit()
                elif text:
                    self.submit_request(text, source="voice", audio=ev.audio)
            if self._async_turns:
                threading.Thread(target=run_utterance, name="NotchVoiceTranscript", daemon=True).start()
            else:
                run_utterance()

    def fetch_models_for_ui(self, provider_id: str) -> None:
        """Fetch live vision-capable models on a background thread for Settings > More models."""
        def _fetch() -> None:
            from providers.catalog import fetch_provider_models

            try:
                base_url = str(self.notch.preferences.get("custom_base_url") or "")
                key = self.vault.get_key(provider_id, base_url=base_url if provider_id == "custom" else "")
                if self._model_fetcher is not None:
                    models = self._model_fetcher(provider_id, key, base_url)
                else:
                    models = fetch_provider_models(provider_id, api_key=key, custom_base_url=base_url)
                self._ui_models_loaded.emit(models, "")
            except Exception as exc:
                self._ui_models_loaded.emit([], friendly_error(provider_id, str(exc)))

        if self._async_turns:
            threading.Thread(target=_fetch, name="NotchModelFetch", daemon=True).start()
        else:
            _fetch()

    def test_active_connection(self) -> None:
        """Probe the configured AI provider/gateway on a background thread."""
        def _probe() -> None:
            try:
                provider = self._provider_factory(dict(self.notch.preferences), self.vault)
                if isinstance(provider, LiveVoiceProvider):
                    try:
                        provider._connect()
                        msg = f"Connected to {provider.display_name}. Live session is ready."
                    finally:
                        provider.cancel()
                elif hasattr(provider, "probe_vision"):
                    ok = provider.probe_vision()
                    msg = (
                        f"Connected to {provider.display_name} and vision probe succeeded."
                        if ok
                        else f"Could not reach {provider.display_name} or the model does not support images."
                    )
                else:
                    msg = f"{provider.display_name} is configured and ready."
                self._account_status.emit(msg)
            except Exception:
                self._account_status.emit("Connection test failed. Check your model, address, and key.")

        if self._async_turns:
            threading.Thread(target=_probe, name="NotchProbe", daemon=True).start()
        else:
            _probe()

    def shutdown(self) -> None:
        self.preparation.cancel()
        self.preparation.cancel_practice()
        if self._auth_provider is not None:
            self._auth_provider.cancel()
        self.cancel_active_task()
        self.whisper_server.stop()
        self.llama_server.stop()
