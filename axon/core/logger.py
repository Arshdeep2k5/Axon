"""
axon/core/logger.py
Centralised logging setup for Axon.
Call setup_logging() once at startup — all modules then use logging.getLogger("axon.*").
"""

from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

from config import LOG_DIR


def setup_logging(level: int = logging.INFO) -> None:
    """
    Configure root logger for Axon.
    - Console: WARNING and above (keeps the terminal clean)
    - File:    DEBUG and above, rotating, max 5 × 1 MB files
    """
    Path(LOG_DIR).mkdir(parents=True, exist_ok=True)
    log_file = os.path.join(LOG_DIR, "axon.log")

    root = logging.getLogger("axon")
    root.setLevel(logging.DEBUG)
    root.propagate = False

    # File handler — full debug detail
    fh = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(
        logging.Formatter(
            "%(asctime)s  %(levelname)-8s  %(name)s  —  %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )

    # Console handler — warnings only
    ch = logging.StreamHandler()
    ch.setLevel(logging.WARNING)
    ch.setFormatter(logging.Formatter("%(levelname)s  %(name)s: %(message)s"))

    root.addHandler(fh)
    root.addHandler(ch)


# Action audit log — separate file for every tool execution
def get_action_logger() -> logging.Logger:
    """Returns a logger that writes only to the action audit trail."""
    action_log = os.path.join(LOG_DIR, "actions.log")
    Path(LOG_DIR).mkdir(parents=True, exist_ok=True)

    lg = logging.getLogger("axon.actions")
    if not lg.handlers:
        fh = logging.handlers.RotatingFileHandler(
            action_log, maxBytes=500_000, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(
            logging.Formatter(
                "%(asctime)s  %(levelname)-8s  %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        lg.addHandler(fh)
        lg.setLevel(logging.DEBUG)
        lg.propagate = False
    return lg
