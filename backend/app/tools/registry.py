"""Central registry of every tool AutoPilot can call."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.models.schemas import ToolMetadata
from app.tools.base import BaseTool


class ToolRegistry:
    """Holds tool instances, indexes them by intent, and tracks reliability."""

    def __init__(self) -> None:
        self._tools: Dict[str, BaseTool] = {}
        self._intent_index: Dict[str, List[str]] = {}

    # --- registration --------------------------------------------------------

    def register(self, tool: BaseTool) -> BaseTool:
        if not tool.name:
            raise ValueError("Tool must define a name")
        self._tools[tool.name] = tool
        self._reindex(tool)
        return tool

    def _reindex(self, tool: BaseTool) -> None:
        for intent in tool.supported_intents:
            bucket = self._intent_index.setdefault(intent, [])
            if tool.name not in bucket:
                bucket.append(tool.name)

    def register_defaults(self) -> "ToolRegistry":
        """Register every built-in tool family."""
        from app.tools import (
            benchmarks,
            browser,
            comms,
            content,
            desktop,
            files,
            n8n_tool,
            scheduler_tool,
            social,
            system,
            web_search,
        )

        for module in (
            system,
            files,
            web_search,
            browser,
            desktop,
            content,
            social,
            comms,
            scheduler_tool,
            n8n_tool,
            benchmarks,
        ):
            for cls in getattr(module, "TOOLS", []):
                self.register(cls())
        return self

    def _register_defaults(self) -> "ToolRegistry":
        return self.register_defaults()

    # --- lookup --------------------------------------------------------------

    def get_tool(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_tools(self, only_enabled: bool = False) -> List[BaseTool]:
        tools = list(self._tools.values())
        if only_enabled:
            tools = [tool for tool in tools if tool.is_enabled]
        return tools

    def list_names(self, only_enabled: bool = False) -> List[str]:
        return [tool.name for tool in self.list_tools(only_enabled=only_enabled)]

    def set_enabled(self, name: str, enabled: bool) -> bool:
        tool = self.get_tool(name)
        if not tool:
            return False
        tool.is_enabled = bool(enabled)
        return True

    def get_candidates_for_intent(self, intent: str,
                                  only_enabled: bool = True) -> List[BaseTool]:
        names = self._intent_index.get(intent, [])
        out = []
        for name in names:
            tool = self._tools.get(name)
            if tool and (tool.is_enabled or not only_enabled):
                out.append(tool)
        return out

    def get_metadata_list(self, stats_by_tool: Optional[Dict[str, Dict[str, Any]]] = None
                          ) -> List[ToolMetadata]:
        stats_by_tool = stats_by_tool or {}
        return [
            tool.to_metadata(stats_by_tool.get(tool.name))
            for tool in self.list_tools()
        ]

    def schemas(self, only_enabled: bool = True) -> List[Dict[str, Any]]:
        """OpenAI-style function schemas handed to the LLM."""
        return [tool.to_openai_schema() for tool in self.list_tools(only_enabled=only_enabled)]

    def get_schema_list(self, only_enabled: bool = True) -> List[Dict[str, Any]]:
        """Return OpenAI-style function schemas for all enabled tools."""
        return self.schemas(only_enabled=only_enabled)

    def get_tool_function_map(self, only_enabled: bool = True) -> Dict[str, BaseTool]:
        """Return {tool_name: tool_instance} for all enabled tools."""
        return {tool.name: tool for tool in self.list_tools(only_enabled=only_enabled)}

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools
