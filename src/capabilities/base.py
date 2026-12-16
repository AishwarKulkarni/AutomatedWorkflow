"""Core abstractions for plug-and-play Notch capabilities."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class ToolResult:
    """Normalized return value from executing a capability tool."""

    payload: dict[str, Any]
    image_b64: str | None = None


@dataclass
class CapabilityContext:
    """Runtime services injected into capability tool handlers."""

    desktop: Any
    capture_screen_fn: Callable[..., dict[str, Any]]
    system_tools: dict[str, Callable[..., dict[str, Any]]] = field(default_factory=dict)


StatusFormatter = Callable[[dict[str, Any]], tuple[str, str]]
GuardedDescriber = Callable[[dict[str, Any]], str]
ToolHandler = Callable[[dict[str, Any], CapabilityContext], ToolResult | dict[str, Any]]


@dataclass(frozen=True)
class CapabilityTool:
    """Definition of a single LLM-callable tool exposed by a Capability."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    guarded: bool = False
    status_formatter: StatusFormatter | None = None
    guarded_description_formatter: GuardedDescriber | None = None

    def to_openai_schema(self) -> dict[str, Any]:
        """Serialize into OpenAI-compatible function tool schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def format_status(self, args: dict[str, Any] | None = None) -> tuple[str, str]:
        """Return (expanded_textfield_status, collapsed_one_word_status)."""
        if self.status_formatter is not None:
            return self.status_formatter(args or {})
        return ("Working...", "Working")

    def describe_guarded(self, args: dict[str, Any] | None = None) -> str:
        """Return plain-text description for Guarded Action confirmation."""
        if self.guarded_description_formatter is not None:
            return self.guarded_description_formatter(args or {})
        return f"run {self.name}"


@dataclass(frozen=True)
class Capability:
    """Self-contained, removable feature unit bundling related tools and metadata."""

    name: str
    description: str
    tools: tuple[CapabilityTool, ...]
    enabled: bool = True
    prompt_hint: str = ""
