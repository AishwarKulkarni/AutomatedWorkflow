"""Offline Live wire-protocol, privacy, and desktop execution tests."""
import json

import pytest

from core.agent import NotchAgent
from core.config import ConfigStore
from providers.live import LiveVoiceProvider
from providers.base import ProviderError
from tests.fakes import FakeDriver
from ui.ui import Notch


class Socket:
    def __init__(self, google):
        self.google = google
        self.sent = []
        self.queue = [{"setupComplete": {}}] if google else [{"type": "session.updated"}]
        self.closed = False

    def send(self, text):
        message = json.loads(text)
        self.sent.append(message)
        if message.get("toolResponse") or message.get("clientContent", {}).get("turnComplete") or message.get("type") == "response.create":
            if any(m.get("toolResponse") or m.get("item", {}).get("type") == "function_call_output" for m in self.sent):
                self.queue.extend([{"serverContent": {"outputTranscription": {"text": "Done."}, "turnComplete": True}}]
                    if self.google else [{"type": "response.output_text.delta", "delta": "Done."},
                        {"type": "response.done", "response": {"status": "completed", "output": []}}])
            else:
                call = {"id": "call1", "name": "desktop", "args": {"actions": [
                    {"action": "scroll", "dy": 240, "effect": "navigate"}]}}
                self.queue.append({"toolCall": {"functionCalls": [call]}} if self.google else
                    {"type": "response.done", "response": {"status": "completed", "output": [
                        {"type": "function_call", "status": "completed", "name": "desktop",
                         "call_id": "call1", "arguments": json.dumps(call["args"])}]}})

    def recv(self, timeout):
        if not self.queue:
            raise TimeoutError()
        return json.dumps(self.queue.pop(0))

    def close(self):
        self.closed = True


@pytest.mark.parametrize("pid", ["gemini", "openai", "openrouter"])
def test_live_tool_round_trip_uses_executor_and_closes(qapp, tmp_path, pid):
    socket = Socket(pid == "gemini")
    headers = []
    def connect(url, **kwargs):
        headers.append((url, kwargs))
        return socket
    provider = LiveVoiceProvider(pid, "private-key", "test", opt_in=True, connector=connect)
    notch = Notch(config_store=ConfigStore(tmp_path))
    driver = FakeDriver()
    agent = NotchAgent(notch, driver, provider_factory=lambda *_: provider, async_turns=False)
    try:
        agent.submit_request("Please move the page slightly")
        assert driver.events == [("scroll", 240)]
        assert notch.config_store.load_chats()[-1]["content"] == "Done."
        assert socket.closed
        if pid == "openrouter":
            assert socket.sent[0]["session"]["output_modalities"] == ["audio"]
        assert "private-key" not in headers[0][0]
        assert headers[0][1]["max_size"] == 1048576
    finally:
        agent.shutdown()
        notch.close()


def test_live_requires_optin_and_does_not_reconnect_after_cancel():
    with pytest.raises(ProviderError):
        LiveVoiceProvider("openai", "key", "model")
    provider = LiveVoiceProvider("openai", "key", "model", opt_in=True,
                                 connector=lambda *a, **k: pytest.fail("Connected after cancellation"))
    provider.cancel()
    with pytest.raises(ProviderError, match="stopped"):
        provider.ask([{"role": "user", "content": "test"}])


def test_builtin_voice_never_builds_cloud_provider(qapp, tmp_path):
    notch = Notch(config_store=ConfigStore(tmp_path))
    driver = FakeDriver()
    agent = NotchAgent(notch, driver, async_turns=False,
                       provider_factory=lambda *_: pytest.fail("Local command reached cloud"))
    try:
        agent.submit_request("scroll down", source="voice", audio=bytes(640))
        assert driver.events == [("scroll", 480)]
    finally:
        agent.shutdown()
        notch.close()


def test_share_control_hints_defaults_off(qapp, tmp_path):
    from providers.base import AIProvider, ProviderResponse
    from drivers.base import UiaControl
    class Provider(AIProvider):
        def ask(self, messages, **kwargs):
            assert kwargs["controls_text"] == ""
            assert self.custom_instructions == "Keep replies brief."
            return ProviderResponse(text="Hello")
    notch = Notch(config_store=ConfigStore(tmp_path))
    notch.update_option("custom_instructions", "Keep replies brief.")
    agent = NotchAgent(notch, FakeDriver(controls=[UiaControl("x", "button", "Private label", 0, 0, 20, 20)]),
                       provider_factory=lambda *_: Provider(), async_turns=False)
    try:
        agent.submit_request("What is visible?")
        assert notch.config_store.load_chats()[-1]["content"] == "Hello"
    finally:
        agent.shutdown()
        notch.close()


def test_silent_video_round_trip_and_cancellation(tmp_path):
    import av
    from core.video import record_video
    driver = FakeDriver()
    ok, message = record_video(driver, 1, lambda: False, output_dir=tmp_path, sleep=lambda _: None)
    assert ok, message
    files = list(tmp_path.glob("*.webm"))
    assert len(files) == 1
    with av.open(str(files[0])) as video:
        assert len(list(video.decode(video=0))) == 10
    ok, _ = record_video(driver, 1, lambda: True, output_dir=tmp_path, sleep=lambda _: None)
    assert not ok and not list(tmp_path.glob("*.part"))
