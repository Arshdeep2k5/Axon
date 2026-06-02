"""
axon/tools/system.py
All system-level tools for Axon: apps, files, input, PC power management.
Each tool is a clean BaseTool subclass with explicit kwargs.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path

import psutil
import pyautogui

from axon.tools.base import BaseTool, ToolResult

log = logging.getLogger("axon.tools.system")

# ── App resolution ────────────────────────────────────────────────────────────

_APP_COMMANDS: dict[str, str] = {
    "chrome":     "start chrome",
    "edge":       "start msedge",
    "whatsapp":   "start whatsapp:",
    "vscode":     "code",
    "spotify":    "start spotify:",
    "word":       "start winword",
    "excel":      "start excel",
    "notepad":    "notepad",
    "explorer":   "explorer",
    "taskmgr":    "taskmgr",
    "calculator": "calc",
    "paint":      "mspaint",
    "settings":   "start ms-settings:",
    "cmd":        "start cmd",
    "powershell": "start powershell",
}

_APP_ALIASES: dict[str, str] = {
    "google chrome": "chrome",
    "microsoft edge": "edge",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "microsoft word": "word",
    "winword": "word",
    "microsoft excel": "excel",
    "file explorer": "explorer",
    "files": "explorer",
    "task manager": "taskmgr",
    "calc": "calculator",
    "mspaint": "paint",
    "command prompt": "cmd",
    "terminal": "cmd",
}

_PROCESS_NAMES: dict[str, str] = {
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "whatsapp": "WhatsApp.exe",
    "vscode": "Code.exe",
    "spotify": "Spotify.exe",
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "notepad": "notepad.exe",
    "explorer": "explorer.exe",
    "paint": "mspaint.exe",
    "calculator": "CalculatorApp.exe",
}


def _resolve(name: str) -> str:
    n = name.lower().strip()
    return _APP_ALIASES.get(n, n)


# ── App tools ─────────────────────────────────────────────────────────────────

class AppOpen(BaseTool):
    name        = "app_open"
    description = "Open an application by name. Args: name (str)"

    def run(self, name: str = "") -> ToolResult:
        key = _resolve(name)
        cmd = _APP_COMMANDS.get(key, f"start {key}")
        try:
            subprocess.Popen(cmd, shell=True)
            return self._ok(f"Opened {name}")
        except Exception as e:
            return self._fail(f"Could not open {name}: {e}")


class AppClose(BaseTool):
    name        = "app_close"
    description = "Close a running application gracefully. Args: name (str)"

    def run(self, name: str = "") -> ToolResult:
        key    = _resolve(name)
        target = _PROCESS_NAMES.get(key, f"{key}.exe")

        found = [
            p for p in psutil.process_iter(["name"])
            if p.info["name"] and p.info["name"].lower() == target.lower()
        ]
        if not found:
            return self._fail(f"{name} is not running")

        for p in found:
            try:
                p.terminate()
            except Exception:
                pass

        deadline   = time.time() + 3
        still_live = list(found)
        while still_live and time.time() < deadline:
            time.sleep(0.3)
            still_live = [p for p in still_live if p.is_running()]
        for p in still_live:
            try:
                p.kill()
            except Exception:
                pass

        return self._ok(f"Closed {name}")


# ── File tools ────────────────────────────────────────────────────────────────

class FileOpen(BaseTool):
    name        = "file_open"
    description = "Open a file with its default application. Args: path (str)"

    def run(self, path: str = "") -> ToolResult:
        try:
            os.startfile(path)
            return self._ok(f"Opened {path}")
        except Exception as e:
            return self._fail(f"Could not open {path}: {e}")


class FileCreate(BaseTool):
    name        = "file_create"
    description = "Create a file with given content. Args: path (str), content (str)"

    def run(self, path: str = "", content: str = "") -> ToolResult:
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return self._ok(f"Created {path}")
        except Exception as e:
            return self._fail(f"Could not create {path}: {e}")


class FileDelete(BaseTool):
    name               = "file_delete"
    description        = "Delete a file permanently. Args: path (str)"
    requires_approval  = True

    def run(self, path: str = "") -> ToolResult:
        try:
            Path(path).unlink()
            return self._ok(f"Deleted {path}")
        except FileNotFoundError:
            return self._fail(f"File not found: {path}")
        except Exception as e:
            return self._fail(f"Could not delete {path}: {e}")


class FolderCreate(BaseTool):
    name        = "folder_create"
    description = "Create a folder (and any missing parents). Args: path (str)"

    def run(self, path: str = "") -> ToolResult:
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
            return self._ok(f"Created folder: {path}")
        except Exception as e:
            return self._fail(str(e))


class FolderOpen(BaseTool):
    name        = "folder_open"
    description = "Open a folder in Windows Explorer. Args: path (str)"

    def run(self, path: str = "") -> ToolResult:
        try:
            subprocess.Popen(f'explorer "{path}"', shell=True)
            return self._ok(f"Opened folder: {path}")
        except Exception as e:
            return self._fail(str(e))


# ── Browser tools ─────────────────────────────────────────────────────────────

class BrowserOpen(BaseTool):
    name               = "browser_open"
    description        = "Open a URL in the default browser. Args: url (str)"
    requires_approval  = True

    def run(self, url: str = "") -> ToolResult:
        if not url.startswith("http"):
            url = "https://" + url
        try:
            subprocess.Popen(f'start "" "{url}"', shell=True)
            return self._ok(f"Opened {url}")
        except Exception as e:
            return self._fail(str(e))


class BrowserSearch(BaseTool):
    name               = "browser_search"
    description        = "Search the web via the browser. Args: query (str)"
    requires_approval  = True

    def run(self, query: str = "") -> ToolResult:
        url = "https://www.google.com/search?q=" + query.replace(" ", "+")
        try:
            subprocess.Popen(f'start "" "{url}"', shell=True)
            return self._ok(f"Searching for: {query}")
        except Exception as e:
            return self._fail(str(e))


# ── Input tools ───────────────────────────────────────────────────────────────

class KeyboardType(BaseTool):
    name        = "keyboard_type"
    description = "Type text at the current cursor position. Args: text (str)"

    def run(self, text: str = "") -> ToolResult:
        try:
            if text.isascii():
                pyautogui.write(text, interval=0.04)
            else:
                try:
                    import pyperclip
                    pyperclip.copy(text)
                    pyautogui.hotkey("ctrl", "v")
                except ImportError:
                    pyautogui.write(text.encode("ascii", "ignore").decode(), interval=0.04)
                    return self._ok("Typed text (non-ASCII skipped — install pyperclip for full unicode)")
            return self._ok("Typed text")
        except Exception as e:
            return self._fail(str(e))


class KeyboardHotkey(BaseTool):
    name        = "keyboard_hotkey"
    description = "Press a key or hotkey combination. Args: keys (str) e.g. 'ctrl+s' or 'enter'"

    def run(self, keys: str = "") -> ToolResult:
        try:
            if "+" in keys:
                pyautogui.hotkey(*keys.split("+"))
            else:
                pyautogui.press(keys.strip())
            return self._ok(f"Pressed [{keys}]")
        except Exception as e:
            return self._fail(str(e))


class MouseClick(BaseTool):
    name        = "mouse_click"
    description = "Click at screen coordinates (relative to 1280×720). Args: x (int), y (int)"

    def run(self, x: int = 0, y: int = 0) -> ToolResult:
        try:
            sw, sh = pyautogui.size()
            ax = int(x * sw / 1280)
            ay = int(y * sh / 720)
            pyautogui.click(ax, ay)
            return self._ok(f"Clicked ({ax}, {ay})")
        except Exception as e:
            return self._fail(str(e))


# ── Shell ─────────────────────────────────────────────────────────────────────

class ShellRun(BaseTool):
    name               = "shell_run"
    description        = "Run a shell command and return its output. Args: command (str)"
    requires_approval  = True

    def run(self, command: str = "") -> ToolResult:
        try:
            out = subprocess.run(
                command, shell=True,
                capture_output=True, text=True, timeout=30
            )
            output = (out.stdout or out.stderr or "Done").strip()[:500]
            return self._ok(output)
        except subprocess.TimeoutExpired:
            return self._fail("Command timed out (30 s)")
        except Exception as e:
            return self._fail(str(e))


# ── Spotify ───────────────────────────────────────────────────────────────────

class SpotifyPlay(BaseTool):
    name        = "spotify_play"
    description = "Play a song or playlist on Spotify. Args: query (str)"

    def run(self, query: str = "") -> ToolResult:
        try:
            uri = query.replace(" ", "%20")
            subprocess.Popen(f"start spotify:search:{uri}", shell=True)
            return self._ok(f"Playing '{query}' on Spotify")
        except Exception as e:
            return self._fail(str(e))


class SpotifyPause(BaseTool):
    name        = "spotify_pause"
    description = "Pause Spotify playback. No args."

    def run(self) -> ToolResult:
        try:
            subprocess.run(
                'powershell -c "(New-Object -ComObject WScript.Shell).SendKeys([char]179)"',
                shell=True,
            )
            return self._ok("Spotify paused")
        except Exception as e:
            return self._fail(str(e))


class SpotifyVolume(BaseTool):
    name        = "spotify_volume"
    description = "Set system volume (0–100). Args: level (int)"

    def run(self, level: int = 50) -> ToolResult:
        vol = max(0, min(100, int(level)))
        try:
            ps = (
                f"$wsh = New-Object -ComObject WScript.Shell; "
                f"for ($i=0;$i -lt 50;$i++){{$wsh.SendKeys([char]174)}}; "
                f"for ($i=0;$i -lt {vol // 2};$i++){{$wsh.SendKeys([char]175)}}"
            )
            subprocess.Popen(
                f'powershell -WindowStyle Hidden -c "{ps}"', shell=True
            )
            return self._ok(f"Volume set to {vol}%")
        except Exception as e:
            return self._fail(str(e))


# ── PC power management ───────────────────────────────────────────────────────

class PcPerformance(BaseTool):
    name        = "pc_performance"
    description = "Switch Windows power plan to High Performance. No args."

    def run(self) -> ToolResult:
        try:
            subprocess.run(
                "powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
                shell=True,
            )
            return self._ok("Switched to High Performance power plan")
        except Exception as e:
            return self._fail(str(e))


class PcBalanced(BaseTool):
    name        = "pc_balanced"
    description = "Switch Windows power plan to Balanced. No args."

    def run(self) -> ToolResult:
        try:
            subprocess.run(
                "powercfg /setactive 381b4222-f694-41f0-9685-ff5bb260df2e",
                shell=True,
            )
            return self._ok("Switched to Balanced power plan")
        except Exception as e:
            return self._fail(str(e))


class PcKillProcess(BaseTool):
    name        = "pc_kill_process"
    description = "Force-kill a process by name. Args: process_name (str)"

    def run(self, process_name: str = "") -> ToolResult:
        killed = 0
        for proc in psutil.process_iter(["name"]):
            try:
                if proc.info["name"] and process_name.lower() in proc.info["name"].lower():
                    proc.kill()
                    killed += 1
            except Exception:
                pass
        if killed:
            return self._ok(f"Killed {killed} instance(s) of '{process_name}'")
        return self._fail(f"No process matching '{process_name}' found")


# ── Notification ──────────────────────────────────────────────────────────────

class Notify(BaseTool):
    name        = "notify"
    description = "Show a Windows toast notification. Args: title (str), message (str)"

    def run(self, title: str = "Axon", message: str = "") -> ToolResult:
        title   = title.replace('"', "'")
        message = message.replace('"', "'")
        script  = f'''
Add-Type -AssemblyName System.Windows.Forms
$n = New-Object System.Windows.Forms.NotifyIcon
$n.Icon = [System.Drawing.SystemIcons]::Information
$n.Visible = $true
$n.ShowBalloonTip(4000, "{title}", "{message}", [System.Windows.Forms.ToolTipIcon]::None)
Start-Sleep -Seconds 5
$n.Dispose()
'''
        try:
            subprocess.Popen(
                ["powershell", "-Command", script],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return self._ok(f"Notified: {title}")
        except Exception as e:
            return self._fail(str(e))


# ── Screenshot ────────────────────────────────────────────────────────────────

class Screenshot(BaseTool):
    name        = "screenshot"
    description = "Capture the current screen and analyse it with vision. No args."

    def run(self) -> ToolResult:
        # Actual capture + analysis is done in the agent loop
        # (needs the LLM client). This tool signals the intent.
        return self._ok("Screenshot requested", data={"action": "screenshot"})
