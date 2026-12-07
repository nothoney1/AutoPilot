"""Cooperative task & workflow cancellation tracking and live task handles."""
from __future__ import annotations

import threading
from typing import Dict


class CancellationRegistry:
    """Tracks cooperative cancellation events keyed by task_id or run_id."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._events: Dict[str, threading.Event] = {}

    def register(self, run_id: str) -> threading.Event:
        with self._lock:
            ev = threading.Event()
            self._events[run_id] = ev
            return ev

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            ev = self._events.get(run_id)
            if ev is None:
                ev = threading.Event()
                self._events[run_id] = ev
            ev.set()
            return True

    def is_cancelled(self, run_id: str) -> bool:
        with self._lock:
            ev = self._events.get(run_id)
            return bool(ev and ev.is_set())

    def unregister(self, run_id: str) -> None:
        with self._lock:
            self._events.pop(run_id, None)


cancellation_registry = CancellationRegistry()
