"""Sliding-window conversation context builder and compaction helpers."""

from __future__ import annotations

import json
from typing import Any


def preview_text(value: object, limit: int = 80) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def compact_tool_message(tool_msg: dict[str, Any]) -> dict[str, Any]:
    """Summarize prior-turn tool output to keep token usage bounded."""
    name = tool_msg.get("name", "tool")
    raw = str(tool_msg.get("content") or "")
    summary = f"[{name} output omitted]"
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            ok = data.get("success", True)
            if not ok and data.get("error"):
                summary = f"[{name} failed: {preview_text(data['error'], 120)}]"
            else:
                summary = f"[{name} succeeded]"
    except (ValueError, TypeError):
        pass
    compacted = dict(tool_msg)
    compacted["content"] = summary
    return compacted


def build_context_messages(history: list[dict[str, Any]], max_context_turns: int) -> list[dict[str, Any]]:
    """Build a bounded sliding-window message list, keeping active-turn details intact."""
    turns: list[list[dict[str, Any]]] = []
    current_turn: list[dict[str, Any]] | None = None
    for msg in history:
        if msg.get("role") == "user" and not msg.get("_ephemeral_image"):
            if current_turn is not None:
                turns.append(current_turn)
            current_turn = [msg]
        elif current_turn is not None:
            current_turn.append(msg)
    if current_turn is not None:
        turns.append(current_turn)

    window_turns = turns[-max_context_turns:] if turns else []
    sanitized: list[dict[str, Any]] = []

    for turn_idx, turn in enumerate(window_turns):
        is_prior_turn = turn_idx < len(window_turns) - 1
        i = 0
        while i < len(turn):
            msg = turn[i]
            role = msg.get("role")
            if role == "user":
                if msg.get("_ephemeral_image") and is_prior_turn:
                    sanitized.append({"role": "user", "content": "[Earlier screenshot omitted]"})
                else:
                    sanitized.append({"role": "user", "content": msg["content"]})
                i += 1
                continue

            if role == "assistant":
                tool_calls = msg.get("tool_calls") or []
                content = msg.get("content")
                if tool_calls:
                    expected_ids = [tc.get("id") for tc in tool_calls if tc.get("id")]
                    j = i + 1
                    following_tools: list[dict[str, Any]] = []
                    while j < len(turn) and turn[j].get("role") == "tool":
                        following_tools.append(turn[j])
                        j += 1

                    tool_by_id = {
                        t.get("tool_call_id"): t
                        for t in following_tools
                        if t.get("tool_call_id")
                    }
                    if expected_ids and all(tc_id in tool_by_id for tc_id in expected_ids):
                        m_copy = {k: v for k, v in msg.items() if not k.startswith("_")}
                        if not content:
                            m_copy["content"] = None
                        sanitized.append(m_copy)
                        for tc_id in expected_ids:
                            t_msg = tool_by_id[tc_id]
                            sanitized.append(
                                compact_tool_message(t_msg) if is_prior_turn else dict(t_msg)
                            )
                    elif content and str(content).strip():
                        sanitized.append({"role": "assistant", "content": content})
                    i = j
                    continue

                if content and str(content).strip():
                    sanitized.append({"role": "assistant", "content": content})
                i += 1
                continue

            i += 1
    return sanitized
