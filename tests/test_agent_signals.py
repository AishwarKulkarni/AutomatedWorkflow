import json
import unicodedata
from unittest.mock import MagicMock, patch
import pytest
from agent.agent import AgentManager
from automation.action_controller import ActionController


def has_emoji(text: str) -> bool:
    """Check if any character in text is an emoji or pictograph."""
    for ch in text:
        cat = unicodedata.category(ch)
        cp = ord(ch)
        if cat in ('So', 'Sk') or cp > 0xFFFF or (0x2600 <= cp <= 0x27BF) or cp in (0x200D, 0xFE0E, 0xFE0F):
            return True
    return False


def test_action_status_mappings_no_emojis():
    """Verify action status mapping produces concise, plain-text strings with zero emojis."""
    expected_mappings = {
        "FocusApp": "Focusing app",
        "SendShortcut": "Sending shortcut",
        "TypeText": "Typing text",
        "CopyToClipboard": "Copying to clipboard",
        "Paste": "Pasting",
        "ClickAt": "Clicking",
        "ShowMessage": "Showing message",
        "ClearMessage": "Clearing message",
        "ClearTextField": "Clearing text field",
        "ToggleVoiceTyping": "Toggling voice typing",
    }
    for action_name, expected_status in expected_mappings.items():
        status = AgentManager._get_action_status(action_name)
        assert status == expected_status
        assert not has_emoji(status), f"Status '{status}' contains emojis!"

    custom_status = AgentManager._get_action_status("OpenExternalWindow")
    assert custom_status == "Executing open external window"
    assert not has_emoji(custom_status)


def test_agent_emits_status_for_read_workflow(qapp):
    """Verify AgentManager emits concise status event when read_workflow is invoked."""
    mock_action_controller = MagicMock(spec=ActionController)
    mock_action_controller.get_system_prompt_additions.return_value = ""

    agent = AgentManager(mock_action_controller)
    agent.client.is_configured = MagicMock(return_value=True)

    tool_call = {
        0: {
            "id": "call_1",
            "name": "read_workflow",
            "arguments": json.dumps({"workflow_name": "windows_notepad"}),
        }
    }

    # First turn: returns tool call; second turn: returns response with no tool calls
    stream_responses = [
        [("", tool_call)],
        [("Opening Notepad guide for you, Boss.", {})],
    ]
    agent.client.stream_chat = MagicMock(side_effect=stream_responses)

    emitted_statuses = []
    agent.status_updated.connect(lambda s: emitted_statuses.append(s))

    with patch("agent.agent.read_workflow", return_value={"title": "Notepad Guide", "steps": []}):
        agent.add_user_message("Open notepad")
        agent.run()

    assert len(emitted_statuses) >= 2
    assert emitted_statuses[0] in ("Reading guide", "Reading workflow")
    assert emitted_statuses[-1] == "Done"

    # Verify strictly zero emojis in all emitted statuses
    for status in emitted_statuses:
        assert not has_emoji(status), f"Emitted status '{status}' contains emojis!"


def test_agent_emits_status_for_execute_actions(qapp):
    """Verify AgentManager emits concise status for execute_actions and its batch items."""
    mock_action_controller = MagicMock(spec=ActionController)
    mock_action_controller.get_system_prompt_additions.return_value = ""
    mock_action_controller.execute_action.return_value = {"success": True, "output": "ok"}

    agent = AgentManager(mock_action_controller)
    agent.client.is_configured = MagicMock(return_value=True)

    actions = [
        {"action_name": "FocusApp", "target_app": "App_Notepad"},
        {"action_name": "SendShortcut", "args": ["^n"]},
        {"action_name": "TypeText", "args": ["Hello Boss"]},
    ]
    tool_call = {
        0: {
            "id": "call_2",
            "name": "execute_actions",
            "arguments": json.dumps({"actions": actions}),
        }
    }

    stream_responses = [
        [("", tool_call)],
        [("Done typing in Notepad, Boss.", {})],
    ]
    agent.client.stream_chat = MagicMock(side_effect=stream_responses)

    emitted_statuses = []
    agent.status_updated.connect(lambda s: emitted_statuses.append(s))

    agent.add_user_message("Type hello in notepad")
    agent.run()

    # Emitted sequence should include Executing actions, Focusing app, Sending shortcut, Typing text, Done
    assert "Executing actions" in emitted_statuses
    assert "Focusing app" in emitted_statuses
    assert "Sending shortcut" in emitted_statuses
    assert "Typing text" in emitted_statuses
    assert emitted_statuses[-1] == "Done"

    # Strictly zero emojis
    for status in emitted_statuses:
        assert not has_emoji(status), f"Emitted status '{status}' contains emojis!"
