"""
axon/tools/chains.py
Keyword-triggered task chains.
Chains are stored, cached, validated and exposed as a proper tool.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from config import DATA_DIR

log = logging.getLogger("axon.tools.chains")

CHAINS_FILE = os.path.join(DATA_DIR, "chains.json")

# ── Default chains ─────────────────────────────────────────────────────────────
# Tool calls use the new name-based API — e.g. {"tool": "app_open", "args": {"name": "vscode"}}

DEFAULT_CHAINS: dict[str, list[dict]] = {
    "work mode": [
        {"tool": "pc_performance"},
        {"tool": "app_open",       "args": {"name": "vscode"}},
        {"tool": "app_open",       "args": {"name": "chrome"}},
        {"tool": "app_close",      "args": {"name": "spotify"}},
    ],
    "chill mode": [
        {"tool": "pc_balanced"},
        {"tool": "app_open",      "args": {"name": "spotify"}},
        {"tool": "spotify_play",  "args": {"query": "lofi hip hop"}},
    ],
    "meeting mode": [
        {"tool": "pc_performance"},
        {"tool": "spotify_pause"},
        {"tool": "app_open",  "args": {"name": "edge"}},
    ],
    "research mode": [
        {"tool": "pc_performance"},
        {"tool": "app_open", "args": {"name": "chrome"}},
        {"tool": "app_open", "args": {"name": "notepad"}},
    ],
    "focus mode": [
        {"tool": "pc_performance"},
        {"tool": "app_close", "args": {"name": "spotify"}},
        {"tool": "app_close", "args": {"name": "chrome"}},
        {"tool": "app_open",  "args": {"name": "vscode"}},
    ],
    "clean up": [
        {"tool": "pc_kill_process", "args": {"process_name": "chrome"}},
        {"tool": "pc_kill_process", "args": {"process_name": "spotify"}},
        {"tool": "pc_balanced"},
    ],
    "shutdown routine": [
        {"tool": "keyboard_hotkey", "args": {"keys": "ctrl+s"}},
        {"tool": "app_close",       "args": {"name": "vscode"}},
        {"tool": "app_close",       "args": {"name": "chrome"}},
        {"tool": "app_close",       "args": {"name": "spotify"}},
        {"tool": "pc_balanced"},
    ],
}

# ── Cache ──────────────────────────────────────────────────────────────────────

_cache_chains: dict | None  = None
_cache_mtime:  float | None = None


def load_chains() -> dict[str, list[dict]]:
    """Return all chains (defaults + custom). Uses mtime-based cache."""
    global _cache_chains, _cache_mtime

    chains = dict(DEFAULT_CHAINS)
    cf     = Path(CHAINS_FILE)

    if not cf.exists():
        return chains

    try:
        mtime = cf.stat().st_mtime
        if _cache_chains is not None and _cache_mtime == mtime:
            chains.update(_cache_chains)
            return chains
        custom = json.loads(cf.read_text(encoding="utf-8"))
        _cache_chains = custom
        _cache_mtime  = mtime
        chains.update(custom)
    except Exception as e:
        log.error(f"Failed to load custom chains: {e}")

    return chains


def _invalidate_cache() -> None:
    global _cache_chains, _cache_mtime
    _cache_chains = None
    _cache_mtime  = None


def save_chain(name: str, steps: list[dict]) -> tuple[bool, str]:
    """Validate and persist a new custom chain. Returns (ok, error_msg)."""
    name = name.strip().lower()
    if not name:
        return False, "Chain name cannot be empty."
    if len(name) > 80:
        return False, "Chain name is too long (max 80 chars)."
    if name in DEFAULT_CHAINS:
        return False, f'"{name}" is a built-in chain and cannot be overridden.'
    if not steps:
        return False, "Chain must have at least one step."
    if len(steps) > 50:
        return False, "Chain is too long (max 50 steps)."
    for step in steps:
        if "tool" not in step:
            return False, f"Each step must have a 'tool' key. Got: {step}"

    Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
    existing: dict = {}
    cf = Path(CHAINS_FILE)
    if cf.exists():
        try:
            existing = json.loads(cf.read_text(encoding="utf-8"))
        except Exception:
            pass

    existing[name] = steps
    try:
        cf.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
        _invalidate_cache()
        return True, ""
    except Exception as e:
        return False, str(e)


def delete_chain(name: str) -> bool:
    name = name.strip().lower()
    cf   = Path(CHAINS_FILE)
    if not cf.exists():
        return False
    try:
        existing = json.loads(cf.read_text(encoding="utf-8"))
        if name in existing:
            del existing[name]
            cf.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
            _invalidate_cache()
            return True
    except Exception as e:
        log.error(f"delete_chain error: {e}")
    return False


def match_chain(text: str) -> tuple[str, list[dict]] | tuple[None, None]:
    """Return (chain_name, steps) if text matches a chain keyword, else (None, None)."""
    text_lower = text.lower().strip()
    for keyword, steps in load_chains().items():
        if keyword in text_lower:
            return keyword, steps
    return None, None


def list_chains() -> str:
    chains = load_chains()
    if not chains:
        return "No chains defined."
    lines = []
    for name, steps in chains.items():
        origin = "(built-in)" if name in DEFAULT_CHAINS else "(custom)"
        lines.append(f'  • "{name}" {origin} → {len(steps)} steps')
    return "\n".join(lines)
