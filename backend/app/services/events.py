"""In-process EventBus persisting events to SQLite and fanning out to SSE clients."""
from __future__ import annotations

import asyncio
import threading
from typing import Any, Dict, List, Optional

from app.database_glass import insert_event


class EventBus:
    """Thread-safe event publisher supporting asyncio SSE subscribers."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: List[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._db_path: Optional[str] = None

    def set_db_path(self, db_path: Optional[str]) -> None:
        with self._lock:
            self._db_path = db_path

    def subscribe(self) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._subscribers.append((loop, q))
        return loop, q

    def unsubscribe(self, entry: tuple[asyncio.AbstractEventLoop, asyncio.Queue]) -> None:
        with self._lock:
            try:
                self._subscribers.remove(entry)
            except ValueError:
                pass

    def emit(
        self,
        event_type: str,
        title: str,
        message: str = "",
        severity: str = "info",
        source: str = "system",
        task_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        db_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        target_db = db_path or self._db_path
        event = insert_event(
            event_type=event_type,
            title=title,
            message=message,
            severity=severity,
            source=source,
            task_id=task_id,
            workflow_id=workflow_id,
            metadata=metadata,
            db_path=target_db,
        )
        with self._lock:
            subs = list(self._subscribers)
        for loop, q in subs:
            if loop.is_closed():
                continue

            def _put(queue: asyncio.Queue = q, payload: Dict[str, Any] = event) -> None:
                try:
                    if queue.full():
                        queue.get_nowait()
                    queue.put_nowait(payload)
                except Exception:
                    pass

            try:
                loop.call_soon_threadsafe(_put)
            except Exception:
                pass
        return event


event_bus = EventBus()
