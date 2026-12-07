"""System tools: clock, environment facts, and local file-system utilities."""
from __future__ import annotations

import os
import platform
import shutil
import sys
from datetime import datetime, timezone
from typing import Any, Dict

from app.tools.base import BaseTool, ToolExecutionError


class CurrentDateTimeTool(BaseTool):
    name = "current_datetime"
    description = ("Return the current local date and time, optionally in a named "
                   "timezone (e.g. Asia/Kolkata, UTC).")
    primary_intents = ["time", "datetime", "schedule"]
    secondary_intents = ["utility"]
    required_inputs = []
    parameters = {
        "timezone": {"type": "string", "description": "IANA timezone name."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        tz_name = (payload.get("timezone") or "").strip()
        if tz_name:
            try:
                from zoneinfo import ZoneInfo

                now = datetime.now(ZoneInfo(tz_name))
            except Exception as exc:
                raise ToolExecutionError(f"Unknown timezone '{tz_name}': {exc}")
        else:
            now = datetime.now()
        return {
            "iso": now.isoformat(),
            "date": now.date().isoformat(),
            "time": now.strftime("%H:%M:%S"),
            "weekday": now.strftime("%A"),
            "timezone": tz_name or "local",
            "unix": int(now.timestamp()),
        }


class SystemInfoTool(BaseTool):
    name = "system_info"
    description = ("Report the machine's OS, Python version, CPU count and total disk "
                   "usage. Useful for checking that AutoPilot can run on this host.")
    primary_intents = ["system", "utility"]
    secondary_intents = ["diagnostic"]
    required_inputs = []
    parameters = {}

    def execute(self, payload=None) -> Dict[str, Any]:
        disk = shutil.disk_usage(os.path.abspath(os.sep))
        return {
            "platform": platform.platform(),
            "os": platform.system(),
            "release": platform.release(),
            "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
            "disk_total_gb": round(disk.total / (1024 ** 3), 2),
            "disk_free_gb": round(disk.free / (1024 ** 3), 2),
        }


class ListDirectoryTool(BaseTool):
    name = "list_directory"
    description = ("List the files and folders at a path. Defaults to the AutoPilot "
                   "sample data folder when no path is given.")
    primary_intents = ["files", "filesystem"]
    secondary_intents = ["utility"]
    required_inputs = []
    parameters = {
        "path": {"type": "string", "description": "Directory to list."},
        "recursive": {"type": "boolean", "description": "Walk subdirectories."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        from app.config import SAMPLE_DATA_DIR
        from app.tools.files import resolve_safe_path

        raw_path = payload.get("path") or str(SAMPLE_DATA_DIR)
        safe_path = resolve_safe_path(str(raw_path))
        path = str(safe_path)
        if not os.path.isdir(path):
            raise ToolExecutionError(f"Not a directory: {path}")
        entries = []
        if payload.get("recursive"):
            for root, _dirs, files in os.walk(path):
                for name in files:
                    full = os.path.join(root, name)
                    entries.append({"name": name, "path": full,
                                    "size": os.path.getsize(full)})
        else:
            for name in sorted(os.listdir(path)):
                full = os.path.join(path, name)
                entries.append({
                    "name": name,
                    "path": full,
                    "is_dir": os.path.isdir(full),
                    "size": os.path.getsize(full) if os.path.isfile(full) else 0,
                })
        return {"path": path, "count": len(entries), "entries": entries[:200]}


class UptimeTool(BaseTool):
    name = "uptime"
    description = "Return how long the AutoPilot backend process has been running."
    primary_intents = ["system", "utility"]
    secondary_intents = ["diagnostic"]
    required_inputs = []
    parameters = {}

    def execute(self, payload=None) -> Dict[str, Any]:
        import time

        started = getattr(app_start_time, "value", None)
        if started is None:
            started = time.time()
            app_start_time.value = started
        seconds = int(time.time() - started)
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        return {
            "uptime_seconds": seconds,
            "uptime": f"{hours}h {minutes}m {secs}s",
            "utc_now": datetime.now(timezone.utc).isoformat(),
        }


class _StartTime:
    """Tiny holder so the process start time survives across requests."""

    value = None


app_start_time = _StartTime()


TOOLS = [
    CurrentDateTimeTool,
    SystemInfoTool,
    ListDirectoryTool,
    UptimeTool,
]
