"""
axon/core/screen.py
Screenshot capture — returns base64-encoded PNG.
Resolution is configurable so high-DPI monitors retain useful detail.
"""

from __future__ import annotations

import base64
import io
import logging

log = logging.getLogger("axon.screen")


def capture(width: int = 1920, height: int = 1080) -> str:
    """
    Take a full-screen screenshot and return it as a base64 PNG string.

    Args:
        width, height: Target resolution for the captured image.
                       Defaults to 1080p — enough detail for the vision model
                       without ballooning memory usage.
    Returns:
        Base64-encoded PNG string.
    """
    try:
        from PIL import ImageGrab, Image
        img = ImageGrab.grab()
        img = img.resize((width, height), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception as e:
        log.error(f"Screenshot failed: {e}")
        raise RuntimeError(f"Could not capture screen: {e}") from e
