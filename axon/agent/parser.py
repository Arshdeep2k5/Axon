"""
axon/agent/parser.py
Parses LLM output to extract tool calls.

The format is deliberately simple and human-readable:
    TOOL: tool_name | key=value | key=value

This avoids the JSON-parsing fragility of bracket-based formats.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

log = logging.getLogger("axon.agent.parser")

# Regex: TOOL: <name> [ | key=value ]*
_TOOL_LINE = re.compile(
    r"^TOOL:\s*(?P<name>[\w_]+)"   # TOOL: tool_name
    r"(?P<args>(?:\s*\|\s*[\w_]+=.*?)*)\s*$",  # optional | key=value pairs
    re.MULTILINE | re.IGNORECASE,
)


@dataclass
class ToolCall:
    name: str
    args: dict[str, str]

    def __repr__(self) -> str:
        args_str = ", ".join(f"{k}={v!r}" for k, v in self.args.items())
        return f"ToolCall({self.name}, {{{args_str}}})"


def parse_tool_calls(text: str) -> list[ToolCall]:
    """
    Extract all TOOL: lines from an LLM response.
    Returns a list of ToolCall objects (may be empty).
    """
    calls = []
    for match in _TOOL_LINE.finditer(text):
        name     = match.group("name").strip().lower()
        raw_args = match.group("args") or ""
        args     = _parse_args(raw_args)
        calls.append(ToolCall(name=name, args=args))
        log.debug(f"Parsed tool call: {calls[-1]}")
    return calls


def strip_tool_calls(text: str) -> str:
    """Remove TOOL: lines from text, leaving only the human-readable reply."""
    cleaned = _TOOL_LINE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _parse_args(raw: str) -> dict[str, str]:
    """
    Parse  ' | key=value | key2=value2 '  into  {'key': 'value', 'key2': 'value2'}.
    Values may contain spaces and most special characters.
    """
    args: dict[str, str] = {}
    # Split on  |  that precede a  key=
    segments = re.split(r"\s*\|\s*(?=[\w_]+=)", raw)
    for seg in segments:
        seg = seg.strip().lstrip("|").strip()
        if "=" not in seg:
            continue
        key, _, val = seg.partition("=")
        key = key.strip()
        val = val.strip()
        if key:
            args[key] = val
    return args


def coerce_args(args: dict[str, str], tool_run_signature: dict[str, type]) -> dict:
    """
    Cast string values to the types expected by the tool's run() method.
    tool_run_signature maps arg_name → expected_type (int, float, str, bool).
    """
    coerced = {}
    for k, v in args.items():
        expected = tool_run_signature.get(k, str)
        try:
            if expected is bool:
                coerced[k] = v.lower() in ("true", "1", "yes")
            elif expected is int:
                coerced[k] = int(v)
            elif expected is float:
                coerced[k] = float(v)
            else:
                coerced[k] = v
        except (ValueError, AttributeError):
            coerced[k] = v  # leave as string if coercion fails
    return coerced
