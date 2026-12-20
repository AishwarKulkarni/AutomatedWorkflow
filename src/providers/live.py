"""Opt-in live cloud voice adapters (Gemini Live / OpenAI Realtime / OpenRouter Live).

Strictly OFF unless explicitly opted in via Settings -> Voice. Never starts implicitly.
"""

from __future__ import annotations

from dataclasses import dataclass

from providers.base import ProviderError

LIVE_PROVIDERS: dict[str, tuple[str, str]] = {
    "gemini_live": ("Google Gemini Live", "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"),
    "openai_realtime": ("OpenAI Realtime", "wss://api.openai.com/v1/realtime"),
    "openrouter_live": ("OpenRouter Live", "wss://openrouter.ai/api/alpha/realtime"),
}


@dataclass(frozen=True)
class LiveSessionConfig:
    provider_id: str
    display_name: str
    ws_url: str
    opt_in_confirmed: bool


class LiveVoiceClient:
    """Guards live cloud audio connections behind explicit opt-in consent."""

    def __init__(self, provider_id: str, *, opt_in: bool = False) -> None:
        if provider_id not in LIVE_PROVIDERS:
            raise ProviderError(f"Unknown live voice provider: {provider_id!r}")
        self.provider_id = provider_id
        self.display_name, self.ws_url = LIVE_PROVIDERS[provider_id]
        self.opt_in = bool(opt_in)
        self.connected = False

    def connect(self) -> LiveSessionConfig:
        if not self.opt_in:
            raise ProviderError(
                f"Live cloud audio with {self.display_name} is turned off. Enable it explicitly in Settings > Voice."
            )
        self.connected = True
        return LiveSessionConfig(
            provider_id=self.provider_id,
            display_name=self.display_name,
            ws_url=self.ws_url,
            opt_in_confirmed=True,
        )

    def disconnect(self) -> None:
        self.connected = False

class LiveVoiceProvider:
    """Task-scoped authenticated Live session with structured tool continuations."""
    supports_live_audio = True
    tools_enabled = True
    custom_instructions = ""
    on_preview = staticmethod(lambda text: None)
    audio_pcm = b""
    frame_source = None
    observation = None

    def __init__(self, provider_id, api_key, model, *, opt_in=False, connector=None):
        from providers.base import ProviderError
        if not opt_in:
            raise ProviderError("Enable Live cloud audio explicitly in Settings before connecting.")
        self.provider_id = provider_id
        self.display_name = {"gemini": "Google Gemini Live", "openai": "OpenAI Realtime",
                             "openrouter": "OpenRouter Live"}[provider_id]
        self.key = api_key
        self.model = model
        self.connector = connector
        self.socket = None
        self.closed = False
        self.pending = None
        self.seen = set()
        self.reply = ""

    @staticmethod
    def _audio24(pcm):
        import array
        samples = array.array("h", pcm)
        out = array.array("h")
        for index in range(0, len(samples) - 1, 2):
            a, b = samples[index], samples[index + 1]
            out.extend((a, (a + b) // 2, b))
        return out.tobytes()

    def _send(self, event):
        import json
        if self.closed:
            raise ProviderError("Live session stopped.")
        self.socket.send(json.dumps(event))

    def _receive(self, timeout):
        import json
        event = json.loads(self.socket.recv(timeout=timeout))
        if not isinstance(event, dict):
            raise ProviderError("Invalid Live event.")
        if event.get("error") or event.get("type") == "error":
            raise ProviderError("Live provider rejected the request. Check your model and key.")
        return event

    def _connect(self):
        import time
        from urllib.parse import quote
        from providers.desktop_tool import desktop_function, request_instructions
        if self.connector is None:
            try:
                from websockets.sync.client import connect
            except ImportError:
                raise ProviderError("Install Notch's Live voice dependencies and restart.") from None
            self.connector = connect
        google = self.provider_id == "gemini"
        url = (LIVE_PROVIDERS["gemini_live"][1] if google else
               LIVE_PROVIDERS["openai_realtime" if self.provider_id == "openai" else "openrouter_live"][1]
               + "?model=" + quote(self.model, safe=""))
        headers = {"x-goog-api-key": self.key} if google else {"Authorization": "Bearer " + self.key}
        self.socket = self.connector(url, additional_headers=headers, compression=None,
                                     open_timeout=10, close_timeout=1, max_size=1048576,
                                     max_queue=16, proxy=None)
        tool = desktop_function()
        prompt = request_instructions(self.tools_enabled, self.custom_instructions)
        if google:
            self._send({"setup": {
                "model": "models/" + self.model, "generationConfig": {"responseModalities": ["AUDIO"]},
                "systemInstruction": {"parts": [{"text": prompt}]},
                "outputAudioTranscription": {},
                "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
                "tools": [{"functionDeclarations": [{"name": tool["name"], "description": tool["description"],
                                                     "parametersJsonSchema": tool["parameters"]}]}] if self.tools_enabled else [],
            }})
        else:
            self._send({"type": "session.update", "session": {
                "type": "realtime", "output_modalities": ["audio"] if self.provider_id == "openrouter" else ["text"],
                "instructions": prompt,
                "tools": [{"type": "function", **tool}] if self.tools_enabled else [],
                "audio": {"input": {"format": {"type": "audio/pcm", "rate": 24000},
                                    "turn_detection": None}},
            }})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            event = self._receive(max(.1, deadline - time.monotonic()))
            if event.get("setupComplete") is not None or event.get("type") == "session.updated":
                return
        raise ProviderError("Live setup timed out.")

    def _image(self, screenshot):
        if not screenshot:
            return
        if self.provider_id == "gemini":
            self._send({"realtimeInput": {"video": {"mimeType": "image/jpeg", "data": screenshot}}})
        else:
            self._send({"type": "conversation.item.create", "item": {
                "type": "message", "role": "user", "content": [
                    {"type": "input_image", "image_url": "data:image/jpeg;base64," + screenshot}]}})

    def ask(self, messages, *, screenshot_b64=None, controls_text=""):
        try:
            return self._ask(messages, screenshot_b64, controls_text)
        except ProviderError:
            self.cancel()
            raise
        except Exception:
            self.cancel()
            raise ProviderError("Live session disconnected. Speak or type again to reconnect. No actions were replayed.") from None

    def _ask(self, messages, screenshot, controls):
        import base64
        import json
        import time
        from core.secrets import scrub_text
        from providers.base import ProviderResponse, ToolCall, desktop_as_text
        google = self.provider_id == "gemini"
        if self.closed:
            raise ProviderError("Live session stopped.")
        if len(self.audio_pcm) > 960000:
            raise ProviderError("Voice requests must be at most 30 seconds. Try a shorter request.")
        if self.socket is None:
            self._connect()
            self._image(screenshot)
            # Local transcription reserves built-in commands before any audio leaves the PC.
            if self.audio_pcm:
                context = json.dumps(messages[:-1], ensure_ascii=False)
                if google:
                    self._send({"clientContent": {"turns": [{"role": "user", "parts": [{"text": context + "\n" + controls}]}],
                                                   "turnComplete": False}})
                    self._send({"realtimeInput": {"activityStart": {}}})
                    data = self.audio_pcm
                else:
                    self._send({"type": "conversation.item.create", "item": {"type": "message", "role": "user",
                        "content": [{"type": "input_text", "text": context + "\n" + controls}]}})
                    data = self._audio24(self.audio_pcm)
                size = 640 if google else 960
                for start in range(0, len(data), size):
                    chunk = base64.b64encode(data[start:start + size]).decode()
                    self._send({"realtimeInput": {"audio": {"mimeType": "audio/pcm;rate=16000", "data": chunk}}}
                               if google else {"type": "input_audio_buffer.append", "audio": chunk})
                self.audio_pcm = b""
                self._send({"realtimeInput": {"activityEnd": {}}} if google else {"type": "input_audio_buffer.commit"})
                if not google:
                    self._send({"type": "response.create"})
            elif google:
                self._send({"clientContent": {"turns": [{"role": "user", "parts": [
                    {"text": json.dumps(messages, ensure_ascii=False) + "\n" + controls}]}], "turnComplete": True}})
            else:
                self._send({"type": "conversation.item.create", "item": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": json.dumps(messages, ensure_ascii=False) + "\n" + controls}]}})
                self._send({"type": "response.create"})
        else:
            result = messages[-1]
            if not self.pending or result.get("tool_call_id") != self.pending:
                raise ProviderError("Live tool result did not match its request.")
            if google:
                self._send({"toolResponse": {"functionResponses": [{"id": self.pending, "name": "desktop",
                    "response": {"output": result["content"] + "\n" + controls}}]}})
            else:
                self._send({"type": "conversation.item.create", "item": {"type": "function_call_output",
                    "call_id": self.pending, "output": result["content"] + "\n" + controls}})
            self.pending = None
            self._image(screenshot)
            if not google:
                self._send({"type": "response.create"})
        deadline, next_image = time.monotonic() + 90, time.monotonic() + 1
        while time.monotonic() < deadline:
            if self.closed:
                raise ProviderError("Live session stopped.")
            if self.tools_enabled and self.frame_source and time.monotonic() >= next_image:
                screenshot = self.frame_source()
                self._image(screenshot)
                next_image = time.monotonic() + 1
            try:
                event = self._receive(.2)
            except TimeoutError:
                continue
            calls, done = [], False
            if google:
                content = event.get("serverContent") or {}
                if content.get("interrupted") or event.get("toolCallCancellation") or event.get("goAway"):
                    raise ProviderError("Live turn interrupted. Ask again.")
                self.reply += content.get("outputTranscription", {}).get("text", "")
                calls = event.get("toolCall", {}).get("functionCalls", [])
                done = content.get("turnComplete") and content.get("interactionStatus") != "IN_PROGRESS"
            else:
                if event.get("type") in ("response.output_text.delta", "response.output_audio_transcript.delta"):
                    self.reply += event.get("delta", "")
                if event.get("type") == "response.done":
                    response = event.get("response") or {}
                    if response.get("status") != "completed":
                        raise ProviderError("Live response did not complete.")
                    for item in response.get("output", []):
                        if item.get("type") == "function_call":
                            if item.get("status") != "completed":
                                raise ProviderError("Incomplete Live tool request.")
                            calls.append({"id": item.get("call_id"), "name": item.get("name"),
                                          "args": json.loads(item.get("arguments", "{}"))})
                    done = not calls
            if len(self.reply) > 200000:
                raise ProviderError("Live reply exceeded its limit.")
            if self.reply and not desktop_as_text(self.reply):
                self.on_preview(scrub_text(self.reply))
            if calls:
                if len(calls) != 1 or not self.tools_enabled:
                    raise ProviderError("Unexpected Live tool request.")
                call = calls[0]
                ident = call.get("id")
                if not ident or ident in self.seen or call.get("name") != "desktop" or not isinstance(call.get("args"), dict):
                    raise ProviderError("Invalid or repeated Live desktop request.")
                self.seen.add(ident)
                self.pending = ident
                return ProviderResponse(tool_call=ToolCall(ident, "desktop", call["args"]))
            if done:
                return ProviderResponse(text=scrub_text(self.reply), leaked_tool_markup=desktop_as_text(self.reply))
        raise ProviderError("Live response timed out.")

    def cancel(self):
        self.closed = True
        self.key = ""
        self.audio_pcm = b""
        if self.socket is not None:
            try:
                self.socket.close()
            except Exception:
                pass
