"""AutoPilot orchestration engine — LLM tool-calling loop with DAG fallback."""
from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Union

from app.agent.failure_handler import FailureHandler
from app.agent.interpreter import LLMInterpreter
from app.agent.planner import DagTaskPlanner
from app.agent.tool_selector import DynamicToolSelector
from app.config import DATABASE_PATH, OLLAMA_MAX_ITERATIONS, OLLAMA_MODEL
from app.database import init_db, insert_task, record_tool_call, update_task
from app.llm.client import OllamaClient
from app.llm.loop import LlmTrace, ToolCallingLoop
from app.llm.providers import LLMRouter, is_task
from app.memory.memory_manager import MemoryManager
from app.models.schemas import (
    DagEdge,
    ExecuteTaskRequest,
    ExecutionDag,
    SubtaskNode,
    SubtaskSpec,
    TaskResult,
    TraceEvent,
)
from app.services.chat_sanitizer import sanitize_chat_answer
from app.services.events import event_bus
from app.services.provider_service import build_router_from_db
from app.services.task_control import cancellation_registry
from app.tools.registry import ToolRegistry

# Mapping from high-level uppercase intents to lowercase registry intent tags
_INTENT_ALIASES: Dict[str, List[str]] = {
    "SEARCH": ["SEARCH", "WEB_SEARCH", "search", "web_search", "research"],
    "WEB_SEARCH": ["WEB_SEARCH", "SEARCH", "web_search", "search"],
    "BROWSER_NAV": ["browser", "navigate", "web"],
    "DESKTOP_OP": ["desktop", "gui", "launch"],
    "FILE_READ": ["files", "file_read", "read"],
    "FILE_WRITE": ["files", "file_write", "write"],
    "EXCEL_READ": ["excel", "files", "spreadsheet"],
    "EXCEL_WRITE": ["excel", "files", "spreadsheet"],
    "PDF_READ": ["pdf", "files"],
    "DOCX_WRITE": ["docx", "files"],
    "EMAIL_SEND": ["email", "gmail", "send", "comms"],
    "CALENDAR_EVENT": ["calendar", "event", "schedule", "comms"],
    "YOUTUBE_UPLOAD": ["youtube", "social", "upload"],
    "INSTAGRAM_POST": ["instagram", "social", "post"],
    "X_POST": ["twitter", "x", "social", "tweet"],
    "SCHEDULE_CREATE": ["schedule", "scheduler", "cron"],
    "YOUTUBE_IDEAS": ["YOUTUBE_IDEAS", "CONTENT_IDEAS", "youtube", "content"],
    "CONTENT_IDEAS": ["CONTENT_IDEAS", "YOUTUBE_IDEAS", "content"],
    "SYSTEM_INFO": ["system", "utility"],
    "DATETIME_OP": ["time", "datetime", "schedule"],
    "ANSWER": ["ANSWER", "QA", "answer", "question"],
    "QA": ["QA", "ANSWER", "question", "answer"],
    "LLM_REASON": ["ANSWER", "QA", "answer"],
}


class TaskExecutionResponse(TaskResult):
    """Extended TaskResult carrying the structured LLM trace."""

    llm_trace: Optional[Dict[str, Any]] = None
    tool_calls_count: int = 0


def _trace_to_dict(llm_trace: LlmTrace) -> Dict[str, Any]:
    return {
        "task_id": llm_trace.task_id,
        "model": llm_trace.model,
        "iterations": llm_trace.iterations,
        "tool_calls": [
            {
                "tool_name": tc.tool_name,
                "arguments": tc.arguments,
                "result": tc.result,
                "error": tc.error,
                "latency_ms": tc.latency_ms,
            }
            for tc in llm_trace.tool_calls
        ],
        "final_answer": llm_trace.final_answer,
        "thinking_snippets": llm_trace.thinking_snippets,
    }


def _dag_from_llm_trace(llm_trace: LlmTrace, interpreter: LLMInterpreter, query: str) -> ExecutionDag:
    """Build a linear/parallel DAG representation from the LLM's tool calls."""
    if not llm_trace.tool_calls:
        return ExecutionDag()

    interp = interpreter.interpret(query, llm_trace=llm_trace)
    nodes: List[SubtaskNode] = []
    edges: List[DagEdge] = []
    levels: List[List[str]] = []

    for idx, (tc, spec) in enumerate(zip(llm_trace.tool_calls, interp.subtask_specs)):
        nid = f"llm_{idx + 1}"
        deps = [nodes[-1].node_id] if nodes else []
        node = SubtaskNode(
            node_id=nid,
            intent=spec.get("intent", "ANSWER"),
            description=f"LLM tool call: {tc.tool_name}",
            params=tc.arguments or {},
            depends_on=deps,
            tool=tc.tool_name,
        )
        if deps:
            edges.append(DagEdge(source=deps[0], target=nid))
        nodes.append(node)
        levels.append([nid])

    return ExecutionDag(nodes=nodes, edges=edges, parallel_levels=levels)


class AutoPilotOrchestrator:
    """Drives AutoPilot task execution via Ollama tool-calling or DAG fallback."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        registry: Optional[ToolRegistry] = None,
        max_retries: int = 2,
        max_llm_iterations: int = OLLAMA_MAX_ITERATIONS,
    ) -> None:
        self.db_path = db_path or DATABASE_PATH
        init_db(self.db_path)

        if registry is None:
            registry = ToolRegistry().register_defaults()
        self.registry = registry

        self.ollama_client = OllamaClient()
        self.llm_router = LLMRouter(ollama_client=self.ollama_client)
        self.tool_loop = ToolCallingLoop(
            client=self.ollama_client,
            registry=self.registry,
            max_iterations=max_llm_iterations,
            router=self.llm_router,
        )
        self.interpreter = LLMInterpreter()
        self.planner = DagTaskPlanner()
        self.tool_selector = DynamicToolSelector(self.registry)
        self.memory = MemoryManager(db_path=self.db_path)
        self.failure_handler = FailureHandler(max_retries=max_retries)

    # ------------------------------------------------------------------
    # Public execution entry-point
    # ------------------------------------------------------------------

    def execute_task(
        self,
        request: Union[ExecuteTaskRequest, Dict[str, Any], str],
        task_id: Optional[str] = None,
        emit_ws: Optional[Callable[[Dict[str, Any]], None]] = None,
        skip_insert: bool = False,
    ) -> TaskExecutionResponse:
        """Execute a user request using LLM tool-calling or deterministic DAG fallback."""
        if isinstance(request, str):
            query = request
            model = OLLAMA_MODEL
            max_iter = self.tool_loop.max_iterations
        elif isinstance(request, dict):
            query = request.get("request") or request.get("query") or ""
            model = request.get("model") or OLLAMA_MODEL
            max_iter = int(request.get("max_iterations") or self.tool_loop.max_iterations)
        else:
            query = request.request
            model = getattr(request, "model", None) or OLLAMA_MODEL
            max_iter = request.max_iterations or self.tool_loop.max_iterations

        task_id = task_id or uuid.uuid4().hex
        created_at = datetime.now(timezone.utc)
        if not skip_insert:
            insert_task(task_id, query, db_path=self.db_path)

        # Refresh DB-backed router unless a caller/test replaced self.llm_router
        active_router = self.llm_router
        if type(self.llm_router) is LLMRouter:
            active_router = build_router_from_db(
                ollama_client=self.ollama_client,
                db_path=self.db_path,
            )
            self.tool_loop.router = active_router

        cancel_ev = cancellation_registry.register(task_id)
        mode = "task" if is_task(query) else "chat"
        trace_events: List[TraceEvent] = []
        llm_trace_dict: Optional[Dict[str, Any]] = None
        tool_calls_count = 0
        dag = ExecutionDag()
        answer = ""
        error: Optional[str] = None
        status = "completed"

        def _push(ev_payload: Dict[str, Any]) -> None:
            if emit_ws:
                try:
                    emit_ws({"task_id": task_id, **ev_payload})
                except Exception:
                    pass

        _push({"event": "started", "mode": mode, "request": query})
        event_bus.emit(
            "task.started",
            f"Started {mode}: {query[:64]}",
            message=query,
            severity="info",
            source=mode,
            task_id=task_id,
            db_path=self.db_path,
        )

        try:
            if cancel_ev.is_set():
                raise InterruptedError("Cancelled before execution")

            if active_router.has_cloud_provider() or self.ollama_client.is_alive():
                # --- Primary Path: Multi-Provider LLM Tool-Calling Loop ----
                orig_max = self.tool_loop.max_iterations
                self.tool_loop.max_iterations = max_iter
                try:
                    llm_trace = self.tool_loop.run(query, model=model)
                finally:
                    self.tool_loop.max_iterations = orig_max

                if cancel_ev.is_set():
                    raise InterruptedError("Cancelled during execution")

                llm_trace_dict = _trace_to_dict(llm_trace)
                llm_trace_dict["mode"] = mode
                if hasattr(active_router, "last_failover_chain") and active_router.last_failover_chain:
                    llm_trace_dict["failovers"] = list(active_router.last_failover_chain)
                tool_calls_count = llm_trace.tool_calls_count
                dag = _dag_from_llm_trace(llm_trace, self.interpreter, query)
                answer = llm_trace.final_answer or ""

                # Convert LLM trace into TraceEvents
                for idx, snippet in enumerate(llm_trace.thinking_snippets):
                    ev = TraceEvent(step=idx + 1, kind="llm", message=snippet)
                    trace_events.append(ev)
                    _push({"event": "trace", "data": ev.model_dump()})
                for idx, tc in enumerate(llm_trace.tool_calls):
                    ev = TraceEvent(
                        step=idx + 1,
                        kind="tool" if tc.ok else "error",
                        message=f"{tc.tool_name}: {'ok' if tc.ok else tc.error}",
                        tool=tc.tool_name,
                        args=tc.arguments,
                        result=tc.result if tc.ok else tc.error,
                        duration_ms=tc.latency_ms,
                    )
                    trace_events.append(ev)
                    _push({"event": "trace", "data": ev.model_dump()})
                    self.memory.record_execution(
                        query=query,
                        tool_name=tc.tool_name,
                        success=tc.ok,
                        result_summary=str(tc.result if tc.ok else tc.error)[:300],
                        latency_ms=tc.latency_ms,
                    )

                if not answer and not llm_trace.tool_calls:
                    if not is_task(query):
                        answer = (
                            "Hi! I'm AutoPilot. Ask me to search the web, inspect files/Excel/PDFs, "
                            "browse websites, control desktop apps, generate YouTube ideas, or schedule workflows."
                        )
                    else:
                        fb_answer, fb_dag, fb_events, fb_error = self._run_deterministic_fallback(query)
                        if fb_answer or fb_dag.nodes:
                            answer = fb_answer
                            dag = fb_dag
                            trace_events.extend(fb_events)
                            tool_calls_count = sum(1 for ev in fb_events if ev.kind == "tool")
                            if fb_error and not answer:
                                status = "failed"
                                error = fb_error
                        else:
                            status = "failed"
                            error = "LLM did not return an answer or tool calls."
                elif not answer and llm_trace.tool_calls:
                    last = llm_trace.tool_calls[-1]
                    answer = str(last.result or last.error or "Task executed.")
            else:
                # --- Fallback Path: Deterministic DAG ----------------------
                answer, dag, trace_events, error = self._run_deterministic_fallback(query)
                tool_calls_count = sum(1 for ev in trace_events if ev.kind == "tool")
                if error and not answer:
                    status = "failed"
                llm_trace_dict = {
                    "mode": mode,
                    "provider": "deterministic",
                    "model": "dag-fallback",
                    "failovers": getattr(active_router, "last_failover_chain", []),
                }

        except InterruptedError as exc:
            status = "cancelled"
            error = str(exc)
            answer = "Task cancelled by user."
            trace_events.append(TraceEvent(step=len(trace_events) + 1, kind="error", message=answer))
        except Exception as exc:  # pragma: no cover - defensive
            status = "failed"
            error = f"{type(exc).__name__}: {exc}"
            trace_events.append(TraceEvent(step=len(trace_events) + 1, kind="error", message=error))
        finally:
            cancellation_registry.unregister(task_id)

        # Strip raw tool-call JSON / <think> blocks so conversational answers stay clean Markdown
        if status != "failed":
            clean_answer, extra_think = sanitize_chat_answer(
                answer,
                {"steps": [ev.model_dump() for ev in trace_events]},
            )
            answer = clean_answer
            for th in extra_think:
                trace_events.append(TraceEvent(step=len(trace_events) + 1, kind="llm", message=th))

        finished_at = datetime.now(timezone.utc)
        trace_events.append(
            TraceEvent(
                step=len(trace_events) + 1,
                kind="result" if status == "completed" else "error",
                message=answer or error or "",
            )
        )

        # Persist final task state
        update_task(
            task_id,
            db_path=self.db_path,
            status=status,
            answer=answer,
            error=error or "",
            dag=dag.model_dump(),
            trace=[ev.model_dump() for ev in trace_events],
            llm_trace_json=llm_trace_dict,
            tool_calls_count=tool_calls_count,
            final_llm_answer=answer,
            finished_at=finished_at.isoformat().replace("+00:00", "Z"),
        )

        if status == "completed":
            event_bus.emit(
                "task.completed",
                f"Completed {mode}: {query[:64]}",
                message=answer[:200],
                severity="success",
                source=mode,
                task_id=task_id,
                db_path=self.db_path,
            )
        elif status == "cancelled":
            event_bus.emit(
                "task.cancelled",
                f"Cancelled {mode}: {query[:64]}",
                message=error or "Cancelled",
                severity="warning",
                source=mode,
                task_id=task_id,
                db_path=self.db_path,
            )
        else:
            event_bus.emit(
                "task.failed",
                f"Failed {mode}: {query[:64]}",
                message=(error or "Task failed")[:200],
                severity="error",
                source=mode,
                task_id=task_id,
                db_path=self.db_path,
            )

        _push(
            {
                "event": status,
                "status": status,
                "answer": answer,
                "error": error,
                "trace": [ev.model_dump() for ev in trace_events],
                "dag": dag.model_dump(),
                "llm_trace": llm_trace_dict,
                "tool_calls_count": tool_calls_count,
            }
        )

        return TaskExecutionResponse(
            task_id=task_id,
            status=status,
            request=query,
            answer=answer,
            dag=dag,
            trace=trace_events,
            error=error,
            created_at=created_at,
            finished_at=finished_at,
            llm_trace=llm_trace_dict,
            tool_calls_count=tool_calls_count,
        )

    # ------------------------------------------------------------------
    # Deterministic Fallback
    # ------------------------------------------------------------------

    def _select_tool_for_intent(self, intent: str, priors: Dict[str, float], stats: Dict[str, Any]):
        """Try exact intent then aliases."""
        tool = self.tool_selector.select(intent, stats_by_tool=stats, priors=priors)
        if tool is not None:
            return tool
        for alias in _INTENT_ALIASES.get(intent, []):
            tool = self.tool_selector.select(alias, stats_by_tool=stats, priors=priors)
            if tool is not None:
                return tool
        return None

    def _run_deterministic_fallback(
        self, query: str
    ) -> tuple[str, ExecutionDag, List[TraceEvent], Optional[str]]:
        interp = self.interpreter.interpret(query, llm_trace=None)
        specs = [
            SubtaskSpec(
                intent=s["intent"],
                description=s.get("description", ""),
                tool=s.get("tool"),
                params=s.get("params", {}),
                depends_on_previous=bool(s.get("depends_on_previous", False)),
            )
            for s in interp.subtask_specs
        ]
        dag = self.planner.build_plan(specs)
        trace_events: List[TraceEvent] = [
            TraceEvent(
                step=1,
                kind="plan",
                message=f"Ollama offline — deterministic DAG fallback ({len(dag.nodes)} node(s))",
            )
        ]

        priors = self.memory.compute_tool_priors(query)
        stats = self.memory.get_tool_stats()
        node_map = {n.node_id: n for n in dag.nodes}
        outputs: Dict[str, Any] = {}
        errors: List[str] = []

        for level_idx, level_ids in enumerate(dag.parallel_levels):
            with ThreadPoolExecutor(max_workers=max(1, len(level_ids))) as pool:
                futures = {}
                for nid in level_ids:
                    node = node_map[nid]
                    tool = (
                        self.registry.get_tool(node.tool)
                        if node.tool
                        else self._select_tool_for_intent(node.intent, priors, stats)
                    )
                    if tool is not None:
                        node.tool = tool.name
                    futures[pool.submit(self._execute_node_with_recovery, node, tool, query)] = node

                for fut in as_completed(futures):
                    node = futures[fut]
                    res, err, latency_ms = fut.result()
                    if err is None:
                        outputs[node.node_id] = res
                        trace_events.append(
                            TraceEvent(
                                step=level_idx + 2,
                                kind="tool",
                                message=f"{node.tool}: ok",
                                tool=node.tool,
                                args=node.params,
                                result=res,
                                duration_ms=latency_ms,
                            )
                        )
                        if node.tool:
                            self.memory.record_execution(
                                query=query,
                                tool_name=node.tool,
                                success=True,
                                result_summary=str(res)[:300],
                                intent=node.intent,
                                latency_ms=latency_ms,
                            )
                    else:
                        errors.append(err)
                        trace_events.append(
                            TraceEvent(
                                step=level_idx + 2,
                                kind="error",
                                message=err,
                                tool=node.tool,
                                args=node.params,
                                result=err,
                                duration_ms=latency_ms,
                            )
                        )
                        if node.tool:
                            self.memory.record_execution(
                                query=query,
                                tool_name=node.tool,
                                success=False,
                                result_summary=err[:300],
                                intent=node.intent,
                                latency_ms=latency_ms,
                            )

        if outputs:
            last_out = list(outputs.values())[-1]
            if isinstance(last_out, dict):
                answer = (
                    last_out.get("answer")
                    or last_out.get("summary")
                    or last_out.get("message")
                    or str(last_out)
                )
            else:
                answer = str(last_out)
        else:
            answer = ""

        error_msg = "; ".join(errors) if errors else None
        return answer, dag, trace_events, error_msg

    def _execute_node_with_recovery(
        self, node: SubtaskNode, tool: Any, query: str
    ) -> tuple[Optional[Dict[str, Any]], Optional[str], float]:
        if tool is None:
            return None, f"No enabled tool available for intent '{node.intent}'", 0.0

        params = dict(node.params or {})
        if "query" not in params and "query" in tool.required_inputs:
            params["query"] = query

        tried: List[str] = []
        current_tool = tool
        attempt = 0

        while True:
            tried.append(current_tool.name)
            started = time.perf_counter()
            try:
                validated = current_tool.validate_inputs(params)
                result = current_tool.execute(validated) or {}
                latency_ms = round((time.perf_counter() - started) * 1000, 2)
                record_tool_call(current_tool.name, True, latency_ms)
                return result, None, latency_ms
            except Exception as exc:
                latency_ms = round((time.perf_counter() - started) * 1000, 2)
                record_tool_call(current_tool.name, False, latency_ms)
                decision = self.failure_handler.decide(
                    error=exc,
                    attempt=attempt,
                    fallback_tools=current_tool.fallback_tools,
                    tried_tools=tried,
                )
                if decision.action == "retry":
                    attempt += 1
                    if decision.backoff_seconds > 0:
                        time.sleep(decision.backoff_seconds)
                    continue
                if decision.action == "fallback" and decision.fallback_tool:
                    fb = self.registry.get_tool(decision.fallback_tool)
                    if fb and fb.is_enabled:
                        current_tool = fb
                        attempt = 0
                        continue
                return None, decision.reason, latency_ms
