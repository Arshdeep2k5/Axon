"""
axon/core/llm.py
Low-level Ollama client.  Everything that touches the HTTP API lives here.
All other modules import from this file — nothing else speaks to Ollama directly.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Generator, Optional

import psutil
import requests

from config import (
    OLLAMA_BASE_URL,
    OLLAMA_API_CHAT,
    MODEL_PREFERENCES,
    VISION_MODEL,
    FALLBACK_MODEL,
)

log = logging.getLogger("axon.llm")

# ── Active model (set once at startup) ───────────────────────────────────────

_active_model: str | None = None


def set_model(name: str) -> None:
    global _active_model
    _active_model = name
    log.info(f"Active model set to: {name}")


def get_model() -> str:
    return _active_model or FALLBACK_MODEL


# ── Health & model discovery ──────────────────────────────────────────────────

def is_running() -> bool:
    """Return True if Ollama is reachable."""
    try:
        return requests.get(OLLAMA_BASE_URL, timeout=3).status_code == 200
    except Exception:
        return False


def wait_until_ready(timeout: int = 45) -> bool:
    """Poll until Ollama responds or timeout expires. Returns True if ready."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_running():
            return True
        time.sleep(2)
    return False


def installed_models() -> list[str]:
    """Return names of models currently installed in Ollama."""
    try:
        data = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5).json()
        return [m["name"] for m in data.get("models", [])]
    except Exception:
        return []


def select_best_model() -> str:
    """
    Pick the best available model based on installed models and free RAM.
    Falls back gracefully down the preference list.
    """
    free_gb   = psutil.virtual_memory().available / (1024 ** 3)
    installed = installed_models()

    for model_name, min_ram in MODEL_PREFERENCES:
        if any(m == model_name for m in installed) and free_gb >= min_ram:
            log.info(f"Selected model: {model_name} (free RAM: {free_gb:.1f} GB)")
            return model_name

    # Last resort: first installed model regardless of RAM
    if installed:
        log.warning(f"No preferred model fits RAM. Using first installed: {installed[0]}")
        return installed[0]

    log.error("No models installed. Falling back to config default.")
    return FALLBACK_MODEL


# ── Chat ──────────────────────────────────────────────────────────────────────

def chat(
    messages: list[dict],
    model: str | None = None,
    stream: bool = True,
    on_token: Optional[callable] = None,
) -> str:
    """
    Send a chat request to Ollama.

    Args:
        messages:  Full message list including system prompt.
        model:     Override active model for this call.
        stream:    If True, stream tokens. Pass on_token callback to receive them.
        on_token:  Called with each token string as it arrives (streaming only).

    Returns:
        Complete response string.
    """
    model = model or get_model()
    try:
        resp = requests.post(
            OLLAMA_API_CHAT,
            json={"model": model, "messages": messages, "stream": stream},
            stream=stream,
            timeout=180,
        )
        resp.raise_for_status()

        result = ""
        if stream:
            for raw in resp.iter_lines():
                if not raw:
                    continue
                chunk = json.loads(raw)
                token = chunk.get("message", {}).get("content", "")
                result += token
                if on_token and token:
                    on_token(token)
                if chunk.get("done"):
                    break
        else:
            result = resp.json()["message"]["content"]

        return result.strip()

    except requests.exceptions.ConnectionError:
        _try_restart_ollama()
        return "__OLLAMA_OFFLINE__"
    except requests.exceptions.HTTPError as e:
        if "404" in str(e):
            return f"__MODEL_NOT_FOUND__{model}__"
        log.error(f"Ollama HTTP error: {e}")
        return f"__LLM_ERROR__{e}__"
    except Exception as e:
        log.error(f"Unexpected LLM error: {e}")
        return f"__LLM_ERROR__{e}__"


def chat_once(
    prompt: str,
    system: str = "",
    model: str | None = None,
) -> str:
    """
    Convenience: single-turn chat without history management.
    Returns the raw response string.
    """
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    return chat(messages, model=model, stream=False)


# ── Vision ────────────────────────────────────────────────────────────────────

def vision(image_b64: str, prompt: str) -> str:
    """Send a screenshot to the vision model for analysis."""
    try:
        resp = requests.post(
            OLLAMA_API_CHAT,
            json={
                "model": VISION_MODEL,
                "messages": [
                    {"role": "user", "content": prompt, "images": [image_b64]}
                ],
                "stream": False,
            },
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"].strip()
    except requests.exceptions.ConnectionError:
        return "Ollama is not running. Start it with: ollama serve"
    except Exception as e:
        return f"Vision error: {e}"


# ── Internal helpers ──────────────────────────────────────────────────────────

def _try_restart_ollama() -> None:
    """Attempt to open a terminal and restart Ollama."""
    import subprocess
    try:
        subprocess.Popen(
            'start cmd /K "echo Starting Ollama... && ollama serve"',
            shell=True,
        )
        log.warning("Ollama offline — launched restart terminal.")
    except Exception as e:
        log.error(f"Could not launch Ollama restart: {e}")
