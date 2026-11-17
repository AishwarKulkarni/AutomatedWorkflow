import json
import os
import re
import datetime
from PyQt6.QtCore import QThread, pyqtSignal
from .llm_client import LLMClient
from .tools import AGENT_TOOLS
from .prompts import BASE_SYSTEM_PROMPT
from .workflow_manager import get_workflow_catalog_prompt, read_workflow
from automation.action_controller import ActionController
from automation.perception import capture_screen, read_screen_ocr

class AgentManager(QThread):
    """
    A deep module that orchestrates the conversational loop.
    Owns the history, communicates with the LLM, and executes workflow actions.
    Operates with a clean, stateless context window per user prompt turn while
    preserving the complete session transcript for UI rendering and disk archiving.
    """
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

    def __init__(self, action_controller: ActionController):
        super().__init__()
        self.history = []          # Active prompt turn messages (stateless per turn)
        self.session_history = []  # Full session transcript across turns for UI / archiving
        self.is_cancelled = False
        self.client = LLMClient()
        self.action_controller = action_controller
        self._new_prompt = None

    def add_user_message(self, text: str):
        # Clear active in-memory history prior to executing each new prompt turn
        self.history.clear()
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
        tools = AGENT_TOOLS
        system_content = f"{BASE_SYSTEM_PROMPT}\n\n{workflow_catalog}\n\n{system_additions}"

        while not self.is_cancelled:
            if not self.history or self.history[-1]["role"] == "assistant":
                break

            # Isolate active prompt turn context: slice from the last user message
            last_user_idx = -1
            for i in range(len(self.history) - 1, -1, -1):
                if self.history[i].get("role") == "user":
                    last_user_idx = i
                    break
            turn_messages = self.history[last_user_idx:] if last_user_idx != -1 else self.history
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
                self.status_updated.emit("Done")
                self.finished_ok.emit()
                break

            except Exception as e:
                if not self.is_cancelled:
                    self.failed.emit(str(e))
                break
