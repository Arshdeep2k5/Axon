"""
axon/tools/base.py
Tool interface for Axon.

Every tool is a subclass of BaseTool.  The ToolRegistry discovers and holds
all tools.  The agent loop calls registry.run(name, **kwargs) and gets back
a ToolResult — a clean, typed value it can reason about and display.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("axon.tools")


# ── Result type ───────────────────────────────────────────────────────────────

@dataclass
class ToolResult:
    tool:        str
    success:     bool
    message:     str                    # human-readable summary
    data:        Any         = None     # structured return value (optional)
    requires_approval: bool = False     # True  → UI must ask user before executing
    approved:    bool        = False    # set by UI after user clicks Allow

    def __str__(self) -> str:
        icon = "✓" if self.success else "✗"
        return f"{icon} [{self.tool}] {self.message}"


# ── Base class ────────────────────────────────────────────────────────────────

class BaseTool(ABC):
    """
    All Axon tools inherit from this class.

    Subclasses must define:
        name        — unique identifier used in tool calls, e.g. "app_open"
        description — one-line description shown in the system prompt
        requires_approval — set to True for destructive / network / shell tools

    Subclasses must implement:
        run(**kwargs) → ToolResult
    """

    name:              str  = ""
    description:       str  = ""
    requires_approval: bool = False

    @abstractmethod
    def run(self, **kwargs) -> ToolResult:
        ...

    def _ok(self, message: str, data: Any = None) -> ToolResult:
        log.info(f"[{self.name}] OK — {message}")
        return ToolResult(
            tool    = self.name,
            success = True,
            message = message,
            data    = data,
            requires_approval = self.requires_approval,
        )

    def _fail(self, message: str) -> ToolResult:
        log.warning(f"[{self.name}] FAIL — {message}")
        return ToolResult(
            tool    = self.name,
            success = False,
            message = message,
            requires_approval = self.requires_approval,
        )


# ── Registry ──────────────────────────────────────────────────────────────────

class ToolRegistry:
    """
    Holds all registered tools and dispatches calls by name.
    Instantiate once; pass it to the agent loop.
    """

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered.")
        self._tools[tool.name] = tool
        log.debug(f"Registered tool: {tool.name}")

    def register_many(self, *tools: BaseTool) -> None:
        for t in tools:
            self.register(t)

    def get(self, name: str) -> BaseTool | None:
        return self._tools.get(name)

    def run(self, tool_name: str, **kwargs) -> ToolResult:
        tool = self._tools.get(tool_name)
        if not tool:
            return ToolResult(
                tool    = tool_name,
                success = False,
                message = f"Unknown tool: '{tool_name}'",
            )
        try:
            return tool.run(**kwargs)
        except Exception as e:
            log.error(f"Tool '{tool_name}' raised an exception: {e}", exc_info=True)
            return ToolResult(
                tool    = tool_name,
                success = False,
                message = f"Tool '{tool_name}' crashed: {e}",
            )

    def all_tools(self) -> list[BaseTool]:
        return list(self._tools.values())

    def system_prompt_block(self) -> str:
        """
        Build the TOOLS section injected into the system prompt.
        Lists every tool and its description so the LLM knows what to call.
        """
        lines = ["━━ AVAILABLE TOOLS ━━"]
        for t in self._tools.values():
            flag = " ⚠ requires approval" if t.requires_approval else ""
            lines.append(f"  {t.name}{flag}")
            lines.append(f"    {t.description}")
        return "\n".join(lines)
