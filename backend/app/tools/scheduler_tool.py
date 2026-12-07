"""Scheduler management tools — wrap SchedulerManager for the LLM."""
from __future__ import annotations

import json
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError


# ---------------------------------------------------------------------------
# Helper: get the global SchedulerManager
# ---------------------------------------------------------------------------

def _get_scheduler():
    """Return the application-level SchedulerManager, or raise."""
    try:
        from app.scheduler.manager import SchedulerManager

        return SchedulerManager.get_instance()
    except AttributeError:
        # get_instance not implemented yet — fall back to constructing one
        try:
            from app.scheduler.manager import SchedulerManager

            return SchedulerManager()
        except ImportError as exc:
            raise ToolExecutionError(f"SchedulerManager not available: {exc}")
    except ImportError as exc:
        raise ToolExecutionError(f"SchedulerManager not available: {exc}")


# ---------------------------------------------------------------------------
# ScheduleCreateTool
# ---------------------------------------------------------------------------

class ScheduleCreateTool(BaseTool):
    name = "schedule_create"
    description = (
        "Create a new scheduled job. Supports cron and interval triggers. "
        "Returns the new job id."
    )
    primary_intents = ["schedule", "automation", "cron"]
    secondary_intents = ["recurring", "job"]
    required_inputs = ["name", "trigger_type", "action"]
    parameters = {
        "name": {"type": "string", "description": "Human-readable job name."},
        "trigger_type": {
            "type": "string",
            "description": "cron | interval | date",
        },
        "trigger_config": {
            "type": "object",
            "description": (
                "Trigger parameters. "
                "For cron: {hour, minute, day_of_week, ...}. "
                "For interval: {seconds | minutes | hours}. "
                "For date: {run_date}."
            ),
        },
        "action": {
            "type": "string",
            "description": "Tool name or callable identifier to invoke.",
        },
        "action_params": {
            "type": "object",
            "description": "Parameters forwarded to the action when it fires.",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        name = str(payload.get("name") or "").strip()
        trigger_type = str(payload.get("trigger_type") or "").strip().lower()
        action = str(payload.get("action") or "").strip()

        if not name:
            raise ToolValidationError("name is required.")
        if trigger_type not in {"cron", "interval", "date"}:
            raise ToolValidationError(
                "trigger_type must be one of: cron, interval, date"
            )
        if not action:
            raise ToolValidationError("action is required.")

        trigger_config = payload.get("trigger_config") or {}
        if isinstance(trigger_config, str):
            try:
                trigger_config = json.loads(trigger_config)
            except Exception:
                trigger_config = {}

        action_params = payload.get("action_params") or {}
        if isinstance(action_params, str):
            try:
                action_params = json.loads(action_params)
            except Exception:
                action_params = {}

        scheduler = _get_scheduler()
        try:
            created = scheduler.create_job(
                name=name,
                trigger_type=trigger_type,
                trigger_config=trigger_config,
                action=action,
                action_params=action_params,
            )
            job_id = getattr(created, "id", created)
        except Exception as exc:
            raise ToolExecutionError(f"Failed to create job: {exc}")

        return {
            "success": True,
            "job_id": str(job_id),
            "name": name,
            "trigger_type": trigger_type,
            "action": action,
        }


# ---------------------------------------------------------------------------
# ScheduleListTool
# ---------------------------------------------------------------------------

class ScheduleListTool(BaseTool):
    name = "schedule_list"
    description = "List all scheduled jobs with their status and next run time."
    primary_intents = ["schedule", "list", "jobs"]
    secondary_intents = ["automation", "cron"]
    required_inputs = []
    parameters = {
        "active_only": {
            "type": "boolean",
            "description": "Return only active jobs (default false).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        active_only = bool(payload.get("active_only", False))
        scheduler = _get_scheduler()
        try:
            raw_jobs = scheduler.list_jobs(active_only=active_only)
            jobs = [j.model_dump() if hasattr(j, "model_dump") else j for j in raw_jobs]
        except Exception as exc:
            raise ToolExecutionError(f"Failed to list jobs: {exc}")

        return {
            "job_count": len(jobs),
            "jobs": jobs,
        }


# ---------------------------------------------------------------------------
# ScheduleDeleteTool
# ---------------------------------------------------------------------------

class ScheduleDeleteTool(BaseTool):
    name = "schedule_delete"
    description = "Delete a scheduled job by its ID."
    primary_intents = ["schedule", "delete", "job"]
    secondary_intents = ["automation", "cron"]
    required_inputs = ["job_id"]
    parameters = {
        "job_id": {"type": "string", "description": "ID of the job to delete."},
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        job_id = str(payload.get("job_id") or "").strip()
        if not job_id:
            raise ToolValidationError("job_id is required.")

        scheduler = _get_scheduler()
        try:
            deleted = scheduler.delete_job(job_id)
        except Exception as exc:
            raise ToolExecutionError(f"Failed to delete job {job_id}: {exc}")

        return {
            "success": deleted,
            "job_id": job_id,
        }


# ---------------------------------------------------------------------------
# YouTubeScheduleUploadTool
# ---------------------------------------------------------------------------

class YouTubeScheduleUploadTool(BaseTool):
    name = "youtube_schedule_upload"
    description = (
        "Schedule a YouTube video upload for a future date/time. "
        "Internally creates a 'date' trigger job that calls youtube_upload_video."
    )
    primary_intents = ["youtube", "schedule", "upload"]
    secondary_intents = ["automation", "content"]
    required_inputs = ["file_path", "title", "run_at"]
    parameters = {
        "file_path": {
            "type": "string",
            "description": "Local path to the video file.",
        },
        "title": {"type": "string", "description": "Video title."},
        "description": {"type": "string", "description": "Video description."},
        "tags": {"type": "array", "description": "List of tag strings."},
        "privacy": {
            "type": "string",
            "description": "public | unlisted | private (default private).",
        },
        "run_at": {
            "type": "string",
            "description": "ISO 8601 datetime when the upload should fire.",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        file_path = str(payload.get("file_path") or "").strip()
        title = str(payload.get("title") or "").strip()
        run_at = str(payload.get("run_at") or "").strip()

        if not file_path:
            raise ToolValidationError("file_path is required.")
        if not title:
            raise ToolValidationError("title is required.")
        if not run_at:
            raise ToolValidationError("run_at is required.")

        action_params = {
            "file_path": file_path,
            "title": title,
            "description": str(payload.get("description") or ""),
            "tags": payload.get("tags") or [],
            "privacy": str(payload.get("privacy") or "private"),
        }

        job_name = f"yt_upload_{title[:40].replace(' ', '_')}"
        scheduler = _get_scheduler()
        try:
            created = scheduler.create_job(
                name=job_name,
                trigger_type="date",
                trigger_config={"run_date": run_at},
                action="youtube_upload_video",
                action_params=action_params,
            )
            job_id = getattr(created, "id", created)
        except Exception as exc:
            raise ToolExecutionError(f"Failed to schedule upload: {exc}")

        return {
            "success": True,
            "job_id": str(job_id),
            "job_name": job_name,
            "scheduled_at": run_at,
            "title": title,
            "file_path": file_path,
        }


# ---------------------------------------------------------------------------
# YouTubeScheduledListTool
# ---------------------------------------------------------------------------

class YouTubeScheduledListTool(BaseTool):
    name = "youtube_scheduled_list"
    description = "List all scheduled YouTube upload jobs."
    primary_intents = ["youtube", "schedule", "list"]
    secondary_intents = ["automation", "content"]
    required_inputs = []
    parameters = {}

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        scheduler = _get_scheduler()
        try:
            raw_jobs = scheduler.list_jobs(active_only=False)
            all_jobs = [j.model_dump() if hasattr(j, "model_dump") else j for j in raw_jobs]
        except Exception as exc:
            raise ToolExecutionError(f"Failed to list jobs: {exc}")

        yt_jobs = [
            j for j in all_jobs
            if isinstance(j, dict) and j.get("action") == "youtube_upload_video"
        ]
        return {
            "count": len(yt_jobs),
            "scheduled_uploads": yt_jobs,
        }


TOOLS = [
    ScheduleCreateTool,
    ScheduleListTool,
    ScheduleDeleteTool,
    YouTubeScheduleUploadTool,
    YouTubeScheduledListTool,
]
