import pytest

from core.agent import NotchAgent
from core.config import ConfigStore
from core.shortcuts import LocalCommands
from core.router import RequestRouter
from drivers.base import UiaControl
from tests.fakes import FakeDriver
from ui.ui import Notch


@pytest.mark.parametrize("phrase,action,value", [
    ("type Hello, WORLD!", "type", "Hello, WORLD!"),
    ("press ctrl+shift+t", "press", "t"),
    ("switch to the next tab", "press", "tab"),
    ("zoom in", "press", "="),
    ("scroll down 750", "scroll", 750),
    ("record 3 seconds", "record", 3),
    ("take a screenshot", "copy_region", 1000),
])
def test_exact_commands(phrase, action, value):
    step, = LocalCommands().match(phrase)
    assert step.action == action
    assert value == getattr(step, {"type":"text", "press":"key", "scroll":"dy",
                                  "record":"duration_s", "copy_region":"x2"}[action])


@pytest.mark.parametrize("count,expected", [(0, "No matching"), (2, "Multiple controls"), (1, "Finished")])
def test_workflow_reports_actual_step_and_stops(qapp, tmp_path, count, expected):
    driver = FakeDriver(controls=[UiaControl(str(i), "button", "Search", 100, 100, 60, 40)
                                  for i in range(count)])
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, provider_factory=lambda *_: pytest.fail("unexpected AI call"), async_turns=False)
    try:
        agent.submit_request('save workflow Find ["scroll down", "expect Search", "click Search", "scroll up"]')
        reviews = []
        def approve(req):
            reviews.append(req)
            return True, "mouse"
        agent.executor._on_approval = approve
        agent.submit_request("run workflow Find")
        last = notch.config_store.load_chats()[-1]["content"]
        assert expected in last
        if count == 1:
            assert len(reviews) == 1
            assert ("invoke", "0") in driver.events
            assert driver.events[-1] == ("scroll", -480)
        else:
            assert "step 2 of 4" in last
            assert driver.events == [("scroll", 480)]
            assert not reviews
    finally:
        agent.shutdown()
        notch.close()


def test_wait_for_rechecks_until_named_control_appears():
    class Appearing(FakeDriver):
        reads = 0
        def list_controls(self, hwnd):
            self.reads += 1
            return [] if self.reads == 1 else [UiaControl("c", "button", "Save", 0, 0, 40, 20)]
    driver = Appearing()
    result = RequestRouter().route("wait for Save", driver=driver)
    assert result.route == "assertion" and driver.reads == 2
    assert not driver.events


def test_wait_for_cancellation_and_timeout(monkeypatch):
    from core import router
    driver = FakeDriver()
    assert RequestRouter().route("wait for Save", driver=driver, is_cancelled=lambda: True).failed
    times = iter([0, 5])
    monkeypatch.setattr(router.time, "monotonic", lambda: next(times))
    result = RequestRouter().route("wait for Save", driver=driver)
    assert result.failed and "No matching" in result.message

def test_workflow_denied_click_stops_before_later_steps(qapp, tmp_path):
    driver = FakeDriver(controls=[UiaControl("save", "button", "Save", 100, 100, 60, 40)])
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, async_turns=False)
    notch.guard.policy = __import__("core.safety", fromlist=["ApprovalPolicy"]).ApprovalPolicy.NEVER
    agent.executor._on_approval = lambda _: (False, "mouse")
    try:
        notch.workflow_store.save("Review", ["click Save", "scroll down"])
        agent.run_workflow("Review")
        last = notch.config_store.load_chats()[-1]["content"]
        assert "step 1 of 2" in last and "not approved" in last
        assert not driver.events
        assert "Finished" not in last
    finally:
        agent.shutdown()
        notch.close()


def test_legacy_invalid_workflow_fails_before_any_input(qapp, tmp_path):
    import json
    notch = Notch(config_store=ConfigStore(tmp_path))
    driver = FakeDriver()
    agent = NotchAgent(notch, driver, async_turns=False)
    notch.workflow_store.path.write_text(json.dumps({"Old": ["scroll down", "do arbitrary work"]}))
    try:
        agent.run_workflow("Old")
        assert "step 2 of 2" in notch.config_store.load_chats()[-1]["content"]
        assert not driver.events
    finally:
        agent.shutdown()
        notch.close()


def test_inline_placeholder_workflow_stays_local(qapp, tmp_path):
    notch = Notch(config_store=ConfigStore(tmp_path))
    driver = FakeDriver()
    agent = NotchAgent(notch, driver, async_turns=False,
                       provider_factory=lambda *_: pytest.fail("Unexpected AI"))
    try:
        agent.submit_request('save workflow Open ["open {{folder}}", "scroll down"]')
        agent.submit_request('run workflow Open with downloads')
        assert driver.events == [("open", "downloads"), ("scroll", 480)]
        assert "Finished" in notch.config_store.load_chats()[-1]["content"]
    finally:
        agent.shutdown()
        notch.close()


def test_wait_for_stops_on_focus_change():
    from dataclasses import replace
    class Changed(FakeDriver):
        def list_controls(self, hwnd):
            self.window = replace(self.window, hwnd=2002)
            return [UiaControl("x", "button", "Save", 10, 10, 50, 20)]
    driver = Changed()
    result = RequestRouter().route("wait for Save", driver=driver)
    assert result.failed and "window changed" in result.message
    assert not driver.events


def test_early_voice_never_types_partial_dictation():
    from voice.early import EarlyTranscriber
    early = EarlyTranscriber(lambda _: "type a partial sentence", LocalCommands())
    assert early.try_early_command(bytes(640)) is None
    assert not early.already_fired
