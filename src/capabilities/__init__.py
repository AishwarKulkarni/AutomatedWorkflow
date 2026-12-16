"""Plug-and-play capability registry for Notch."""

from capabilities.base import Capability, CapabilityContext, CapabilityTool, ToolResult
from capabilities.registry import CapabilityRegistry, get_default_registry, reset_default_registry

__all__ = [
    "Capability",
    "CapabilityContext",
    "CapabilityRegistry",
    "CapabilityTool",
    "ToolResult",
    "get_default_registry",
    "reset_default_registry",
]
