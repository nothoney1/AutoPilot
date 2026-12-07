"""FastAPI API router for AutoPilot (/api prefix + WebSocket)."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.concurrency import run_in_threadpool

from app.agent.orchestrator import AutoPilotOrchestrator, TaskExecutionResponse
from app.benchmarks.runner import BenchmarkRunner
from app.config import (
    BACKEND_ROOT,
    LLM_PROVIDER_ORDER,
    N8N_URL,
    OLLAMA_MODEL,
    OLLAMA_URL,
    gemini_configured,
    google_configured,
    groq_configured,
    instagram_configured,
    openrouter_configured,
    x_configured,
    youtube_configured,
)
from app.llm.providers import LLMRouter
from app.database import (
    all_tool_stats,
    get_task,
    list_tasks,
)
from app.llm.client import get_client
from app.memory.memory_manager import MemoryManager
from app.models.schemas import (
    ExecuteTaskRequest,
    IdeaRequest,
    ScheduleCreateRequest,
    ScheduledJob,
    ScheduleItem,
    SearchRequest,
    SocialPostRequest,
    ToolMetadata,
    ToolToggleRequest,
)
from app.scheduler.manager import SchedulerManager
from app.tools.registry import ToolRegistry

router = APIRouter(prefix="/api", tags=["autopilot"])
ws_router = APIRouter(tags=["websocket"])

_SECRET_KEYS = {
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "YOUTUBE_API_KEY",
    "YOUTUBE_CLIENT_ID",
    "YOUTUBE_CLIENT_SECRET",
    "INSTAGRAM_ACCESS_TOKEN",
    "INSTAGRAM_BUSINESS_ACCOUNT_ID",
    "X_API_KEY",
    "X_API_SECRET",
    "X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN_SECRET",
}

_PUBLIC_KEYS = {
    "LLM_PROVIDER_ORDER",
    "GEMINI_MODEL",
    "GROQ_MODEL",
    "OPENROUTER_MODEL",
    "N8N_URL",
    "OLLAMA_URL",
    "OLLAMA_MODEL",
    "OLLAMA_TIMEOUT",
    "OLLAMA_MAX_ITERATIONS",
    "API_HOST",
    "API_PORT",
    "GMAIL_SENDER",
    "GOOGLE_REDIRECT_URI",
    "YOUTUBE_REDIRECT_URI",
    "SEARCH_MAX_RESULTS",
    "SEARCH_TIMEOUT",
}


# ---------------------------------------------------------------------------
# Helpers to obtain app-scoped singletons
# ---------------------------------------------------------------------------

def _get_registry(request: Request) -> ToolRegistry:
    reg = getattr(request.app.state, "registry", None)
    if reg is None:
        reg = ToolRegistry().register_defaults()
        request.app.state.registry = reg
    return reg


def _get_orchestrator(request: Request) -> AutoPilotOrchestrator:
    orch = getattr(request.app.state, "orchestrator", None)
    if orch is None:
        orch = AutoPilotOrchestrator(registry=_get_registry(request))
        request.app.state.orchestrator = orch
    return orch


def _get_scheduler(request: Request) -> SchedulerManager:
    mgr = getattr(request.app.state, "scheduler_manager", None)
    if mgr is None:
        mgr = SchedulerManager(registry=_get_registry(request))
        request.app.state.scheduler_manager = mgr
    return mgr


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health")
def health(request: Request) -> Dict[str, Any]:
    client = get_client()
    registry = _get_registry(request)
    alive = client.is_alive()
    models: List[str] = []
    if alive:
        try:
            models = client.list_models()
        except Exception:
            models = []
    llm_router = LLMRouter(ollama_client=client)
    return {
        "status": "ok",
        "ollama": alive,
        "ollama_alive": alive,
        "ollama_url": client.url,
        "model": os.getenv("OLLAMA_MODEL") or OLLAMA_MODEL,
        "models": models,
        "providers": llm_router.active_provider_names(),
        "provider_order": os.getenv("LLM_PROVIDER_ORDER") or LLM_PROVIDER_ORDER,
        "tools_count": len(registry),
        "version": "1.0.0",
    }


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

@router.post("/tasks/execute", response_model=TaskExecutionResponse)
async def execute_task(payload: ExecuteTaskRequest, request: Request) -> TaskExecutionResponse:
    orchestrator = _get_orchestrator(request)
    result = await run_in_threadpool(orchestrator.execute_task, payload)
    traces = getattr(request.app.state, "traces", None)
    if isinstance(traces, dict):
        traces[result.task_id] = [ev.model_dump() for ev in result.trace]
    return result


@router.get("/tasks")
def get_tasks(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    items = list_tasks(limit=limit + offset)
    for item in items:
        if "query" not in item:
            item["query"] = item.get("request", "")
    sliced = items[offset : offset + limit]
    return {"tasks": sliced, "total": len(items), "limit": limit, "offset": offset}


@router.get("/tasks/{task_id}")
def get_task_by_id(task_id: str) -> Dict[str, Any]:
    task = get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    if "llm_trace" not in task and task.get("llm_trace_json"):
        task["llm_trace"] = task["llm_trace_json"]
    if "query" not in task:
        task["query"] = task.get("request", "")
    return task


@router.get("/tasks/{task_id}/trace")
def get_task_trace(task_id: str, request: Request) -> Dict[str, Any]:
    task = get_task(task_id)
    if task is not None:
        return {
            "task_id": task_id,
            "status": task.get("status"),
            "trace": task.get("trace", []),
            "llm_trace": task.get("llm_trace_json"),
            "dag": task.get("dag", {}),
        }
    traces = getattr(request.app.state, "traces", {}) or {}
    if task_id in traces:
        return {"task_id": task_id, "trace": traces[task_id]}
    raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@router.get("/tools", response_model=List[ToolMetadata])
def list_tools(request: Request) -> List[ToolMetadata]:
    registry = _get_registry(request)
    return registry.get_metadata_list(all_tool_stats())


@router.patch("/tools/{name}/toggle")
@router.patch("/tools/{name}")
def toggle_tool(name: str, payload: ToolToggleRequest, request: Request) -> Dict[str, Any]:
    registry = _get_registry(request)
    ok = registry.set_enabled(name, payload.enabled)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Tool '{name}' not found")
    return {"name": name, "enabled": payload.enabled}


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------

@router.get("/memory")
def query_memory(
    query: str = Query(default=""),
    top_k: int = Query(default=10, ge=1, le=100),
) -> Dict[str, Any]:
    mm = MemoryManager()
    if query.strip():
        items = mm.retrieve_similar(query, top_k=top_k)
    else:
        items = mm.list_memories(limit=top_k)
    return {"query": query, "memories": items, "count": len(items)}


@router.delete("/memory")
def delete_all_memory() -> Dict[str, Any]:
    MemoryManager().clear_memory()
    return {"cleared": True}


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------

@router.get("/analytics")
def get_analytics(request: Request) -> Dict[str, Any]:
    tasks = list_tasks(limit=500)
    total_tasks = len(tasks)
    completed = sum(1 for t in tasks if t.get("status") == "completed")
    failed = sum(1 for t in tasks if t.get("status") == "failed")
    tool_stats = all_tool_stats()
    total_calls = sum(int(s.get("total_calls", 0)) for s in tool_stats.values())
    successful_calls = sum(int(s.get("successful_calls", 0)) for s in tool_stats.values())
    avg_latency = (
        round(
            sum(float(s.get("avg_latency_ms", 0.0)) for s in tool_stats.values())
            / max(1, len(tool_stats)),
            2,
        )
        if tool_stats
        else 0.0
    )
    registry = _get_registry(request)
    success_rate = round(completed / total_tasks, 4) if total_tasks else 0.0
    tool_usage = [
        {"tool_name": name, "calls": int(s.get("total_calls", 0))}
        for name, s in tool_stats.items()
        if int(s.get("total_calls", 0)) > 0
    ]
    latency_history = [
        {"index": idx + 1, "latency_ms": float(t.get("total_execution_time_ms") or 0.0)}
        for idx, t in enumerate(reversed(tasks[:50]))
    ]
    return {
        "total_tasks": total_tasks,
        "completed_tasks": completed,
        "failed_tasks": failed,
        "success_rate": success_rate,
        "avg_latency_ms": avg_latency,
        "tool_usage": tool_usage,
        "latency_history": latency_history,
        "failure_breakdown": [],
        "tasks": {
            "total": total_tasks,
            "completed": completed,
            "failed": failed,
            "success_rate": success_rate,
        },
        "tools": {
            "registered": len(registry),
            "enabled": len(registry.list_tools(only_enabled=True)),
            "total_calls": total_calls,
            "successful_calls": successful_calls,
            "avg_latency_ms": avg_latency,
            "by_tool": tool_stats,
        },
        "memory_count": len(MemoryManager().list_memories(limit=1000)),
    }


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------

@router.post("/schedules", response_model=ScheduledJob)
def create_schedule(payload: ScheduleCreateRequest, request: Request) -> ScheduledJob:
    mgr = _get_scheduler(request)
    try:
        return mgr.create_job(
            name=payload.name,
            trigger_type=payload.trigger_type,
            trigger_config=payload.trigger_config,
            action=payload.action,
            action_params=payload.action_params,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/schedules", response_model=List[ScheduledJob])
def get_schedules(request: Request) -> List[ScheduledJob]:
    return _get_scheduler(request).list_jobs()


@router.patch("/schedules/{schedule_id}", response_model=ScheduledJob)
def toggle_schedule_route(
    schedule_id: str, payload: Dict[str, Any], request: Request
) -> ScheduledJob:
    is_active = bool((payload or {}).get("is_active", (payload or {}).get("enabled", True)))
    job = _get_scheduler(request).toggle_job(schedule_id, is_active)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found")
    return job


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule_route(schedule_id: str, request: Request) -> Response:
    ok = _get_scheduler(request).delete_job(schedule_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Social, Ideas, Search convenience endpoints
# ---------------------------------------------------------------------------

@router.post("/social/post")
async def post_social(payload: SocialPostRequest, request: Request) -> Dict[str, Any]:
    registry = _get_registry(request)
    platform = payload.platform.strip().lower()

    if platform == "youtube":
        tool_name = "youtube_upload_video" if payload.media_path else "youtube_create_post"
        tool_args: Dict[str, Any] = {
            "file_path": payload.media_path or "",
            "title": payload.title or payload.content[:80],
            "description": payload.description or payload.content,
            "tags": payload.tags,
            "text": payload.content,
            "publish_at": payload.publish_at or payload.schedule_time,
        }
    elif platform == "instagram":
        tool_name = "instagram_post_media"
        tool_args = {
            "media_url": payload.media_path or "",
            "caption": payload.content,
            **payload.extra,
        }
    elif platform in {"x", "twitter"}:
        tool_name = "x_post_tweet"
        tool_args = {"text": payload.content, **payload.extra}
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported social platform '{payload.platform}'")

    tool = registry.get_tool(tool_name)
    if tool is None:
        raise HTTPException(status_code=404, detail=f"Social tool '{tool_name}' not registered")

    def _run() -> Dict[str, Any]:
        validated = tool.validate_inputs(tool_args)
        return tool.execute(validated)

    try:
        return await run_in_threadpool(_run)
    except Exception as exc:
        return {"ok": False, "platform": platform, "tool": tool_name, "error": str(exc)}


@router.post("/ideas/youtube")
@router.post("/social/youtube-ideas")
async def youtube_ideas(payload: IdeaRequest, request: Request) -> Dict[str, Any]:
    registry = _get_registry(request)
    tool = registry.get_tool("youtube_topic_ideas")
    if tool is None:
        raise HTTPException(status_code=404, detail="youtube_topic_ideas tool not registered")

    args = {
        "seed_topic": payload.topic,
        "count": payload.count,
        "audience": payload.audience or "",
        "tone": payload.tone or "",
    }

    def _run() -> Dict[str, Any]:
        validated = tool.validate_inputs(args)
        return tool.execute(validated)

    return await run_in_threadpool(_run)


@router.post("/search")
async def web_search_route(payload: SearchRequest, request: Request) -> Dict[str, Any]:
    registry = _get_registry(request)
    mode = (payload.mode or "quick").lower()
    if payload.deep and mode == "quick":
        mode = "deep"
    if mode == "deep":
        tool_name = "web_search_deep"
        args: Dict[str, Any] = {"query": payload.query}
    elif mode == "answer":
        tool_name = "answer_question"
        args = {"question": payload.query}
    else:
        tool_name = "web_search"
        args = {"query": payload.query}
    if payload.max_results is not None:
        args["max_results"] = payload.max_results

    tool = registry.get_tool(tool_name)
    if tool is None:
        raise HTTPException(status_code=404, detail=f"Search tool '{tool_name}' not registered")

    def _run() -> Dict[str, Any]:
        validated = tool.validate_inputs(args)
        raw = tool.execute(validated) or {}
        if mode == "deep" and not raw.get("synthesized_answer") and not raw.get("answer"):
            ans_tool = registry.get_tool("answer_question")
            if ans_tool:
                try:
                    ans = ans_tool.execute({"question": payload.query}) or {}
                    raw["synthesized_answer"] = ans.get("answer") or ""
                except Exception:
                    pass
        if "answer" in raw and not raw.get("synthesized_answer"):
            raw["synthesized_answer"] = raw["answer"]
        return raw

    try:
        return await run_in_threadpool(_run)
    except Exception as exc:
        return {
            "ok": False,
            "query": payload.query,
            "mode": mode,
            "results": [],
            "result_count": 0,
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# Benchmarks
# ---------------------------------------------------------------------------

@router.post("/benchmarks/run")
async def run_benchmarks(request: Request) -> Dict[str, Any]:
    runner = BenchmarkRunner(registry=_get_registry(request))
    report = await run_in_threadpool(runner.run_all_modes)
    modes = report.get("modes") or {}
    report["benchmarks"] = list(modes.values()) if isinstance(modes, dict) else []
    return report


@router.get("/benchmarks/latest")
@router.get("/benchmarks")
def get_latest_benchmark(request: Request) -> Dict[str, Any]:
    latest = BenchmarkRunner(registry=_get_registry(request)).get_latest()
    if latest is None:
        return {"benchmarks": [], "status": "none", "message": "No benchmark runs recorded yet."}
    results = latest.get("results") or {}
    modes = results.get("modes") or {}
    benchmarks = [
        {**m, "created_at": latest.get("created_at")}
        for m in (modes.values() if isinstance(modes, dict) else [])
    ]
    return {**latest, "benchmarks": benchmarks}


# ---------------------------------------------------------------------------
# Settings (masked secrets)
# ---------------------------------------------------------------------------

@router.get("/settings")
def get_settings() -> Dict[str, Any]:
    public_values = {k: os.getenv(k, "") for k in sorted(_PUBLIC_KEYS)}
    if not public_values.get("OLLAMA_URL"):
        public_values["OLLAMA_URL"] = OLLAMA_URL
    if not public_values.get("OLLAMA_MODEL"):
        public_values["OLLAMA_MODEL"] = OLLAMA_MODEL
    if not public_values.get("LLM_PROVIDER_ORDER"):
        public_values["LLM_PROVIDER_ORDER"] = LLM_PROVIDER_ORDER
    if not public_values.get("N8N_URL"):
        public_values["N8N_URL"] = N8N_URL

    secrets_status = {
        k: {"configured": bool(os.getenv(k, "").strip())}
        for k in sorted(_SECRET_KEYS)
    }
    return {
        "config": public_values,
        "secrets": secrets_status,
        "integrations": {
            "gemini": gemini_configured(),
            "groq": groq_configured(),
            "openrouter": openrouter_configured(),
            "google": google_configured(),
            "youtube": youtube_configured(),
            "instagram": instagram_configured(),
            "x": x_configured(),
        },
    }


@router.post("/settings")
def update_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    env_path = Path(BACKEND_ROOT) / ".env"
    existing: Dict[str, str] = {}
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            existing[k.strip()] = v.strip()

    allowed = _PUBLIC_KEYS | _SECRET_KEYS
    updated_keys: List[str] = []
    for k, v in (payload or {}).items():
        if k not in allowed or v is None:
            continue
        str_val = str(v).strip()
        existing[k] = str_val
        os.environ[k] = str_val
        updated_keys.append(k)

    lines = [f"{k}={v}" for k, v in sorted(existing.items())]
    env_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return {"updated": updated_keys, "count": len(updated_keys)}


# ---------------------------------------------------------------------------
# WebSocket task progress
# ---------------------------------------------------------------------------

@ws_router.websocket("/ws/tasks/{task_id}")
@router.websocket("/ws/tasks/{task_id}")
async def ws_task_progress(websocket: WebSocket, task_id: str) -> None:
    await websocket.accept()
    last_snapshot = ""
    try:
        while True:
            task = get_task(task_id)
            if task is not None:
                snapshot = json.dumps(
                    {
                        "task_id": task_id,
                        "status": task.get("status"),
                        "trace": task.get("trace", []),
                        "answer": task.get("answer", ""),
                        "error": task.get("error", ""),
                    },
                    default=str,
                )
                if snapshot != last_snapshot:
                    await websocket.send_text(snapshot)
                    last_snapshot = snapshot
                if task.get("status") in {"completed", "failed"}:
                    break
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
