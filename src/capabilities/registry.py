"""Auto-discovery and runtime registry for Notch capabilities."""

from __future__ import annotations

import importlib
import logging
import os
import pkgutil
from types import ModuleType
from typing import Any, Iterable

from capabilities.base import Capability, CapabilityContext, CapabilityTool, ToolResult

logger = logging.getLogger(__name__)

_INTERNAL_MODULES = frozenset({"base", "registry", "__init__"})


class CapabilityRegistry:
    """Registry managing enabled Notch capabilities and dispatching tool calls."""

    def __init__(self, capabilities: Iterable[Capability] = ()) -> None:
        self._capabilities: dict[str, Capability] = {}
        self._tools: dict[str, CapabilityTool] = {}
        for cap in capabilities:
            self.register(cap)

    @classmethod
    def discover(
        cls,
        package_name: str = "capabilities",
        disabled: Iterable[str] = (),
    ) -> CapabilityRegistry:
        """Discover all capability modules inside `package_name` automatically."""
        registry = cls()
        disabled_set = {name.strip().lower() for name in disabled if name}
        pkg = importlib.import_module(package_name)
        pkg_path = getattr(pkg, "__path__", None)
        if pkg_path is None:
            return registry

        module_names = sorted(
            mod.name
            for mod in pkgutil.iter_modules(pkg_path)
            if not mod.name.startswith("_") and mod.name not in _INTERNAL_MODULES
        )
        for mod_name in module_names:
            full_name = f"{package_name}.{mod_name}"
            module = importlib.import_module(full_name)
            for cap in cls._extract_capabilities(module):
                if cap.name.lower() in disabled_set:
                    logger.info("Skipping disabled capability: %s", cap.name)
                    continue
                if not cap.enabled:
                    logger.info("Capability '%s' has enabled=False; skipping", cap.name)
                    continue
                registry.register(cap)
        return registry

    @staticmethod
    def _extract_capabilities(module: ModuleType) -> list[Capability]:
        if hasattr(module, "CAPABILITIES"):
            caps = getattr(module, "CAPABILITIES")
            return [c for c in caps if isinstance(c, Capability)]
        if hasattr(module, "CAPABILITY"):
            cap = getattr(module, "CAPABILITY")
            if isinstance(cap, Capability):
                return [cap]
        return []

    def register(self, capability: Capability) -> None:
        """Register (or replace) a capability and index its tools."""
        if not capability.enabled:
            return
        if capability.name in self._capabilities:
            self.unregister(capability.name)

        for tool in capability.tools:
            if tool.name in self._tools:
                raise ValueError(
                    f"Duplicate tool name '{tool.name}' while registering capability '{capability.name}'."
                )

        self._capabilities[capability.name] = capability
        for tool in capability.tools:
            self._tools[tool.name] = tool

    def unregister(self, capability_name: str) -> bool:
        """Remove a capability and all of its tools at runtime."""
        cap = self._capabilities.pop(capability_name, None)
        if cap is None:
            return False
        for tool in cap.tools:
            self._tools.pop(tool.name, None)
        return True

    def list_capabilities(self) -> list[Capability]:
        """Return registered capabilities in registration order."""
        return list(self._capabilities.values())

    def get_capability(self, name: str) -> Capability | None:
        return self._capabilities.get(name)

    def get_tool(self, tool_name: str) -> CapabilityTool | None:
        return self._tools.get(tool_name)

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        """Return OpenAI-compatible tool schemas for all active capabilities."""
        return [tool.to_openai_schema() for tool in self._tools.values()]

    def guarded_tool_names(self) -> frozenset[str]:
        """Return names of all registered tools marked as Guarded Actions."""
        return frozenset(name for name, tool in self._tools.items() if tool.guarded)

    def is_guarded(self, tool_name: str) -> bool:
        tool = self._tools.get(tool_name)
        return bool(tool and tool.guarded)

    def format_status(self, tool_name: str, args: dict[str, Any] | None = None) -> tuple[str, str]:
        tool = self._tools.get(tool_name)
        if tool is None:
            return ("Working...", "Working")
        return tool.format_status(args)

    def describe_guarded_action(self, tool_name: str, args: dict[str, Any] | None = None) -> str:
        tool = self._tools.get(tool_name)
        if tool is None:
            return f"run {tool_name}"
        return tool.describe_guarded(args)

    def build_prompt_hints(self) -> str:
        """Collect optional prompt hints from active capabilities."""
        hints = [cap.prompt_hint.strip() for cap in self._capabilities.values() if cap.prompt_hint.strip()]
        return "\n".join(hints)

    def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        ctx: CapabilityContext,
    ) -> tuple[dict[str, Any], str | None]:
        """Execute a tool by name and return (payload, optional_b64_image)."""
        tool = self._tools.get(tool_name)
        if tool is None:
            return {"success": False, "error": f"Unknown tool: {tool_name}"}, None
        result = tool.handler(args, ctx)
        if isinstance(result, ToolResult):
            return result.payload, result.image_b64
        return result, None


_default_registry: CapabilityRegistry | None = None


def get_default_registry() -> CapabilityRegistry:
    """Return the lazily-discovered default CapabilityRegistry."""
    global _default_registry
    if _default_registry is None:
        raw_disabled = os.getenv("NOTCH_DISABLED_CAPABILITIES", "")
        disabled = [item.strip() for item in raw_disabled.split(",") if item.strip()]
        _default_registry = CapabilityRegistry.discover(disabled=disabled)
    return _default_registry


def reset_default_registry() -> None:
    """Clear the cached default registry (useful after tests or dynamic reloads)."""
    global _default_registry
    _default_registry = None
