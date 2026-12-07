import json
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np

from agent.agent import AgentManager
from agent.llm_client import LLMClient
from agent.workflow_manager import _parse_frontmatter, read_workflow
from automation.action_controller import ActionController
from automation.ahk_bridge import AHKBridge
from config import normalize_region, parse_region_crop


def test_parse_region_crop_handles_one_percent_and_aliases():
    assert normalize_region("chat_panel") == "right:35%"
    left, top, right, bottom = parse_region_crop("right:1%", 1000, 500)
    assert (left, top, right, bottom) == (990, 0, 1000, 500)

    assert parse_region_crop("left:0.25", 400, 200) == (0, 0, 100, 200)
    assert parse_region_crop("[10, 20, 100, 50]", 400, 200) == (10, 20, 110, 70)


def test_action_controller_fail_closed_and_target_allowlist(tmp_path, monkeypatch):
    missing_manifest = tmp_path / "missing.md"
    monkeypatch.setattr(ActionController, "_MANIFEST_PATH", str(missing_manifest))
    ctrl = ActionController()
    ctrl._ahk = MagicMock()

    res = ctrl.execute_action("FocusApp", [], "App_Notepad")
    assert res["success"] is False
    assert "manifest" in res["error"].lower()
    ctrl._ahk.call.assert_not_called()


def test_action_controller_rejects_arbitrary_target_app_and_allows_active_for_ocr():
    ctrl = ActionController()
    ctrl._ahk = MagicMock()
    ctrl._ahk.call.return_value = {"success": True, "output": "hello", "error": "", "duration_ms": 5}

    bad = ctrl.execute_action("FocusApp", [], "cmd.exe")
    assert bad["success"] is False
    assert "unsupported target_app" in bad["error"].lower()
    ctrl._ahk.call.assert_not_called()

    ocr_ok = ctrl.execute_action("ReadWindowText", [], "active")
    assert ocr_ok["success"] is True
    ctrl._ahk.call.assert_called_once_with(
        "ReadWindowText", [], target_app="A", target_exec=None, target_win="A"
    )


def test_llm_client_stream_handles_null_tool_calls_and_late_id_name(monkeypatch):
    chunks = [
        b'data: {"choices":[{"delta":{"content":null,"tool_calls":null}}]}',
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"workflow_name\\":"}}]}}]}',
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"read_workflow","arguments":"\\"brave\\"}"}}]}}]}',
        b"data: [DONE]",
    ]

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.ok = True
    fake_resp.iter_lines.return_value = iter(chunks)
    fake_resp.__enter__ = MagicMock(return_value=fake_resp)
    fake_resp.__exit__ = MagicMock(return_value=False)

    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "llama-test")
    monkeypatch.setattr("agent.llm_client.requests.post", lambda *a, **kw: fake_resp)

    client = LLMClient()
    results = list(client.stream_chat([{"role": "user", "content": "hi"}], [], lambda: False))
    assert all(chunk_text == "" for chunk_text, _ in results)
    final_tc = results[-1][1][0]
    assert final_tc["id"] == "call_1"
    assert final_tc["name"] == "read_workflow"
    assert json.loads(final_tc["arguments"]) == {"workflow_name": "brave"}


def test_agent_does_not_mask_failed_action_and_filters_tool_messages_in_transcript(qapp, tmp_path, monkeypatch):
    ctrl = MagicMock()
    ctrl.get_system_prompt_additions.return_value = "Target apps: App_Notepad"
    ctrl.execute_action.side_effect = [
        {"success": True, "output": "", "error": "", "duration_ms": 1},
        {"success": False, "output": "", "error": "Window lost focus", "duration_ms": 1},
    ]

    agent = AgentManager(ctrl)
    agent.client = MagicMock()
    agent.client.is_configured.return_value = True
    monkeypatch.setattr("agent.agent.get_workflow_catalog_prompt", lambda: "## Available Workflows")

    # First stream emits execute_actions with two actions (second fails); second stream raises network error
    first_tool_call = {
        0: {
            "id": "call_act",
            "name": "execute_actions",
            "arguments": json.dumps({
                "actions": [
                    {"action_name": "FocusApp", "args": [], "target_app": "App_Notepad"},
                    {"action_name": "TypeText", "args": ["hello"], "target_app": "App_Notepad"},
                ]
            }),
        }
    }

    calls = iter([iter([("", first_tool_call)]), RuntimeError("Upstream timeout")])

    def fake_stream(msgs, tools, is_cancelled):
        nxt = next(calls)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    agent.client.stream_chat.side_effect = fake_stream

    errors = []
    finished = []
    agent.failed.connect(errors.append)
    agent.finished_ok.connect(lambda: finished.append(True))

    agent.add_user_message("Type hello in notepad")
    agent.run()

    assert errors == ["Upstream timeout"]
    assert finished == []

    transcript_path = tmp_path / "chat.md"
    agent.save_transcript(str(transcript_path))
    saved = transcript_path.read_text(encoding="utf-8")
    assert "Window lost focus" not in saved
    assert "### YOU" in saved


def test_workflow_frontmatter_with_hr_and_ambiguous_lookup(tmp_path, monkeypatch):
    content = "---\nname: sample_app\ndescription: Do stuff\n---\n\n# Body\n\n---\n\nMore text"
    meta, body = _parse_frontmatter(content)
    assert meta == {"name": "sample_app", "description": "Do stuff"}
    assert "More text" in body

    (tmp_path / "antigravity_app.md").write_text("---\nname: antigravity_app\ndescription: A\n---\n", encoding="utf-8")
    (tmp_path / "antigravity_ide.md").write_text("---\nname: antigravity_ide\ndescription: B\n---\n", encoding="utf-8")
    monkeypatch.setattr("agent.workflow_manager.INSTRUCTIONS_DIR", str(tmp_path))

    res = read_workflow("antigravity")
    assert res["success"] is False
    assert "ambiguous" in res["error"].lower()


def test_ahk_bridge_times_out_cleanly_when_process_hangs(monkeypatch):
    bridge = AHKBridge()
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.stdin = MagicMock()
    bridge._proc = fake_proc
    bridge._DEFAULT_CALL_TIMEOUT_S = 0.05

    res = bridge.call("TypeText", ["hi"])
    assert res["success"] is False
    assert "timed out" in res["error"].lower()


def test_ui_render_escapes_span_and_formats_perception_tools(qapp, monkeypatch):
    from ui.ui import Notch

    monkeypatch.setattr(ActionController, "start", lambda self: None)
    monkeypatch.setattr(ActionController, "stop", lambda self: None)
    monkeypatch.setattr("ui.ui.VoiceTranscriber", lambda *a, **kw: MagicMock())
    monkeypatch.setattr("ui.ui.HotkeyThread", lambda *a, **kw: MagicMock())
    monkeypatch.setattr("ui.ui.TTSManager", lambda *a, **kw: MagicMock())

    win = Notch()
    win.agent.session_history = [
        {"role": "user", "content": "check screen"},
        {
            "role": "assistant",
            "content": "<span onclick=alert(1)>xss</span>",
            "tool_calls": [
                {"id": "1", "type": "function", "function": {"name": "read_screen_ocr", "arguments": '{"target_app": "App_Brave"}'}},
                {"id": "2", "type": "function", "function": {"name": "capture_screen", "arguments": '{"target_app": "active"}'}},
            ],
        },
    ]
    win._render()
    rendered_html = win.chat.toHtml()
    assert "&lt;span onclick=alert(1)&gt;xss&lt;/span&gt;" in rendered_html
    assert "Reading screen:" in rendered_html
    assert "Capturing screen:" in rendered_html
    assert "Unknown tool" not in rendered_html
    win.deleteLater()
