"""Desktop GUI automation tools.

pywinauto drives native Windows windows; pyautogui is the fallback for
coordinate clicking and typing. Screen capture uses Pillow ImageGrab.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError

_FORBIDDEN_SHELL_CHARS = set(";&|`$><\n\r")
_BLOCKED_INTERPRETERS = {
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe",
    "bash", "sh", "zsh", "wscript", "wscript.exe", "cscript", "cscript.exe", "mshta", "mshta.exe",
}
_ALLOWED_APP_NAMES = {
    "notepad", "calc", "mspaint", "explorer", "code", "msedge", "chrome",
    "firefox", "vlc", "spotify", "obsidian", "winword", "excel", "powerpnt",
}


def _require(module_name: str):
    """Import an optional dependency or fail with a friendly message."""
    try:
        return __import__(module_name)
    except ImportError as exc:
        raise ToolExecutionError(
            f"{module_name} is not installed: {exc}. "
            "Run: pip install pywinauto pyautogui pillow")


def _desktop():
    """Return a connected pywinauto Desktop object."""
    pywinauto = _require("pywinauto")
    try:
        return pywinauto.Desktop(backend="uia")
    except Exception:
        try:
            return pywinauto.Desktop(backend="win32")
        except Exception as exc:
            raise ToolExecutionError(f"Cannot connect to the desktop: {exc}")


def _windows() -> List[Dict[str, Any]]:
    """List the visible top-level windows."""
    try:
        desktop = _desktop()
    except ToolExecutionError:
        return []
    found: List[Dict[str, Any]] = []
    try:
        for window in desktop.windows():
            try:
                title = (window.window_text() or "").strip()
                if not title:
                    continue
                found.append({"title": title,
                              "class": window.class_name() or "",
                              "handle": str(window.handle)})
            except Exception:
                continue
    except Exception:
        pass
    return found[:100]


def _find_window(title: str):
    """Return the first top-level window whose title contains `title`."""
    try:
        desktop = _desktop()
    except ToolExecutionError:
        return None
    needle = (title or "").lower()
    try:
        for window in desktop.windows():
            try:
                if needle in (window.window_text() or "").lower():
                    return window
            except Exception:
                continue
    except Exception:
        pass
    return None


class DesktopOpenAppTool(BaseTool):
    name = "desktop_open_app"
    description = ("Launch a Windows application or open a URL or file with its "
                   "default handler, then report the windows that appeared.")
    primary_intents = ["desktop", "gui", "launch"]
    secondary_intents = ["automation", "apps"]
    required_inputs = ["app"]
    parameters = {
        "app": {"type": "string", "description": "Application name, path or URL."},
        "wait_seconds": {"type": "number",
                         "description": "Seconds to wait before listing windows."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        app = str(payload.get("app") or "").strip()
        if not app:
            raise ToolValidationError("app is required.")
        wait = float(payload.get("wait_seconds") or 2.0)

        if app.startswith(("http://", "https://")):
            parsed = urllib.parse.urlparse(app)
            if not parsed.netloc:
                raise ToolValidationError("Invalid URL provided to desktop_open_app.")
            try:
                webbrowser.open(app)
            except Exception as exc:
                raise ToolExecutionError(f"Cannot open URL '{app}': {exc}")
            time.sleep(min(wait, 5.0))
            return {"launched": app, "windows": _windows()[:20]}

        if any(ch in _FORBIDDEN_SHELL_CHARS for ch in app):
            raise ToolValidationError("Shell metacharacters are not permitted in app command.")

        try:
            parts = shlex.split(app, posix=(os.name != "nt"))
        except ValueError as exc:
            raise ToolValidationError(f"Invalid app specification: {exc}")
        if not parts:
            raise ToolValidationError("app is required.")

        exe_raw = parts[0].strip('"')
        exe_base = Path(exe_raw).name.lower()
        exe_stem = Path(exe_raw).stem.lower()
        if exe_base in _BLOCKED_INTERPRETERS or exe_stem in _BLOCKED_INTERPRETERS:
            raise ToolValidationError(f"Interpreter '{exe_base}' cannot be launched directly.")

        if exe_stem not in _ALLOWED_APP_NAMES:
            from app.tools.files import resolve_safe_path

            # Only allow executables/files inside sandbox unless in safe desktop app allowlist
            resolve_safe_path(exe_raw)

        resolved_exe = shutil.which(exe_raw) or exe_raw
        try:
            subprocess.Popen([resolved_exe, *parts[1:]], shell=False)
        except Exception as exc:
            raise ToolExecutionError(f"Cannot launch '{app}': {exc}")
        time.sleep(min(wait, 5.0))
        return {"launched": exe_base, "windows": _windows()[:20]}


class DesktopWindowListTool(BaseTool):
    name = "desktop_window_list"
    description = "List the visible top-level windows with their titles."
    primary_intents = ["desktop", "gui", "windows"]
    secondary_intents = ["automation", "inspect"]
    required_inputs = []
    parameters = {}

    def execute(self, payload=None) -> Dict[str, Any]:
        windows = _windows()
        return {"count": len(windows), "windows": windows}


def _pyautogui():
    return _require("pyautogui")


class DesktopClickTool(BaseTool):
    name = "desktop_click"
    description = ("Click on the desktop. Either give screen coordinates, or a "
                   "window title to focus first. Clicks the element that "
                   "contains the given text when it can be found.")
    primary_intents = ["desktop", "gui", "click"]
    secondary_intents = ["automation", "mouse"]
    required_inputs = []
    parameters = {
        "x": {"type": "integer", "description": "Screen X coordinate."},
        "y": {"type": "integer", "description": "Screen Y coordinate."},
        "window_title": {"type": "string", "description": "Window to focus first."},
        "text": {"type": "string",
                 "description": "Click the control containing this text."},
        "double": {"type": "boolean", "description": "Double click."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        title = str(payload.get("window_title") or "").strip()
        if title:
            window = _find_window(title)
            if window is None:
                raise ToolExecutionError(f"No window titled '{title}'.")
            try:
                window.set_focus()
            except Exception:
                pass
            time.sleep(0.4)
        text = str(payload.get("text") or "").strip()
        if text:
            window = _find_window(title) if title else None
            if window is None:
                raise ToolExecutionError("No matching window to click in.")
            try:
                child = window.child_window(title=text)
                child.click_input()
            except Exception:
                try:
                    window.type_keys("{ENTER}")
                except Exception as exc:
                    raise ToolExecutionError(f"Cannot click '{text}': {exc}")
            return {"clicked": text, "window": title or "focused"}
        x = payload.get("x")
        y = payload.get("y")
        if x is None or y is None:
            raise ToolValidationError(
                "Provide x and y coordinates, or a text to click.")
        gui = _pyautogui()
        try:
            if payload.get("double"):
                gui.doubleClick(int(x), int(y))
            else:
                gui.click(int(x), int(y))
        except Exception as exc:
            raise ToolExecutionError(f"Click failed: {exc}")
        return {"clicked_at": [int(x), int(y)]}


class DesktopTypeTool(BaseTool):
    name = "desktop_type"
    description = "Type text into the currently focused desktop control."
    primary_intents = ["desktop", "gui", "type"]
    secondary_intents = ["automation", "keyboard"]
    required_inputs = ["text"]
    parameters = {
        "text": {"type": "string", "description": "Text to type."},
        "interval": {"type": "number", "description": "Seconds between keystrokes (default 0.05)."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        text = str(payload.get("text") or "")
        if not text:
            raise ToolValidationError("text is required.")
        interval = float(payload.get("interval") or 0.05)
        gui = _pyautogui()
        try:
            gui.typewrite(text, interval=interval)
        except Exception as exc:
            raise ToolExecutionError(f"Type failed: {exc}")
        return {"typed": text[:200], "interval": interval}


class DesktopKeypressTool(BaseTool):
    name = "desktop_keypress"
    description = "Press a keyboard shortcut or key combination (e.g. ctrl+c, alt+F4)."
    primary_intents = ["desktop", "gui", "keyboard"]
    secondary_intents = ["automation", "shortcut"]
    required_inputs = ["keys"]
    parameters = {
        "keys": {
            "type": "string",
            "description": "Key or combination, e.g. 'ctrl+c' or 'enter'. "
                           "Can also be a JSON array of key strings.",
        },
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        raw = payload.get("keys") or ""
        gui = _pyautogui()
        import json as _json
        if isinstance(raw, list):
            keys = [str(k) for k in raw]
        else:
            raw = str(raw).strip()
            try:
                parsed = _json.loads(raw)
                keys = [str(k) for k in parsed] if isinstance(parsed, list) else [raw]
            except Exception:
                keys = [part.strip() for part in raw.replace("+", " ").split()]
        if not keys:
            raise ToolValidationError("keys is required.")
        try:
            gui.hotkey(*keys)
        except Exception as exc:
            raise ToolExecutionError(f"Keypress failed: {exc}")
        return {"pressed": keys}


class DesktopScreenshotTool(BaseTool):
    name = "desktop_screenshot"
    description = "Take a screenshot of the entire desktop and save it as a PNG."
    primary_intents = ["desktop", "screenshot", "gui"]
    secondary_intents = ["evidence", "automation"]
    required_inputs = []
    parameters = {
        "path": {"type": "string", "description": "Where to save the PNG (optional)."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        try:
            from PIL import ImageGrab
        except ImportError as exc:
            raise ToolExecutionError(f"Pillow is not installed: {exc}")
        import datetime as _dt

        from app.config import SANDBOX_ROOT
        from app.tools.files import resolve_safe_path

        target_raw = payload.get("path")
        if not target_raw:
            ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            target = resolve_safe_path(str(Path(SANDBOX_ROOT) / "screenshots" / f"desktop_{ts}.png"))
        else:
            target = resolve_safe_path(str(target_raw))
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            img = ImageGrab.grab()
            img.save(str(target))
        except Exception as exc:
            raise ToolExecutionError(f"Screenshot failed: {exc}")
        return {"path": str(target), "size": target.stat().st_size}


TOOLS = [
    DesktopOpenAppTool,
    DesktopWindowListTool,
    DesktopClickTool,
    DesktopTypeTool,
    DesktopKeypressTool,
    DesktopScreenshotTool,
]

