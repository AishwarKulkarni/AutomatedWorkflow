import io
import json
import pytest
from providers.base import ProviderError
from providers.custom import CustomGatewayProvider
from providers.openai import OpenAIProvider
from core.agent import NotchAgent
from core.config import ConfigStore
from tests.fakes import FakeDriver
from ui.ui import Notch


def sse(event):
    return ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode()


class Response:
    def __init__(self, chunks, before_end=lambda: None):
        self.chunks = iter(chunks)
        self.before_end = before_end
    def read1(self, size):
        try:
            return next(self.chunks)
        except StopIteration:
            self.before_end()
            return b""
    read = read1
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


@pytest.mark.parametrize("kind", ["chat", "responses"])
def test_http_text_is_visible_before_completion(kind):
    previews, bodies = [], []
    if kind == "chat":
        chunks = [sse({"choices":[{"delta":{"content":"Hello"}}]}),
                  sse({"choices":[{"delta":{"content":" world"},"finish_reason":"stop"}]})]
    else:
        chunks = [sse({"type":"response.output_text.delta", "delta":"Hello"}),
                  sse({"type":"response.completed", "response":{"status":"completed","output_text":"Hello world"}})]
    def open_response(request, timeout):
        bodies.append(json.loads(request.data))
        return Response(chunks, lambda: pytest.fail("preview missing") if not previews else None)
    provider = (OpenAIProvider("test", opener=open_response) if kind == "responses" else
                CustomGatewayProvider("http://127.0.0.1:1234", "test", opener=open_response))
    provider.on_preview = previews.append
    reply = provider.ask([{"role":"user","content":"Hello"}])
    assert reply.text == "Hello world" and previews[0] == "Hello"
    assert bodies[0]["stream"] is True


@pytest.mark.parametrize("kind", ["chat", "responses"])
def test_truncated_tool_stream_is_never_committed(kind):
    event = ({"type":"response.output_text.delta", "delta":"Working"} if kind == "responses" else
             {"choices":[{"delta":{"tool_calls":[{"id":"x","function":{"name":"desktop","arguments":"{"}}]}}]})
    def open_response(*args):
        return Response([sse(event)])
    provider = (OpenAIProvider("test", opener=open_response) if kind == "responses" else
                CustomGatewayProvider("http://127.0.0.1:1234", "test", opener=open_response))
    with pytest.raises(ProviderError):
        provider.ask([{"role":"user","content":"Do a task"}])


def test_followup_receives_history_without_screen_and_new_chat_clears_context(qapp, tmp_path):
    from providers.base import AIProvider, ProviderResponse
    class NoScreen(FakeDriver):
        def capture_screen(self):
            pytest.fail("Conversation-only request captured a screen")
    class Provider(AIProvider):
        def ask(self, messages, **kwargs):
            assert not self.tools_enabled and kwargs["screenshot_b64"] is None
            assert {"role":"assistant","content":"The choice was blue."} in messages
            return ProviderResponse(text="Blue.")
    notch = Notch(config_store=ConfigStore(tmp_path))
    notch.append_assistant_reply("The choice was blue.")
    agent = NotchAgent(notch, NoScreen(), provider_factory=lambda *_: Provider(), async_turns=False)
    try:
        notch.input.setText("Repeat your previous answer")
        notch.send()
        assert notch.config_store.load_chats()[-1]["content"] == "Blue."
        notch.start_new_chat()
        assert notch.config_store.load_chats() == []
        assert not notch.task_active
    finally:
        agent.shutdown()
        notch.close()


@pytest.mark.parametrize("prompt", ["hey", "Tell me a joke about computers"])
def test_conversation_uses_text_only_provider_without_screen_or_desktop_tools(qapp, tmp_path, prompt):
    from providers.base import AIProvider, ProviderResponse
    class NoScreen(FakeDriver):
        def capture_screen(self):
            pytest.fail("Greeting captured the desktop")
    class Provider(AIProvider):
        def ask(self, messages, **kwargs):
            assert self.tools_enabled is False
            assert kwargs["screenshot_b64"] is None
            assert kwargs["controls_text"] == ""
            return ProviderResponse(text="Hey! How can I help?")
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, NoScreen(), provider_factory=lambda *_: Provider(), async_turns=False)
    try:
        agent.submit_request(prompt)
        assert "Hey! How can I help?" in notch.chat.toPlainText()
    finally:
        agent.shutdown()
        notch.close()


def test_history_is_bounded_and_visual_requests_keep_screen_access():
    from core.conversation import bounded_history, conversation_only
    history = bounded_history([{"role":"user","content":"a"*9000} for _ in range(30)])
    assert sum(len(m["content"]) for m in history) <= 16000
    assert conversation_only("Summarize your last reply", history)
    assert conversation_only("hey", [])
    assert conversation_only("Hello, Notch!", [])
    assert not conversation_only("hey, open Brave", [])
    assert not conversation_only("Summarize your last reply and click the button", history)


@pytest.mark.parametrize("prompt", [
    "Tell me a joke", "What is a screenshot?", "How do I open a browser?",
    "Can you explain how search engines work?", "Brainstorm names for a project",
    "Write a short thank-you note", "Tell me about Python lists",
    "I play guitar and like music", "We should search for that later",
])
def test_normal_conversation_needs_no_desktop_context(prompt):
    from core.conversation import conversation_only
    assert conversation_only(prompt, [])


@pytest.mark.parametrize("prompt", [
    "What is on my screen?", "Summarize this page", "What do you see?",
    "Please click the button", "Can you search for YouTube?", "Do it",
])
def test_desktop_intent_keeps_screen_or_tools_available(prompt):
    from core.conversation import conversation_only
    assert not conversation_only(prompt, [])
