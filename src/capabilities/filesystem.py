"""Capability: Read and guardedly write local text files."""

from __future__ import annotations

from typing import Any

from automation.system_tools import read_file, write_file
from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_read_file(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Reading file...", "Reading")


def _status_write_file(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Writing file...", "Writing")


def _describe_write_file(args: dict[str, Any]) -> str:
    path = str(args.get("path") or "").strip()
    verb = "append to" if args.get("append") else "write to"
    return f"{verb} file {path}"


def _handle_read_file(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    fn = ctx.system_tools.get("read_file", read_file)
    return fn(
        path=str(args.get("path") or ""),
        start_line=int(args.get("start_line", 1)),
        max_lines=int(args.get("max_lines", 200)),
    )


def _handle_write_file(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    fn = ctx.system_tools.get("write_file", write_file)
    return fn(
        path=str(args.get("path") or ""),
        content=str(args.get("content") or ""),
        append=bool(args.get("append", False)),
    )


CAPABILITY = Capability(
    name="filesystem",
    description="Read local text files and write or append files (with Guarded Action confirmation).",
    tools=(
        CapabilityTool(
            name="read_file",
            description="Read lines from a local text file.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to read."},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                    "max_lines": {"type": "integer", "description": "Max lines to read (default 200)."},
                },
                "required": ["path"],
            },
            handler=_handle_read_file,
            status_formatter=_status_read_file,
        ),
        CapabilityTool(
            name="write_file",
            description="Write or append text to a local file. Guarded Action: pauses for user approval before executing.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to write."},
                    "content": {"type": "string", "description": "Text content to write."},
                    "append": {"type": "boolean", "description": "Append instead of overwriting (default false)."},
                },
                "required": ["path", "content"],
            },
            handler=_handle_write_file,
            guarded=True,
            status_formatter=_status_write_file,
            guarded_description_formatter=_describe_write_file,
        ),
    ),
)
