"""
run.py — Axon entry point
"""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pyautogui
from PyQt6.QtWidgets import QApplication

from axon.core.logger import setup_logging
setup_logging()

import logging
log = logging.getLogger("axon.main")

def main():
    pyautogui.FAILSAFE = True
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    try:
        from axon.ui.widget import AxonWindow
        window = AxonWindow()
    except Exception as e:
        log.critical(f"Startup failed: {e}", exc_info=True)
        print(f"\nFATAL: {e}\n")
        import traceback; traceback.print_exc()
        sys.exit(1)

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
