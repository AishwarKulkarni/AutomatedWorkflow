"""ChatGPT plan sessions over the Codex app-server's newline-delimited RPC protocol."""

from __future__ import annotations

import json
import queue
import subprocess
import tempfile
import threading
import time
import webbrowser
from urllib.parse import urlsplit

from core.secrets import scrub_text, scrubbed_child_env
from providers.base import AIProvider, ProviderError, ProviderResponse, ToolCall, desktop_as_text
from providers.desktop_tool import desktop_function, request_instructions


class CodexProvider(AIProvider):
    provider_id = "chatgpt"
    display_name = "ChatGPT Plan"

    def __init__(self, codex_binary, *, model="", speed="", spawner=None):
        self.codex_binary = codex_binary
        self.model = model
        self.speed = speed
        self._spawn = spawner or subprocess.Popen
        self.on_preview = lambda text: None
        self._proc = None
        self._inbox = queue.Queue(maxsize=512)
        self._closed = threading.Event()
        self._lock = threading.RLock()
        self._seq = 0
        self._thread_id = None
        self._turn_id = None
        self._pending = None
        self._wire_request = None
        self._seen = set()
        self._text = ""

    def build_args(self):
        return [self.codex_binary, "app-server", "--stdio", "-c", 'model_provider="openai"',
                "-c", 'web_search="disabled"', "-c", "features.shell_tool=false",
                "-c", "features.apps=false"]

    def _start(self):
        with self._lock:
            if self._closed.is_set():
                raise ProviderError("ChatGPT session stopped.")
            self._proc = self._spawn(self.build_args(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, cwd=tempfile.gettempdir(), shell=False,
                                     env=scrubbed_child_env(), text=True, encoding="utf-8",
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            threading.Thread(target=self._read, args=(self._proc.stdout,), daemon=True).start()
        self._rpc("initialize", {"clientInfo": {"name": "notch", "version": "1"},
                                 "capabilities": {"experimentalApi": True}})
        self._send({"method": "initialized", "params": {}})

    def _read(self, stream):
        try:
            while not self._closed.is_set():
                line = stream.readline(1048577)
                if not line or len(line) > 1048576:
                    break
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    break
                if msg.get("method") == "item/tool/call":
                    with self._lock:
                        if self._wire_request is not None or msg.get("id") is None:
                            self.cancel()
                            return
                        self._wire_request = msg["id"]
                self._inbox.put_nowait(msg)
        except (OSError, ValueError, queue.Full):
            pass
        finally:
            try:
                self._inbox.put_nowait(None)
            except queue.Full:
                self.cancel()

    def _next(self, deadline):
        if self._closed.is_set():
            raise ProviderError("ChatGPT session stopped.")
        try:
            msg = self._inbox.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise ProviderError("ChatGPT timed out. Try again.") from None
        if msg is None:
            raise ProviderError("ChatGPT connector disconnected.")
        return msg

    def _send(self, msg):
        with self._lock:
            if self._closed.is_set() or not self._proc:
                raise ProviderError("ChatGPT session stopped.")
            try:
                self._proc.stdin.write(json.dumps(msg) + "\n")
                self._proc.stdin.flush()
            except (ValueError, OSError):
                raise ProviderError("ChatGPT connector disconnected.") from None

    def _rpc(self, method, params):
        self._seq += 1
        self._send({"id": self._seq, "method": method, "params": params})
        deadline = time.monotonic() + 30
        early = []
        while True:
            msg = self._next(deadline)
            if "method" in msg:
                if len(early) >= 128:
                    raise ProviderError("Too many early ChatGPT events.")
                early.append(msg)
                continue
            if msg.get("id") != self._seq or "error" in msg:
                raise ProviderError(f"ChatGPT could not complete {method}. Check the connector and account.")
            self._early = early
            return msg.get("result") or {}

    def _event(self, deadline):
        return self._early.pop(0) if self._early else self._next(deadline)

    def _signed_in(self):
        account = self._rpc("account/read", {"refreshToken": False}).get("account") or {}
        return account.get("type") == "chatgpt"

    def sign_in(self, open_browser=None):
        open_browser = open_browser or webbrowser.open
        try:
            self._start()
            if self._signed_in():
                return
            login = self._rpc("account/login/start", {"type": "chatgpt"})
            url = login.get("authUrl", "")
            parsed = urlsplit(url)
            if (parsed.scheme != "https" or parsed.netloc != "auth.openai.com" or
                    not login.get("loginId") or not open_browser(url)):
                raise ProviderError("Could not open ChatGPT sign-in.")
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                msg = self._event(deadline)
                p = msg.get("params") or {}
                if msg.get("method") == "account/login/completed" and p.get("loginId") == login["loginId"]:
                    if p.get("success") is True and self._signed_in():
                        return
                    raise ProviderError("ChatGPT sign-in did not complete.")
            raise ProviderError("ChatGPT sign-in timed out.")
        finally:
            self.cancel()

    def ask(self, messages, *, screenshot_b64=None, controls_text=""):
        image = "data:image/jpeg;base64," + screenshot_b64 if screenshot_b64 else None
        if self._thread_id is None:
            self._start()
            if not self._signed_in():
                raise ProviderError("Sign in with ChatGPT in Settings > Your AI.")
            spec = desktop_function()
            thread = self._rpc("thread/start", {
                "modelProvider": "openai", "ephemeral": True, "sandbox": "read-only",
                "approvalPolicy": "never", "environments": [], "isolatedDynamicTools": True,
                "baseInstructions": request_instructions(self.tools_enabled, self.custom_instructions), "cwd": tempfile.gettempdir(),
                **({"model": self.model} if self.model else {}),
                "dynamicTools": [{"type": "function", "name": spec["name"],
                                  "description": spec["description"], "inputSchema": spec["parameters"]}] if self.tools_enabled else [],
            })
            self._thread_id = thread["thread"]["id"]
            parts = [{"type": "text", "text": json.dumps(messages, ensure_ascii=False), "text_elements": []}]
            if controls_text:
                parts.append({"type": "text", "text": controls_text, "text_elements": []})
            if image:
                parts.append({"type": "image", "url": image})
            turn = self._rpc("turn/start", {"threadId": self._thread_id, "input": parts,
                                           **({"serviceTierForTurn": "priority"} if self.speed == "priority" else {})})
            self._turn_id = turn["turn"]["id"]
        else:
            result = messages[-1]
            if not self._pending or result.get("tool_call_id") != self._pending[1]:
                raise ProviderError("ChatGPT desktop result did not match the request.")
            items = [{"type": "inputText", "text": result["content"] + "\n" + controls_text}]
            if image:
                items.append({"type": "inputImage", "imageUrl": image})
            with self._lock:
                self._send({"id": self._pending[0], "result": {"success": True, "contentItems": items}})
                self._wire_request = None
                self._pending = None

        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            msg = self._event(deadline)
            method, p = msg.get("method"), msg.get("params") or {}
            turn = p.get("turn") or {}
            active = p.get("threadId") == self._thread_id and (p.get("turnId") or turn.get("id")) == self._turn_id
            if "id" in msg:
                if not active or method != "item/tool/call" or p.get("tool") != "desktop":
                    raise ProviderError("Stopped an unexpected ChatGPT tool request.")
                call_id = p.get("callId")
                if (not isinstance(call_id, str) or not call_id or msg["id"] in self._seen
                        or not isinstance(p.get("arguments"), dict)):
                    raise ProviderError("Invalid or repeated ChatGPT desktop request.")
                self._seen.add(msg["id"])
                self._pending = (msg["id"], call_id)
                return ProviderResponse(tool_call=ToolCall(call_id, "desktop", p["arguments"]))
            if not active:
                continue
            if method == "item/agentMessage/delta":
                self._text += p.get("delta", "")
                if len(self._text) > 200000:
                    raise ProviderError("ChatGPT reply exceeded the display limit.")
                self.on_preview(scrub_text(self._text))
            elif method == "item/completed" and p.get("item", {}).get("type") == "agentMessage":
                self._text = p["item"]["text"]
            elif method == "turn/completed":
                if turn.get("status") != "completed":
                    raise ProviderError("ChatGPT turn was interrupted.")
                return ProviderResponse(text=scrub_text(self._text) or "Done.", leaked_tool_markup=desktop_as_text(self._text))
        raise ProviderError("ChatGPT turn timed out.")

    def cancel(self):
        with self._lock:
            self._closed.set()
            proc, self._proc = self._proc, None
        try:
            self._inbox.put_nowait(None)
        except queue.Full:
            pass
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
            try:
                proc.stdin.close()
            except OSError:
                pass

