"""
axon/core/monitor.py
Real-time system health monitor — CPU, RAM, top processes.
Calls on_alert callback when thresholds are breached.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

import psutil

log = logging.getLogger("axon.monitor")

# ── Thresholds ────────────────────────────────────────────────────────────────
CPU_WARN_PCT  = 90
RAM_WARN_PCT  = 88
# Seconds between repeated alerts for the same condition
ALERT_COOLDOWN_SEC = 30


class SystemMonitor:
    def __init__(self, on_alert: Optional[Callable[[str], None]] = None):
        self.on_alert  = on_alert
        self._running  = False
        self._thread:  threading.Thread | None = None

        # Live readings
        self.cpu_pct:  float = 0.0
        self.ram_pct:  float = 0.0
        self._ram_total_gb: float = psutil.virtual_memory().total / (1024 ** 3)

        # Alert suppression
        self._last_alert: float = 0.0

        # Prime the CPU meter so the first reading is not always 0.0
        psutil.cpu_percent()

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        self._running = True
        self._thread  = threading.Thread(target=self._loop, daemon=True, name="axon-monitor")
        self._thread.start()
        log.info("System monitor started.")

    def stop(self) -> None:
        self._running = False

    # ── Public API ────────────────────────────────────────────────────────────

    def status_line(self) -> str:
        ram_used = psutil.virtual_memory().used / (1024 ** 3)
        return (
            f"CPU {self.cpu_pct:.0f}%  ·  "
            f"RAM {self.ram_pct:.0f}%  ·  "
            f"{ram_used:.1f} / {self._ram_total_gb:.0f} GB"
        )

    def top_processes(self, n: int = 5) -> list[dict]:
        procs = []
        for p in psutil.process_iter(["name", "cpu_percent", "memory_percent"]):
            try:
                procs.append(p.info)
            except Exception:
                pass
        procs.sort(key=lambda x: x.get("cpu_percent", 0), reverse=True)
        return procs[:n]

    # ── Internal ─────────────────────────────────────────────────────────────

    def _loop(self) -> None:
        while self._running:
            self.cpu_pct = psutil.cpu_percent(interval=2)
            self.ram_pct = psutil.virtual_memory().percent
            self._check_alerts()
            time.sleep(3)

    def _check_alerts(self) -> None:
        now = time.time()
        if now - self._last_alert < ALERT_COOLDOWN_SEC:
            return
        if self.cpu_pct > CPU_WARN_PCT:
            msg = f"CPU at {self.cpu_pct:.0f}% — Axon can kill background processes if needed."
            log.warning(msg)
            if self.on_alert:
                self.on_alert(msg)
            self._last_alert = now
        elif self.ram_pct > RAM_WARN_PCT:
            ram_used = psutil.virtual_memory().used / (1024 ** 3)
            msg = f"RAM at {self.ram_pct:.0f}% ({ram_used:.1f} GB) — consider closing unused apps."
            log.warning(msg)
            if self.on_alert:
                self.on_alert(msg)
            self._last_alert = now
