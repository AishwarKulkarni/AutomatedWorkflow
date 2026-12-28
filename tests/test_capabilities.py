import json
from unittest.mock import MagicMock

from agent.agent import AgentManager
from agent.llm_client import LLMClient
from capabilities import (
    Capability,
    CapabilityContext,
    CapabilityRegistry,
    CapabilityTool,
    get_default_registry,
    reset_default_registry,
)


def test_default_registry_discovers_all_builtin_capabilities():
    reset_default_registry()
    registry = get_default_registry()

    cap_names = {cap.name for cap in registry.list_capabilities()}
    assert cap_names == {
        "app_launcher",
        "app_notes",
        "web_browser",
        "window_management",
        "ui_interaction",
        "screen_vision",
        "clipboard",
        "filesystem",
        "shell",
    }

    tool_names = {schema["function"]["name"] for schema in registry.get_tool_schemas()}
    assert tool_names == {
        "open_app",
        "app_notes",
        "open_url",
        "list_windows",
        "focus_window",
        "list_ui_elements",
        "act_element",
        "click",
        "scroll",
        "drag",
        "type_text",
        "press_keys",
        "capture_screen",
        "clipboard",
        "read_file",
        "write_file",
        "run_command",
    }
    assert registry.guarded_tool_names() == frozenset({"write_file", "run_command"})


def test_capability_can_be_added_and_removed_easily():
    registry = CapabilityRegistry()
    assert registry.get_tool_schemas() == []

    custom_cap = Capability(
        name="greeter",
        description="Greet users by name.",
        prompt_hint="Use greet when the user wants a custom greeting.",
        tools=(
            CapabilityTool(
                name="greet",
                description="Return a friendly greeting.",
                parameters={
                    "type": "object",
                    "properties": {"who": {"type": "string"}},
                    "required": ["who"],
                },
                handler=lambda args, _ctx: {"success": True, "greeting": f"Hello, {args['who']}!"},
                status_formatter=lambda args: (f"Greeting {args.get('who', 'friend')}...", "Greeting"),
            ),
        ),
    )

    registry.register(custom_cap)
    assert len(registry.get_tool_schemas()) == 1
    assert registry.format_status("greet", {"who": "Boss"}) == ("Greeting Boss...", "Greeting")
    assert "Use greet" in registry.build_prompt_hints()

    ctx = CapabilityContext(desktop=MagicMock(), capture_screen_fn=MagicMock())
    payload, image = registry.execute("greet", {"who": "Boss"}, ctx)
    assert payload == {"success": True, "greeting": "Hello, Boss!"}
    assert image is None

    # Removing the capability cleanly removes its tools and status metadata
    assert registry.unregister("greeter") is True
    assert registry.get_tool_schemas() == []
    assert registry.execute("greet", {"who": "Boss"}, ctx)[0]["success"] is False


def test_disabled_capability_via_env_is_skipped(monkeypatch):
    reset_default_registry()
    monkeypatch.setenv("NOTCH_DISABLED_CAPABILITIES", "shell,clipboard")
    try:
        registry = get_default_registry()
        cap_names = {cap.name for cap in registry.list_capabilities()}
        assert "shell" not in cap_names
        assert "clipboard" not in cap_names
        assert "app_launcher" in cap_names
        assert registry.get_tool("run_command") is None
        assert registry.get_tool("clipboard") is None
    finally:
        reset_default_registry()


def test_agent_executes_custom_capability_from_registry(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "llama-test")

    custom_cap = Capability(
        name="math_helper",
        description="Simple arithmetic helper.",
        tools=(
            CapabilityTool(
                name="add_numbers",
                description="Add two integers.",
                parameters={
                    "type": "object",
                    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                    "required": ["a", "b"],
                },
                handler=lambda args, _ctx: {"success": True, "sum": int(args["a"]) + int(args["b"])},
                status_formatter=lambda _args: ("Calculating sum...", "Calculating"),
            ),
        ),
    )
    registry = CapabilityRegistry([custom_cap])

    def _sse(delta):
        reply = MagicMock(status_code=200, ok=True)
        reply.__enter__.return_value = reply
        reply.iter_lines.return_value = iter([f"data: {json.dumps({'choices': [{'delta': delta}]})}".encode(), b"data: [DONE]"])
        return reply

    post = MagicMock(side_effect=[
        _sse({"tool_calls": [{"id": "call_add", "function": {"name": "add_numbers", "arguments": '{"a": 2, "b": 3}'}}]}),
        _sse({"content": "The sum is 5."}),
    ])
    monkeypatch.setattr("agent.llm_client.requests.post", post)

    agent = AgentManager(
        desktop=MagicMock(),
        memory_path=str(tmp_path / "Memory.md"),
        client=LLMClient("groq", "llama-test"),
        registry=registry,
    )
    statuses = []
    agent.status_updated.connect(lambda exp, col: statuses.append((exp, col)))

    agent.add_user_message("what is 2 plus 3")
    agent.run()

    assert ("Calculating sum...", "Calculating") in statuses
    assert agent.session_history[-1]["content"] == "The sum is 5."
    # Only the custom capability's tool schema was sent to the LLM
    sent_tools = post.call_args_list[0].kwargs["json"]["tools"]
    assert [t["function"]["name"] for t in sent_tools] == ["add_numbers"]
