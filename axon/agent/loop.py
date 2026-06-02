"""
axon/agent/loop.py
The Axon agent loop.

Flow for every user message:
  1. Add user turn to memory
  2. Call LLM → stream tokens to UI
  3. Parse response for TOOL: calls
  4. For each tool call:
       a. If requires_approval  → yield ApprovalRequest, pause, wait for UI decision
       b. Otherwise             → execute, feed result back as assistant context
  5. If tool calls were made, loop back to step 2 (LLM reasons about results)
  6. When no more tool calls: yield FinalReply and stop

All communication with the UI happens through a generator that yields typed events.
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass, field
from typing import Generator

from axon.agent.parser import ToolCall, parse_tool_calls, strip_tool_calls, coerce_args
from axon.core.llm import chat, vision
from axon.core.memory import ConversationMemory
from axon.core.screen import capture
from axon.tools.base import ToolRegistry, ToolResult
from config import MAX_TOOL_ITERATIONS

log = logging.getLogger("axon.agent.loop")


# ── Event types yielded by the loop ──────────────────────────────────────────

@dataclass
class TokenEvent:
    """A single streamed token from the LLM."""
    token: str


@dataclass
class ToolStartEvent:
    """About to run a tool (no approval needed)."""
    call: ToolCall


@dataclass
class ToolResultEvent:
    """A tool just finished."""
    call:   ToolCall
    result: ToolResult


@dataclass
class ApprovalRequestEvent:
    """This tool requires the user's approval before running."""
    call:    ToolCall
    pending: list[ToolCall]   # all remaining calls in this batch


@dataclass
class ErrorEvent:
    message: str


@dataclass
class FinalReplyEvent:
    """The agent has finished. full_text is the complete assistant reply (no TOOL: lines)."""
    full_text: str


AgentEvent = (
    TokenEvent | ToolStartEvent | ToolResultEvent
    | ApprovalRequestEvent | ErrorEvent | FinalReplyEvent
)


# ── The loop ──────────────────────────────────────────────────────────────────

class AgentLoop:
    def __init__(self, memory: ConversationMemory, registry: ToolRegistry):
        self.memory   = memory
        self.registry = registry

    def run(
        self,
        user_text: str,
        approved_calls: list[ToolCall] | None = None,
    ) -> Generator[AgentEvent, None, None]:
        """
        Main entry point. Yields AgentEvents.

        Args:
            user_text:      The user's message (empty string when resuming after approval).
            approved_calls: Pre-approved tool calls to execute immediately (after user clicked Allow).
        """
        if user_text:
            self.memory.add_user(user_text)

        # ── Execute pre-approved calls (resuming after user approval) ─────────
        if approved_calls:
            for call in approved_calls:
                yield ToolStartEvent(call=call)
                result = self._execute(call)
                yield ToolResultEvent(call=call, result=result)
                self._feed_result(call, result)

        # ── Agent loop ────────────────────────────────────────────────────────
        iterations = 0
        while iterations < MAX_TOOL_ITERATIONS:
            iterations += 1
            full_response = ""

            def on_token(tok: str) -> None:
                nonlocal full_response
                full_response += tok

            # LLM call — streaming
            messages = self.memory.build_messages()
            raw      = chat(messages, on_token=on_token)

            # Handle LLM-level errors
            if raw.startswith("__OLLAMA_OFFLINE__"):
                yield ErrorEvent("Ollama is offline. Launch a terminal and run: ollama serve")
                return
            if raw.startswith("__MODEL_NOT_FOUND__"):
                model = raw.split("__")[2] if len(raw.split("__")) > 2 else "?"
                yield ErrorEvent(f"Model '{model}' is not installed. Run: ollama pull {model}")
                return
            if raw.startswith("__LLM_ERROR__"):
                yield ErrorEvent(f"LLM error: {raw}")
                return

            # Parse tool calls out of the response
            calls = parse_tool_calls(raw)
            reply = strip_tool_calls(raw)

            if not calls:
                # No tool calls — we're done
                self.memory.add_assistant(reply)
                yield FinalReplyEvent(full_text=reply)
                return

            # Store the assistant's reasoning (without tool lines)
            if reply:
                self.memory.add_assistant(reply)

            # Process tool calls
            safe_calls: list[ToolCall]    = []
            risky_calls: list[ToolCall]   = []

            for call in calls:
                tool = self.registry.get(call.name)
                if tool and tool.requires_approval:
                    risky_calls.append(call)
                else:
                    safe_calls.append(call)

            # Execute safe tools immediately
            for call in safe_calls:
                yield ToolStartEvent(call=call)
                result = self._execute(call)
                yield ToolResultEvent(call=call, result=result)
                self._feed_result(call, result)

            # Handle screenshot specially (needs vision model)
            safe_calls_names = {c.name for c in safe_calls}
            if "screenshot" in safe_calls_names:
                yield from self._run_screenshot()

            # Gate risky tools behind approval
            if risky_calls:
                yield ApprovalRequestEvent(call=risky_calls[0], pending=risky_calls)
                return  # UI resumes via run(user_text="", approved_calls=[...])

        # Hit iteration cap
        yield ErrorEvent(f"Agent hit the {MAX_TOOL_ITERATIONS}-tool limit for this request.")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _execute(self, call: ToolCall) -> ToolResult:
        tool = self.registry.get(call.name)
        if not tool:
            return ToolResult(
                tool=call.name, success=False,
                message=f"Unknown tool: '{call.name}'"
            )
        # Coerce string args to the types the tool's run() method expects
        sig       = inspect.signature(tool.run)
        type_map  = {
            name: (param.annotation if param.annotation is not inspect.Parameter.empty else str)
            for name, param in sig.parameters.items()
        }
        coerced = coerce_args(call.args, type_map)
        return self.registry.run(call.name, **coerced)

    def _feed_result(self, call: ToolCall, result: ToolResult) -> None:
        """Inject tool result back into memory so the LLM can reason about it."""
        status   = "✓" if result.success else "✗"
        feedback = f"Tool '{call.name}' result: {status} {result.message}"
        self.memory.add_tool_result(call.name, feedback)

    def _run_screenshot(self) -> Generator[AgentEvent, None, None]:
        try:
            b64   = capture()
            reply = vision(b64,
                "Describe this screen concisely. What apps are open? "
                "What is the user doing? Any important information visible?")
            self.memory.add_tool_result("screenshot", f"Screen analysis: {reply}")
            yield ToolResultEvent(
                call   = ToolCall(name="screenshot", args={}),
                result = ToolResult(tool="screenshot", success=True, message=reply),
            )
        except Exception as e:
            yield ErrorEvent(f"Screenshot failed: {e}")
