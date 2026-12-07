"""Extended SQLite schema and CRUD helpers for AutoPilot Glass OS features."""
from __future__ import annotations

import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_MODEL,
    LLM_PROVIDER_ORDER,
    OLLAMA_MODEL,
    OLLAMA_URL,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
)
from app.database import _LOCK, db_session, now_iso

GLASS_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS events (
        id TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        severity TEXT NOT NULL DEFAULT 'info',
        title TEXT NOT NULL,
        message TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'system',
        task_id TEXT,
        workflow_id TEXT,
        read INTEGER NOT NULL DEFAULT 0,
        archived INTEGER NOT NULL DEFAULT 0,
        metadata TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_events_created ON events (created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS workflows (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1,
        trigger_type TEXT NOT NULL DEFAULT 'manual',
        trigger_config TEXT NOT NULL DEFAULT '{}',
        nodes TEXT NOT NULL DEFAULT '[]',
        edges TEXT NOT NULL DEFAULT '[]',
        last_run_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS workflow_runs (
        id TEXT PRIMARY KEY,
        workflow_id TEXT NOT NULL,
        workflow_name TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        trigger TEXT NOT NULL DEFAULT 'manual',
        node_states TEXT NOT NULL DEFAULT '{}',
        outputs TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        duration_ms INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS schedule_runs (
        id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL,
        job_name TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'completed',
        summary TEXT NOT NULL DEFAULT '',
        error TEXT,
        task_id TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        duration_ms INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS provider_configs (
        name TEXT PRIMARY KEY,
        display_name TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'openai_compat',
        base_url TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1,
        priority INTEGER NOT NULL DEFAULT 100,
        is_custom INTEGER NOT NULL DEFAULT 0,
        api_key TEXT NOT NULL DEFAULT '',
        latency_ms INTEGER NOT NULL DEFAULT 0,
        last_status TEXT NOT NULL DEFAULT 'unknown',
        last_checked_at TEXT,
        requests_count INTEGER NOT NULL DEFAULT 0,
        failures_count INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password_hash TEXT NOT NULL DEFAULT '',
        salt TEXT NOT NULL DEFAULT '',
        email TEXT COLLATE NOCASE,
        google_sub TEXT,
        role TEXT NOT NULL DEFAULT 'user',
        display_name TEXT NOT NULL DEFAULT '',
        disabled INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        last_login_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_users_username ON users (username)",
    """
    CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        revoked INTEGER NOT NULL DEFAULT 0
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id)",
    """
    CREATE TABLE IF NOT EXISTS oauth_states (
        state TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        next_path TEXT NOT NULL DEFAULT '/'
    )
    """,
]


def _dumps(value: Any) -> str:
    return json.dumps(value, default=str)


def _loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


def init_glass_tables(conn: sqlite3.Connection) -> None:
    """Create Glass OS tables inside an open SQLite connection."""
    for ddl in GLASS_SCHEMA:
        conn.execute(ddl)
    # Migrate pre-OAuth databases that predate the email/google_sub columns.
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    except sqlite3.Error:
        existing = set()
    if existing:
        if "email" not in existing:
            conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
        if "google_sub" not in existing:
            conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_users_email ON users (email)")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_google_sub "
            "ON users (google_sub) WHERE google_sub IS NOT NULL"
        )


def _ensure_tables(db_path: Optional[str] = None) -> None:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)


# ---------------------------------------------------------------------------
# Events (Notifications & Activity Feed)
# ---------------------------------------------------------------------------


def insert_event(
    event_type: str,
    title: str,
    message: str = "",
    severity: str = "info",
    source: str = "system",
    task_id: Optional[str] = None,
    workflow_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    event_id: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    eid = event_id or f"evt_{uuid.uuid4().hex[:12]}"
    ts = now_iso()
    meta_dict = dict(metadata or {})
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                """
                INSERT INTO events (
                    id, type, severity, title, message, source,
                    task_id, workflow_id, read, archived, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
                """,
                (
                    eid,
                    event_type,
                    severity,
                    title,
                    message,
                    source,
                    task_id,
                    workflow_id,
                    _dumps(meta_dict),
                    ts,
                ),
            )
    return {
        "id": eid,
        "type": event_type,
        "severity": severity,
        "title": title,
        "message": message,
        "source": source,
        "task_id": task_id,
        "workflow_id": workflow_id,
        "read": False,
        "archived": False,
        "metadata": meta_dict,
        "created_at": ts,
    }


def list_events(
    limit: int = 100,
    unread_only: bool = False,
    event_type: Optional[str] = None,
    include_archived: bool = False,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if not include_archived:
        clauses.append("archived = 0")
    if unread_only:
        clauses.append("read = 0")
    if event_type and event_type != "all":
        clauses.append("type LIKE ?")
        params.append(f"{event_type}%")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(int(limit))
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            rows = conn.execute(
                f"SELECT * FROM events {where} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
    return [
        {
            "id": r["id"],
            "type": r["type"],
            "severity": r["severity"],
            "title": r["title"],
            "message": r["message"],
            "source": r["source"],
            "task_id": r["task_id"],
            "workflow_id": r["workflow_id"],
            "read": bool(r["read"]),
            "archived": bool(r["archived"]),
            "metadata": _loads(r["metadata"], {}),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def get_unread_event_count(db_path: Optional[str] = None) -> int:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM events WHERE read = 0 AND archived = 0"
            ).fetchone()
            return int(row["cnt"]) if row else 0


def mark_events_read(
    ids: Optional[List[str]] = None,
    archive: bool = False,
    db_path: Optional[str] = None,
) -> int:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            if ids:
                placeholders = ",".join("?" for _ in ids)
                if archive:
                    cur = conn.execute(
                        f"UPDATE events SET read = 1, archived = 1 WHERE id IN ({placeholders})",
                        list(ids),
                    )
                else:
                    cur = conn.execute(
                        f"UPDATE events SET read = 1 WHERE id IN ({placeholders})",
                        list(ids),
                    )
            else:
                if archive:
                    cur = conn.execute("UPDATE events SET read = 1, archived = 1 WHERE archived = 0")
                else:
                    cur = conn.execute("UPDATE events SET read = 1 WHERE read = 0")
            return int(cur.rowcount or 0)


# ---------------------------------------------------------------------------
# Provider Configs
# ---------------------------------------------------------------------------


def _default_provider_defs() -> List[Dict[str, Any]]:
    raw_order = LLM_PROVIDER_ORDER if isinstance(LLM_PROVIDER_ORDER, str) else ",".join(LLM_PROVIDER_ORDER)
    order_list = [p.strip().lower() for p in raw_order.split(",") if p.strip()]
    def _prio(name: str, fallback: int) -> int:
        return order_list.index(name) + 1 if name in order_list else fallback

    return [
        {
            "name": "gemini",
            "display_name": "Gemini",
            "kind": "openai_compat",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "model": GEMINI_MODEL,
            "enabled": 1,
            "priority": _prio("gemini", 1),
            "is_custom": 0,
            "api_key": GEMINI_API_KEY or "",
        },
        {
            "name": "groq",
            "display_name": "Groq",
            "kind": "openai_compat",
            "base_url": "https://api.groq.com/openai/v1",
            "model": GROQ_MODEL,
            "enabled": 1,
            "priority": _prio("groq", 2),
            "is_custom": 0,
            "api_key": GROQ_API_KEY or "",
        },
        {
            "name": "openrouter",
            "display_name": "OpenRouter",
            "kind": "openai_compat",
            "base_url": "https://openrouter.ai/api/v1",
            "model": OPENROUTER_MODEL,
            "enabled": 1,
            "priority": _prio("openrouter", 3),
            "is_custom": 0,
            "api_key": OPENROUTER_API_KEY or "",
        },
        {
            "name": "ollama",
            "display_name": "Ollama (Local)",
            "kind": "ollama",
            "base_url": OLLAMA_URL,
            "model": OLLAMA_MODEL,
            "enabled": 1,
            "priority": _prio("ollama", 4),
            "is_custom": 0,
            "api_key": "",
        },
    ]


def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 4:
        return "••••"
    return f"••••{key[-4:]}"


def _row_to_provider(row: sqlite3.Row, include_secret: bool = False) -> Dict[str, Any]:
    raw_key = row["api_key"] or ""
    item: Dict[str, Any] = {
        "name": row["name"],
        "display_name": row["display_name"] or row["name"].title(),
        "kind": row["kind"],
        "base_url": row["base_url"],
        "model": row["model"],
        "enabled": bool(row["enabled"]),
        "priority": int(row["priority"]),
        "is_custom": bool(row["is_custom"]),
        "has_key": bool(raw_key) or row["kind"] == "ollama",
        "masked_key": _mask_key(raw_key),
        "latency_ms": int(row["latency_ms"] or 0),
        "last_status": row["last_status"] or "unknown",
        "last_checked_at": row["last_checked_at"],
        "requests_count": int(row["requests_count"] or 0),
        "failures_count": int(row["failures_count"] or 0),
        "updated_at": row["updated_at"],
    }
    if include_secret:
        item["api_key"] = raw_key
    return item


def seed_default_providers(db_path: Optional[str] = None) -> None:
    ts = now_iso()
    defaults = _default_provider_defs()
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            for item in defaults:
                existing = conn.execute(
                    "SELECT name, api_key FROM provider_configs WHERE name = ?",
                    (item["name"],),
                ).fetchone()
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO provider_configs (
                            name, display_name, kind, base_url, model, enabled, priority,
                            is_custom, api_key, latency_ms, last_status, requests_count,
                            failures_count, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'unknown', 0, 0, ?)
                        """,
                        (
                            item["name"],
                            item["display_name"],
                            item["kind"],
                            item["base_url"],
                            item["model"],
                            item["enabled"],
                            item["priority"],
                            item["is_custom"],
                            item["api_key"],
                            ts,
                        ),
                    )
                elif not existing["api_key"] and item["api_key"]:
                    conn.execute(
                        "UPDATE provider_configs SET api_key = ?, updated_at = ? WHERE name = ?",
                        (item["api_key"], ts, item["name"]),
                    )


def list_provider_configs(
    include_secret: bool = False, db_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    seed_default_providers(db_path)
    with _LOCK:
        with db_session(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM provider_configs ORDER BY priority ASC, name ASC"
            ).fetchall()
    return [_row_to_provider(r, include_secret=include_secret) for r in rows]


def get_provider_config(
    name: str, include_secret: bool = False, db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    seed_default_providers(db_path)
    with _LOCK:
        with db_session(db_path) as conn:
            row = conn.execute(
                "SELECT * FROM provider_configs WHERE name = ?", (name,)
            ).fetchone()
    return _row_to_provider(row, include_secret=include_secret) if row else None


def upsert_provider_config(
    name: str, fields: Dict[str, Any], db_path: Optional[str] = None
) -> Dict[str, Any]:
    seed_default_providers(db_path)
    ts = now_iso()
    clean_name = name.strip().lower()
    with _LOCK:
        with db_session(db_path) as conn:
            existing = conn.execute(
                "SELECT * FROM provider_configs WHERE name = ?", (clean_name,)
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO provider_configs (
                        name, display_name, kind, base_url, model, enabled, priority,
                        is_custom, api_key, latency_ms, last_status, requests_count,
                        failures_count, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'unknown', 0, 0, ?)
                    """,
                    (
                        clean_name,
                        fields.get("display_name") or clean_name.replace("-", " ").title(),
                        fields.get("kind") or ("ollama" if clean_name == "ollama" else "openai_compat"),
                        fields.get("base_url") or "",
                        fields.get("model") or "",
                        1 if fields.get("enabled", True) else 0,
                        int(fields.get("priority", 10)),
                        1 if fields.get("is_custom", True) else 0,
                        fields.get("api_key") or "",
                        ts,
                    ),
                )
            else:
                updates: Dict[str, Any] = {"updated_at": ts}
                for key in ("display_name", "kind", "base_url", "model", "last_status", "last_checked_at"):
                    if key in fields and fields[key] is not None:
                        updates[key] = fields[key]
                if "enabled" in fields and fields["enabled"] is not None:
                    updates["enabled"] = 1 if fields["enabled"] else 0
                if "priority" in fields and fields["priority"] is not None:
                    updates["priority"] = int(fields["priority"])
                if "latency_ms" in fields and fields["latency_ms"] is not None:
                    updates["latency_ms"] = int(fields["latency_ms"])
                if "api_key" in fields and fields["api_key"] is not None:
                    # Empty string explicitly clears; non-empty updates; omitted keeps existing.
                    val = str(fields["api_key"]).strip()
                    if val and not val.startswith("••••"):
                        updates["api_key"] = val
                    elif fields.get("clear_key"):
                        updates["api_key"] = ""
                cols = ", ".join(f"{k} = ?" for k in updates)
                conn.execute(
                    f"UPDATE provider_configs SET {cols} WHERE name = ?",
                    list(updates.values()) + [clean_name],
                )
            row = conn.execute(
                "SELECT * FROM provider_configs WHERE name = ?", (clean_name,)
            ).fetchone()
    return _row_to_provider(row)


def delete_provider_config(name: str, db_path: Optional[str] = None) -> bool:
    clean_name = name.strip().lower()
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            cur = conn.execute(
                "DELETE FROM provider_configs WHERE name = ? AND is_custom = 1",
                (clean_name,),
            )
            return int(cur.rowcount or 0) > 0


def record_provider_metric(
    name: str,
    success: bool,
    latency_ms: int = 0,
    status: Optional[str] = None,
    db_path: Optional[str] = None,
) -> None:
    seed_default_providers(db_path)
    ts = now_iso()
    clean_name = name.strip().lower()
    new_status = status or ("online" if success else "degraded")
    with _LOCK:
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE provider_configs
                SET requests_count = requests_count + 1,
                    failures_count = failures_count + ?,
                    latency_ms = ?,
                    last_status = ?,
                    last_checked_at = ?,
                    updated_at = ?
                WHERE name = ?
                """,
                (0 if success else 1, int(latency_ms), new_status, ts, ts, clean_name),
            )


# ---------------------------------------------------------------------------
# Workflows & Workflow Runs
# ---------------------------------------------------------------------------


def _row_to_workflow(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "enabled": bool(row["enabled"]),
        "trigger_type": row["trigger_type"],
        "trigger_config": _loads(row["trigger_config"], {}),
        "nodes": _loads(row["nodes"], []),
        "edges": _loads(row["edges"], []),
        "last_run_at": row["last_run_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_workflow_run(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "workflow_id": row["workflow_id"],
        "workflow_name": row["workflow_name"],
        "status": row["status"],
        "trigger": row["trigger"],
        "node_states": _loads(row["node_states"], {}),
        "outputs": _loads(row["outputs"], {}),
        "error": row["error"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "duration_ms": int(row["duration_ms"] or 0),
    }


def create_workflow(
    name: str,
    description: str = "",
    enabled: bool = True,
    trigger_type: str = "manual",
    trigger_config: Optional[Dict[str, Any]] = None,
    nodes: Optional[List[Dict[str, Any]]] = None,
    edges: Optional[List[Dict[str, Any]]] = None,
    workflow_id: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    wid = workflow_id or f"wf_{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                """
                INSERT INTO workflows (
                    id, name, description, enabled, trigger_type, trigger_config,
                    nodes, edges, last_run_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    wid,
                    name,
                    description,
                    1 if enabled else 0,
                    trigger_type,
                    _dumps(trigger_config or {}),
                    _dumps(nodes or []),
                    _dumps(edges or []),
                    ts,
                    ts,
                ),
            )
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (wid,)).fetchone()
    return _row_to_workflow(row)


def list_workflows(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            rows = conn.execute("SELECT * FROM workflows ORDER BY updated_at DESC").fetchall()
    return [_row_to_workflow(r) for r in rows]


def get_workflow(workflow_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
    return _row_to_workflow(row) if row else None


def update_workflow(
    workflow_id: str, fields: Dict[str, Any], db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    ts = now_iso()
    updates: Dict[str, Any] = {"updated_at": ts}
    for col in ("name", "description", "trigger_type", "last_run_at"):
        if col in fields and fields[col] is not None:
            updates[col] = fields[col]
    if "enabled" in fields and fields["enabled"] is not None:
        updates["enabled"] = 1 if fields["enabled"] else 0
    for jcol in ("trigger_config", "nodes", "edges"):
        if jcol in fields and fields[jcol] is not None:
            updates[jcol] = _dumps(fields[jcol])
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            cols = ", ".join(f"{k} = ?" for k in updates)
            cur = conn.execute(
                f"UPDATE workflows SET {cols} WHERE id = ?",
                list(updates.values()) + [workflow_id],
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
    return _row_to_workflow(row) if row else None


def delete_workflow(workflow_id: str, db_path: Optional[str] = None) -> bool:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            cur = conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
            return int(cur.rowcount or 0) > 0


def create_workflow_run(
    workflow_id: str,
    workflow_name: str = "",
    trigger: str = "manual",
    run_id: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    rid = run_id or f"wfr_{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    id, workflow_id, workflow_name, status, trigger,
                    node_states, outputs, error, started_at, finished_at, duration_ms
                ) VALUES (?, ?, ?, 'running', ?, '{}', '{}', NULL, ?, NULL, 0)
                """,
                (rid, workflow_id, workflow_name, trigger, ts),
            )
            row = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (rid,)).fetchone()
    return _row_to_workflow_run(row)


def update_workflow_run(
    run_id: str, fields: Dict[str, Any], db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    updates: Dict[str, Any] = {}
    for col in ("status", "error", "finished_at"):
        if col in fields:
            updates[col] = fields[col]
    if "duration_ms" in fields:
        updates["duration_ms"] = int(fields["duration_ms"])
    for jcol in ("node_states", "outputs"):
        if jcol in fields and fields[jcol] is not None:
            updates[jcol] = _dumps(fields[jcol])
    if not updates:
        return get_workflow_run(run_id, db_path)
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            cols = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE workflow_runs SET {cols} WHERE id = ?",
                list(updates.values()) + [run_id],
            )
            row = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    return _row_to_workflow_run(row) if row else None


def get_workflow_run(run_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    return _row_to_workflow_run(row) if row else None


def list_workflow_runs(
    workflow_id: Optional[str] = None, limit: int = 50, db_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            if workflow_id:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs WHERE workflow_id = ? ORDER BY started_at DESC LIMIT ?",
                    (workflow_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs ORDER BY started_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
    return [_row_to_workflow_run(r) for r in rows]


# ---------------------------------------------------------------------------
# Schedule Extensions & Task Delete
# ---------------------------------------------------------------------------


def update_schedule_fields(
    schedule_id: int, fields: Dict[str, Any], db_path: Optional[str] = None
) -> bool:
    updates: Dict[str, Any] = {}
    for col in ("name", "trigger_type", "action", "next_run_time"):
        if col in fields and fields[col] is not None:
            updates[col] = fields[col]
    for jcol in ("trigger_config", "action_params"):
        if jcol in fields and fields[jcol] is not None:
            updates[jcol] = _dumps(fields[jcol])
    if "is_active" in fields and fields["is_active"] is not None:
        updates["is_active"] = 1 if fields["is_active"] else 0
    if not updates:
        return False
    with _LOCK:
        with db_session(db_path) as conn:
            cols = ", ".join(f"{k} = ?" for k in updates)
            cur = conn.execute(
                f"UPDATE schedules SET {cols} WHERE id = ?",
                list(updates.values()) + [int(schedule_id)],
            )
            return int(cur.rowcount or 0) > 0


def insert_schedule_run(
    job_id: str,
    job_name: str = "",
    status: str = "completed",
    summary: str = "",
    error: Optional[str] = None,
    task_id: Optional[str] = None,
    duration_ms: int = 0,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    srid = f"srun_{uuid.uuid4().hex[:10]}"
    ts = now_iso()
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                """
                INSERT INTO schedule_runs (
                    id, job_id, job_name, status, summary, error, task_id,
                    started_at, finished_at, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (srid, str(job_id), job_name, status, summary, error, task_id, ts, ts, int(duration_ms)),
            )
    return {
        "id": srid,
        "job_id": str(job_id),
        "job_name": job_name,
        "status": status,
        "summary": summary,
        "error": error,
        "task_id": task_id,
        "started_at": ts,
        "finished_at": ts,
        "duration_ms": int(duration_ms),
    }


def list_schedule_runs(
    job_id: Optional[str] = None, limit: int = 50, db_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            if job_id is not None:
                rows = conn.execute(
                    "SELECT * FROM schedule_runs WHERE job_id = ? ORDER BY started_at DESC LIMIT ?",
                    (str(job_id), int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM schedule_runs ORDER BY started_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
    return [dict(r) for r in rows]


def delete_task_record(task_id: str, db_path: Optional[str] = None) -> bool:
    with _LOCK:
        with db_session(db_path) as conn:
            conn.execute("DELETE FROM subtasks WHERE task_id = ?", (task_id,))
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return int(cur.rowcount or 0) > 0


# ---------------------------------------------------------------------------
# App Settings & Profile
# ---------------------------------------------------------------------------


def get_app_setting(
    key: str, default: Any = None, db_path: Optional[str] = None
) -> Any:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return default
    return _loads(row["value"], default)


def set_app_setting(
    key: str, value: Any, db_path: Optional[str] = None
) -> Any:
    ts = now_iso()
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, _dumps(value), ts),
            )
    return value


def get_all_app_settings(db_path: Optional[str] = None) -> Dict[str, Any]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    return {r["key"]: _loads(r["value"], {}) for r in rows}


def reset_app_settings(clear_history: bool = False, db_path: Optional[str] = None) -> None:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute("DELETE FROM app_settings")
            if clear_history:
                conn.execute("DELETE FROM subtasks")
                conn.execute("DELETE FROM tasks")
                conn.execute("DELETE FROM events")
                conn.execute("DELETE FROM memory_records")
                conn.execute("DELETE FROM workflow_runs")
                conn.execute("DELETE FROM schedule_runs")


# ---------------------------------------------------------------------------
# Analytics & Insights (Real DB Aggregation)
# ---------------------------------------------------------------------------


_TOOL_FAMILY_MAP = {
    "current_datetime": "system",
    "system_info": "system",
    "read_file": "files",
    "write_file": "files",
    "append_file": "files",
    "list_directory": "files",
    "search_files": "files",
    "delete_file": "files",
    "web_search": "web_search",
    "fetch_webpage": "web_search",
    "browser_navigate": "browser",
    "browser_click": "browser",
    "browser_type": "browser",
    "browser_screenshot": "browser",
    "browser_extract": "browser",
    "browser_evaluate": "browser",
    "n8n_webhook": "n8n",
    "youtube_topic_ideas": "content",
    "x_post_tweet": "social",
    "youtube_upload_video": "social",
}


def _infer_family(tool_name: str) -> str:
    if tool_name in _TOOL_FAMILY_MAP:
        return _TOOL_FAMILY_MAP[tool_name]
    for prefix, fam in (
        ("browser_", "browser"),
        ("x_", "social"),
        ("youtube_", "social"),
        ("instagram_", "social"),
        ("schedule_", "scheduler"),
        ("email_", "comms"),
        ("slack_", "comms"),
        ("n8n", "n8n"),
        ("desktop_", "desktop"),
        ("mouse_", "desktop"),
        ("keyboard_", "desktop"),
        ("screenshot", "desktop"),
        ("web_", "web_search"),
    ):
        if tool_name.startswith(prefix):
            return fam
    return "automation"


def compute_analytics_range(
    range_name: str = "week", db_path: Optional[str] = None
) -> Dict[str, Any]:
    days_map = {"today": 1, "week": 7, "month": 30, "quarter": 90}
    days = days_map.get(range_name, 7)
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).isoformat()

    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            task_rows = conn.execute(
                "SELECT id, status, created_at, finished_at, trace, llm_trace_json FROM tasks"
            ).fetchall()
            tool_rows = conn.execute("SELECT * FROM tool_stats").fetchall()
            mem_row = conn.execute("SELECT COUNT(*) AS cnt FROM memory_records").fetchone()
            wf_row = conn.execute("SELECT COUNT(*) AS cnt FROM workflows").fetchone()
            sched_row = conn.execute("SELECT COUNT(*) AS cnt FROM schedules WHERE is_active = 1").fetchone()

    total_tasks = len(task_rows)
    completed = sum(1 for r in task_rows if r["status"] == "completed")
    failed = sum(1 for r in task_rows if r["status"] == "failed")
    running = sum(1 for r in task_rows if r["status"] in ("running", "pending"))
    cancelled = sum(1 for r in task_rows if r["status"] == "cancelled")

    # Bucket tasks inside window by YYYY-MM-DD (or hour for 'today')
    buckets: Dict[str, Dict[str, Any]] = {}
    if range_name == "today":
        for h in range(24):
            key = f"{h:02d}:00"
            buckets[key] = {"label": key, "total": 0, "completed": 0, "failed": 0, "latency_sum": 0.0, "latency_n": 0}
    else:
        for i in range(days - 1, -1, -1):
            d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
            short_lbl = (now - timedelta(days=i)).strftime("%a") if days <= 7 else (now - timedelta(days=i)).strftime("%b %d")
            buckets[d] = {"date": d, "label": short_lbl, "total": 0, "completed": 0, "failed": 0, "latency_sum": 0.0, "latency_n": 0}

    latencies: List[float] = []
    provider_counts: Dict[str, int] = {}
    window_tasks = 0

    for row in task_rows:
        created = row["created_at"] or ""
        if created >= cutoff:
            window_tasks += 1
        # Compute latency
        dur_ms: Optional[float] = None
        if created and row["finished_at"]:
            try:
                t0 = datetime.fromisoformat(created.replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(str(row["finished_at"]).replace("Z", "+00:00"))
                dur_ms = max(0.0, (t1 - t0).total_seconds() * 1000.0)
                latencies.append(dur_ms)
            except ValueError:
                pass
        # Attribution to bucket
        bkey: Optional[str] = None
        if range_name == "today" and created[:10] == now.strftime("%Y-%m-%d"):
            bkey = f"{created[11:13]}:00" if len(created) >= 13 else None
        elif len(created) >= 10:
            bkey = created[:10]
        if bkey and bkey in buckets:
            b = buckets[bkey]
            b["total"] += 1
            if row["status"] == "completed":
                b["completed"] += 1
            elif row["status"] == "failed":
                b["failed"] += 1
            if dur_ms is not None:
                b["latency_sum"] += dur_ms
                b["latency_n"] += 1

        llm_trace = _loads(row["llm_trace_json"], {})
        prov = llm_trace.get("provider") if isinstance(llm_trace, dict) else None
        if prov:
            provider_counts[prov] = provider_counts.get(prov, 0) + 1

    daily_series = []
    for b in buckets.values():
        avg_b = round(b["latency_sum"] / b["latency_n"], 1) if b["latency_n"] else 0.0
        daily_series.append(
            {
                "label": b["label"],
                "date": b.get("date", b["label"]),
                "total": b["total"],
                "completed": b["completed"],
                "failed": b["failed"],
                "avg_latency_ms": avg_b,
            }
        )

    tool_stats: Dict[str, Any] = {}
    family_totals: Dict[str, Dict[str, Any]] = {}
    for tr in tool_rows:
        tname = tr["tool_name"]
        calls = int(tr["total_calls"] or 0)
        succ = int(tr["successful_calls"] or 0)
        fail = int(tr["failed_calls"] or 0)
        tot_lat = float(tr["total_latency_ms"] or 0.0)
        tool_stats[tname] = {
            "total_calls": calls,
            "successful_calls": succ,
            "failed_calls": fail,
            "total_latency_ms": tot_lat,
            "avg_latency_ms": round(tot_lat / calls, 1) if calls else 0.0,
            "success_rate": round(succ / calls, 4) if calls else 0.0,
        }
        fam = _infer_family(tname)
        bucket = family_totals.setdefault(fam, {"family": fam, "calls": 0, "successful": 0, "failed": 0})
        bucket["calls"] += calls
        bucket["successful"] += succ
        bucket["failed"] += fail

    providers = list_provider_configs(db_path=db_path)
    for p in providers:
        if p["name"] in provider_counts:
            p["task_share"] = provider_counts[p["name"]]
        else:
            p["task_share"] = p["requests_count"]

    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else 0.0
    success_rate = round(completed / total_tasks, 4) if total_tasks else 0.0

    return {
        "range": range_name,
        "total_tasks": total_tasks,
        "window_tasks": window_tasks,
        "completed_tasks": completed,
        "failed_tasks": failed,
        "running_tasks": running,
        "cancelled_tasks": cancelled,
        "success_rate": success_rate,
        "avg_latency_ms": avg_latency,
        "memory_count": int(mem_row["cnt"]) if mem_row else 0,
        "workflows_count": int(wf_row["cnt"]) if wf_row else 0,
        "active_schedules": int(sched_row["cnt"]) if sched_row else 0,
        "tool_stats": tool_stats,
        "tool_families": sorted(family_totals.values(), key=lambda x: x["calls"], reverse=True),
        "daily_series": daily_series,
        "providers": providers,
    }


def compute_insights(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Generate real statistics-backed insights from SQLite records (zero fake numbers)."""
    analytics = compute_analytics_range("week", db_path=db_path)
    insights: List[Dict[str, Any]] = []

    total = analytics["total_tasks"]
    if total == 0:
        insights.append(
            {
                "id": "no-tasks",
                "severity": "info",
                "title": "No tasks executed yet",
                "detail": "Run a task or workflow from Overview or Chat to start collecting latency and success telemetry.",
                "metric": "0 tasks",
            }
        )
    else:
        pct = round(analytics["success_rate"] * 100)
        insights.append(
            {
                "id": "overall-reliability",
                "severity": "success" if pct >= 85 else ("warning" if pct >= 60 else "danger"),
                "title": f"{pct}% overall task completion rate",
                "detail": f"{analytics['completed_tasks']} completed, {analytics['failed_tasks']} failed across {total} logged runs (avg {analytics['avg_latency_ms']} ms).",
                "metric": f"{pct}%",
            }
        )

    tool_items = [
        (name, st)
        for name, st in analytics["tool_stats"].items()
        if st.get("total_calls", 0) > 0
    ]
    if tool_items:
        top_tool, top_st = max(tool_items, key=lambda kv: kv[1]["total_calls"])
        insights.append(
            {
                "id": "most-used-tool",
                "severity": "info",
                "title": f"Top tool: {top_tool}",
                "detail": f"Called {top_st['total_calls']} times with {round(top_st['success_rate'] * 100)}% success and {top_st['avg_latency_ms']} ms avg latency.",
                "metric": f"{top_st['total_calls']} calls",
            }
        )
        failing = [(n, s) for n, s in tool_items if s.get("failed_calls", 0) > 0]
        if failing:
            worst_name, worst_st = max(failing, key=lambda kv: kv[1]["failed_calls"])
            insights.append(
                {
                    "id": "tool-failures",
                    "severity": "warning",
                    "title": f"{worst_name} recorded {worst_st['failed_calls']} failure(s)",
                    "detail": "Inspect its configuration or run a parameter test on the Tools page.",
                    "metric": f"{worst_st['failed_calls']} err",
                }
            )

    degraded = [p for p in analytics["providers"] if p["enabled"] and p["last_status"] in ("degraded", "offline", "error")]
    if degraded:
        names = ", ".join(p["display_name"] for p in degraded)
        insights.append(
            {
                "id": "provider-health",
                "severity": "warning",
                "title": f"Provider warning: {names}",
                "detail": "Run Test Connection on Team/Settings -> Providers to verify credentials and latency.",
                "metric": f"{len(degraded)} degraded",
            }
        )

    return {"insights": insights, "generated_at": now_iso()}


# ---------------------------------------------------------------------------
# Users & Sessions (web login / accounts)
# ---------------------------------------------------------------------------


def count_users(db_path: Optional[str] = None) -> int:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
            return int(row["c"]) if row else 0


def create_user(
    username: str,
    password_hash: str,
    salt: str,
    role: str = "user",
    display_name: str = "",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    uid = f"usr_{uuid.uuid4().hex[:12]}"
    ts = now_iso()
    clean_role = role if role in ("owner", "admin", "user") else "user"
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                """INSERT INTO users (id, username, password_hash, salt, role, display_name, disabled, created_at, last_login_at)
                   VALUES (?, ?, ?, ?, ?, ?, 0, ?, NULL)""",
                (uid, username.strip(), password_hash, salt, clean_role, (display_name or username).strip()[:120], ts),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return _row_to_user(row)


def _row_to_user(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"] if "email" in keys else None,
        "google_sub": row["google_sub"] if "google_sub" in keys else None,
        "has_password": bool(row["password_hash"]) if "password_hash" in keys else False,
        "role": row["role"],
        "display_name": row["display_name"] or row["username"],
        "disabled": bool(row["disabled"]),
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
    }


def get_user_by_email(email: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not email:
        return None
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute(
                "SELECT * FROM users WHERE email = ? COLLATE NOCASE LIMIT 1", (email.strip(),)
            ).fetchone()
    return _row_to_user(row) if row else None


def get_user_by_google_sub(sub: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not sub:
        return None
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute("SELECT * FROM users WHERE google_sub = ? LIMIT 1", (sub,)).fetchone()
    return _row_to_user(row) if row else None


def create_oauth_user(
    username: str,
    email: str,
    google_sub: str,
    role: str = "user",
    display_name: str = "",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    uid = f"usr_{uuid.uuid4().hex[:12]}"
    ts = now_iso()
    clean_role = role if role in ("owner", "admin", "user") else "user"
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                """INSERT INTO users
                   (id, username, password_hash, salt, email, google_sub, role, display_name, disabled, created_at, last_login_at)
                   VALUES (?, ?, '', '', ?, ?, ?, ?, 0, ?, ?)""",
                (
                    uid,
                    username.strip(),
                    (email or "").strip().lower() or None,
                    google_sub,
                    clean_role,
                    (display_name or username).strip()[:120],
                    ts,
                    ts,
                ),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return _row_to_user(row)


def link_google_identity(
    user_id: str, google_sub: str, email: str, db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                "UPDATE users SET google_sub = ?, email = COALESCE(NULLIF(email, ''), ?) WHERE id = ?",
                (google_sub, (email or "").strip().lower() or None, user_id),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _row_to_user(row) if row else None


def create_oauth_state(
    state: str, next_path: str = "/", db_path: Optional[str] = None
) -> None:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                "INSERT INTO oauth_states (state, created_at, next_path) VALUES (?, ?, ?)",
                (state, now_iso(), (next_path or "/")[:300]),
            )


def consume_oauth_state(
    state: str, max_age_seconds: int = 600, db_path: Optional[str] = None
) -> Optional[str]:
    """Validate and delete a pending OAuth state, returning its next path."""
    if not state:
        return None
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute(
                "SELECT created_at, next_path FROM oauth_states WHERE state = ?", (state,)
            ).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
            conn.execute(
                "DELETE FROM oauth_states WHERE created_at < ?",
                (_iso_before(max_age_seconds),),
            )
    age_ok = True
    try:
        from datetime import datetime, timezone

        created = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
        age_ok = (datetime.now(timezone.utc) - created).total_seconds() <= max_age_seconds
    except Exception:
        age_ok = True
    return row["next_path"] if age_ok else None


def _iso_before(seconds: int) -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) - timedelta(seconds=max(seconds * 4, 3600))).isoformat().replace(
        "+00:00", "Z"
    )


def get_user_by_username(username: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username.strip(),)
            ).fetchone()
    if not row:
        return None
    u = _row_to_user(row)
    u["_password_hash"] = row["password_hash"]
    u["_salt"] = row["salt"]
    return u


def get_user_by_id(user_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return None
    u = _row_to_user(row)
    u["_password_hash"] = row["password_hash"]
    u["_salt"] = row["salt"]
    return u


def list_users(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            rows = conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
    return [_row_to_user(r) for r in rows]


def update_user(user_id: str, fields: Dict[str, Any], db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    updates: Dict[str, Any] = {}
    if "display_name" in fields and fields["display_name"] is not None:
        updates["display_name"] = str(fields["display_name"])[:120]
    if "role" in fields and fields["role"] in ("owner", "admin", "user"):
        updates["role"] = fields["role"]
    if "disabled" in fields and fields["disabled"] is not None:
        updates["disabled"] = 1 if fields["disabled"] else 0
    if "password_hash" in fields and fields["password_hash"] is not None:
        updates["password_hash"] = fields["password_hash"]
    if "salt" in fields and fields["salt"] is not None:
        updates["salt"] = fields["salt"]
    if "last_login_at" in fields:
        updates["last_login_at"] = fields["last_login_at"]
    if not updates:
        return get_user_by_id(user_id, db_path=db_path)
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            cols = ", ".join(f"{k} = ?" for k in updates)
            cur = conn.execute(
                f"UPDATE users SET {cols} WHERE id = ?", list(updates.values()) + [user_id]
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _row_to_user(row) if row else None


def delete_user(user_id: str, db_path: Optional[str] = None) -> bool:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            return int(cur.rowcount or 0) > 0


def create_session(user_id: str, db_path: Optional[str] = None, ttl_days: int = 30) -> str:
    token = secrets.token_urlsafe(40)
    ts = now_iso()
    from datetime import datetime, timedelta, timezone
    expires = (datetime.now(timezone.utc) + timedelta(days=ttl_days)).isoformat().replace("+00:00", "Z")
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at, expires_at, revoked) VALUES (?, ?, ?, ?, 0)",
                (token, user_id, ts, expires),
            )
    return token


def get_session_user(token: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute(
                """SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
                   WHERE s.token = ? AND s.revoked = 0""",
                (token,),
            ).fetchone()
    if not row:
        return None
    from datetime import datetime, timezone
    # check expiry
    try:
        exp = datetime.fromisoformat(str(row["expires_at"] if "expires_at" in row.keys() else "").replace("Z", "+00:00"))
    except Exception:
        exp = None
    # sessions row expiry stored separately; re-fetch
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            srow = conn.execute("SELECT expires_at, revoked FROM sessions WHERE token = ?", (token,)).fetchone()
    if not srow or srow["revoked"]:
        return None
    try:
        exp = datetime.fromisoformat(str(srow["expires_at"]).replace("Z", "+00:00"))
        if exp < datetime.now(timezone.utc):
            return None
    except Exception:
        pass
    u = _row_to_user(row)
    u["_password_hash"] = row["password_hash"]
    u["_salt"] = row["salt"]
    if u["disabled"]:
        return None
    return u


def revoke_session(token: str, db_path: Optional[str] = None) -> bool:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            cur = conn.execute("UPDATE sessions SET revoked = 1 WHERE token = ?", (token,))
            return int(cur.rowcount or 0) > 0


def count_owners(db_path: Optional[str] = None) -> int:
    with _LOCK:
        with db_session(db_path) as conn:
            init_glass_tables(conn)
            row = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'owner'").fetchone()
            return int(row["c"]) if row else 0
