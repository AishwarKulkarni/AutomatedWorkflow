"""Source worker bootstrap and foreground identity regressions."""
from dataclasses import replace
import sys
import pytest
from core.executor import ActionExecutor
from core.safety import Guard
from tests.fakes import FakeDriver
from drivers.uia_worker import UiaWorkerClient
from drivers.base import Rect


@pytest.mark.parametrize('change', [
    {'hwnd': 1002}, {'pid': 77}, {'exe_path': 'C:/other.exe'},
    {'bounds': Rect(1, 0, 1280, 720)},
])
def test_real_target_changes_still_stop_before_input(change):
    class ChangingWindow(FakeDriver):
        reads = 0
        def foreground_window(self):
            self.reads += 1
            return self.window if self.reads == 1 else replace(self.window, **change)
    driver = ChangingWindow()
    result = ActionExecutor(driver, Guard()).execute_batch([
        {'action': 'open', 'effect': 'navigate', 'target': 'downloads'}])
    assert not result.ok and result.cancelled
    assert driver.events == []


@pytest.mark.parametrize('role, expected', [('hyperlink', 'link'), ('tabitem', 'tab'), ('radiobutton', 'radio')])
def test_native_accessibility_roles_are_recognized(role, expected):
    from drivers.uia_worker import filter_and_normalize_control
    control = filter_and_normalize_control(
        {'role': role, 'runtime_id': '1,2', 'name': 'Sample', 'rect': [1, 1, 50, 50]},
        screen_w=100, screen_h=100, salt=b'test')
    assert control.role == expected


def test_practice_waits_for_external_released_stable_target(qapp, tmp_path, monkeypatch):
    import os
    from core.agent import NotchAgent
    from core.config import ConfigStore
    from drivers.base import UserInputState
    from ui.ui import Notch
    now = [100.0]
    monkeypatch.setattr('core.preparation.time.monotonic', lambda: now[0])
    driver = FakeDriver()
    external = driver.window
    driver.window = replace(external, pid=os.getpid())
    notch = Notch(config_store=ConfigStore(tmp_path))
    agent = NotchAgent(notch, driver, async_turns=False)
    calls = []
    monkeypatch.setattr(agent, 'submit_request', calls.append)
    controller = agent.preparation
    try:
        controller.practice('scroll down')
        controller.practice_timer.stop()
        controller._start_practice()
        assert calls == []
        driver.window = external
        driver.input_state = UserInputState(mouse_down=True)
        controller._start_practice()
        assert calls == []
        driver.input_state = UserInputState()
        controller._start_practice()
        now[0] += .5
        controller._start_practice()
        controller._start_practice()
        assert calls == ['scroll down']
        controller.cancel_practice()
        controller.practice('show numbers')
        controller.practice_timer.stop()
        now[0] += 21
        controller._start_practice()
        assert controller.pending_practice is None
        assert calls == ['scroll down']
        notch.setup_page.set_step('practice')
        controller.practice('show numbers')
        notch.setup_page.skip_btn.click()
        assert notch.setup_page.current_step == 'ready'
        assert not notch.setup_page._practiced
        assert 'skipped' in notch.setup_page.body_label.text()
        assert controller.pending_practice is None
        assert not controller.practice_timer.isActive()
    finally:
        agent.shutdown()
        notch.close()


def test_caption_change_does_not_block_explicit_local_open():
    class ChangingTitle(FakeDriver):
        reads = 0
        def foreground_window(self):
            self.reads += 1
            return replace(self.window, title='caption ' + str(self.reads))
    driver = ChangingTitle()
    result = ActionExecutor(driver, Guard()).execute_batch([
        {'action': 'open', 'effect': 'navigate', 'target': 'downloads'}])
    assert result.ok, result.message
    assert driver.events == [('open', 'downloads')]


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows worker bootstrap')
def test_source_worker_starts_without_pythonpath_or_project_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('PYTHONPATH', raising=False)
    worker = UiaWorkerClient(timeout_s=8)
    try:
        assert worker._rpc({'cmd': 'ping'}) == {'ok': True}
    finally:
        worker.stop()
