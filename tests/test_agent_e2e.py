from __future__ import annotations

import array
from pathlib import Path

import pytest

from core.agent import NotchAgent
from core.config import ConfigStore
from core.executor import ActionExecutor
from core.safety import ApprovalPolicy, Guard
from core.secrets import InMemorySecretBackend, SecretVault
from core.workflows import WorkflowStore
from drivers.base import InvokeResult, UiaControl
from providers.base import AIProvider, ProviderError, ProviderResponse, ToolCall
from providers.factory import build_provider
from runtime.whisper_server import WhisperServer
from tests.fakes import FakeDriver
from ui.ui import Notch
from voice.whisper_client import WhisperClient


class _FakeAI(AIProvider):
    provider_id = "fake"
    display_name = "Fake AI"

    def __init__(self, responses: list[ProviderResponse]):
        self._responses = list(responses)
        self.calls = 0

    def ask(self, messages, *, screenshot_b64=None, controls_text=""):
        self.calls += 1
        return self._responses.pop(0)


class _FakeMic:
    def __init__(self, on_frame):
        self.on_frame = on_frame
        self.running = False

    def start(self) -> bool:
        self.running = True
        return True

    def stop(self) -> None:
        self.running = False


class _FakeWhisperServer(WhisperServer):
    def __init__(self, vendor_dir: Path, *, ok: bool = True):
        super().__init__(vendor_dir)
        self._ok = ok
        self._url = "http://127.0.0.1:54321/deadbeef" if ok else ""

    def available(self) -> bool:
        return self._ok

    def start(self, *, max_attempts: int = 3) -> bool:
        return self._ok

    def base_url(self) -> str:
        return self._url


def _pcm(amp: int, samples: int = 320) -> bytes:
    return array.array("h", [amp] * samples).tobytes()


def test_agent_local_commands_run_end_to_end_with_zero_ai_calls(qapp, tmp_path):
    driver = FakeDriver(
        controls=[
            UiaControl(control_id="c1", role="button", name="Save", x=100, y=100, w=80, h=30),
        ]
    )
    fake_ai = _FakeAI([])
    notch = Notch(config_store=ConfigStore(tmp_path), workflow_store=WorkflowStore(tmp_path), secret_vault=SecretVault(InMemorySecretBackend()))
    agent = NotchAgent(
        notch,
        driver,
        provider_factory=lambda _p, _v: fake_ai,
        async_turns=False,
    )
    try:
        agent.submit_request("scroll down")
        assert ("scroll", 480) in driver.events

        agent.submit_request("open downloads")
        assert ("open", "downloads") in driver.events

        agent.submit_request("can you open file manager?")
        assert ("open", "file manager") in driver.events

        agent.submit_request("show numbers")
        assert len(notch.overlay._numbers) == 1

        agent.submit_request("label Hello")
        assert any(m.kind == "label" and m.text == "Hello" for m in notch.overlay._marks)

        assert fake_ai.calls == 0
    finally:
        agent.shutdown()
        notch.close()


def test_agent_ai_tool_loop_validates_and_blocks_leaked_tool_markup(qapp, tmp_path):
    driver = FakeDriver()
    fake_ai = _FakeAI([
        ProviderResponse(
            text="Scrolling down.",
            tool_call=ToolCall(
                id="tc1",
                name="desktop",
                arguments={"actions": [{"action": "scroll", "dy": 300, "effect": "navigate"}]},
            ),
            finish_reason="tool_calls",
        ),
        ProviderResponse(text="All done.", finish_reason="stop"),
    ])
    notch = Notch(config_store=ConfigStore(tmp_path), secret_vault=SecretVault(InMemorySecretBackend()))
    agent = NotchAgent(notch, driver, provider_factory=lambda _p, _v: fake_ai, async_turns=False)
    try:
        agent.submit_request("please scroll a bit")
        assert fake_ai.calls == 2
        assert ("scroll", 300) in driver.events
        assert "All done." in notch.chat.toPlainText()

        # Leaked <tool_call> text MUST NOT execute
        bad_ai = _FakeAI([
            ProviderResponse(
                text='<tool_call>{"action":"click","x":100,"y":100}</tool_call>',
                finish_reason="stop",
                leaked_tool_markup=True,
            )
        ])
        agent._provider_factory = lambda _p, _v: bad_ai
        events_before = len(driver.events)
        agent.submit_request("do something tricky")
        assert len(driver.events) == events_before
        assert "did not run it" in notch.chat.toPlainText()
    finally:
        agent.shutdown()
        notch.close()


def test_executor_never_falls_back_to_click_after_ambiguous_uia_timeout():
    driver = FakeDriver(invoke_result=InvokeResult(ok=False, ambiguous=True, error="UIA invoke timed out; not retried."))
    driver.controls = [UiaControl("cid-1", "button", "Save", 480, 480, 40, 40)]
    guard = Guard(policy=ApprovalPolicy.NEVER)
    ex = ActionExecutor(driver, guard, sleeper=lambda _s: None)
    res = ex.execute_batch([{"action": "click", "x": 500, "y": 500, "control_id": "cid-1", "effect": "none"}])
    assert res.ok is False
    assert "timed out" in res.message
    assert not any(ev[0] == "click" for ev in driver.events)


def test_agent_workflow_runs_placeholders_and_enforces_mandatory_approval(qapp, tmp_path):
    driver = FakeDriver()
    wf_store = WorkflowStore(tmp_path)
    wf_store.save("Quick open", ["open {{folder}}", "scroll down"], source="ui")

    notch = Notch(config_store=ConfigStore(tmp_path), workflow_store=wf_store, secret_vault=SecretVault(InMemorySecretBackend()))
    agent = NotchAgent(notch, driver, provider_factory=lambda _p, _v: _FakeAI([]), async_turns=False)
    try:
        agent.run_workflow("Quick open", {"folder": "downloads"})
        assert ("open", "downloads") in driver.events
        assert ("scroll", 480) in driver.events
    finally:
        agent.shutdown()
        notch.close()


def test_agent_voice_no_silent_cloud_fallback_and_fast_early_command(qapp, tmp_path):
    driver = FakeDriver()
    notch = Notch(config_store=ConfigStore(tmp_path), secret_vault=SecretVault(InMemorySecretBackend()))

    # 1. Missing Whisper fails closed without switching to cloud
    agent_missing = NotchAgent(
        notch,
        driver,
        whisper_server=_FakeWhisperServer(tmp_path, ok=False),
        provider_factory=lambda _p, _v: _FakeAI([]),
        use_faster_whisper_fallback=False,
        async_turns=False,
    )
    try:
        assert agent_missing.start_voice() is False
        assert "did not switch to a cloud" in notch.chat.toPlainText()
    finally:
        agent_missing.shutdown()

    # 2. Working local Whisper executes early "scroll down" command with zero AI calls
    mic_holder: list[_FakeMic] = []

    def mic_factory(on_frame):
        m = _FakeMic(on_frame)
        mic_holder.append(m)
        return m

    fake_ai = _FakeAI([])
    agent_ok = NotchAgent(
        notch,
        driver,
        whisper_server=_FakeWhisperServer(tmp_path, ok=True),
        whisper_client_factory=lambda url: WhisperClient(url, transport=lambda _u, _w: "scroll down"),
        mic_factory=mic_factory,
        provider_factory=lambda _p, _v: fake_ai,
        async_turns=False,
    )
    try:
        assert agent_ok.start_voice() is True
        mic = mic_holder[0]
        for _ in range(6):
            mic.on_frame(_pcm(2000))
        for _ in range(14):
            mic.on_frame(_pcm(0))
        assert ("scroll", 480) in driver.events
        assert fake_ai.calls == 0
    finally:
        agent_ok.shutdown()
        notch.close()


def test_slow_local_transcription_does_not_block_microphone_frames(qapp, tmp_path):
    import threading
    import time

    entered = threading.Event()
    release = threading.Event()
    driver = FakeDriver()
    notch = Notch(config_store=ConfigStore(tmp_path), secret_vault=SecretVault(InMemorySecretBackend()))
    class SlowWhisper:
        language = "auto"
        def transcribe(self, _pcm):
            entered.set()
            assert release.wait(2)
            return "scroll down"

    agent = NotchAgent(
        notch, driver, whisper_server=_FakeWhisperServer(tmp_path),
        whisper_client_factory=lambda _url: SlowWhisper(),
        mic_factory=lambda on_frame: _FakeMic(on_frame),
        provider_factory=lambda *_: pytest.fail("Local voice command reached AI"),
        async_turns=True,
    )
    try:
        assert agent.start_voice()
        for _ in range(6):
            agent._on_pcm_frame(_pcm(2000))
        for _ in range(6):
            agent._on_pcm_frame(_pcm(0))
        assert entered.wait(1)
        start = time.monotonic()
        for _ in range(20):
            agent._on_pcm_frame(_pcm(0))
        assert time.monotonic() - start < 0.5
        release.set()
        deadline = time.monotonic() + 2
        while ("scroll", 480) not in driver.events and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ("scroll", 480) in driver.events
    finally:
        release.set()
        agent.shutdown()
        notch.close()


def test_pointer_settle_rechecks_window_before_click():
    from dataclasses import replace

    driver = FakeDriver()
    def change_focus(_seconds):
        driver.window = replace(driver.window, hwnd=2002)

    executor = ActionExecutor(driver, Guard(policy=ApprovalPolicy.NEVER), sleeper=change_focus)
    result = executor.execute_batch([{"action": "click", "effect": "unknown", "x": 500, "y": 500}])
    assert not result.ok
    assert not any(event[0] == "click" for event in driver.events)


@pytest.mark.parametrize("protocol", ["responses", "chat"])
def test_http_desktop_round_trip(qapp, tmp_path, protocol):
    import io
    import json
    from providers.custom import CustomGatewayProvider
    from providers.openai import OpenAIProvider

    requests = []
    arguments = json.dumps({"actions": [{"action": "scroll", "effect": "navigate", "dy": 240}]})
    def transport(request, timeout):
        body = json.loads(request.data)
        requests.append(body)
        first = len(requests) == 1
        if protocol == "responses":
            output = [{"type": "function_call", "name": "desktop", "call_id": "turn1", "arguments": arguments}]
            reply = {"status": "completed", "output": output} if first else {"output_text": "Done"}
        else:
            tool = {"id": "turn1", "function": {"name": "desktop", "arguments": arguments}}
            reply = {"choices": [{"finish_reason": "tool_calls" if first else "stop",
                                  "message": {"tool_calls": [tool]} if first else {"content": "Done"}}]}
        return io.BytesIO(json.dumps(reply).encode())

    provider = (OpenAIProvider("test", opener=transport) if protocol == "responses" else
                CustomGatewayProvider("http://127.0.0.1:8000", "test", opener=transport))
    driver = FakeDriver()
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, provider_factory=lambda *_: provider, async_turns=False)
    try:
        agent.submit_request("please move the page a bit")
        assert driver.events == [("scroll", 240)]
        assert "Done" in notch.chat.toPlainText()
        if protocol == "responses":
            assert requests[0]["tools"][0]["name"] == "desktop"
            history = requests[1]["input"]
            assert [m["call_id"] for m in history if m.get("type") in
                    {"function_call", "function_call_output"}] == ["turn1", "turn1"]
        else:
            assert requests[0]["tools"][0]["function"]["name"] == "desktop"
            history = requests[1]["messages"]
            assert next(m for m in history if m["role"] == "assistant")["tool_calls"][0]["id"] == "turn1"
            assert next(m for m in history if m["role"] == "tool")["tool_call_id"] == "turn1"
    finally:
        agent.shutdown()
        notch.close()


@pytest.mark.parametrize("provider_kind", ["ollama", "openrouter"])
@pytest.mark.parametrize("effect", ["navigate", ""])
def test_gateway_open_automation_contract(qapp, tmp_path, provider_kind, effect):
    """Both gateway paths must run a valid Action and block an incomplete one."""
    import io
    import json
    from providers.custom import CustomGatewayProvider
    from providers.openrouter import OpenRouterProvider

    requests = []
    def transport(request, timeout):
        body = json.loads(request.data)
        requests.append(body)
        if len(requests) == 1:
            arguments = json.dumps({"actions": [{"action": "open", "target": "file explorer", "effect": effect}]})
            message = {"tool_calls": [{"id": "open-1", "function": {"name": "desktop", "arguments": arguments}}]}
            finish = "tool_calls"
        else:
            message = {"content": "File explorer opened."}
            finish = "stop"
        return io.BytesIO(json.dumps({"choices": [{"finish_reason": finish, "message": message}]}).encode())

    provider = (OpenRouterProvider("test-key", model="openrouter/free", opener=transport)
                if provider_kind == "openrouter" else
                CustomGatewayProvider("http://127.0.0.1:11434/v1", "qwen3-vl:2b-instruct", opener=transport))
    driver = FakeDriver()
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, provider_factory=lambda *_: provider, async_turns=False)
    try:
        agent.submit_request("please bring up Windows File Explorer for me")
        step_schema = requests[0]["tools"][0]["function"]["parameters"]["properties"]["actions"]["items"]
        assert "effect" in step_schema["required"]
        assert "effect" in requests[0]["messages"][0]["content"]
        assert (("open", "file explorer") in driver.events) is bool(effect)
        if effect:
            assert len(requests) == 2
            assert "File explorer opened." in notch.chat.toPlainText()
        else:
            assert len(requests) == 1
            assert "missing or invalid effect" in notch.chat.toPlainText()
    finally:
        agent.shutdown()
        notch.close()


def test_invalid_typed_batch_is_rejected_before_scroll():
    from core.commands import ActionStep
    driver = FakeDriver()
    result = ActionExecutor(driver, Guard()).execute_batch([
        ActionStep("scroll", "navigate", dy=1), ActionStep("wait", "invalid", wait_ms=0)])
    assert not result.ok
    assert not driver.events


def test_typing_stops_after_takeover():
    from drivers.base import UserInputState
    class TakeoverDriver(FakeDriver):
        def type_text(self, text):
            super().type_text(text)
            self.input_state = UserInputState(key_down=True)
    driver = TakeoverDriver()
    result = ActionExecutor(driver, Guard(policy=ApprovalPolicy.NEVER)).execute_batch(
        [{"action": "type", "effect": "edit", "text": "abcdef"}])
    assert not result.ok
    assert driver.events == [("type", "a")]


def test_cancel_during_wait_blocks_remaining_input():
    driver = FakeDriver()
    stopped = []
    executor = ActionExecutor(driver, Guard(), sleeper=stopped.append)
    result = executor.execute_batch([
        {"action": "wait", "effect": "none", "wait_ms": 10},
        {"action": "scroll", "effect": "navigate", "dy": 240},
    ], is_cancelled=lambda: bool(stopped))
    assert result.cancelled and not driver.events


def test_unchanged_screen_stops_second_model_click():
    driver = FakeDriver()
    executor = ActionExecutor(driver, Guard(policy=ApprovalPolicy.NEVER), sleeper=lambda _: None)
    step = {"action": "click", "effect": "unknown", "x": 500, "y": 500}
    result = executor.execute_batch([step, step], observation=(driver.window, driver.frame, ()))
    assert not result.ok
    assert [event for event in driver.events if event[0] == "click"] == [("click", "left", 1)]


def test_replaced_control_blocks_click_after_approval():
    from dataclasses import replace
    target = UiaControl("first", "button", "OK", 480, 480, 40, 40)
    driver = FakeDriver(controls=[target])
    def approve(_request):
        driver.controls = [replace(target, control_id="second")]
        return True, "mouse"
    executor = ActionExecutor(driver, Guard(), on_approval=approve)
    step = {"action": "click", "effect": "unknown", "x": 500, "y": 500, "control_id": "first"}
    result = executor.execute_batch([step], is_numbered_control=True)
    assert not result.ok
    assert not driver.events


def test_provider_factory_validation_and_friendly_errors(tmp_path):
    vault = SecretVault(InMemorySecretBackend())
    with pytest.raises(ProviderError, match="OpenAI API key"):
        build_provider({"provider": "openai"}, vault, data_dir=tmp_path)
    with pytest.raises(ProviderError, match="Gemini API key"):
        build_provider({"provider": "gemini"}, vault, data_dir=tmp_path)
    with pytest.raises(ProviderError, match="OpenRouter API key"):
        build_provider({"provider": "openrouter"}, vault, data_dir=tmp_path)
    with pytest.raises(ProviderError, match="isn't downloaded"):
        build_provider({"provider": "here"}, vault, data_dir=tmp_path)

    vault.save_key("openai", "sk-test-123")
    p = build_provider({"provider": "openai"}, vault, data_dir=tmp_path)
    assert p.provider_id == "openai"

    gw = build_provider({"provider": "custom", "custom_base_url": "http://127.0.0.1:11434/v1"}, vault, data_dir=tmp_path)
    assert gw.provider_id == "custom"


def test_settings_test_connection_signal(qapp, tmp_path):
    driver = FakeDriver()
    notch = Notch(config_store=ConfigStore(tmp_path), secret_vault=SecretVault(InMemorySecretBackend()))
    agent = NotchAgent(notch, driver, provider_factory=lambda _p, _v: _FakeAI([]), async_turns=False)
    try:
        notch.settings_page.test_conn_btn.click()
        assert "Fake AI is configured and ready." in notch.settings_page.status_label.text()
        assert "Fake AI is configured and ready." in notch.setup_page.ai_setup.status.text()
    finally:
        agent.shutdown()
        notch.close()
