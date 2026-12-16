"""Capability: Execute PowerShell commands as a Guarded Action."""

from __future__ import annotations

from typing import Any

from automation.system_tools import run_command
from capabilities.base import Capability, CapabilityContext, CapabilityTool


def _status_run_command(_args: dict[str, Any]) -> tuple[str, str]:
    return ("Running command...", "Running")


def _describe_run_command(args: dict[str, Any]) -> str:
    cmd = str(args.get("command") or "").strip()
    preview = cmd if len(cmd) <= 120 else cmd[:117] + "..."
    return f"run PowerShell command: {preview}"


def _handle_run_command(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    fn = ctx.system_tools.get("run_command", run_command)
    return fn(
        command=str(args.get("command") or ""),
        cwd=args.get("cwd"),
        timeout=int(args.get("timeout", 30)),
    )


CAPABILITY = Capability(
    name="shell",
    description="Execute PowerShell commands on Windows (with Guarded Action confirmation).",
    tools=(
        CapabilityTool(
            name="run_command",
            description="Run a PowerShell command on Windows. Guarded Action: pauses for user approval before executing.",
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "PowerShell command to execute."},
                    "cwd": {"type": "string", "description": "Optional working directory."},
                    "timeout": {"type": "integer", "description": "Timeout in seconds (default 30, max 120)."},
                },
                "required": ["command"],
            },
            handler=_handle_run_command,
            guarded=True,
            status_formatter=_status_run_command,
            guarded_description_formatter=_describe_run_command,
        ),
    ),
)
