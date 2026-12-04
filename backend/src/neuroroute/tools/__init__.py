"""Built-in tools behind the `tool` plan node (SPEC-02). No code execution (D15)."""

from neuroroute.tools.base import Tool, ToolRegistry, ToolResult
from neuroroute.tools.calculator import Calculator


def default_tools() -> dict[str, Tool]:
    """The tool registry: name -> tool. Web search and clock arrive in T-02.02."""
    return {"calculator": Calculator()}


__all__ = ["Tool", "ToolRegistry", "ToolResult", "default_tools"]
