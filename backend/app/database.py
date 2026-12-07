"""SQLite persistence layer for AutoPilot (raw sqlite3, no ORM).

Tables
------
tasks              – every agent task + LLM trace data
subtasks           – individual plan steps within a task
memory_records     – long-term key/value memory
tool_stats         – per-tool call statistics
scheduled_jobs     – APScheduler job metadata
benchmark_runs     – benchmark results
schedules          – user-defined automation schedules
youtube_scheduled  – YouTube upload queue
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Generator, List, Optional

_LOCK = threading.RLock()

# ---------------------------------------------------------------------------
# Schema DDL
# ---------------------------------------------------------------------------

SCHEMA: list[str] = [
    # tasks — includes llm trace columns
    """CREATE TABLE IF NOT EXISTS tasks (
        id                TEXT PRIMARY KEY,
        request           TEXT NOT NULL,
        status            TEXT NOT NULL DEFAULT 'pending',
        answer            TEXT DEFAULT '',
        error             TEXT DEFAULT '',
        dag               TEXT DEFAULT '',
        trace             TEXT DEFAULT '[]',
        llm_trace_json    TEXT DEFAULT NULL,
        tool_calls_count  INTEGER NOT NULL DEFAULT 0,
        final_llm_answer  TEXT DEFAULT NULL,
        created_at        TEXT NOT NULL,
        finished_at       TEXT
    )""",

    # subtasks
    """CREATE TABLE IF NOT EXISTS subtasks (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id      TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        node_id      TEXT NOT NULL,
        intent       TEXT NOT NULL,
        description  TEXT DEFAULT '',
        tool         TEXT,
        params       TEXT DEFAULT '{}',
        depends_on   TEXT DEFAULT '[]',
        status       TEXT NOT NULL DEFAULT 'pending',
        result       TEXT DEFAULT NULL,
        error        TEXT DEFAULT NULL,
        started_at   TEXT,
        finished_at  TEXT,
        created_at   TEXT NOT NULL
    )""",

    # long-term memory
    """CREATE TABLE IF NOT EXISTS memory_records (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        content    TEXT NOT NULL,
        kind       TEXT NOT NULL DEFAULT 'fact',
        meta       TEXT DEFAULT '{}',
        created_at TEXT NOT NULL
    )""",

    # per-tool stats
    """CREATE TABLE IF NOT EXISTS tool_stats (
        tool_name        TEXT PRIMARY KEY,
        total_calls      INTEGER NOT NULL DEFAULT 0,
        successful_calls INTEGER NOT NULL DEFAULT 0,
        failed_calls     INTEGER NOT NULL DEFAULT 0,
        total_latency_ms REAL NOT NULL DEFAULT 0
    )""",

    # APScheduler job registry
    """CREATE TABLE IF NOT EXISTS scheduled_jobs (
        id           TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        trigger_type TEXT NOT NULL,
        trigger_args TEXT DEFAULT '{}',
        func_ref     TEXT NOT NULL,
        job_kwargs   TEXT DEFAULT '{}',
        is_active    INTEGER NOT NULL DEFAULT 1,
        next_run     TEXT,
        created_at   TEXT NOT NULL
    )""",

    # benchmark history
    """CREATE TABLE IF NOT EXISTS benchmark_runs (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        name       TEXT NOT NULL,
        results    TEXT NOT NULL DEFAULT '{}',
        summary    TEXT DEFAULT '',
        created_at TEXT NOT NULL
    )""",

    # user-defined automation schedules
    """CREATE TABLE IF NOT EXISTS schedules (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        name           TEXT NOT NULL,
        trigger_type   TEXT NOT NULL,
        trigger_config TEXT NOT NULL DEFAULT '{}',
        action         TEXT NOT NULL,
        action_params  TEXT NOT NULL DEFAULT '{}',
        is_active      INTEGER NOT NULL DEFAULT 1,
        next_run_time  TEXT,
        created_at     TEXT NOT NULL
    )""",

    # YouTube upload queue (kept from original)
    """CREATE TABLE IF NOT EXISTS youtube_scheduled (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        video_path  TEXT NOT NULL,
        title       TEXT NOT NULL,
        description TEXT DEFAULT '',
        tags        TEXT DEFAULT '[]',
        publish_at  TEXT NOT NULL,
        status      TEXT NOT NULL DEFAULT 'scheduled',
        youtube_id  TEXT,
        created_at  TEXT NOT NULL
    )""",
]

# ---------------------------------------------------------------------------
# ALTER TABLE migrations — safely add columns that may not exist yet
# ---------------------------------------------------------------------------

_MIGRATIONS: list[tuple[str, str, str]] = [
    # (table, column, definition)
    ("tasks", "llm_trace_json",   "TEXT DEFAULT NULL"),
    ("tasks", "tool_calls_count", "INTEGER NOT NULL DEFAULT 0"),
    ("tasks", "final_llm_answer", "TEXT DEFAULT NULL"),
]

__all__ = [
    "get_connection", "db_session", "init_db", "reset_db", "now_iso",
    # tasks
    "insert_task", "update_task", "get_task", "list_tasks",
    # subtasks
    "insert_subtask", "list_subtasks", "update_subtask",
    # memory
    "add_memory", "all_memory", "delete_memory", "clear_memory",
    # tool stats
    "record_tool_call", "get_tool_stats", "all_tool_stats",
    # schedules
    "insert_schedule", "list_schedules", "get_schedule", "delete_schedule",
    "mark_schedule_run", "set_schedule_enabled",
    # youtube
    "insert_youtube_schedule", "list_youtube_schedules",
    "update_youtube_schedule", "delete_youtube_schedule",
    # benchmarks
    "insert_benchmark", "latest_benchmark", "list_benchmarks",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a SQLite connection with WAL mode and row_factory set."""
    from app.config import DATABASE_PATH

    path = db_path or DATABASE_PATH
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextmanager
def db_session(db_path: Optional[str] = None) -> Generator[sqlite3.Connection, None, None]:
    """Context manager: yields a connection, commits on exit, rolls back on error."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == column for r in rows)


def init_db(db_path: Optional[str] = None) -> None:
    """Create all tables and apply any missing column migrations."""
    with _LOCK:
        with db_session(db_path) as conn:
            for ddl in SCHEMA:
                conn.execute(ddl)
            # Apply migrations for existing DBs
            for table, col, defn in _MIGRATIONS:
                if not _column_exists(conn, table, col):
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {defn}")
            from app.database_glass import init_glass_tables

            init_glass_tables(conn)


def reset_db(db_path: Optional[str] = None) -> None:
    """Drop every table and recreate from scratch. Used in tests."""
    tables = [
        "tasks", "subtasks", "memory_records", "tool_stats",
        "scheduled_jobs", "benchmark_runs", "schedules", "youtube_scheduled",
    ]
    with _LOCK:
        with db_session(db_path) as conn:
            for t in tables:
                conn.execute(f"DROP TABLE IF EXISTS {t}")
    init_db(db_path)


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

def insert_task(task_id: str, request: str, db_path: Optional[str] = None) -> None:
    with _LOCK, db_session(db_path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, request, status, created_at) VALUES (?,?,?,?)",
            (task_id, request, "running", now_iso()),
        )


def update_task(task_id: str, db_path: Optional[str] = None, **fields: Any) -> None:
    if not fields:
        return
    for json_col in ("dag", "trace", "llm_trace_json"):
        if json_col in fields and not isinstance(fields[json_col], (str, type(None))):
            fields[json_col] = json.dumps(fields[json_col], default=str)
    columns = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [task_id]
    with _LOCK, db_session(db_path) as conn:
        conn.execute(f"UPDATE tasks SET {columns} WHERE id = ?", values)


def _row_to_task(row: sqlite3.Row) -> Dict[str, Any]:
    task = dict(row)
    for key in ("dag", "trace"):
        raw = task.get(key) or ""
        try:
            task[key] = json.loads(raw) if raw else ({} if key == "dag" else [])
        except (ValueError, TypeError):
            task[key] = {} if key == "dag" else []
    for key in ("llm_trace_json",):
        raw = task.get(key)
        if raw:
            try:
                task[key] = json.loads(raw)
            except (ValueError, TypeError):
                pass
    return task


def get_task(task_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _row_to_task(row) if row else None


def list_tasks(limit: int = 50, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (int(limit),)
            ).fetchall()
    return [_row_to_task(r) for r in rows]


# ---------------------------------------------------------------------------
# Subtasks
# ---------------------------------------------------------------------------

def insert_subtask(
    task_id: str,
    node_id: str,
    intent: str,
    description: str = "",
    tool: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    depends_on: Optional[List[str]] = None,
    db_path: Optional[str] = None,
) -> int:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO subtasks (task_id, node_id, intent, description, tool, params,"
            " depends_on, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                task_id, node_id, intent, description, tool,
                json.dumps(params or {}, default=str),
                json.dumps(depends_on or [], default=str),
                now_iso(),
            ),
        )
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def list_subtasks(task_id: str, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM subtasks WHERE task_id = ? ORDER BY id", (task_id,)
            ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        for key in ("params", "depends_on"):
            try:
                item[key] = json.loads(item.get(key) or "[]")
            except (ValueError, TypeError):
                item[key] = []
        out.append(item)
    return out


def update_subtask(subtask_id: int, db_path: Optional[str] = None, **fields: Any) -> None:
    if not fields:
        return
    columns = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [int(subtask_id)]
    with _LOCK, db_session(db_path) as conn:
        conn.execute(f"UPDATE subtasks SET {columns} WHERE id = ?", values)


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------

def add_memory(
    content: str,
    kind: str = "fact",
    meta: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
) -> int:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO memory_records (content, kind, meta, created_at) VALUES (?,?,?,?)",
            (content, kind, json.dumps(meta or {}, default=str), now_iso()),
        )
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def all_memory(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM memory_records ORDER BY id DESC"
            ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["meta"] = json.loads(item.get("meta") or "{}")
        except (ValueError, TypeError):
            item["meta"] = {}
        out.append(item)
    return out


def delete_memory(memory_id: int, db_path: Optional[str] = None) -> bool:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM memory_records WHERE id = ?", (int(memory_id),)
        )
        return cursor.rowcount > 0


def clear_memory(db_path: Optional[str] = None) -> None:
    with _LOCK, db_session(db_path) as conn:
        conn.execute("DELETE FROM memory_records")


# ---------------------------------------------------------------------------
# Tool stats
# ---------------------------------------------------------------------------

def record_tool_call(
    tool_name: str,
    success: bool,
    latency_ms: float = 0.0,
    db_path: Optional[str] = None,
) -> None:
    with _LOCK, db_session(db_path) as conn:
        conn.execute(
            "INSERT INTO tool_stats (tool_name, total_calls, successful_calls,"
            " failed_calls, total_latency_ms) VALUES (?,1,?,?,?)"
            " ON CONFLICT(tool_name) DO UPDATE SET"
            " total_calls = total_calls + 1,"
            " successful_calls = successful_calls + excluded.successful_calls,"
            " failed_calls = failed_calls + excluded.failed_calls,"
            " total_latency_ms = total_latency_ms + excluded.total_latency_ms",
            (tool_name, 1 if success else 0, 0 if success else 1, float(latency_ms)),
        )


def get_tool_stats(tool_name: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    with _LOCK:
        with db_session(db_path) as conn:
            row = conn.execute(
                "SELECT * FROM tool_stats WHERE tool_name = ?", (tool_name,)
            ).fetchone()
    if not row:
        return {"tool_name": tool_name, "total_calls": 0, "successful_calls": 0,
                "failed_calls": 0, "avg_latency_ms": 0.0}
    stats = dict(row)
    total = stats.get("total_calls") or 0
    stats["avg_latency_ms"] = (
        round((stats.get("total_latency_ms") or 0.0) / total, 2) if total else 0.0
    )
    return stats


def all_tool_stats(db_path: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute("SELECT * FROM tool_stats").fetchall()
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        stats = dict(row)
        total = stats.get("total_calls") or 0
        stats["avg_latency_ms"] = (
            round((stats.get("total_latency_ms") or 0.0) / total, 2) if total else 0.0
        )
        out[stats["tool_name"]] = stats
    return out


# ---------------------------------------------------------------------------
# User-defined schedules
# ---------------------------------------------------------------------------

def insert_schedule(
    name: str,
    trigger_type: str,
    trigger_config: Dict[str, Any],
    action: str,
    action_params: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
) -> int:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO schedules (name, trigger_type, trigger_config, action,"
            " action_params, created_at) VALUES (?,?,?,?,?,?)",
            (
                name,
                trigger_type,
                json.dumps(trigger_config or {}, default=str),
                action,
                json.dumps(action_params or {}, default=str),
                now_iso(),
            ),
        )
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def _row_to_schedule(row: sqlite3.Row) -> Dict[str, Any]:
    item = dict(row)
    for key in ("trigger_config", "action_params"):
        try:
            item[key] = json.loads(item.get(key) or "{}")
        except (ValueError, TypeError):
            item[key] = {}
    item["is_active"] = bool(item.get("is_active"))
    return item


def list_schedules(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM schedules ORDER BY id DESC"
            ).fetchall()
    return [_row_to_schedule(r) for r in rows]


def get_schedule(schedule_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            row = conn.execute(
                "SELECT * FROM schedules WHERE id = ?", (int(schedule_id),)
            ).fetchone()
    return _row_to_schedule(row) if row else None


def delete_schedule(schedule_id: int, db_path: Optional[str] = None) -> bool:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM schedules WHERE id = ?", (int(schedule_id),)
        )
        return cursor.rowcount > 0


def mark_schedule_run(
    schedule_id: int,
    next_run_time: Optional[str] = None,
    db_path: Optional[str] = None,
) -> None:
    with _LOCK, db_session(db_path) as conn:
        conn.execute(
            "UPDATE schedules SET next_run_time = ? WHERE id = ?",
            (next_run_time, int(schedule_id)),
        )


def set_schedule_enabled(
    schedule_id: int,
    enabled: bool,
    db_path: Optional[str] = None,
) -> None:
    with _LOCK, db_session(db_path) as conn:
        conn.execute(
            "UPDATE schedules SET is_active = ? WHERE id = ?",
            (1 if enabled else 0, int(schedule_id)),
        )


# ---------------------------------------------------------------------------
# YouTube scheduled uploads
# ---------------------------------------------------------------------------

def insert_youtube_schedule(
    video_path: str,
    title: str,
    description: str,
    tags: List[str],
    publish_at: str,
    db_path: Optional[str] = None,
) -> int:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO youtube_scheduled (video_path, title, description, tags,"
            " publish_at, created_at) VALUES (?,?,?,?,?,?)",
            (video_path, title, description, json.dumps(tags or []), publish_at, now_iso()),
        )
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def _row_to_youtube(row: sqlite3.Row) -> Dict[str, Any]:
    item = dict(row)
    try:
        item["tags"] = json.loads(item.get("tags") or "[]")
    except (ValueError, TypeError):
        item["tags"] = []
    return item


def list_youtube_schedules(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM youtube_scheduled ORDER BY publish_at ASC"
            ).fetchall()
    return [_row_to_youtube(r) for r in rows]


def update_youtube_schedule(
    schedule_id: int,
    db_path: Optional[str] = None,
    **fields: Any,
) -> None:
    if not fields:
        return
    if "tags" in fields and isinstance(fields["tags"], list):
        fields["tags"] = json.dumps(fields["tags"])
    columns = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [int(schedule_id)]
    with _LOCK, db_session(db_path) as conn:
        conn.execute(f"UPDATE youtube_scheduled SET {columns} WHERE id = ?", values)


def delete_youtube_schedule(schedule_id: int, db_path: Optional[str] = None) -> bool:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM youtube_scheduled WHERE id = ?", (int(schedule_id),)
        )
        return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Benchmarks
# ---------------------------------------------------------------------------

def insert_benchmark(
    name: str,
    results: Dict[str, Any],
    summary: str = "",
    db_path: Optional[str] = None,
) -> int:
    with _LOCK, db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO benchmark_runs (name, results, summary, created_at) VALUES (?,?,?,?)",
            (name, json.dumps(results or {}, default=str), summary, now_iso()),
        )
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def latest_benchmark(db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            row = conn.execute(
                "SELECT * FROM benchmark_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["results"] = json.loads(item.get("results") or "{}")
    except (ValueError, TypeError):
        item["results"] = {}
    return item


def list_benchmarks(limit: int = 20, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM benchmark_runs ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["results"] = json.loads(item.get("results") or "{}")
        except (ValueError, TypeError):
            item["results"] = {}
        out.append(item)
    return out
