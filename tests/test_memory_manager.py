from unittest.mock import MagicMock

from agent.agent import AgentManager
from agent.memory_manager import (
    MEMORY_TEMPLATE,
    ensure_memory_file,
    extract_and_update_memory,
    format_session_for_extraction,
    get_memory_prompt,
)


def test_empty_template_memory_is_not_injected_into_prompt(tmp_path):
    mem_file = tmp_path / "Memory.md"
    ensure_memory_file(mem_file)
    assert mem_file.read_text(encoding="utf-8") == MEMORY_TEMPLATE
    assert get_memory_prompt(mem_file) == ""


def test_populated_memory_is_injected_into_agent_system_prompt(qapp, tmp_path, monkeypatch):
    mem_file = tmp_path / "Memory.md"
    mem_file.write_text(
        "# Notch Long-Term Memory\n\n## User Profile\n- Software developer working on Notch\n",
        encoding="utf-8",
    )

    controller = MagicMock()
    controller.get_system_prompt_additions.return_value = "Target apps: App_Brave"
    agent = AgentManager(controller, memory_path=str(mem_file))
    agent.client = MagicMock()
    agent.client.is_configured.return_value = True

    monkeypatch.setattr("agent.agent.get_workflow_catalog_prompt", lambda: "## Available Workflows")

    captured = []
    agent.client.stream_chat.side_effect = lambda msgs, tools, is_cancelled: (
        captured.append(msgs) or iter([("Hey Boss!", {})])
    )

    agent.add_user_message("Do you know who I am?")
    agent.run()

    system_msg = captured[0][0]["content"]
    assert "Persistent Memory (from past conversations)" in system_msg
    assert "Software developer working on Notch" in system_msg


def test_extract_and_update_memory_writes_updated_markdown(tmp_path):
    mem_file = tmp_path / "Memory.md"
    ensure_memory_file(mem_file)

    client = MagicMock()
    client.is_configured.return_value = True
    client.complete_chat.return_value = (
        "```markdown\n"
        "# Notch Long-Term Memory\n\n"
        "## User Profile\n"
        "- Software developer working on Notch\n"
        "```"
    )

    session = [
        {"role": "user", "content": "I am a software developer working on Notch."},
        {"role": "assistant", "content": "Got it, Boss!"},
    ]
    updated = extract_and_update_memory(session, client, memory_path=mem_file)

    assert updated is True
    saved = mem_file.read_text(encoding="utf-8")
    assert "Software developer working on Notch" in saved
    assert "```" not in saved


def test_extract_and_update_memory_skips_when_no_updates_or_trivial(tmp_path):
    mem_file = tmp_path / "Memory.md"
    ensure_memory_file(mem_file)

    client = MagicMock()
    client.is_configured.return_value = True
    client.complete_chat.return_value = "NO_UPDATES"

    session = [
        {"role": "user", "content": "What is the date today?"},
        {"role": "assistant", "content": "December 5, 2026."},
    ]
    assert extract_and_update_memory(session, client, memory_path=mem_file) is False
    assert mem_file.read_text(encoding="utf-8") == MEMORY_TEMPLATE

    # Empty or assistant-only transcript skips LLM call altogether
    client.complete_chat.reset_mock()
    assert extract_and_update_memory([{"role": "assistant", "content": "Hi"}], client, memory_path=mem_file) is False
    client.complete_chat.assert_not_called()


def test_agent_background_memory_update_and_wait(qapp, tmp_path):
    mem_file = tmp_path / "Memory.md"
    ensure_memory_file(mem_file)

    controller = MagicMock()
    agent = AgentManager(controller, memory_path=str(mem_file))
    agent.client = MagicMock()
    agent.client.is_configured.return_value = True
    agent.client.complete_chat.return_value = (
        "# Notch Long-Term Memory\n\n## Known Links & Targets\n- YouTube channel: https://youtube.com/@test\n"
    )

    snapshot = [
        {"role": "user", "content": "My YouTube channel is https://youtube.com/@test"},
        {"role": "assistant", "content": "Got it!"},
    ]
    started = agent.update_memory_from_session(snapshot, background=True)
    assert started is True
    agent.wait_for_memory_updates(timeout=5.0)

    assert "https://youtube.com/@test" in mem_file.read_text(encoding="utf-8")


def test_format_session_for_extraction_ignores_tool_blobs():
    session = [
        {"role": "user", "content": "Open YouTube"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]},
        {"role": "tool", "content": "HUGE WORKFLOW TEXT"},
        {"role": "assistant", "content": "Opening YouTube now."},
    ]
    transcript = format_session_for_extraction(session)
    assert transcript == "USER: Open YouTube\nNOTCH: Opening YouTube now."
