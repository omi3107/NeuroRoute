"""Built-in tools behind the `tool` plan node (SPEC-02). No code execution (D15)."""

from neuroroute.config import AppConfig
from neuroroute.providers.registry import ProviderRegistry
from neuroroute.tools.base import Tool, ToolRegistry, ToolResult
from neuroroute.tools.calculator import Calculator
from neuroroute.tools.clock import Clock
from neuroroute.tools.web_search import WebSearchTool


def default_tools(config: AppConfig, registry: ProviderRegistry) -> dict[str, Tool]:
    """The tool registry: name -> tool. Outside services (web search, time) come
    from the provider registry, so tests swap them for fakes (D30)."""
    return {
        "calculator": Calculator(),
        "web_search": WebSearchTool(
            registry.web_search, max_results=config.tools.web_search_max_results
        ),
        "clock": Clock(registry.now),
    }


__all__ = ["Tool", "ToolRegistry", "ToolResult", "default_tools"]
