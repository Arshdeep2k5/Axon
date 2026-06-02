"""
axon/core/memory.py
Manages conversation history for the agent loop.
Handles pruning, serialisation, and building the message list for the LLM.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from config import DATA_DIR, MAX_HISTORY_TURNS

log = logging.getLogger("axon.memory")

Role = Literal["system", "user", "assistant", "tool"]

HISTORY_FILE = os.path.join(DATA_DIR, "history.json")


@dataclass
class Turn:
    role:      Role
    content:   str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    tool_name: str | None = None   # populated for role=="tool"

    def to_msg(self) -> dict:
        """Convert to the dict format Ollama expects."""
        return {"role": self.role, "content": self.content}


class ConversationMemory:
    """
    Stores the conversation as a list of Turn objects.
    Thread-safe for reads; callers must not write from multiple threads.
    """

    def __init__(self, system_prompt: str):
        self._system  = system_prompt
        self._turns:  list[Turn] = []

    # ── Mutation ──────────────────────────────────────────────────────────────

    def add_user(self, text: str) -> None:
        self._turns.append(Turn(role="user", content=text))
        self._maybe_prune()

    def add_assistant(self, text: str) -> None:
        self._turns.append(Turn(role="assistant", content=text))

    def add_tool_result(self, tool_name: str, result: str) -> None:
        self._turns.append(
            Turn(role="tool", content=result, tool_name=tool_name)
        )

    def clear(self) -> None:
        self._turns.clear()
        log.info("Conversation cleared.")

    # ── Query ─────────────────────────────────────────────────────────────────

    def build_messages(self) -> list[dict]:
        """Return the full message list ready to send to the LLM."""
        msgs = [{"role": "system", "content": self._system}]
        for t in self._turns:
            # Ollama doesn't support "tool" role — map it to "assistant" context
            role = "assistant" if t.role == "tool" else t.role
            msgs.append({"role": role, "content": t.content})
        return msgs

    def last_n_user_messages(self, n: int = 3) -> list[str]:
        return [t.content for t in self._turns if t.role == "user"][-n:]

    def turn_count(self) -> int:
        return len(self._turns)

    # ── Persistence ───────────────────────────────────────────────────────────

    def save(self) -> None:
        try:
            Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {
                            "role":      t.role,
                            "content":   t.content,
                            "timestamp": t.timestamp,
                            "tool_name": t.tool_name,
                        }
                        for t in self._turns
                    ],
                    f, indent=2, ensure_ascii=False,
                )
        except Exception as e:
            log.error(f"Could not save history: {e}")

    def load(self) -> None:
        if not os.path.exists(HISTORY_FILE):
            return
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                raw = json.load(f)
            self._turns = [
                Turn(
                    role      = r["role"],
                    content   = r["content"],
                    timestamp = r.get("timestamp", ""),
                    tool_name = r.get("tool_name"),
                )
                for r in raw
            ]
            log.info(f"Loaded {len(self._turns)} turns from history.")
        except Exception as e:
            log.error(f"Could not load history: {e}")

    # ── Internal ──────────────────────────────────────────────────────────────

    def _maybe_prune(self) -> None:
        """Keep only the most recent MAX_HISTORY_TURNS user+assistant pairs."""
        user_turns = [t for t in self._turns if t.role == "user"]
        if len(user_turns) > MAX_HISTORY_TURNS:
            # Drop oldest pair (user + following assistant)
            first_user_idx = next(i for i, t in enumerate(self._turns) if t.role == "user")
            # Drop that user turn and the next assistant turn after it
            to_drop = {first_user_idx}
            for i in range(first_user_idx + 1, len(self._turns)):
                if self._turns[i].role == "assistant":
                    to_drop.add(i)
                    break
            self._turns = [t for i, t in enumerate(self._turns) if i not in to_drop]
            log.debug("Pruned oldest conversation turn.")
