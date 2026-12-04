"""Tool interface (SPEC-02): `run(input) -> ToolResult`.

Tools are built-in and safe: no code execution of any kind (D15). The `tool`
plan node looks a tool up by name in the tool registry (a plain name -> Tool map).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolResult:
    output: Any = None  # tool-specific dict; None on error
    sources: list[dict[str, str]] | None = None  # e.g. web search results (SPEC-02.02)
    ms: float = 0.0
    error: str | None = None  # clear message; the plan falls back to the model


class Tool(Protocol):
    name: str

    async def run(self, input: str) -> ToolResult: ...


ToolRegistry = Mapping[str, Tool]
