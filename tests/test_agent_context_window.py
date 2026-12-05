import json
from unittest.mock import MagicMock

import pytest

from agent.agent import AgentManager
from agent.prompts import BASE_SYSTEM_PROMPT


def _make_agent(max_context_turns=None):
    controller = MagicMock()
    controller.get_system_prompt_additions.return_value = "Target apps: App_Brave"
    agent = AgentManager(controller, max_context_turns=max_context_turns)
    agent.client = MagicMock()
    agent.client.is_configured.return_value = True
    return agent


def test_multi_turn_retains_recent_context_and_compacts_prior_tools(qapp, monkeypatch):
    agent = _make_agent(max_context_turns=6)
    captured_payloads = []

    monkeypatch.setattr("agent.agent.get_workflow_catalog_prompt", lambda: "## Available Workflows\n- brave_browser")
    monkeypatch.setattr(
        "agent.agent.read_workflow",
        lambda name: {"success": True, "workflow_name": name, "content": "HUGE GUIDE CONTENT " * 200},
    )

    # Turn 1: user asks for YouTube channel -> tool call read_workflow -> assistant asks for URL
    turn1_calls = [
        [("", {0: {"id": "call_wf_1", "name": "read_workflow", "arguments": '{"workflow_name": "brave_browser"}'}})],
        [("Sure, let me know the URL or channel name.", {})],
    ]
    turn2_calls = [
        [("Opening YouTube in Brave now.", {})],
    ]
    responses = iter(turn1_calls + turn2_calls)

    def fake_stream(messages, tools, is_cancelled):
        captured_payloads.append(messages)
        return iter(next(responses))

    agent.client.stream_chat.side_effect = fake_stream

    agent.add_user_message("Can you open my YouTube channel?")
    agent.run()

    # Inside Turn 1 second LLM call, the active turn's read_workflow content must be full
    turn1_second_call = captured_payloads[1]
    assert any("HUGE GUIDE CONTENT" in str(m.get("content", "")) for m in turn1_second_call if m.get("role") == "tool")

    # Turn 2: user says "just open it"
    agent.add_user_message("just open it")
    agent.run()

    turn2_call = captured_payloads[2]
    roles_and_contents = [(m["role"], m.get("content")) for m in turn2_call]

    # System prompt + Turn 1 user + Turn 1 assistant tool_call + compacted tool + Turn 1 reply + Turn 2 user
    assert roles_and_contents[0][0] == "system"
    assert ("user", "Can you open my YouTube channel?") in roles_and_contents
    assert ("assistant", "Sure, let me know the URL or channel name.") in roles_and_contents
    assert roles_and_contents[-1] == ("user", "just open it")

    prior_tool_msgs = [m for m in turn2_call if m.get("role") == "tool"]
    assert len(prior_tool_msgs) == 1
    assert "HUGE GUIDE CONTENT" not in prior_tool_msgs[0]["content"]
    assert "read_workflow('brave_browser')" in prior_tool_msgs[0]["content"]


def test_sliding_window_drops_turns_beyond_limit(qapp):
    agent = _make_agent(max_context_turns=3)

    for i in range(1, 6):
        agent.add_user_message(f"msg {i}")
        agent.history.append({"role": "assistant", "content": f"reply {i}"})
        agent.session_history.append({"role": "assistant", "content": f"reply {i}"})

    agent.add_user_message("msg 6")
    context = agent._build_context_messages()

    user_contents = [m["content"] for m in context if m["role"] == "user"]
    assert user_contents == ["msg 4", "msg 5", "msg 6"]
    # Full session_history stays intact for UI/archiving
    session_users = [m["content"] for m in agent.session_history if m["role"] == "user"]
    assert session_users == ["msg 1", "msg 2", "msg 3", "msg 4", "msg 5", "msg 6"]


def test_prior_turn_perception_and_action_tools_are_compacted(qapp):
    agent = _make_agent(max_context_turns=6)

    agent.history = [
        {"role": "user", "content": "check brave"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "capture_screen", "arguments": "{}"}},
                {"id": "c2", "type": "function", "function": {"name": "read_screen_ocr", "arguments": "{}"}},
                {"id": "c3", "type": "function", "function": {"name": "execute_actions", "arguments": "{}"}},
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "c1",
            "name": "capture_screen",
            "content": json.dumps({"success": True, "width": 1280, "height": 720, "image_b64": "A" * 5000}),
        },
        {
            "role": "tool",
            "tool_call_id": "c2",
            "name": "read_screen_ocr",
            "content": json.dumps({"success": True, "text": "Long OCR text " * 100}),
        },
        {
            "role": "tool",
            "tool_call_id": "c3",
            "name": "execute_actions",
            "content": json.dumps([{"success": True}, {"success": False, "error": "Window not found"}]),
        },
        {"role": "assistant", "content": "Tried checking Brave."},
        {"role": "user", "content": "try again"},
    ]

    context = agent._build_context_messages()
    tool_msgs = [m for m in context if m["role"] == "tool"]
    assert len(tool_msgs) == 3
    assert tool_msgs[0]["content"] == "[capture_screen: ok (1280x720)]"
    assert "AAAA" not in tool_msgs[0]["content"]
    assert tool_msgs[1]["content"].startswith("[read_screen_ocr: ok (")
    assert "Long OCR text" not in tool_msgs[1]["content"]
    assert "1/2 succeeded" in tool_msgs[2]["content"]
    assert "Window not found" in tool_msgs[2]["content"]

    # Assistant tool_calls message with empty content gets normalized to None
    assistant_tc = next(m for m in context if m["role"] == "assistant" and m.get("tool_calls"))
    assert assistant_tc["content"] is None


def test_incomplete_cancelled_tool_calls_and_clear_history(qapp):
    agent = _make_agent(max_context_turns=6)
    agent.history = [
        {"role": "user", "content": "open notepad"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "dangling", "type": "function", "function": {"name": "read_workflow", "arguments": "{}"}}],
        },
        {"role": "user", "content": "never mind"},
        {"role": "assistant", "content": ""},
        {"role": "user", "content": "hello"},
    ]

    context = agent._build_context_messages()
    assert context == [
        {"role": "user", "content": "open notepad"},
        {"role": "user", "content": "never mind"},
        {"role": "user", "content": "hello"},
    ]

    agent.clear_history()
    assert agent.history == []
    assert agent.session_history == []


def test_max_context_turns_env_override(qapp, monkeypatch):
    monkeypatch.setenv("MAX_CONTEXT_TURNS", "4")
    agent = _make_agent()
    assert agent.max_context_turns == 4


def test_system_prompt_covers_continuity_baseline_actions_and_perception():
    assert "Conversational Continuity & Follow-Ups" in BASE_SYSTEM_PROMPT
    assert "just open it" in BASE_SYSTEM_PROMPT
    assert "read_screen_ocr" in BASE_SYSTEM_PROMPT
    assert "capture_screen" in BASE_SYSTEM_PROMPT
