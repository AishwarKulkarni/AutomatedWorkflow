import json
import os
import re
import datetime
import threading
from PyQt6.QtCore import QThread, pyqtSignal
from .llm_client import LLMClient
from .tools import AGENT_TOOLS
from .prompts import BASE_SYSTEM_PROMPT
from .memory_manager import DEFAULT_MEMORY_PATH, extract_and_update_memory, get_memory_prompt
from .workflow_manager import get_workflow_catalog_prompt, read_workflow
from automation.action_controller import ActionController
from automation.perception import capture_screen, read_screen_ocr

class AgentManager(QThread):
    """
    A deep module that orchestrates the conversational loop.
    Owns the history, communicates with the LLM, and executes workflow actions.
    Maintains a bounded sliding window of recent turns in active LLM context with
    compacted prior-turn tool payloads, while preserving the complete session
    transcript for UI rendering and disk archiving.
    """
    DEFAULT_MAX_CONTEXT_TURNS = 6
    chunk = pyqtSignal(str)
    history_updated = pyqtSignal(list)
    finished_ok = pyqtSignal()
    failed = pyqtSignal(str)
    status_updated = pyqtSignal(str)

    @staticmethod
    def _get_action_status(action_name: str, target_app: str | None = None) -> str:
        """Returns a concise, plain-text non-emoji description for an automation action."""
        status_map = {
            "FocusApp": "Focusing app",
            "SendShortcut": "Sending shortcut",
            "TypeText": "Typing text",
            "CopyToClipboard": "Copying to clipboard",
            "Paste": "Pasting",
            "ClickAt": "Clicking",
            "ShowMessage": "Showing message",
            "ClearMessage": "Clearing message",
            "ClearTextField": "Clearing text field",
            "ToggleVoiceTyping": "Toggling voice typing",
            "ReadWindowText": "Reading screen text",
            "WaitForText": "Waiting for text",
            "read_screen_ocr": "Reading screen OCR",
            "capture_screen": "Capturing screen",
        }
        if action_name in status_map:
            return status_map[action_name]
        if action_name:
            clean_name = re.sub(r"([a-z])([A-Z])", r"\1 \2", action_name).lower()
            return f"Executing {clean_name}"
        return "Executing actions"

    @staticmethod
    def _resolve_max_context_turns(max_context_turns: int | None) -> int:
        """Resolves the sliding-window turn cap from argument, env, or default."""
        if max_context_turns is not None:
            return max(1, int(max_context_turns))
        env_val = os.getenv("MAX_CONTEXT_TURNS", "").strip()
        if env_val:
            try:
                return max(1, int(env_val))
            except ValueError:
                pass
        return AgentManager.DEFAULT_MAX_CONTEXT_TURNS

    @staticmethod
    def _compact_tool_message(tool_msg: dict) -> dict:
        """Replaces heavy prior-turn tool output with a concise one-line summary."""
        name = tool_msg.get("name", "") or "tool"
        raw_content = tool_msg.get("content", "")
        summary = ""
        try:
            parsed = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
        except (TypeError, ValueError):
            parsed = None

        if name == "read_workflow" and isinstance(parsed, dict):
            wf_name = parsed.get("workflow_name", "")
            if parsed.get("success"):
                summary = f"[read_workflow('{wf_name}'): loaded; re-read if needed before executing actions]"
            else:
                err = str(parsed.get("error", "failed"))[:100]
                summary = f"[read_workflow('{wf_name}'): failed ({err})]"
        elif name == "execute_actions" and isinstance(parsed, list):
            total = len(parsed)
            ok_count = sum(1 for item in parsed if isinstance(item, dict) and item.get("success"))
            if ok_count == total:
                summary = f"[execute_actions: {ok_count}/{total} succeeded]"
            else:
                first_err = next(
                    (str(item.get("error", "failed"))[:100] for item in parsed if isinstance(item, dict) and not item.get("success")),
                    "failed",
                )
                summary = f"[execute_actions: {ok_count}/{total} succeeded; stopped: {first_err}]"
        elif name == "read_screen_ocr" and isinstance(parsed, dict):
            if parsed.get("success"):
                text_len = len(str(parsed.get("text", "")))
                summary = f"[read_screen_ocr: ok ({text_len} chars)]"
            else:
                err = str(parsed.get("error", "failed"))[:100]
                summary = f"[read_screen_ocr: failed ({err})]"
        elif name == "capture_screen" and isinstance(parsed, dict):
            if parsed.get("success"):
                w = parsed.get("width", "?")
                h = parsed.get("height", "?")
                summary = f"[capture_screen: ok ({w}x{h})]"
            else:
                err = str(parsed.get("error", "failed"))[:100]
                summary = f"[capture_screen: failed ({err})]"
        else:
            snippet = str(raw_content).replace("\n", " ").strip()[:120]
            summary = f"[{name}: {snippet}]"

        compacted = dict(tool_msg)
        compacted["content"] = summary
        return compacted

    def _build_context_messages(self) -> list[dict]:
        """
        Builds a bounded sliding-window message list from self.history.
        Retains up to self.max_context_turns recent user turns, compacting tool
        outputs from prior turns while keeping the active turn's tool outputs full.
        """
        turns: list[list[dict]] = []
        current_turn: list[dict] | None = None
        for msg in self.history:
            if msg.get("role") == "user":
                if current_turn is not None:
                    turns.append(current_turn)
                current_turn = [msg]
            elif current_turn is not None:
                current_turn.append(msg)
        if current_turn is not None:
            turns.append(current_turn)

        window_turns = turns[-self.max_context_turns:] if turns else []
        sanitized: list[dict] = []

        for turn_idx, turn in enumerate(window_turns):
            is_prior_turn = turn_idx < len(window_turns) - 1
            i = 0
            while i < len(turn):
                msg = turn[i]
                role = msg.get("role")

                if role == "user":
                    sanitized.append(dict(msg))
                    i += 1
                    continue

                if role == "assistant":
                    tool_calls = msg.get("tool_calls") or []
                    content = msg.get("content")
                    if tool_calls:
                        expected_ids = [tc.get("id") for tc in tool_calls if tc.get("id")]
                        j = i + 1
                        following_tools: list[dict] = []
                        while j < len(turn) and turn[j].get("role") == "tool":
                            following_tools.append(turn[j])
                            j += 1

                        tool_by_id = {
                            t.get("tool_call_id"): t for t in following_tools if t.get("tool_call_id")
                        }
                        if expected_ids and all(tc_id in tool_by_id for tc_id in expected_ids):
                            m_copy = dict(msg)
                            if not content:
                                m_copy["content"] = None
                            sanitized.append(m_copy)
                            for tc_id in expected_ids:
                                t_msg = tool_by_id[tc_id]
                                sanitized.append(
                                    self._compact_tool_message(t_msg) if is_prior_turn else dict(t_msg)
                                )
                        elif content and str(content).strip():
                            sanitized.append({"role": "assistant", "content": content})
                        i = j
                        continue

                    if content and str(content).strip():
                        sanitized.append({"role": "assistant", "content": content})
                    i += 1
                    continue

                # Skip stray/orphan tool messages not paired with a preceding tool_calls assistant message
                i += 1

        return sanitized

    def __init__(
        self,
        action_controller: ActionController,
        max_context_turns: int | None = None,
        memory_path: str | None = None,
    ):
        super().__init__()
        self.max_context_turns = self._resolve_max_context_turns(max_context_turns)
        self.memory_path = memory_path or DEFAULT_MEMORY_PATH
        self.history = []          # Active sliding-window session messages sent to LLM
        self.session_history = []  # Full session transcript across turns for UI / archiving
        self.is_cancelled = False
        self.client = LLMClient()
        self.action_controller = action_controller
        self._new_prompt = None
        self._memory_threads: list[threading.Thread] = []

    def update_memory_from_session(
        self,
        session_history: list[dict] | None = None,
        background: bool = False,
    ) -> bool:
        """
        Extracts durable user facts from a completed session into Memory.md.
        When background=True, runs in a worker thread so UI resets stay instant.
        """
        snapshot = [dict(m) for m in (session_history if session_history is not None else self.session_history)]
        if not snapshot:
            return False

        if background:
            def _worker():
                extract_and_update_memory(snapshot, self.client, memory_path=self.memory_path)

            thread = threading.Thread(target=_worker, daemon=False)
            self._memory_threads = [t for t in self._memory_threads if t.is_alive()]
            self._memory_threads.append(thread)
            thread.start()
            return True

        return extract_and_update_memory(snapshot, self.client, memory_path=self.memory_path)

    def wait_for_memory_updates(self, timeout: float = 5.0):
        """Waits briefly for any in-flight background memory extraction threads."""
        for thread in list(self._memory_threads):
            if thread.is_alive():
                thread.join(timeout=timeout)
        self._memory_threads = [t for t in self._memory_threads if t.is_alive()]

    def add_user_message(self, text: str):
        user_msg = {"role": "user", "content": text}
        self.history.append(user_msg)
        self.session_history.append(user_msg)
        self._new_prompt = True
        self.history_updated.emit(self.session_history)

    def clear_turn_history(self):
        """Clears active turn messages sent to the LLM."""
        self.history.clear()

    def clear_history(self):
        """Clears both active turn and session history."""
        self.history.clear()
        self.session_history.clear()
        self.history_updated.emit(self.session_history)

    def save_transcript(self, filepath: str | None = None) -> str:
        """
        Archive the session conversation transcript to disk in Markdown format.
        Preserves the full multi-turn conversation without contaminating active LLM context.
        """
        history = self.session_history if self.session_history else self.history
        if not history:
            return ""
        os.makedirs("conversations", exist_ok=True)
        if not filepath:
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            filepath = os.path.join("conversations", f"chat_{timestamp}.md")
        with open(filepath, "w", encoding="utf-8") as f:
            for msg in history:
                if msg.get("role") == "assistant" and not msg.get("content") and not msg.get("tool_calls"):
                    continue
                role = "YOU" if msg.get("role") == "user" else "NOTCH"
                f.write(f"### {role}\n")
                if msg.get("tool_calls"):
                    for tc in msg["tool_calls"]:
                        fn = tc.get("function", {})
                        f.write(f"**Tool Call:** {fn.get('name')}\n```json\n{fn.get('arguments')}\n```\n")
                if msg.get("content"):
                    f.write(f"{msg['content']}\n")
                f.write("\n")
        return filepath

    def run(self):
        if not self.client.is_configured():
            if not self.is_cancelled:
                self.failed.emit("No GROQ_API_KEY set in .env")
            return

        workflow_catalog = get_workflow_catalog_prompt()
        system_additions = self.action_controller.get_system_prompt_additions()
        memory_prompt = get_memory_prompt(self.memory_path)
        tools = AGENT_TOOLS
        prompt_parts = [BASE_SYSTEM_PROMPT]
        if memory_prompt:
            prompt_parts.append(memory_prompt.strip())
        prompt_parts.append(workflow_catalog)
        prompt_parts.append(system_additions)
        system_content = "\n\n".join(part for part in prompt_parts if part)
        actions_executed = False

        while not self.is_cancelled:
            if not self.history or self.history[-1]["role"] == "assistant":
                break

            turn_messages = self._build_context_messages()
            if not turn_messages:
                break

            messages = [{"role": "system", "content": system_content}] + turn_messages

            try:
                tool_calls_accumulator = {}
                assistant_msg = {"role": "assistant", "content": ""}
                self.history.append(assistant_msg)
                self.session_history.append(assistant_msg)
                self.history_updated.emit(self.session_history)

                for content_chunk, current_tool_calls in self.client.stream_chat(messages, tools, lambda: self.is_cancelled):
                    if self.is_cancelled:
                        break
                    if content_chunk:
                        assistant_msg["content"] += content_chunk
                        self.chunk.emit(content_chunk)
                    if current_tool_calls:
                        tool_calls_accumulator.update(current_tool_calls)

                if self.is_cancelled:
                    break

                if tool_calls_accumulator:
                    parsed_calls = []
                    for idx, tc in sorted(tool_calls_accumulator.items()):
                        try:
                            parsed_calls.append({
                                "id": tc["id"],
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": tc["arguments"] if tc["arguments"] else "{}"
                                }
                            })
                        except Exception:
                            pass

                    if parsed_calls:
                        assistant_msg["tool_calls"] = parsed_calls
                        self.history_updated.emit(self.session_history)

                        # Execute all tool calls
                        for call in parsed_calls:
                            if self.is_cancelled:
                                break
                            fn = call.get("function", {})
                            name = fn.get("name", "")
                            try:
                                args = json.loads(fn.get("arguments", "{}"))
                            except json.JSONDecodeError:
                                args = {}

                            if name == "read_workflow":
                                self.status_updated.emit("Reading guide")
                                wf_name = args.get("workflow_name", "")
                                res = read_workflow(wf_name)
                                result_content = json.dumps(res)

                            elif name == "execute_actions":
                                self.status_updated.emit("Executing actions")
                                actions = args.get("actions", [])
                                batch_results = []
                                for action in actions:
                                    if self.is_cancelled:
                                        break
                                    a_name = action.get("action_name", "")
                                    a_args = action.get("args", [])
                                    a_app = action.get("target_app")
                                    action_status = self._get_action_status(a_name, a_app)
                                    self.status_updated.emit(action_status)
                                    res = self.action_controller.execute_action(a_name, a_args, a_app)
                                    batch_results.append(res)
                                    if not res.get("success", False):
                                        break
                                if any(r.get("success") for r in batch_results):
                                    actions_executed = True
                                result_content = json.dumps(batch_results)

                            elif name == "read_screen_ocr":
                                self.status_updated.emit("Reading screen OCR")
                                target_app = args.get("target_app")
                                region = args.get("region")
                                res = read_screen_ocr(target_app=target_app, region=region, action_controller=self.action_controller)
                                result_content = json.dumps(res)

                            elif name == "capture_screen":
                                self.status_updated.emit("Capturing screen")
                                target_app = args.get("target_app")
                                region = args.get("region")
                                res = capture_screen(target_app=target_app, region=region, action_controller=self.action_controller)
                                result_content = json.dumps(res)

                            else:
                                self.status_updated.emit(f"Executing {name}" if name else "Executing tool")
                                result_content = json.dumps({"success": False, "error": f"Unknown tool: {name}"})

                            tool_msg = {
                                "role": "tool",
                                "content": result_content,
                                "tool_call_id": call["id"],
                                "name": name,
                            }
                            self.history.append(tool_msg)
                            self.session_history.append(tool_msg)
                            self.history_updated.emit(self.session_history)

                        # Continue the loop to process tool output with LLM
                        continue

                # If no tool calls, we are done with this turn
                if not assistant_msg.get("content") or not assistant_msg["content"].strip():
                    fallback_text = "Done, Boss."
                    assistant_msg["content"] = fallback_text
                    self.chunk.emit(fallback_text)
                    self.history_updated.emit(self.session_history)

                self.status_updated.emit("Done")
                self.finished_ok.emit()
                break

            except Exception as e:
                if not self.is_cancelled:
                    if actions_executed:
                        # Desktop actions succeeded, but streaming the verbal confirmation failed.
                        # Provide the fallback completion so the user is informed and spoken to.
                        if not assistant_msg.get("content") or not assistant_msg["content"].strip():
                            assistant_msg["content"] = "Done, Boss."
                            self.chunk.emit("Done, Boss.")
                            self.history_updated.emit(self.session_history)
                        self.status_updated.emit("Done")
                        self.finished_ok.emit()
                    else:
                        # Remove empty incomplete assistant message so it doesn't leave dangling empty NOTCH
                        if not assistant_msg.get("content"):
                            if assistant_msg in self.history:
                                self.history.remove(assistant_msg)
                            if assistant_msg in self.session_history:
                                self.session_history.remove(assistant_msg)
                        self.failed.emit(str(e))
                break
