"""Topological workflow DAG runner supporting Trigger, Tool, LLM, Condition, Loop, HTTP & n8n."""
from __future__ import annotations

import json
import re
import threading
import time
from collections import defaultdict, deque
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.database import now_iso, record_tool_call
from app.database_glass import (
    create_workflow_run,
    update_workflow,
    update_workflow_run,
)
from app.llm.providers import trigger_n8n
from app.services.chat_sanitizer import sanitize_chat_answer
from app.services.events import event_bus
from app.services.provider_service import build_router_from_db
from app.services.task_control import cancellation_registry

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.\-]+)\s*\}\}")


def _lookup_path(context: Dict[str, Any], path: str) -> Any:
    parts = [p for p in path.split(".") if p]
    cur: Any = context
    for part in parts:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def resolve_templates(value: Any, context: Dict[str, Any]) -> Any:
    """Resolve {{node.output.field}} placeholders recursively without eval."""
    if isinstance(value, str):
        full_match = _VAR_RE.fullmatch(value.strip())
        if full_match:
            resolved = _lookup_path(context, full_match.group(1))
            return resolved if resolved is not None else value

        def _repl(m: re.Match[str]) -> str:
            val = _lookup_path(context, m.group(1))
            if val is None:
                return m.group(0)
            if isinstance(val, (dict, list)):
                return json.dumps(val, default=str)
            return str(val)

        return _VAR_RE.sub(_repl, value)
    if isinstance(value, list):
        return [resolve_templates(v, context) for v in value]
    if isinstance(value, dict):
        return {k: resolve_templates(v, context) for k, v in value.items()}
    return value


def topological_sort_nodes(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
) -> List[str]:
    """Return node IDs in topological execution order; raise ValueError on cycles."""
    ids = [str(n["id"]) for n in nodes if "id" in n]
    id_set = set(ids)
    indeg: Dict[str, int] = {nid: 0 for nid in ids}
    adj: Dict[str, List[str]] = defaultdict(list)

    for e in edges:
        src = str(e.get("source") or "")
        dst = str(e.get("target") or "")
        if src in id_set and dst in id_set and src != dst:
            adj[src].append(dst)
            indeg[dst] += 1

    queue: deque[str] = deque([nid for nid in ids if indeg[nid] == 0])
    order: List[str] = []
    while queue:
        cur = queue.popleft()
        order.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)

    if len(order) != len(ids):
        raise ValueError("Workflow contains a cycle — remove circular connections before saving or running.")
    return order


def _eval_condition(cfg: Dict[str, Any], context: Dict[str, Any]) -> bool:
    left_raw = cfg.get("left") or cfg.get("field") or cfg.get("expression") or ""
    left = resolve_templates(left_raw, context)
    op = str(cfg.get("operator") or "truthy").lower()
    right = resolve_templates(cfg.get("right", ""), context)

    if op == "truthy":
        return bool(left) and str(left).lower() not in ("false", "0", "none", "null")
    if op == "falsy":
        return not bool(left) or str(left).lower() in ("false", "0", "none", "null")
    if op == "equals":
        return str(left) == str(right)
    if op == "not_equals":
        return str(left) != str(right)
    if op == "contains":
        return str(right).lower() in str(left).lower()
    if op in ("gt", "lt"):
        try:
            a, b = float(left), float(right)
            return a > b if op == "gt" else a < b
        except (ValueError, TypeError):
            return False
    return bool(left)


def execute_workflow_sync(
    workflow: Dict[str, Any],
    registry: Any,
    trigger: str = "manual",
    inputs: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
    emit_ws: Optional[Callable[[str, Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Execute a workflow DAG synchronously (safe inside FastAPI threadpool / scheduler)."""
    nodes = workflow.get("nodes") or []
    edges = workflow.get("edges") or []
    order = topological_sort_nodes(nodes, edges)
    node_map = {str(n["id"]): n for n in nodes if "id" in n}

    run = create_workflow_run(
        workflow_id=workflow["id"],
        workflow_name=workflow.get("name") or "",
        trigger=trigger,
        db_path=db_path,
    )
    run_id = run["id"]
    cancel_ev = cancellation_registry.register(run_id)
    t_start = time.perf_counter()

    node_states: Dict[str, str] = {nid: "pending" for nid in order}
    outputs: Dict[str, Any] = {}
    context: Dict[str, Any] = {"trigger": inputs or {}, "input": inputs or {}}
    skipped_nodes: set[str] = set()

    incoming_edges: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in edges:
        if e.get("target"):
            incoming_edges[str(e["target"])].append(e)

    def _push_ws(payload: Dict[str, Any]) -> None:
        if emit_ws:
            try:
                emit_ws(run_id, payload)
            except Exception:
                pass

    event_bus.emit(
        "workflow.started",
        f"Workflow started: {workflow.get('name')}",
        message=f"Trigger: {trigger}",
        severity="info",
        source="workflow",
        workflow_id=workflow["id"],
        metadata={"run_id": run_id},
        db_path=db_path,
    )

    try:
        for nid in order:
            if cancel_ev.is_set():
                raise RuntimeError("Workflow run cancelled by user")

            # Determine if all incoming conditional branches skipped this node
            inc = incoming_edges.get(nid, [])
            if inc:
                any_active = False
                for e in inc:
                    src = str(e.get("source"))
                    if src in skipped_nodes:
                        continue
                    handle = str(e.get("sourceHandle") or "").lower()
                    if handle in ("true", "false"):
                        branch_val = str((outputs.get(src) or {}).get("branch", "")).lower()
                        if branch_val == handle:
                            any_active = True
                    else:
                        any_active = True
                if not any_active:
                    skipped_nodes.add(nid)
                    node_states[nid] = "skipped"
                    _push_ws({"type": "node_update", "run_id": run_id, "node_id": nid, "status": "skipped"})
                    continue

            node = node_map[nid]
            data = node.get("data") or {}
            ntype = str(data.get("nodeType") or node.get("type") or "tool").lower()
            cfg = data.get("config") or data
            node_states[nid] = "running"
            _push_ws({"type": "node_update", "run_id": run_id, "node_id": nid, "status": "running"})

            n_t0 = time.perf_counter()
            if ntype == "trigger":
                result: Any = {"trigger": trigger, "payload": inputs or {}, "timestamp": now_iso()}
            elif ntype == "tool":
                tool_name = str(cfg.get("tool") or cfg.get("toolName") or "").strip()
                tool = registry.get_tool(tool_name)
                if tool is None:
                    raise ValueError(f"Unknown tool '{tool_name}' on node '{nid}'")
                params = resolve_templates(cfg.get("params") or {}, context)
                validated = tool.validate_inputs(params if isinstance(params, dict) else {})
                try:
                    result = tool.execute(validated)
                    lat = (time.perf_counter() - n_t0) * 1000.0
                    record_tool_call(tool_name, True, lat, db_path=db_path)
                except Exception as exc:
                    lat = (time.perf_counter() - n_t0) * 1000.0
                    record_tool_call(tool_name, False, lat, db_path=db_path)
                    raise
            elif ntype in ("llm", "llm_prompt"):
                prompt = str(resolve_templates(cfg.get("prompt") or "", context))
                sys_prompt = str(cfg.get("systemPrompt") or "Respond concisely in Markdown.")
                router = build_router_from_db(db_path=db_path)
                llm_res = router.chat(
                    [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": prompt or "Summarize workflow inputs."},
                    ]
                )
                clean, _ = sanitize_chat_answer(llm_res.get("content") or "")
                result = {
                    "answer": clean,
                    "provider": llm_res.get("provider"),
                    "model": llm_res.get("model"),
                }
            elif ntype == "condition":
                matched = _eval_condition(cfg, context)
                result = {"matched": matched, "branch": "true" if matched else "false"}
            elif ntype == "loop":
                items_raw = resolve_templates(cfg.get("items") or [], context)
                if isinstance(items_raw, str):
                    try:
                        items_raw = json.loads(items_raw)
                    except ValueError:
                        items_raw = [s.strip() for s in items_raw.split(",") if s.strip()]
                if not isinstance(items_raw, list):
                    items_raw = [items_raw] if items_raw is not None else []
                loop_items = items_raw[:25]
                sub_tool = str(cfg.get("tool") or "").strip()
                sub_results = []
                for idx, item in enumerate(loop_items):
                    if cancel_ev.is_set():
                        raise RuntimeError("Workflow run cancelled by user")
                    if sub_tool and registry.get_tool(sub_tool):
                        t = registry.get_tool(sub_tool)
                        p = resolve_templates(cfg.get("params") or {}, {**context, "item": item, "index": idx})
                        sub_results.append(t.execute(t.validate_inputs(p if isinstance(p, dict) else {})))
                    else:
                        sub_results.append(item)
                result = {"count": len(sub_results), "results": sub_results}
            elif ntype == "http_request":
                url = str(resolve_templates(cfg.get("url") or "", context)).strip()
                method = str(cfg.get("method") or "GET").upper()
                if not url:
                    raise ValueError(f"HTTP Request node '{nid}' requires a URL")
                headers = resolve_templates(cfg.get("headers") or {}, context)
                body = resolve_templates(cfg.get("body"), context)
                with httpx.Client(timeout=20) as client:
                    resp = client.request(
                        method,
                        url,
                        headers=headers if isinstance(headers, dict) else None,
                        json=body if isinstance(body, (dict, list)) else None,
                    )
                try:
                    parsed_body = resp.json()
                except ValueError:
                    parsed_body = resp.text[:2000]
                result = {"status_code": resp.status_code, "ok": resp.status_code < 400, "body": parsed_body}
                if not result["ok"]:
                    raise RuntimeError(f"HTTP {resp.status_code} from {url}")
            elif ntype == "n8n_webhook":
                wh_path = str(resolve_templates(cfg.get("webhook_path") or "", context)).strip()
                wh_payload = resolve_templates(cfg.get("payload") or {}, context)
                result = trigger_n8n(wh_path, wh_payload if isinstance(wh_payload, dict) else {"value": wh_payload})
            else:
                result = {"message": f"Executed {ntype}", "config": resolve_templates(cfg, context)}

            outputs[nid] = result
            context[nid] = {"output": result, **(result if isinstance(result, dict) else {})}
            node_states[nid] = "completed"
            _push_ws(
                {
                    "type": "node_update",
                    "run_id": run_id,
                    "node_id": nid,
                    "status": "completed",
                    "output": result,
                }
            )
            update_workflow_run(run_id, {"node_states": node_states, "outputs": outputs}, db_path=db_path)

        dur_ms = int((time.perf_counter() - t_start) * 1000)
        done = update_workflow_run(
            run_id,
            {
                "status": "completed",
                "node_states": node_states,
                "outputs": outputs,
                "finished_at": now_iso(),
                "duration_ms": dur_ms,
            },
            db_path=db_path,
        )
        update_workflow(workflow["id"], {"last_run_at": now_iso()}, db_path=db_path)
        _push_ws({"type": "run_complete", "run_id": run_id, "status": "completed", "duration_ms": dur_ms})
        event_bus.emit(
            "workflow.completed",
            f"Workflow finished: {workflow.get('name')}",
            message=f"Completed {len(order)} nodes in {dur_ms} ms",
            severity="success",
            source="workflow",
            workflow_id=workflow["id"],
            metadata={"run_id": run_id, "duration_ms": dur_ms},
            db_path=db_path,
        )
        return done or run
    except Exception as exc:
        dur_ms = int((time.perf_counter() - t_start) * 1000)
        status = "cancelled" if cancel_ev.is_set() else "failed"
        for k, v in list(node_states.items()):
            if v == "running":
                node_states[k] = status
        failed = update_workflow_run(
            run_id,
            {
                "status": status,
                "node_states": node_states,
                "outputs": outputs,
                "error": str(exc),
                "finished_at": now_iso(),
                "duration_ms": dur_ms,
            },
            db_path=db_path,
        )
        _push_ws({"type": "run_complete", "run_id": run_id, "status": status, "error": str(exc)})
        event_bus.emit(
            "workflow.failed",
            f"Workflow {status}: {workflow.get('name')}",
            message=str(exc)[:220],
            severity="error",
            source="workflow",
            workflow_id=workflow["id"],
            metadata={"run_id": run_id},
            db_path=db_path,
        )
        return failed or run
    finally:
        cancellation_registry.unregister(run_id)
