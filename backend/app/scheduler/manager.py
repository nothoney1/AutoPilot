"""APScheduler-backed job store persisted to SQLite."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Union

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.database import (
    delete_schedule,
    get_schedule,
    init_db,
    insert_schedule,
    list_schedules,
    mark_schedule_run,
    set_schedule_enabled,
)
from app.models.schemas import ScheduledJob
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


def _build_trigger(trigger_type: str, trigger_config: Dict[str, Any]):
    ttype = (trigger_type or "").strip().lower()
    cfg = dict(trigger_config or {})
    if ttype == "cron":
        cron_expr = cfg.get("cron") or cfg.get("expression")
        if isinstance(cron_expr, str) and cron_expr.strip():
            return CronTrigger.from_crontab(cron_expr.strip())
        return CronTrigger(**cfg)
    if ttype == "interval":
        return IntervalTrigger(**(cfg or {"minutes": 60}))
    if ttype == "date":
        return DateTrigger(**cfg)
    raise ValueError(f"Unsupported trigger_type '{trigger_type}'. Must be cron, interval, or date.")


class SchedulerManager:
    """Manages APScheduler jobs backed by the SQLite ``schedules`` table."""

    _instance: Optional["SchedulerManager"] = None

    def __init__(self, registry: Optional[ToolRegistry] = None, db_path: Optional[str] = None) -> None:
        self.db_path = db_path
        init_db(db_path)
        self.registry = registry or ToolRegistry().register_defaults()
        self._scheduler = BackgroundScheduler(daemon=True)
        self._started = False
        SchedulerManager._instance = self

    @classmethod
    def get_instance(cls) -> "SchedulerManager":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if not self._started:
            self._scheduler.start()
            self._started = True
            self._restore_jobs()

    def shutdown(self, wait: bool = False) -> None:
        if self._started:
            self._scheduler.shutdown(wait=wait)
            self._started = False

    def _register_ap_job(
        self,
        schedule_id: int,
        trigger: Any,
        action: str,
        action_params: Dict[str, Any],
    ):
        return self._scheduler.add_job(
            self._run_action,
            trigger=trigger,
            id=str(schedule_id),
            replace_existing=True,
            kwargs={
                "action": action,
                "action_params": action_params,
                "schedule_id": schedule_id,
            },
        )

    def _restore_jobs(self) -> None:
        """Re-register active persisted jobs on startup."""
        for row in list_schedules(db_path=self.db_path):
            if not row.get("is_active", True):
                continue
            try:
                trigger = _build_trigger(
                    row.get("trigger_type", "interval"),
                    row.get("trigger_config") or {},
                )
                self._register_ap_job(
                    schedule_id=int(row["id"]),
                    trigger=trigger,
                    action=str(row.get("action") or ""),
                    action_params=row.get("action_params") or {},
                )
            except Exception as exc:  # pragma: no cover
                logger.warning("Failed to restore schedule %s: %s", row.get("id"), exc)

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def create_job(
        self,
        name: str,
        trigger_type: str,
        trigger_config: Optional[Dict[str, Any]] = None,
        action: str = "",
        action_params: Optional[Dict[str, Any]] = None,
    ) -> ScheduledJob:
        cfg = dict(trigger_config or {})
        params = dict(action_params or {})
        trigger = _build_trigger(trigger_type, cfg)

        schedule_id = insert_schedule(
            name=name,
            trigger_type=trigger_type,
            trigger_config=cfg,
            action=action,
            action_params=params,
            db_path=self.db_path,
        )

        job = self._register_ap_job(schedule_id, trigger, action, params)
        next_run = (
            job.next_run_time.isoformat() if getattr(job, "next_run_time", None) else None
        )
        if next_run:
            mark_schedule_run(schedule_id, next_run_time=next_run, db_path=self.db_path)

        return ScheduledJob(
            id=str(schedule_id),
            name=name,
            trigger_type=trigger_type,
            trigger_config=cfg,
            action=action,
            action_params=params,
            is_active=True,
            next_run_time=next_run,
        )

    def list_jobs(self, active_only: bool = False) -> List[ScheduledJob]:
        rows = list_schedules(db_path=self.db_path)
        items: List[ScheduledJob] = []
        for row in rows:
            is_active = bool(row.get("is_active", True))
            if active_only and not is_active:
                continue
            ap_job = self._scheduler.get_job(str(row["id"]))
            next_run = (
                ap_job.next_run_time.isoformat()
                if ap_job and getattr(ap_job, "next_run_time", None)
                else row.get("next_run_time")
            )
            items.append(
                ScheduledJob(
                    id=str(row["id"]),
                    name=row["name"],
                    trigger_type=row.get("trigger_type") or "interval",
                    trigger_config=row.get("trigger_config") or {},
                    action=row.get("action") or "",
                    action_params=row.get("action_params") or {},
                    is_active=is_active,
                    next_run_time=next_run,
                    created_at=row.get("created_at"),
                )
            )
        return items

    def toggle_job(self, job_id: Union[str, int], is_active: bool) -> Optional[ScheduledJob]:
        try:
            sid = int(job_id)
        except (TypeError, ValueError):
            return None
        row = get_schedule(sid, db_path=self.db_path)
        if not row:
            return None
        set_schedule_enabled(sid, is_active, db_path=self.db_path)
        str_id = str(sid)
        if not is_active:
            try:
                if self._scheduler.get_job(str_id) is not None:
                    self._scheduler.remove_job(str_id)
            except Exception:
                pass
            next_run = None
        else:
            try:
                trigger = _build_trigger(
                    row.get("trigger_type", "interval"),
                    row.get("trigger_config") or {},
                )
                job = self._register_ap_job(
                    sid,
                    trigger,
                    str(row.get("action") or ""),
                    row.get("action_params") or {},
                )
                next_run = (
                    job.next_run_time.isoformat() if getattr(job, "next_run_time", None) else None
                )
            except Exception:
                next_run = row.get("next_run_time")
        return ScheduledJob(
            id=str_id,
            name=row["name"],
            trigger_type=row.get("trigger_type") or "interval",
            trigger_config=row.get("trigger_config") or {},
            action=row.get("action") or "",
            action_params=row.get("action_params") or {},
            is_active=is_active,
            next_run_time=next_run,
            created_at=row.get("created_at"),
        )

    def delete_job(self, job_id: Union[str, int]) -> bool:
        str_id = str(job_id)
        try:
            if self._scheduler.get_job(str_id) is not None:
                self._scheduler.remove_job(str_id)
        except Exception:
            pass
        try:
            return delete_schedule(int(job_id), db_path=self.db_path)
        except (TypeError, ValueError):
            return False

    def update_job(
        self,
        job_id: Union[str, int],
        name: Optional[str] = None,
        trigger_type: Optional[str] = None,
        trigger_config: Optional[Dict[str, Any]] = None,
        action: Optional[str] = None,
        action_params: Optional[Dict[str, Any]] = None,
    ) -> Optional[ScheduledJob]:
        try:
            sid = int(job_id)
        except (TypeError, ValueError):
            return None
        row = get_schedule(sid, db_path=self.db_path)
        if not row:
            return None

        new_type = trigger_type or row.get("trigger_type") or "interval"
        new_cfg = trigger_config if trigger_config is not None else (row.get("trigger_config") or {})
        new_action = action if action is not None else (row.get("action") or "")
        new_params = action_params if action_params is not None else (row.get("action_params") or {})
        new_name = name if name is not None else row["name"]
        is_active = bool(row.get("is_active", True))

        next_run = row.get("next_run_time")
        if is_active:
            trigger = _build_trigger(new_type, new_cfg)
            ap_job = self._register_ap_job(sid, trigger, new_action, new_params)
            next_run = (
                ap_job.next_run_time.isoformat() if getattr(ap_job, "next_run_time", None) else None
            )

        from app.database_glass import update_schedule_fields

        update_schedule_fields(
            sid,
            {
                "name": new_name,
                "trigger_type": new_type,
                "trigger_config": new_cfg,
                "action": new_action,
                "action_params": new_params,
                "next_run_time": next_run,
            },
            db_path=self.db_path,
        )
        return ScheduledJob(
            id=str(sid),
            name=new_name,
            trigger_type=new_type,
            trigger_config=new_cfg,
            action=new_action,
            action_params=new_params,
            is_active=is_active,
            next_run_time=next_run,
            created_at=row.get("created_at"),
        )

    def run_job_now(self, job_id: Union[str, int]) -> Dict[str, Any]:
        try:
            sid = int(job_id)
        except (TypeError, ValueError):
            return {"ok": False, "error": f"Invalid schedule id '{job_id}'"}
        row = get_schedule(sid, db_path=self.db_path)
        if not row:
            return {"ok": False, "error": f"Schedule '{job_id}' not found"}
        res = self._run_action(
            action=str(row.get("action") or ""),
            action_params=row.get("action_params") or {},
            schedule_id=sid,
            job_name=row.get("name") or "",
        )
        return res

    # ------------------------------------------------------------------
    # Job execution
    # ------------------------------------------------------------------

    def _run_action(
        self,
        action: str,
        action_params: Optional[Dict[str, Any]] = None,
        schedule_id: Optional[int] = None,
        job_name: str = "",
    ) -> Dict[str, Any]:
        """Execute a registered tool or workflow when a scheduled job fires."""
        import time
        from app.database_glass import get_workflow, insert_schedule_run
        from app.services.events import event_bus

        t0 = time.perf_counter()
        if not job_name and schedule_id is not None:
            row = get_schedule(schedule_id, db_path=self.db_path)
            job_name = (row or {}).get("name") or f"Schedule #{schedule_id}"

        # Workflow target support: "workflow:<id>" or action=="run_workflow"
        if action.startswith("workflow:") or action == "run_workflow":
            wf_id = action.split(":", 1)[1] if action.startswith("workflow:") else str((action_params or {}).get("workflow_id") or "")
            wf = get_workflow(wf_id, db_path=self.db_path)
            if not wf:
                err = f"Scheduled workflow '{wf_id}' not found"
                insert_schedule_run(
                    job_id=str(schedule_id or action),
                    job_name=job_name,
                    status="failed",
                    error=err,
                    db_path=self.db_path,
                )
                return {"ok": False, "error": err}
            from app.workflows.engine import execute_workflow_sync

            run = execute_workflow_sync(wf, self.registry, trigger="schedule", db_path=self.db_path)
            dur = int((time.perf_counter() - t0) * 1000)
            ok = run.get("status") == "completed"
            insert_schedule_run(
                job_id=str(schedule_id or action),
                job_name=job_name,
                status=run.get("status", "completed"),
                summary=f"Workflow '{wf['name']}' {run.get('status')}",
                error=run.get("error"),
                duration_ms=dur,
                db_path=self.db_path,
            )
            return {"ok": ok, "workflow_run": run}

        tool = self.registry.get_tool(action)
        if tool is None:
            logger.warning("Scheduled action '%s' not found in registry", action)
            err = f"Unknown tool '{action}'"
            insert_schedule_run(
                job_id=str(schedule_id or action),
                job_name=job_name,
                status="failed",
                error=err,
                db_path=self.db_path,
            )
            return {"ok": False, "error": err}

        try:
            validated = tool.validate_inputs(action_params or {})
            result = tool.execute(validated) or {}
            dur = int((time.perf_counter() - t0) * 1000)
            if schedule_id is not None:
                ap_job = self._scheduler.get_job(str(schedule_id))
                nxt = (
                    ap_job.next_run_time.isoformat()
                    if ap_job and getattr(ap_job, "next_run_time", None)
                    else None
                )
                mark_schedule_run(schedule_id, next_run_time=nxt, db_path=self.db_path)
            insert_schedule_run(
                job_id=str(schedule_id or action),
                job_name=job_name,
                status="completed",
                summary=f"{action} succeeded",
                duration_ms=dur,
                db_path=self.db_path,
            )
            event_bus.emit(
                "schedule.executed",
                f"Schedule ran: {job_name or action}",
                message=f"Tool {action} finished in {dur} ms",
                severity="success",
                source="scheduler",
                db_path=self.db_path,
            )
            return {"ok": True, "result": result, "duration_ms": dur}
        except Exception as exc:
            dur = int((time.perf_counter() - t0) * 1000)
            logger.exception("Scheduled job %s (%s) failed: %s", schedule_id, action, exc)
            insert_schedule_run(
                job_id=str(schedule_id or action),
                job_name=job_name,
                status="failed",
                error=str(exc),
                duration_ms=dur,
                db_path=self.db_path,
            )
            event_bus.emit(
                "schedule.failed",
                f"Schedule failed: {job_name or action}",
                message=str(exc)[:200],
                severity="error",
                source="scheduler",
                db_path=self.db_path,
            )
            return {"ok": False, "error": str(exc), "duration_ms": dur}
