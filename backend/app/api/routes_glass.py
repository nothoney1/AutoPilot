"""Extended FastAPI API routes for AutoPilot Glass OS."""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.config import (
    BACKEND_ROOT,
    N8N_URL,
    SANDBOX_ROOT,
)

N8N_API_KEY = os.getenv("N8N_API_KEY", "").strip()
from app.database import (
    delete_memory,
    get_task,
    insert_task,
    list_tasks,
    now_iso,
    record_tool_call,
    update_task,
)
from app.database_glass import (
    count_owners,
    count_users,
    create_user,
    delete_user,
    get_user_by_id,
    get_user_by_username,
    list_users,
    revoke_session,
    update_user,
    compute_analytics_range,
    compute_insights,
    create_workflow,
    delete_provider_config,
    delete_task_record,
    delete_workflow,
    get_all_app_settings,
    get_app_setting,
    get_provider_config,
    get_unread_event_count,
    get_workflow,
    get_workflow_run,
    list_events,
    list_provider_configs,
    list_schedule_runs,
    list_workflow_runs,
    list_workflows,
    mark_events_read,
    reset_app_settings,
    seed_default_providers,
    set_app_setting,
    update_workflow,
    upsert_provider_config,
)
from app.llm.providers import trigger_n8n
from app.services.events import event_bus
from app.services.provider_service import test_provider_connection
from app.services.task_control import cancellation_registry
from app.tools.base import ToolExecutionError, ToolValidationError
from app.workflows.engine import execute_workflow_sync, topological_sort_nodes

glass_router = APIRouter(prefix="/api")
glass_ws_router = APIRouter()

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_ALLOWED_UPLOAD_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg",
    ".txt", ".md", ".csv", ".json", ".pdf", ".docx", ".xlsx", ".log", ".py", ".js",
}


def _db(request: Request) -> Optional[str]:
    return getattr(request.app.state, "db_path", None)


def _registry(request: Request) -> Any:
    return request.app.state.registry


def _orchestrator(request: Request) -> Any:
    return request.app.state.orchestrator


def _scheduler(request: Request) -> Any:
    return request.app.state.scheduler_manager


def _ws(request: Request) -> Any:
    return getattr(request.app.state, "ws_manager", None)


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class ProviderUpdateRequest(BaseModel):
    display_name: Optional[str] = None
    kind: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    enabled: Optional[bool] = None
    priority: Optional[int] = Field(default=None, ge=1, le=999)
    api_key: Optional[str] = None
    clear_key: bool = False


class ProviderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    display_name: Optional[str] = None
    base_url: str = Field(min_length=4)
    model: str = Field(min_length=1)
    enabled: bool = True
    priority: int = Field(default=10, ge=1, le=999)
    api_key: str = ""


class EventsReadRequest(BaseModel):
    ids: Optional[List[str]] = None
    archive: bool = False


class WorkflowCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    enabled: bool = True
    trigger_type: str = "manual"
    trigger_config: Dict[str, Any] = Field(default_factory=dict)
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[Dict[str, Any]] = Field(default_factory=list)


class WorkflowUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    enabled: Optional[bool] = None
    trigger_type: Optional[str] = None
    trigger_config: Optional[Dict[str, Any]] = None
    nodes: Optional[List[Dict[str, Any]]] = None
    edges: Optional[List[Dict[str, Any]]] = None


class WorkflowToggleRequest(BaseModel):
    enabled: bool


class WorkflowRunRequest(BaseModel):
    trigger: str = "manual"
    inputs: Dict[str, Any] = Field(default_factory=dict)
    async_mode: bool = False


class ToolTestRequest(BaseModel):
    params: Dict[str, Any] = Field(default_factory=dict)


class N8nRunRequest(BaseModel):
    webhook_path: str = Field(min_length=1)
    payload: Dict[str, Any] = Field(default_factory=dict)


class ScheduleUpdateRequest(BaseModel):
    name: Optional[str] = None
    trigger_type: Optional[str] = None
    trigger_config: Optional[Dict[str, Any]] = None
    action: Optional[str] = None
    action_params: Optional[Dict[str, Any]] = None


class SettingsResetRequest(BaseModel):
    confirm: str
    clear_history: bool = False


class BootstrapOwnerRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=256)
    display_name: str = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=256)
    role: str = "user"
    display_name: str = ""


class UpdateUserRequest(BaseModel):
    display_name: Optional[str] = None
    role: Optional[str] = None
    disabled: Optional[bool] = None


class UpdateAccountRequest(BaseModel):
    display_name: Optional[str] = None
    current_password: Optional[str] = None
    new_password: Optional[str] = None


# ---------------------------------------------------------------------------
# Tasks Extensions (Async WS Execute, Cancel, Rerun, Delete)
# ---------------------------------------------------------------------------


def _sync_env_and_file(updates: Dict[str, str]) -> None:
    if not updates:
        return
    env_path = Path(BACKEND_ROOT) / ".env"
    existing: Dict[str, str] = {}
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            existing[k.strip()] = v.strip()
    for k, v in updates.items():
        existing[k] = v
        os.environ[k] = v
    lines = [f"{k}={v}" for k, v in sorted(existing.items())]
    env_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


@glass_router.post("/tasks/execute")
async def execute_task_glass(payload: Dict[str, Any], request: Request) -> Any:
    """Execute a task synchronously (default) or asynchronously with WS streaming."""
    from app.agent.orchestrator import TaskExecutionResponse
    from app.models.schemas import ExecuteTaskRequest

    req = ExecuteTaskRequest(**(payload or {}))
    orchestrator = _orchestrator(request)
    if orchestrator is None:
        raise HTTPException(status_code=503, detail="Orchestrator unavailable")

    if not req.async_mode:
        result = await run_in_threadpool(orchestrator.execute_task, req)
        traces = getattr(request.app.state, "traces", None)
        if isinstance(traces, dict):
            traces[result.task_id] = [ev.model_dump() for ev in result.trace]
        return result

    db_path = _db(request)
    task_id = uuid.uuid4().hex
    insert_task(task_id, req.request, db_path=db_path)
    update_task(task_id, db_path=db_path, status="running")

    ws_manager = _ws(request)
    loop = asyncio.get_running_loop()
    traces = getattr(request.app.state, "traces", None)
    if isinstance(traces, dict):
        traces[task_id] = []

    def _emit_ws(ev_payload: Dict[str, Any]) -> None:
        if isinstance(traces, dict):
            traces.setdefault(task_id, []).append(ev_payload)
        if ws_manager is not None and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(ws_manager.broadcast(task_id, ev_payload), loop)

    async def _bg() -> None:
        await run_in_threadpool(
            orchestrator.execute_task,
            req,
            task_id=task_id,
            emit_ws=_emit_ws,
            skip_insert=True,
        )

    asyncio.create_task(_bg())
    return TaskExecutionResponse(
        task_id=task_id,
        status="running",
        request=req.request,
        answer="",
        trace=[],
        created_at=datetime.now(timezone.utc),
    )


@glass_router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    task = get_task(task_id, db_path=db_path)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    cancellation_registry.cancel(task_id)
    if task.get("status") in ("pending", "running"):
        update_task(
            task_id,
            db_path=db_path,
            status="cancelled",
            error="Cancelled by user",
            finished_at=now_iso(),
        )
    ws_manager = _ws(request)
    if ws_manager is not None:
        await ws_manager.broadcast(task_id, {"event": "cancelled", "task_id": task_id, "status": "cancelled"})
    event_bus.emit(
        "task.cancelled",
        f"Cancelled task {task_id[:8]}",
        message=task.get("request", "")[:160],
        severity="warning",
        source="task",
        task_id=task_id,
        db_path=db_path,
    )
    return {"task_id": task_id, "status": "cancelled", "cancelled": True}


@glass_router.post("/tasks/{task_id}/rerun")
async def rerun_task(
    task_id: str,
    request: Request,
    async_mode: bool = Query(default=False),
) -> Any:
    db_path = _db(request)
    task = get_task(task_id, db_path=db_path)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    prompt = task.get("request") or ""
    if not prompt:
        raise HTTPException(status_code=400, detail="Original task has no request text")
    return await execute_task_glass({"request": prompt, "async_mode": async_mode}, request)


@glass_router.delete("/tasks/{task_id}")
def remove_task(task_id: str, request: Request) -> Dict[str, Any]:
    deleted = delete_task_record(task_id, db_path=_db(request))
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    return {"deleted": True, "task_id": task_id}


# ---------------------------------------------------------------------------
# Providers Management & Live Health
# ---------------------------------------------------------------------------


@glass_router.get("/providers")
def get_providers(request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    seed_default_providers(db_path)
    items = list_provider_configs(include_secret=False, db_path=db_path)
    return {"providers": items}


@glass_router.post("/providers")
def create_custom_provider(payload: ProviderCreateRequest, request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    clean_name = re.sub(r"[^a-z0-9_-]", "-", payload.name.strip().lower()).strip("-")
    if not clean_name:
        raise HTTPException(status_code=400, detail="Invalid provider name")
    existing = get_provider_config(clean_name, db_path=db_path)
    if existing:
        raise HTTPException(status_code=409, detail=f"Provider '{clean_name}' already exists")
    created = upsert_provider_config(
        clean_name,
        {
            "display_name": payload.display_name or payload.name.strip(),
            "kind": "openai_compat",
            "base_url": payload.base_url.strip(),
            "model": payload.model.strip(),
            "enabled": payload.enabled,
            "priority": payload.priority,
            "is_custom": True,
            "api_key": payload.api_key.strip(),
        },
        db_path=db_path,
    )
    event_bus.emit(
        "provider.added",
        f"Added provider: {created['display_name']}",
        message=f"Model {created['model']}",
        severity="info",
        source="providers",
        db_path=db_path,
    )
    return {"provider": created}


@glass_router.get("/providers/health")
async def providers_health(
    request: Request,
    live: bool = Query(default=False),
) -> Dict[str, Any]:
    db_path = _db(request)
    items = list_provider_configs(include_secret=False, db_path=db_path)
    if live:
        tested: List[Dict[str, Any]] = []
        for p in items:
            if p.get("enabled"):
                res = await run_in_threadpool(test_provider_connection, p["name"], db_path)
                tested.append(res)
        items = list_provider_configs(include_secret=False, db_path=db_path)
        return {"providers": items, "checks": tested, "live": True}
    return {"providers": items, "live": False}


@glass_router.put("/providers/{name}")
def update_provider(name: str, payload: ProviderUpdateRequest, request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    existing = get_provider_config(name, db_path=db_path)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Provider '{name}' not found")
    fields = payload.model_dump(exclude_none=True)
    updated = upsert_provider_config(name, fields, db_path=db_path)

    # Keep .env / env vars synced for core providers
    env_map: Dict[str, str] = {}
    lname = name.lower()
    if payload.api_key and not payload.api_key.startswith("••••"):
        if lname == "gemini":
            env_map["GEMINI_API_KEY"] = payload.api_key.strip()
        elif lname == "groq":
            env_map["GROQ_API_KEY"] = payload.api_key.strip()
        elif lname == "openrouter":
            env_map["OPENROUTER_API_KEY"] = payload.api_key.strip()
    if payload.model:
        if lname == "gemini":
            env_map["GEMINI_MODEL"] = payload.model.strip()
        elif lname == "groq":
            env_map["GROQ_MODEL"] = payload.model.strip()
        elif lname == "openrouter":
            env_map["OPENROUTER_MODEL"] = payload.model.strip()
        elif lname == "ollama":
            env_map["OLLAMA_MODEL"] = payload.model.strip()
    if payload.base_url and lname == "ollama":
        env_map["OLLAMA_URL"] = payload.base_url.strip()
    if env_map:
        _sync_env_and_file(env_map)

    event_bus.emit(
        "provider.updated",
        f"Updated provider: {updated['display_name']}",
        message=f"Enabled={updated['enabled']}, priority={updated['priority']}",
        severity="info",
        source="providers",
        db_path=db_path,
    )
    return {"provider": updated}


@glass_router.delete("/providers/{name}")
def delete_provider(name: str, request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    existing = get_provider_config(name, db_path=db_path)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Provider '{name}' not found")
    if not existing.get("is_custom"):
        raise HTTPException(status_code=400, detail="Built-in providers cannot be deleted; disable instead.")
    ok = delete_provider_config(name, db_path=db_path)
    return {"deleted": ok, "name": name}


@glass_router.post("/providers/{name}/test")
async def test_provider(name: str, request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    existing = get_provider_config(name, db_path=db_path)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Provider '{name}' not found")
    return await run_in_threadpool(test_provider_connection, name, db_path)


# ---------------------------------------------------------------------------
# Events & SSE Live Stream
# ---------------------------------------------------------------------------


@glass_router.get("/events")
def get_events(
    request: Request,
    limit: int = Query(default=80, ge=1, le=500),
    unread_only: bool = Query(default=False),
    type: str = Query(default="all"),
    include_archived: bool = Query(default=False),
) -> Dict[str, Any]:
    db_path = _db(request)
    items = list_events(
        limit=limit,
        unread_only=unread_only,
        event_type=type,
        include_archived=include_archived,
        db_path=db_path,
    )
    return {
        "events": items,
        "unread_count": get_unread_event_count(db_path=db_path),
    }


@glass_router.post("/events/read")
def read_events(payload: EventsReadRequest, request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    updated = mark_events_read(ids=payload.ids, archive=payload.archive, db_path=db_path)
    return {
        "updated": updated,
        "unread_count": get_unread_event_count(db_path=db_path),
    }


@glass_router.get("/stream/events")
async def stream_events() -> StreamingResponse:
    async def _gen():
        sub = event_bus.subscribe()
        _, q = sub
        try:
            yield f"event: connected\ndata: {json.dumps({'ok': True, 'ts': now_iso()})}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"event: activity\ndata: {json.dumps(ev, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(sub)

    return StreamingResponse(_gen(), media_type="text/event-stream")


@glass_ws_router.websocket("/ws/events")
async def ws_events(websocket: WebSocket) -> None:
    """Live activity feed over WebSocket.

    The EventSource variant above holds one HTTP connection open per tab, which
    starves the browser's per-host connection pool (every queued POST then hangs).
    WebSocket connections are exempt from that pool, so the UI uses this instead.
    """
    await websocket.accept()
    sub = event_bus.subscribe()
    _, queue = sub

    async def _drain() -> None:
        # Keep the socket drained so a closing client is noticed promptly.
        try:
            while True:
                await websocket.receive_text()
        except Exception:
            pass

    drain_task = asyncio.create_task(_drain())
    try:
        await websocket.send_text(json.dumps({"type": "connected", "ts": now_iso()}, default=str))
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=15.0)
                await websocket.send_text(json.dumps(event, default=str))
            except asyncio.TimeoutError:
                await websocket.send_text(json.dumps({"type": "keepalive"}, default=str))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        drain_task.cancel()
        event_bus.unsubscribe(sub)


# ---------------------------------------------------------------------------
# Workflows & DAG Execution
# ---------------------------------------------------------------------------


@glass_router.get("/workflows")
def get_workflows(request: Request) -> Dict[str, Any]:
    return {"workflows": list_workflows(db_path=_db(request))}


@glass_router.post("/workflows")
def post_workflow(payload: WorkflowCreateRequest, request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    try:
        topological_sort_nodes(payload.nodes, payload.edges)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    wf = create_workflow(
        name=payload.name.strip(),
        description=payload.description.strip(),
        enabled=payload.enabled,
        trigger_type=payload.trigger_type,
        trigger_config=payload.trigger_config,
        nodes=payload.nodes,
        edges=payload.edges,
        db_path=db_path,
    )
    event_bus.emit(
        "workflow.created",
        f"Workflow created: {wf['name']}",
        message=f"{len(wf['nodes'])} node(s)",
        severity="info",
        source="workflow",
        workflow_id=wf["id"],
        db_path=db_path,
    )
    return {"workflow": wf}


@glass_router.get("/workflows/runs")
def get_workflow_runs(
    request: Request,
    workflow_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    return {"runs": list_workflow_runs(workflow_id=workflow_id, limit=limit, db_path=_db(request))}


@glass_router.get("/workflows/runs/{run_id}")
def get_workflow_run_by_id(run_id: str, request: Request) -> Dict[str, Any]:
    run = get_workflow_run(run_id, db_path=_db(request))
    if not run:
        raise HTTPException(status_code=404, detail=f"Workflow run '{run_id}' not found")
    return {"run": run}


@glass_router.get("/workflows/{workflow_id}")
def get_workflow_by_id(workflow_id: str, request: Request) -> Dict[str, Any]:
    wf = get_workflow(workflow_id, db_path=_db(request))
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found")
    return {"workflow": wf}


@glass_router.put("/workflows/{workflow_id}")
def put_workflow(
    workflow_id: str, payload: WorkflowUpdateRequest, request: Request
) -> Dict[str, Any]:
    db_path = _db(request)
    existing = get_workflow(workflow_id, db_path=db_path)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found")
    nodes = payload.nodes if payload.nodes is not None else existing["nodes"]
    edges = payload.edges if payload.edges is not None else existing["edges"]
    try:
        topological_sort_nodes(nodes, edges)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    wf = update_workflow(workflow_id, payload.model_dump(exclude_none=True), db_path=db_path)
    return {"workflow": wf}


@glass_router.delete("/workflows/{workflow_id}")
def remove_workflow(workflow_id: str, request: Request) -> Dict[str, Any]:
    ok = delete_workflow(workflow_id, db_path=_db(request))
    if not ok:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found")
    return {"deleted": True, "workflow_id": workflow_id}


@glass_router.patch("/workflows/{workflow_id}/toggle")
def toggle_workflow_route(
    workflow_id: str, payload: WorkflowToggleRequest, request: Request
) -> Dict[str, Any]:
    wf = update_workflow(workflow_id, {"enabled": payload.enabled}, db_path=_db(request))
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found")
    return {"workflow": wf}


@glass_router.post("/workflows/{workflow_id}/run")
async def run_workflow_route(
    workflow_id: str,
    request: Request,
    payload: Optional[WorkflowRunRequest] = None,
) -> Dict[str, Any]:
    db_path = _db(request)
    wf = get_workflow(workflow_id, db_path=db_path)
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found")
    req = payload or WorkflowRunRequest()
    registry = _registry(request)
    ws_manager = _ws(request)
    loop = asyncio.get_running_loop()

    def _emit_ws(rid: str, msg: Dict[str, Any]) -> None:
        if ws_manager is not None and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(ws_manager.broadcast(f"wf:{rid}", msg), loop)

    if req.async_mode:
        async def _bg() -> None:
            await run_in_threadpool(
                execute_workflow_sync, wf, registry, req.trigger, req.inputs, db_path, _emit_ws
            )

        asyncio.create_task(_bg())
        return {"status": "started", "workflow_id": workflow_id}

    run = await run_in_threadpool(
        execute_workflow_sync, wf, registry, req.trigger, req.inputs, db_path, _emit_ws
    )
    return {"run": run}


@glass_ws_router.websocket("/ws/workflows/runs/{run_id}")
async def ws_workflow_run(websocket: WebSocket, run_id: str) -> None:
    ws_manager = getattr(websocket.app.state, "ws_manager", None)
    db_path = getattr(websocket.app.state, "db_path", None)
    room = f"wf:{run_id}"
    if ws_manager is not None:
        await ws_manager.connect(room, websocket)
    else:
        await websocket.accept()
    existing = get_workflow_run(run_id, db_path=db_path)
    if existing:
        try:
            await websocket.send_text(
                json.dumps({"type": "replay", "run": existing}, default=str)
            )
        except Exception:
            pass
    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
        if ws_manager is not None:
            await ws_manager.disconnect(room, websocket)


# ---------------------------------------------------------------------------
# n8n Bridge
# ---------------------------------------------------------------------------


def _n8n_config(db_path: Optional[str]) -> tuple[str, str]:
    app_cfg = get_app_setting("integrations", {}, db_path=db_path) or {}
    url = str(app_cfg.get("n8n_url") or os.getenv("N8N_URL", "") or N8N_URL or "").rstrip("/")
    api_key = str(app_cfg.get("n8n_api_key") or os.getenv("N8N_API_KEY", "") or N8N_API_KEY or "").strip()
    return url, api_key


@glass_router.get("/n8n/status")
async def get_n8n_status(request: Request) -> Dict[str, Any]:
    url, api_key = _n8n_config(_db(request))
    if not url:
        return {"configured": False, "reachable": False, "url": "", "error": "N8N_URL not set"}

    def _probe() -> Dict[str, Any]:
        headers = {"X-N8N-API-KEY": api_key} if api_key else {}
        try:
            with httpx.Client(timeout=4) as client:
                r = client.get(f"{url}/healthz", headers=headers)
                reachable = r.status_code < 500
            return {"configured": bool(api_key), "reachable": reachable, "url": url, "status_code": r.status_code}
        except Exception as exc:
            return {"configured": bool(api_key), "reachable": False, "url": url, "error": str(exc)}

    return await run_in_threadpool(_probe)


@glass_router.get("/n8n/workflows")
async def get_n8n_workflows(request: Request) -> Dict[str, Any]:
    url, api_key = _n8n_config(_db(request))
    if not url:
        return {"workflows": [], "reachable": False, "error": "N8N_URL not configured"}

    def _fetch() -> Dict[str, Any]:
        headers = {"X-N8N-API-KEY": api_key} if api_key else {}
        try:
            with httpx.Client(timeout=6) as client:
                resp = client.get(f"{url}/api/v1/workflows", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                items = data.get("data") if isinstance(data, dict) else data
                return {"workflows": items or [], "reachable": True, "url": url}
            return {
                "workflows": [],
                "reachable": True,
                "url": url,
                "error": f"n8n API returned HTTP {resp.status_code} (add N8N_API_KEY in Settings -> Integrations if auth is enabled).",
            }
        except Exception as exc:
            return {"workflows": [], "reachable": False, "url": url, "error": str(exc)}

    return await run_in_threadpool(_fetch)


@glass_router.post("/n8n/run")
async def run_n8n_webhook(payload: N8nRunRequest, request: Request) -> Dict[str, Any]:
    db_path = _db(request)

    def _call() -> Dict[str, Any]:
        return trigger_n8n(payload.webhook_path, payload.payload)

    try:
        res = await run_in_threadpool(_call)
        event_bus.emit(
            "n8n.executed",
            f"n8n webhook: {payload.webhook_path}",
            message="Webhook triggered cleanly",
            severity="success",
            source="n8n",
            db_path=db_path,
        )
        return {"ok": True, "webhook_path": payload.webhook_path, "result": res}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Tools Test Run
# ---------------------------------------------------------------------------


@glass_router.post("/tools/{name}/test")
async def test_tool_run(name: str, payload: ToolTestRequest, request: Request) -> Dict[str, Any]:
    registry = _registry(request)
    db_path = _db(request)
    tool = registry.get_tool(name)
    if tool is None:
        raise HTTPException(status_code=404, detail=f"Tool '{name}' not found")

    try:
        validated = tool.validate_inputs(payload.params or {})
    except ToolValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _exec() -> tuple[Any, float]:
        t0 = time.perf_counter()
        out = tool.execute(validated)
        lat = round((time.perf_counter() - t0) * 1000.0, 2)
        return out, lat

    try:
        result, latency_ms = await run_in_threadpool(_exec)
        record_tool_call(name, True, latency_ms, db_path=db_path)
        return {
            "tool": name,
            "ok": True,
            "latency_ms": latency_ms,
            "result": result,
        }
    except (ToolExecutionError, Exception) as exc:
        record_tool_call(name, False, 0.0, db_path=db_path)
        event_bus.emit(
            "tool.failed",
            f"Tool test failed: {name}",
            message=str(exc)[:200],
            severity="error",
            source=name,
            db_path=db_path,
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Uploads & Safe Screenshot Serving
# ---------------------------------------------------------------------------


@glass_router.post("/uploads")
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    purpose: str = Form(default="chat"),
) -> Dict[str, Any]:
    orig = Path(file.filename or "upload.bin").name
    ext = Path(orig).suffix.lower()
    if ext not in _ALLOWED_UPLOAD_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(_ALLOWED_UPLOAD_EXTS))}",
        )
    safe_stem = _SAFE_NAME_RE.sub("_", Path(orig).stem)[:48] or "file"
    uid = uuid.uuid4().hex[:8]
    dest_name = f"{uid}_{safe_stem}{ext}"
    upload_dir = Path(SANDBOX_ROOT) / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = (upload_dir / dest_name).resolve()
    if upload_dir.resolve() not in dest.parents:
        raise HTTPException(status_code=400, detail="Invalid upload path")

    content = await file.read()
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 15 MB upload limit")
    dest.write_bytes(content)

    # Optionally persist custom wallpaper reference
    if purpose == "wallpaper":
        set_app_setting(
            "wallpaper",
            {"mode": "custom", "url": f"/api/uploads/{dest_name}", "filename": orig},
            db_path=_db(request),
        )

    return {
        "id": uid,
        "filename": orig,
        "stored_name": dest_name,
        "path": str(dest),
        "size": len(content),
        "content_type": file.content_type or "application/octet-stream",
        "purpose": purpose,
        "url": f"/api/uploads/{dest_name}",
    }


@glass_router.get("/uploads/{filename}")
def get_uploaded_file(filename: str) -> FileResponse:
    upload_dir = (Path(SANDBOX_ROOT) / "uploads").resolve()
    target = (upload_dir / Path(filename).name).resolve()
    if target.parent != upload_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="Uploaded file not found")
    return FileResponse(str(target))


@glass_router.get("/lab/screenshots/{filename}")
def get_screenshot_file(filename: str) -> FileResponse:
    shots_dir = (Path(SANDBOX_ROOT) / "screenshots").resolve()
    target = (shots_dir / Path(filename).name).resolve()
    if target.parent != shots_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(str(target))


# ---------------------------------------------------------------------------
# Memory Individual Delete
# ---------------------------------------------------------------------------


@glass_router.delete("/memory/{memory_id}")
def delete_single_memory(memory_id: int, request: Request) -> Dict[str, Any]:
    ok = delete_memory(memory_id, db_path=_db(request))
    if not ok:
        raise HTTPException(status_code=404, detail=f"Memory record {memory_id} not found")
    return {"deleted": True, "id": memory_id}


# ---------------------------------------------------------------------------
# Analytics & Insights (Range Support)
# ---------------------------------------------------------------------------


@glass_router.get("/analytics")
def get_analytics_glass(
    request: Request,
    range: str = Query(default="week", pattern="^(today|week|month|quarter)$"),
) -> Dict[str, Any]:
    db_path = _db(request)
    data = compute_analytics_range(range_name=range, db_path=db_path)
    registry = _registry(request)
    tool_stats = data["tool_stats"]
    tasks = list_tasks(limit=200, db_path=db_path)

    total_calls = sum(int(s.get("total_calls", 0)) for s in tool_stats.values())
    successful_calls = sum(int(s.get("successful_calls", 0)) for s in tool_stats.values())

    data["tool_usage"] = [
        {"tool_name": name, "calls": int(s.get("total_calls", 0))}
        for name, s in tool_stats.items()
        if int(s.get("total_calls", 0)) > 0
    ]
    data["latency_history"] = [
        {"index": idx + 1, "latency_ms": float(t.get("total_execution_time_ms") or 0.0)}
        for idx, t in enumerate(reversed(tasks[:50]))
    ]
    data["tasks"] = {
        "total": data["total_tasks"],
        "completed": data["completed_tasks"],
        "failed": data["failed_tasks"],
        "success_rate": data["success_rate"],
    }
    data["tools"] = {
        "registered": len(registry),
        "enabled": len(registry.list_tools(only_enabled=True)),
        "total_calls": total_calls,
        "successful_calls": successful_calls,
        "avg_latency_ms": data["avg_latency_ms"],
    }
    return data


@glass_router.get("/insights")
def get_insights(request: Request) -> Dict[str, Any]:
    return compute_insights(db_path=_db(request))


# ---------------------------------------------------------------------------
# Schedules Extensions (Runs, Full Edit, Immediate Trigger)
# ---------------------------------------------------------------------------


@glass_router.get("/schedules/runs")
def get_schedule_runs(
    request: Request,
    job_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    return {"runs": list_schedule_runs(job_id=job_id, limit=limit, db_path=_db(request))}


@glass_router.put("/schedules/{schedule_id}")
def update_schedule_route(
    schedule_id: str, payload: ScheduleUpdateRequest, request: Request
) -> Any:
    mgr = _scheduler(request)
    if mgr is None:
        raise HTTPException(status_code=503, detail="Scheduler unavailable")
    try:
        updated = mgr.update_job(
            schedule_id,
            name=payload.name,
            trigger_type=payload.trigger_type,
            trigger_config=payload.trigger_config,
            action=payload.action,
            action_params=payload.action_params,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found")
    return updated


@glass_router.post("/schedules/{schedule_id}/run")
async def run_schedule_now(schedule_id: str, request: Request) -> Dict[str, Any]:
    mgr = _scheduler(request)
    if mgr is None:
        raise HTTPException(status_code=503, detail="Scheduler unavailable")
    res = await run_in_threadpool(mgr.run_job_now, schedule_id)
    if not res.get("ok") and "not found" in str(res.get("error", "")).lower():
        raise HTTPException(status_code=404, detail=res["error"])
    return res


# ---------------------------------------------------------------------------
# Web Auth (login / accounts / owner)
# ---------------------------------------------------------------------------


def _public_user(u: Dict[str, Any]) -> Dict[str, Any]:
    from app.auth import public_user

    return public_user(u)


def _current_user(request: Request) -> Optional[Dict[str, Any]]:
    from app.auth import current_user

    return current_user(request, db_path=_db(request))


def _require_owner(request: Request) -> Dict[str, Any]:
    from app.auth import require_owner

    try:
        return require_owner(request, db_path=_db(request))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@glass_router.get("/auth/status")
def get_auth_status(request: Request) -> Dict[str, Any]:
    from app.security import get_configured_api_token, is_local_client

    client_host = request.client.host if request.client else ""
    user = _current_user(request)
    return {
        "auth_required": bool(get_configured_api_token()),
        "is_localhost": is_local_client(client_host),
        "login_enabled": count_users(db_path=_db(request)) > 0,
        "user": _public_user(user) if user else None,
    }


@glass_router.post("/auth/bootstrap")
def bootstrap_owner_route(payload: BootstrapOwnerRequest, request: Request) -> Dict[str, Any]:
    from app.auth import bootstrap_owner, validate_credentials
    from app.security import is_local_client

    db_path = _db(request)
    client_host = request.client.host if request.client else ""
    if count_users(db_path=db_path) > 0:
        raise HTTPException(status_code=409, detail="An owner account already exists. Please log in.")
    # Bootstrap is only allowed from localhost (first-run setup).
    if not is_local_client(client_host):
        raise HTTPException(status_code=403, detail="Bootstrap is only allowed from localhost")
    err = validate_credentials(payload.username, payload.password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    try:
        user, token = bootstrap_owner(
            payload.username, payload.password, payload.display_name, db_path=db_path
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"token": token, "user": _public_user(user)}


@glass_router.post("/auth/login")
def login_route(payload: LoginRequest, request: Request) -> Dict[str, Any]:
    from app.auth import login

    db_path = _db(request)
    try:
        user, token = login(payload.username, payload.password, db_path=db_path)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return {"token": token, "user": _public_user(user)}


@glass_router.post("/auth/logout")
def logout_route(request: Request) -> Dict[str, Any]:
    from app.auth import extract_session_token

    token = extract_session_token(request)
    if token:
        revoke_session(token, db_path=_db(request))
    return {"ok": True}


@glass_router.get("/auth/me")
def auth_me(request: Request) -> Dict[str, Any]:
    user = _current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"user": _public_user(user)}


@glass_router.get("/users")
def list_users_route(request: Request) -> Dict[str, Any]:
    _require_owner(request)
    db_path = _db(request)
    return {"users": [_public_user(u) for u in list_users(db_path=db_path)]}


@glass_router.post("/users")
def create_user_route(payload: CreateUserRequest, request: Request) -> Dict[str, Any]:
    _require_owner(request)
    from app.auth import hash_password, validate_credentials

    db_path = _db(request)
    err = validate_credentials(payload.username, payload.password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    if payload.role not in ("admin", "user"):
        raise HTTPException(status_code=400, detail="Role must be 'admin' or 'user'")
    existing = get_user_by_username(payload.username, db_path=db_path)
    if existing:
        raise HTTPException(status_code=409, detail="Username already taken")
    salt, h = hash_password(payload.password)
    user = create_user(
        username=payload.username,
        password_hash=h,
        salt=salt,
        role=payload.role,
        display_name=payload.display_name or payload.username,
        db_path=db_path,
    )
    return {"user": _public_user(user)}


@glass_router.patch("/users/{user_id}")
def update_user_route(user_id: str, payload: UpdateUserRequest, request: Request) -> Dict[str, Any]:
    owner = _require_owner(request)
    db_path = _db(request)
    target = get_user_by_id(user_id, db_path=db_path)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    # Prevent demoting/disabling the last owner
    if target["role"] == "owner" and (payload.role and payload.role != "owner"):
        if count_owners(db_path=db_path) <= 1:
            raise HTTPException(status_code=400, detail="Cannot demote the last owner")
    if target["id"] == owner["id"] and payload.disabled:
        raise HTTPException(status_code=400, detail="Cannot disable your own account")
    fields: Dict[str, Any] = {}
    if payload.display_name is not None:
        fields["display_name"] = payload.display_name
    if payload.role is not None:
        if payload.role not in ("owner", "admin", "user"):
            raise HTTPException(status_code=400, detail="Invalid role")
        fields["role"] = payload.role
    if payload.disabled is not None:
        fields["disabled"] = payload.disabled
    updated = update_user(user_id, fields, db_path=db_path)
    return {"user": _public_user(updated)}


@glass_router.delete("/users/{user_id}")
def delete_user_route(user_id: str, request: Request) -> Dict[str, Any]:
    owner = _require_owner(request)
    db_path = _db(request)
    target = get_user_by_id(user_id, db_path=db_path)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target["id"] == owner["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")
    if target["role"] == "owner" and count_owners(db_path=db_path) <= 1:
        raise HTTPException(status_code=400, detail="Cannot delete the last owner")
    ok = delete_user(user_id, db_path=db_path)
    return {"deleted": ok}


@glass_router.put("/account")
def update_account_route(payload: UpdateAccountRequest, request: Request) -> Dict[str, Any]:
    from app.auth import hash_password, verify_password

    user = _current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    db_path = _db(request)
    fields: Dict[str, Any] = {}
    if payload.display_name is not None:
        fields["display_name"] = payload.display_name
    if payload.new_password:
        if not payload.current_password:
            raise HTTPException(status_code=400, detail="Current password required")
        if not verify_password(payload.current_password, user["_salt"], user["_password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        if len(payload.new_password) < 6:
            raise HTTPException(status_code=400, detail="New password too short")
        salt, h = hash_password(payload.new_password)
        fields["password_hash"] = h
        fields["salt"] = salt
    if fields:
        update_user(user["id"], fields, db_path=db_path)
    refreshed = get_user_by_id(user["id"], db_path=db_path)
    return {"user": _public_user(refreshed)}


# ---------------------------------------------------------------------------
# Profile, Glass App Settings & Safe Reset
# ---------------------------------------------------------------------------


@glass_router.get("/profile")
def get_profile(request: Request) -> Dict[str, Any]:
    default_profile = {
        "name": "Operator",
        "role": "Automation Lead",
        "workspace": "AutoPilot Studio",
        "avatar_initial": "A",
        "avatar_url": "",
    }
    saved = get_app_setting("profile", {}, db_path=_db(request)) or {}
    return {**default_profile, **saved}


@glass_router.put("/profile")
def update_profile(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    current = get_profile(request)
    allowed = {"name", "role", "workspace", "avatar_initial", "avatar_url"}
    for k, v in (payload or {}).items():
        if k in allowed and v is not None:
            current[k] = str(v)[:120]
    set_app_setting("profile", current, db_path=db_path)
    return current


@glass_router.get("/settings/app")
def get_app_settings_route(request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    raw = get_all_app_settings(db_path=db_path)
    integrations = dict(raw.get("integrations") or {})
    if integrations.get("n8n_api_key"):
        integrations["has_n8n_api_key"] = True
        integrations["n8n_api_key"] = "••••" + str(integrations["n8n_api_key"])[-4:]
    else:
        integrations["has_n8n_api_key"] = bool(N8N_API_KEY)
        integrations["n8n_api_key"] = ""
    raw["integrations"] = integrations
    return raw


@glass_router.put("/settings/app")
def update_app_settings_route(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    db_path = _db(request)
    for section in ("appearance", "notifications", "integrations", "wallpaper"):
        if section in payload and isinstance(payload[section], dict):
            prev = get_app_setting(section, {}, db_path=db_path) or {}
            merged = {**prev, **payload[section]}
            if section == "integrations":
                key_val = str(merged.get("n8n_api_key") or "")
                if key_val.startswith("••••"):
                    merged["n8n_api_key"] = prev.get("n8n_api_key", "")
                elif key_val:
                    _sync_env_and_file({"N8N_API_KEY": key_val})
                if merged.get("n8n_url"):
                    _sync_env_and_file({"N8N_URL": str(merged["n8n_url"]).strip()})
            set_app_setting(section, merged, db_path=db_path)
    return get_app_settings_route(request)


@glass_router.post("/settings/reset")
def reset_settings_route(payload: SettingsResetRequest, request: Request) -> Dict[str, Any]:
    if payload.confirm.strip().upper() != "RESET":
        raise HTTPException(status_code=400, detail="Type RESET to confirm")
    db_path = _db(request)
    reset_app_settings(clear_history=payload.clear_history, db_path=db_path)
    return {"reset": True, "clear_history": payload.clear_history}
