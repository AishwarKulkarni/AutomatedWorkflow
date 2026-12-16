import json
from unittest.mock import MagicMock

import pytest

from agent.agent import AgentManager
from agent.llm_client import LLMClient


def _sse_response(delta: dict) -> MagicMock:
    reply = MagicMock(status_code=200, ok=True)
    reply.__enter__.return_value = reply
    payload = json.dumps({"choices": [{"delta": delta}]})
    reply.iter_lines.return_value = iter([f"data: {payload}".encode(), b"data: [DONE]"])
    return reply


def test_llm_client_stream_handles_null_tool_calls_and_late_id(monkeypatch):
    chunks = [
        b'data: {"choices":[{"delta":{"content":null,"tool_calls":null}}]}',
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"url\\":"}}]}}]}',
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"open_url","arguments":"\\"https://example.com\\"}"}}]}}]}',
        b"data: [DONE]",
    ]
    fake_resp = MagicMock(status_code=200, ok=True)
    fake_resp.__enter__.return_value = fake_resp
    fake_resp.iter_lines.return_value = iter(chunks)

    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "llama-test")
    monkeypatch.setattr("agent.llm_client.requests.post", lambda *a, **kw: fake_resp)

    client = LLMClient()
    results = list(client.stream_chat([{"role": "user", "content": "hi"}], [], lambda: False))
    final_tc = results[-1][1][0]
    assert final_tc["id"] == "call_1"
    assert final_tc["name"] == "open_url"
    assert json.loads(final_tc["arguments"]) == {"url": "https://example.com"}


@pytest.mark.parametrize(("provider_id", "key_var"), [
    ("gemini", "GEMINI_API_KEY"),
    ("openrouter", "OPENROUTER_API_KEY"),
])
def test_provider_tool_followup_preserves_metadata(qapp, monkeypatch, tmp_path, provider_id, key_var):
    monkeypatch.setenv(key_var, "test-key")
    call = {
        "id": "call_1",
        "function": {"name": "list_windows", "arguments": "{}"},
    }
    delta = {"tool_calls": [call]}
    if provider_id == "gemini":
        call["extra_content"] = {"google": {"thought_signature": "sig-1"}}
    else:
        delta["reasoning_details"] = [{"type": "reasoning.encrypted", "index": 0, "data": "sig-2"}]

    post = MagicMock(side_effect=[_sse_response(delta), _sse_response({"content": "All set."})])
    monkeypatch.setattr("agent.llm_client.requests.post", post)

    desktop = MagicMock()
    desktop.list_windows.return_value = {"success": True, "windows": []}
    agent = AgentManager(
        desktop=desktop,
        memory_path=str(tmp_path / "Memory.md"),
        client=LLMClient(provider_id, "test-model"),
    )
    agent.add_user_message("what is open")
    agent.run()

    followup_messages = post.call_args_list[1].kwargs["json"]["messages"]
    assistant_msg = next(m for m in followup_messages if m.get("tool_calls"))
    if provider_id == "gemini":
        assert assistant_msg["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig-1"
    else:
        assert assistant_msg["reasoning_details"][0]["data"] == "sig-2"


def test_guarded_action_pauses_and_executes_on_yes(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "llama-test")

    call = {
        "id": "call_cmd",
        "function": {"name": "run_command", "arguments": '{"command": "Get-Date"}'},
    }
    post = MagicMock(side_effect=[
        _sse_response({"tool_calls": [call]}),
        _sse_response({"content": "Today is Wednesday."}),
    ])
    monkeypatch.setattr("agent.llm_client.requests.post", post)

    run_mock = MagicMock(return_value={"success": True, "returncode": 0, "stdout": "Wednesday", "stderr": ""})
    agent = AgentManager(
        desktop=MagicMock(),
        memory_path=str(tmp_path / "Memory.md"),
        client=LLMClient("groq", "llama-test"),
        system_tools={"read_file": MagicMock(), "write_file": MagicMock(), "run_command": run_mock},
    )

    approvals = []
    statuses = []
    agent.approval_requested.connect(approvals.append)
    agent.status_updated.connect(lambda exp, col: statuses.append((exp, col)))

    agent.add_user_message("check the date with powershell")
    agent.run()

    assert agent.has_pending_approval() is True
    run_mock.assert_not_called()
    assert approvals[-1]["tool"] == "run_command"
    assert ("Waiting for approval...", "Waiting") in statuses
    assert "Should I run PowerShell command: Get-Date?" in agent.session_history[-1]["content"]

    agent.add_user_message("yes")
    agent.run()

    assert agent.has_pending_approval() is False
    run_mock.assert_called_once_with(command="Get-Date", cwd=None, timeout=30)
    assert approvals[-1] == {}
    assert agent.session_history[-1]["content"] == "Today is Wednesday."


def test_guarded_action_cancels_on_no(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "llama-test")

    call = {
        "id": "call_write",
        "function": {"name": "write_file", "arguments": '{"path": "a.txt", "content": "hi"}'},
    }
    post = MagicMock(side_effect=[_sse_response({"tool_calls": [call]})])
    monkeypatch.setattr("agent.llm_client.requests.post", post)

    write_mock = MagicMock()
    agent = AgentManager(
        desktop=MagicMock(),
        memory_path=str(tmp_path / "Memory.md"),
        client=LLMClient("groq", "llama-test"),
        system_tools={"read_file": MagicMock(), "write_file": write_mock, "run_command": MagicMock()},
    )
    agent.add_user_message("write a.txt")
    agent.run()
    assert agent.has_pending_approval() is True

    agent.add_user_message("no")
    agent.run()
    assert agent.has_pending_approval() is False
    write_mock.assert_not_called()
    assert agent.session_history[-1]["content"] == "Cancelled, Boss."


def test_capture_screen_attaches_ephemeral_image_and_compacts_later_turns(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "llama-test")

    call = {"id": "call_shot", "function": {"name": "capture_screen", "arguments": '{"target": "active"}'}}
    post = MagicMock(side_effect=[
        _sse_response({"tool_calls": [call]}),
        _sse_response({"content": "I see Notepad."}),
        _sse_response({"content": "Still remember."}),
    ])
    monkeypatch.setattr("agent.llm_client.requests.post", post)

    capture_mock = MagicMock(return_value={
        "success": True,
        "width": 800,
        "height": 600,
        "format": "jpeg",
        "media_type": "image/jpeg",
        "image_b64": "ZmFrZQ==",
        "target": "active",
        "region": None,
    })

    agent = AgentManager(
        desktop=MagicMock(),
        memory_path=str(tmp_path / "Memory.md"),
        client=LLMClient("groq", "llama-test"),
        perception_fn=capture_mock,
    )
    agent.add_user_message("what is on screen")
    agent.run()

    # Turn 1 follow-up should contain the multimodal image_url
    turn1_followup = post.call_args_list[1].kwargs["json"]["messages"]
    assert any(
        isinstance(m.get("content"), list)
        and any(p.get("type") == "image_url" for p in m["content"])
        for m in turn1_followup
    )

    # Turn 2 should compact the earlier screenshot out
    agent.add_user_message("thanks")
    agent.run()
    turn2_msgs = post.call_args_list[2].kwargs["json"]["messages"]
    assert any(m.get("content") == "[Earlier screenshot omitted]" for m in turn2_msgs)
    assert not any(isinstance(m.get("content"), list) for m in turn2_msgs)
