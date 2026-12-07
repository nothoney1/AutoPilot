"""FastAPI application factory for AutoPilot.

Provides:
- CORS for all origins
- Full /api router from app.api.routes (when available)
- WebSocket /ws/tasks/{task_id}  — live trace event broadcast
- APScheduler lifecycle (start on startup, shutdown on shutdown)
- SPA static mount from ../frontend/dist
- app.state.orchestrator  (AutoPilotOrchestrator)
- app.state.scheduler_manager  (SchedulerManager)
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional, Set

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import API_HOST, API_PORT, DATABASE_PATH, OLLAMA_MODEL, OLLAMA_URL


# ---------------------------------------------------------------------------
# WebSocket connection manager — keyed by task_id
# ---------------------------------------------------------------------------

class _ConnectionManager:
    """Thread-safe registry of WebSocket connections grouped by task_id."""

    def __init__(self) -> None:
        self._rooms: Dict[str, Set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, task_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._rooms.setdefault(task_id, set()).add(ws)

    async def disconnect(self, task_id: str, ws: WebSocket) -> None:
        async with self._lock:
            room = self._rooms.get(task_id, set())
            room.discard(ws)
            if not room:
                self._rooms.pop(task_id, None)

    async def broadcast(self, task_id: str, payload: Any) -> None:
        """Send *payload* (serialised as JSON) to every subscriber of task_id."""
        text = json.dumps(payload, default=str)
        async with self._lock:
            sockets = list(self._rooms.get(task_id, set()))
        dead: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            await self.disconnect(task_id, ws)


_ws_manager = _ConnectionManager()


# ---------------------------------------------------------------------------
# Frontend SPA resolution
# ---------------------------------------------------------------------------

def _resolve_frontend_dist() -> Path:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "frontend" / "dist")
    here = Path(__file__).resolve()
    candidates.append(here.parent.parent.parent / "frontend" / "dist")
    candidates.append(here.parent.parent / "static")
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[0]  # may not exist — handled gracefully in SPA route


# ---------------------------------------------------------------------------
# Lazy imports for optional heavy subsystems
# ---------------------------------------------------------------------------

def _load_orchestrator(db_path: str) -> Any:
    try:
        from app.agent.orchestrator import AutoPilotOrchestrator  # type: ignore[import]
        return AutoPilotOrchestrator(db_path=db_path)
    except ImportError:
        return None


def _load_scheduler_manager(db_path: Optional[str] = None) -> Any:
    try:
        from app.scheduler.manager import SchedulerManager  # type: ignore[import]
        return SchedulerManager(db_path=db_path)
    except ImportError:
        return None


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------

def create_app(db_path: str = DATABASE_PATH) -> FastAPI:
    """Build and return the AutoPilot FastAPI application."""

    # -- Lifespan -----------------------------------------------------------
    @asynccontextmanager
    async def lifespan(application: FastAPI):  # type: ignore[misc]
        scheduler_manager = application.state.scheduler_manager
        if scheduler_manager is not None:
            try:
                scheduler_manager.start()
            except Exception as exc:  # pragma: no cover
                print(f"[autopilot] scheduler start failed: {exc}")

        yield

        if scheduler_manager is not None:
            try:
                scheduler_manager.shutdown(wait=False)
            except Exception:  # pragma: no cover
                pass

    app = FastAPI(
        title="AutoPilot",
        description="A free, offline-first AI automation agent.",
        version="1.0.0",
        lifespan=lifespan,
    )

    # -- CORS (strict localhost / configured origins only) ------------------
    from app.security import check_api_request, get_allowed_origins

    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-Id", "X-API-Key"],
    )

    @app.middleware("http")
    async def _api_security_middleware(request: Any, call_next: Any) -> Any:
        blocked = check_api_request(request)
        if blocked is not None:
            return blocked
        return await call_next(request)

    # -- Database bootstrap -------------------------------------------------
    from app.database import init_db

    init_db(db_path)

    # -- Tool registry & core state -----------------------------------------
    from app.tools.registry import ToolRegistry

    orchestrator = _load_orchestrator(db_path)
    if orchestrator is not None and hasattr(orchestrator, "registry"):
        registry = orchestrator.registry
    else:
        registry = ToolRegistry()
        try:
            registry.register_defaults()
        except Exception as exc:  # pragma: no cover
            print(f"[autopilot] tool registration degraded: {exc}")

    app.state.db_path = db_path
    app.state.registry = registry
    app.state.ws_manager = _ws_manager
    app.state.traces: Dict[str, list] = {}
    app.state.orchestrator = orchestrator
    app.state.scheduler_manager = _load_scheduler_manager(db_path)

    try:
        from app.database_glass import seed_default_providers
        from app.services.events import event_bus

        event_bus.set_db_path(db_path)
        seed_default_providers(db_path)
    except Exception as exc:  # pragma: no cover
        print(f"[autopilot] glass services bootstrap degraded: {exc}")

    # -----------------------------------------------------------------------
    # API Routers (Glass OS extensions + core routes) with standalone fallback
    # -----------------------------------------------------------------------
    routes_loaded = False
    try:
        from app.api.routes_glass import glass_router, glass_ws_router

        app.include_router(glass_router)
        app.include_router(glass_ws_router)
        # Also accept the un-prefixed OAuth callback path older .env files use.
        from app.api.routes_glass import google_callback_alias_route

        app.add_api_route(
            "/oauth/google/callback",
            google_callback_alias_route,
            methods=["GET"],
            include_in_schema=False,
        )
    except ImportError as exc:
        print(f"[autopilot] routes_glass not loaded: {exc}")

    try:
        from app.api.routes import router as api_router

        app.include_router(api_router)
        routes_loaded = True
        try:
            from app.api.routes import ws_router

            app.include_router(ws_router)
        except ImportError:
            pass
    except ImportError as exc:
        print(f"[autopilot] app.api.routes not available, using core routes: {exc}")

    if not routes_loaded:
        @app.get("/api/health")
        def health() -> Dict[str, Any]:
            from app.llm.client import get_client

            client = get_client()
            available = client.is_alive() if hasattr(client, "is_alive") else False
            return {
                "status": "ok",
                "ollama": available,
                "model": OLLAMA_MODEL,
                "ollama_url": OLLAMA_URL,
                "tools": len(registry),
            }

        @app.get("/api/tools")
        def list_tools() -> Dict[str, Any]:
            from app.database import all_tool_stats

            return {
                "tools": [t.model_dump() for t in registry.get_metadata_list(all_tool_stats())]
            }

        @app.patch("/api/tools/{name}/toggle")
        def toggle_tool(name: str, payload: Dict[str, Any]) -> Any:
            enabled = bool((payload or {}).get("enabled", True))
            ok = registry.set_enabled(name, enabled)
            if not ok:
                return JSONResponse({"error": f"Unknown tool '{name}'"}, status_code=404)
            return {"name": name, "enabled": enabled}

    # -----------------------------------------------------------------------
    # WebSocket — live trace broadcast at /ws/tasks/{task_id}
    # -----------------------------------------------------------------------

    @app.websocket("/ws/tasks/{task_id}")
    async def ws_task_trace(websocket: WebSocket, task_id: str) -> None:
        """Subscribe to live trace events for a running task."""
        await _ws_manager.connect(task_id, websocket)
        existing = app.state.traces.get(task_id, [])
        if existing:
            try:
                await websocket.send_text(
                    json.dumps({"event": "replay", "events": existing}, default=str)
                )
            except Exception:
                pass
        try:
            while True:
                data = await websocket.receive_text()
                if data == "ping":
                    await websocket.send_text("pong")
        except WebSocketDisconnect:
            pass
        finally:
            await _ws_manager.disconnect(task_id, websocket)

    # -----------------------------------------------------------------------
    # SPA static files
    # -----------------------------------------------------------------------

    dist = _resolve_frontend_dist()
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str, request: Request) -> Any:
        dist_root = dist.resolve()
        index = dist_root / "index.html"
        raw = full_path or ""
        raw_url = str((getattr(request, "scope", {}) or {}).get("raw_path", b""))
        lower_raw = raw.lower()
        if (
            ".." in raw
            or "%2e" in raw_url.lower()
            or "\\" in raw
            or raw.startswith("/")
            or lower_raw.endswith((".env", ".db", ".sqlite", ".sqlite3"))
            or "/.git" in lower_raw
            or lower_raw.startswith(".git")
        ):
            return JSONResponse({"detail": "Forbidden"}, status_code=403)
        if raw:
            try:
                candidate = (dist_root / raw).resolve()
            except OSError:
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
            if not candidate.is_relative_to(dist_root):
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
            if candidate.is_file() and not candidate.name.startswith("."):
                return FileResponse(str(candidate))
        if index.is_file():
            return FileResponse(str(index))
        return JSONResponse(
            {"detail": "Frontend not built. Run 'npm run build' in the frontend folder."},
            status_code=404,
        )

    return app


# ---------------------------------------------------------------------------
# Module-level app instance (used by uvicorn / run.py)
# ---------------------------------------------------------------------------

app = create_app()


def main() -> None:
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=API_HOST,
        port=int(API_PORT),
        reload=os.getenv("RELOAD", "false").lower() == "true",
    )


if __name__ == "__main__":
    main()
