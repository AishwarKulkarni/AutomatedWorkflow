import os
import sys
import json
import pytest
from unittest.mock import MagicMock, patch

# Ensure src is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from agent.agent import AgentManager
from automation.action_controller import ActionController


@pytest.fixture
def mock_controller():
    controller = MagicMock(spec=ActionController)
    controller.get_system_prompt_additions.return_value = "TARGET APP: test_app"
    controller.execute_action.return_value = {"success": True, "result": "ok"}
    return controller


@pytest.fixture
def agent(mock_controller):
    mgr = AgentManager(mock_controller)
    mgr.client.is_configured = MagicMock(return_value=True)
    return mgr


def test_stateless_in_memory_history_cleared_on_new_turn(agent):
    """
    Acceptance Criteria 1:
    Clear in-memory conversation history prior to executing each new prompt turn.
    """
    # Turn 1
    agent.add_user_message("First instruction")
    assert len(agent.history) == 1
    assert agent.history[0] == {"role": "user", "content": "First instruction"}
    assert len(agent.session_history) == 1

    # Simulate completion of Turn 1
    assistant_msg = {"role": "assistant", "content": "Done with first."}
    agent.history.append(assistant_msg)
    agent.session_history.append(assistant_msg)
    assert len(agent.history) == 2

    # Turn 2: adding a new user message must clear in-memory history of previous turn
    agent.add_user_message("Second instruction")
    assert len(agent.history) == 1
    assert agent.history[0] == {"role": "user", "content": "Second instruction"}

    # Session history preserves multi-turn transcript
    assert len(agent.session_history) == 3
    assert agent.session_history[0]["content"] == "First instruction"
    assert agent.session_history[1]["content"] == "Done with first."
    assert agent.session_history[2]["content"] == "Second instruction"


def test_llm_call_receives_clean_stateless_context_per_turn(agent):
    """
    Acceptance Criteria 3:
    Verify multi-turn interactions do not retain stale context or exceed LLM token limits over extended sessions.
    """
    captured_messages = []

    def fake_stream_chat(messages, tools, is_cancelled_func):
        # Record a snapshot of messages sent to LLM for this invocation
        captured_messages.append([dict(m) for m in messages])
        content = f"Response for {messages[-1]['content']}"
        yield (content, {})

    agent.client.stream_chat = MagicMock(side_effect=fake_stream_chat)

    # Turn 1
    agent.add_user_message("Open Calculator")
    agent.run()

    assert len(captured_messages) == 1
    t1_msgs = captured_messages[0]
    # Expect system prompt and Turn 1 user message
    assert t1_msgs[0]["role"] == "system"
    assert t1_msgs[1] == {"role": "user", "content": "Open Calculator"}
    assert len(t1_msgs) == 2

    # Turn 2
    agent.add_user_message("Check Battery")
    agent.run()

    assert len(captured_messages) == 2
    t2_msgs = captured_messages[1]
    # Expect system prompt and Turn 2 user message ONLY - no Turn 1 messages
    assert t2_msgs[0]["role"] == "system"
    assert t2_msgs[1] == {"role": "user", "content": "Check Battery"}
    assert len(t2_msgs) == 2

    # Verify no stale context from Turn 1 is present in Turn 2 LLM payload
    for msg in t2_msgs:
        assert "Calculator" not in msg.get("content", "")

    # Turn 3
    agent.add_user_message("Open Notepad")
    agent.run()

    assert len(captured_messages) == 3
    t3_msgs = captured_messages[2]
    assert len(t3_msgs) == 2
    assert t3_msgs[1] == {"role": "user", "content": "Open Notepad"}
    for msg in t3_msgs:
        assert "Calculator" not in msg.get("content", "")
        assert "Battery" not in msg.get("content", "")


def test_system_prompt_catalog_and_manifest_reinjected_per_turn(agent, mock_controller):
    """
    Acceptance Criteria 2:
    Ensure system prompt, dynamic workflow catalog, and action manifest are cleanly reinjected per turn.
    """
    captured_messages = []

    def fake_stream_chat(messages, tools, is_cancelled_func):
        captured_messages.append([dict(m) for m in messages])
        yield ("OK", {})

    agent.client.stream_chat = MagicMock(side_effect=fake_stream_chat)

    # Turn 1: with manifest version 1
    mock_controller.get_system_prompt_additions.return_value = "APPS: [AppA]"
    with patch("agent.agent.get_workflow_catalog_prompt", return_value="WORKFLOWS: [wf1]"):
        agent.add_user_message("Turn 1")
        agent.run()

    t1_system = captured_messages[0][0]["content"]
    assert "APPS: [AppA]" in t1_system
    assert "WORKFLOWS: [wf1]" in t1_system

    # Turn 2: dynamic catalog / manifest changes
    mock_controller.get_system_prompt_additions.return_value = "APPS: [AppA, AppB]"
    with patch("agent.agent.get_workflow_catalog_prompt", return_value="WORKFLOWS: [wf1, wf2]"):
        agent.add_user_message("Turn 2")
        agent.run()

    t2_system = captured_messages[1][0]["content"]
    assert "APPS: [AppA, AppB]" in t2_system
    assert "WORKFLOWS: [wf1, wf2]" in t2_system


def test_within_turn_tool_calling_retains_tool_context_then_clears_on_next_turn(agent):
    """
    Verify that within-turn tool execution retains context for the subsequent assistant turn,
    but does NOT leak into the next user instruction turn.
    """
    call_count = 0
    captured_messages = []

    def fake_stream_chat(messages, tools, is_cancelled_func):
        nonlocal call_count
        call_count += 1
        captured_messages.append([dict(m) for m in messages])

        if call_count == 1:
            # Turn 1, first call: return a tool call
            tool_calls = {
                0: {
                    "id": "call_123",
                    "name": "execute_actions",
                    "arguments": json.dumps({"actions": [{"action_name": "press", "args": ["ctrl", "c"]}]})
                }
            }
            yield ("", tool_calls)
        elif call_count == 2:
            # Turn 1, second call: final answer after tool execution
            yield ("Copied to clipboard.", {})
        elif call_count == 3:
            # Turn 2, first call: next prompt response
            yield ("Second turn answer.", {})

    agent.client.stream_chat = MagicMock(side_effect=fake_stream_chat)

    # Execute Turn 1 (involves 2 LLM calls due to tool execution)
    agent.add_user_message("Copy text")
    agent.run()

    assert call_count == 2
    # Verify Turn 1 second call received tool results in context
    t1_followup_msgs = captured_messages[1]
    roles = [m["role"] for m in t1_followup_msgs]
    assert roles == ["system", "user", "assistant", "tool"]
    assert t1_followup_msgs[3]["role"] == "tool"

    # Now execute Turn 2
    agent.add_user_message("Paste text")
    agent.run()

    assert call_count == 3
    t2_msgs = captured_messages[2]
    # Turn 2 must NOT have Turn 1's tool calls, tool results, or user message
    t2_roles = [m["role"] for m in t2_msgs]
    assert t2_roles == ["system", "user"]
    assert t2_msgs[1]["content"] == "Paste text"
    for m in t2_msgs:
        assert m.get("role") != "tool"
        assert "call_123" != m.get("tool_call_id")


def test_transcript_archiving_preserves_full_history_on_disk(agent, tmp_path):
    """
    Acceptance Criteria 4:
    Preserve chat transcript archiving on disk without contaminating the active LLM context.
    """
    transcript_file = tmp_path / "chat_test.md"

    # Turn 1
    agent.add_user_message("First request")
    agent.session_history.append({"role": "assistant", "content": "First response."})
    agent.history.append({"role": "assistant", "content": "First response."})

    # Turn 2
    agent.add_user_message("Second request")
    agent.session_history.append({"role": "assistant", "content": "Second response."})
    agent.history.append({"role": "assistant", "content": "Second response."})

    # Save transcript
    saved_path = agent.save_transcript(str(transcript_file))
    assert os.path.exists(saved_path)

    with open(saved_path, "r", encoding="utf-8") as f:
        content = f.read()

    # The transcript file must preserve the complete multi-turn conversation
    assert "### YOU\nFirst request" in content
    assert "### NOTCH\nFirst response." in content
    assert "### YOU\nSecond request" in content
    assert "### NOTCH\nSecond response." in content

    # The active LLM context remains stateless (only Turn 2 in history)
    assert len(agent.history) == 2
    assert agent.history[0]["content"] == "Second request"
    assert agent.history[1]["content"] == "Second response."


def test_clear_history_clears_active_and_session(agent):
    """
    Verify clear_history clears both active turn and full session.
    """
    agent.add_user_message("Hello")
    agent.session_history.append({"role": "assistant", "content": "Hi"})
    agent.history.append({"role": "assistant", "content": "Hi"})

    agent.clear_history()
    assert agent.history == []
    assert agent.session_history == []


def test_notch_ui_renders_session_history_statelessly(tmp_path):
    """
    Verify Notch UI renders accumulated session_history across multiple turns
    while active agent.history remains stateless, and save_conversation persists correctly.
    """
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])

    with patch("ui.ui.HotkeyThread"), \
         patch("ui.ui.ActionController"), \
         patch("ui.ui.VoiceTranscriber"), \
         patch("ui.ui.TTSManager"):
        from ui.ui import Notch
        window = Notch()

        # Turn 1
        window.agent.add_user_message("Turn 1 Question")
        assistant_turn1 = {"role": "assistant", "content": "Turn 1 Answer"}
        window.agent.history.append(assistant_turn1)
        window.agent.session_history.append(assistant_turn1)
        window._render()

        chat_html = window.chat.toHtml()
        assert "Turn 1 Question" in chat_html
        assert "Turn 1 Answer" in chat_html

        # Turn 2
        window.agent.add_user_message("Turn 2 Question")
        # In-memory history for LLM must have only Turn 2
        assert len(window.agent.history) == 1
        assert window.agent.history[0]["content"] == "Turn 2 Question"

        assistant_turn2 = {"role": "assistant", "content": "Turn 2 Answer"}
        window.agent.history.append(assistant_turn2)
        window.agent.session_history.append(assistant_turn2)
        window._render()

        chat_html = window.chat.toHtml()
        # UI must still display Turn 1 AND Turn 2 from session_history
        assert "Turn 1 Question" in chat_html
        assert "Turn 1 Answer" in chat_html
        assert "Turn 2 Question" in chat_html
        assert "Turn 2 Answer" in chat_html

        # Test save_conversation writes the full session
        conv_file = tmp_path / "saved_chat.md"
        window._current_session_file = str(conv_file)
        window.save_conversation()

        assert conv_file.exists()
        saved_text = conv_file.read_text(encoding="utf-8")
        assert "Turn 1 Question" in saved_text
        assert "Turn 2 Question" in saved_text

        # Test start_new_chat resets UI and history
        window.start_new_chat()
        assert len(window.agent.history) == 0
        assert len(window.agent.session_history) == 0
        assert window.chat.toPlainText() == ""

