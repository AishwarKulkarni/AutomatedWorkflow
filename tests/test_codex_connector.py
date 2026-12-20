"""A pipe-connected app-server fixture. No network, browser or desktop input."""
import json
import subprocess
import sys

import pytest

from core.agent import NotchAgent
from core.config import ConfigStore
from providers.codex import CodexProvider
from tests.fakes import FakeDriver
from ui.ui import Notch


SERVER = r"""
import json, sys
mode = sys.argv[1]
signed = mode == "chat"
def send(msg):
    print(json.dumps(msg), flush=True)
def event(method, **params):
    send({"method":method, "params":{"threadId":"th", "turnId":"tu", **params}})
for line in sys.stdin:
    msg = json.loads(line)
    method, ident = msg.get("method"), msg.get("id")
    def reply(value):
        send({"id":ident, "result":value})
    if method == "initialize":
        reply({})
    elif method == "initialized":
        pass
    elif method == "account/read":
        reply({"account":{"type":"chatgpt"} if signed else None})
    elif method == "account/login/start":
        reply({"authUrl":"https://auth.openai.com/test" if mode == "login" else "https://example.org/test", "loginId":"login"})
        send({"method":"account/login/completed","params":{"loginId":"login","success":True}})
        signed = True
    elif method == "thread/start":
        params = msg["params"]
        assert params["isolatedDynamicTools"] and params["ephemeral"]
        assert params["dynamicTools"][0]["name"] == "desktop"
        reply({"thread":{"id":"th"}})
    elif method == "turn/start":
        assert any(x["type"] == "image" for x in msg["params"]["input"])
        event("item/agentMessage/delta", delta="Scrolling")
        reply({"turn":{"id":"tu"}})
        send({"id":77, "method":"item/tool/call", "params":{"threadId":"th", "turnId":"tu",
              "callId":"scroll-call", "tool":"desktop",
              "arguments":{"actions":[{"action":"scroll","dy":240,"effect":"navigate"}]}}})
    else:
        assert ident == 77 and msg["result"]["success"]
        assert any(x["type"] == "inputImage" for x in msg["result"]["contentItems"])
        event("item/completed", item={"type":"agentMessage", "text":"Scrolled."})
        event("turn/completed", turn={"id":"tu","status":"completed"})
"""


def connector(mode):
    def spawn(_args, **options):
        return subprocess.Popen([sys.executable, "-u", "-c", SERVER, mode], **options)
    return CodexProvider("fixture", spawner=spawn)


@pytest.mark.parametrize("expanded", [True, False])
def test_chatgpt_settings_to_streamed_desktop_turn(qapp, tmp_path, monkeypatch, expanded):
    import webbrowser
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    notch = Notch(config_store=ConfigStore(tmp_path))
    providers = iter([connector("login"), connector("chat")])
    driver = FakeDriver()
    agent = NotchAgent(notch, driver, provider_factory=lambda *_: next(providers), async_turns=False)
    previews = []
    def preview(_epoch, text):
        previews.append((text, notch.chat.toPlainText(), notch.config_store.load_chats()))
        if not expanded:
            assert notch.overlay._reply_text == text
    agent._ui_preview.connect(preview)
    try:
        notch.update_option("provider", "chatgpt")
        notch.settings_page.load_preferences(notch.preferences)
        notch.settings_page.sign_in_btn.click()
        assert opened == ["https://auth.openai.com/test"]
        assert "Signed in" in notch.settings_page.status_label.text()
        if expanded:
            notch.expand()
        notch.input.setText("Please move the page a little")
        notch.send()
        assert driver.events == [("scroll", 240)]
        assert previews[0][0] == "Scrolling" and "Scrolling" in previews[0][1]
        assert [m["role"] for m in previews[0][2]] == ["user"]
        assert notch.config_store.load_chats()[-1] == {"role":"assistant", "content":"Scrolled."}
        assert "Scrolling" not in notch.chat.toPlainText()
    finally:
        agent.shutdown()
        notch.close()


def test_chatgpt_rejects_unexpected_signin_host():
    from providers.base import ProviderError
    with pytest.raises(ProviderError, match="sign-in"):
        connector("bad-url").sign_in(lambda _: pytest.fail("unexpected browser launch"))
