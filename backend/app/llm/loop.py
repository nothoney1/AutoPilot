"""The ReAct-style tool-calling loop.

The model proposes a tool call, we execute it, feed the result back, and repeat
until the model answers in plain text or we hit the iteration cap. Every step is
recorded as a trace event so the UI can show the agent thinking out loud.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.database import record_tool_call
from app.llm.client import LLMError, OllamaClient, get_client
from app.llm.prompts import AGENT_SYSTEM, SYSTEM_PLANNER, with_tool_catalogue
from app.llm.providers import (
    LLMError as ProviderLLMError,
    LLMRouter,
    agent_step,
    shortlist_tools,
    tool_result_message,
)
from app.models.schemas import TraceEvent
from app.tools.base import ToolExecutionError, ToolValidationError
from app.tools.registry import ToolRegistry


class ToolCallOutcome:
    """Result of executing one tool call."""

    def __init__(self, name: str, arguments: Dict[str, Any],
                 result: Optional[Dict[str, Any]], error: Optional[str]) -> None:
        self.name = name
        self.arguments = arguments
        self.result = result
        self.error = error

    @property
    def ok(self) -> bool:
        return self.error is None

    def as_message(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "name": self.name,
            "content": _stringify(self.result if self.error is None else {"error": self.error}),
        }
        return {"role": "tool", "tool_name": self.name, "content": payload["content"]}


def _stringify(value: Any) -> str:
    import json

    try:
        return json.dumps(value, default=str)[:8000]
    except (TypeError, ValueError):
        return str(value)[:8000]


class AgentLoop:
    """Drives one user request through the local model and the tool registry."""

    def __init__(self, registry: ToolRegistry,
                 client: Optional[OllamaClient] = None,
                 max_iterations: Optional[int] = None,
                 on_event: Optional[Callable[[TraceEvent], None]] = None) -> None:
        self.registry = registry
        self.client = client or get_client()
        self.max_iterations = max_iterations or 8
        self.on_event = on_event

    # --- events --------------------------------------------------------------

    def _emit(self, event: TraceEvent) -> TraceEvent:
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:
                pass
        return event

    # --- main loop -----------------------------------------------------------

    def run(self, request: str, context: Optional[str] = None) -> Dict[str, Any]:
        """Execute the request and return the final answer plus the trace."""
        trace: List[TraceEvent] = []
        tools = self.registry.schemas(only_enabled=True)
        system = with_tool_catalogue(AGENT_SYSTEM, tools)

        user_content = request if not context else f"{request}\n\nContext:\n{context}"
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ]

        step = 0
        answer = ""
        error: Optional[str] = None

        for _ in range(self.max_iterations):
            step += 1
            try:
                reply = self.client.chat(messages, tools=tools)
            except LLMError as exc:
                error = str(exc)
                trace.append(self._emit(TraceEvent(
                    step=step, kind="error", message=error)))
                break

            if reply.get("thinking"):
                trace.append(self._emit(TraceEvent(
                    step=step, kind="llm", message=str(reply["thinking"])[:600])))

            tool_calls = reply.get("tool_calls") or []
            if not tool_calls:
                answer = reply.get("content") or ""
                trace.append(self._emit(TraceEvent(
                    step=step, kind="result", message=answer)))
                break

            messages.append({
                "role": "assistant",
                "content": reply.get("content") or "",
                "tool_calls": tool_calls,
            })

            for call in tool_calls:
                outcome = self.execute_tool(call)
                messages.append({
                    "role": "tool",
                    "tool_name": outcome.name,
                    "content": _stringify(outcome.result if outcome.ok
                                         else {"error": outcome.error}),
                })
                trace.append(self._emit(TraceEvent(
                    step=step,
                    kind="tool" if outcome.ok else "error",
                    message=f"{outcome.name}: " + (
                        "ok" if outcome.ok else str(outcome.error)),
                    tool=outcome.name,
                    args=outcome.arguments,
                    result=outcome.result if outcome.ok else outcome.error,
                )))
        else:
            error = "Reached the maximum number of reasoning steps."
            trace.append(self._emit(TraceEvent(
                step=step, kind="error", message=error)))

        if not answer and error is None:
            error = "The model did not produce a final answer."
            trace.append(self._emit(TraceEvent(
                step=step, kind="error", message=error)))

        return {
            "task_id": uuid.uuid4().hex,
            "status": "completed" if answer else "failed",
            "answer": answer,
            "error": error,
            "trace": trace,
        }

    # --- tool execution ------------------------------------------------------

    def execute_tool(self, call: Dict[str, Any]) -> ToolCallOutcome:
        name = call.get("name", "")
        arguments = call.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}

        tool = self.registry.get_tool(name)
        if tool is None:
            return ToolCallOutcome(name, arguments, None,
                                   f"Unknown tool '{name}'.")
        if not tool.is_enabled:
            return ToolCallOutcome(name, arguments, None,
                                   f"Tool '{name}' is disabled.")

        started = time.time()
        try:
            payload = tool.validate_inputs(arguments)
            result = tool.execute(payload) or {}
            latency = (time.time() - started) * 1000
            record_tool_call(name, True, latency)
            return ToolCallOutcome(name, arguments, result, None)
        except ToolValidationError as exc:
            record_tool_call(name, False)
            return ToolCallOutcome(name, arguments, None, str(exc))
        except ToolExecutionError as exc:
            record_tool_call(name, False)
            return ToolCallOutcome(name, arguments, None, str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            record_tool_call(name, False)
            return ToolCallOutcome(name, arguments, None,
                                   f"{type(exc).__name__}: {exc}")



# ---------------------------------------------------------------------------
# Data classes for the structured LLM trace (brief contract)
# ---------------------------------------------------------------------------


@dataclass
class LlmToolCall:
    """Record of a single tool invocation within an LLM trace."""

    tool_name: str
    arguments: Dict[str, Any]
    result: Optional[Dict[str, Any]]
    error: Optional[str]
    latency_ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass
class LlmTrace:
    """Full record of one ReAct loop run."""

    task_id: str
    model: str
    iterations: int
    tool_calls: List[LlmToolCall] = field(default_factory=list)
    final_answer: str = ""
    thinking_snippets: List[str] = field(default_factory=list)

    @property
    def tool_calls_count(self) -> int:
        return len(self.tool_calls)


# ---------------------------------------------------------------------------
# ToolCallingLoop — the brief's primary interface
# ---------------------------------------------------------------------------


class ToolCallingLoop:
    """ReAct-style LLM loop that returns a structured :class:`LlmTrace`.

    Usage::

        loop = ToolCallingLoop(client, registry)
        trace = loop.run("What is the weather today?")
        print(trace.final_answer)
    """

    def __init__(self, client: OllamaClient, registry: ToolRegistry,
                 max_iterations: int = 8,
                 router: Optional[LLMRouter] = None) -> None:
        self.client = client
        self.registry = registry
        self.max_iterations = max_iterations
        self.router = router

    # --- public entry-point -------------------------------------------------

    def run(self, user_query: str,
            system_prompt: str = SYSTEM_PLANNER,
            model: Optional[str] = None) -> LlmTrace:
        """Drive the ReAct loop for *user_query* and return the trace.

        If ``self.router`` is provided, routes chat vs. task requests across
        configured providers (Gemini -> Groq -> OpenRouter -> Ollama) while
        shortlisting only the ~6 most relevant tools per request.
        """
        if self.router is not None:
            return self._run_with_router(user_query, model=model)

        task_id = uuid.uuid4().hex
        effective_model = model or self.client.model

        # --- Ollama health check ---
        if not self.client.is_alive():
            return LlmTrace(
                task_id=task_id,
                model=effective_model,
                iterations=0,
                final_answer=(
                    "Ollama not reachable — running deterministic fallback"
                ),
            )

        all_schemas = self._build_schemas()
        schemas = shortlist_tools(user_query, all_schemas, k=6)
        system = with_tool_catalogue(system_prompt, schemas)

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_query},
        ]

        tool_calls: List[LlmToolCall] = []
        thinking_snippets: List[str] = []
        final_answer = ""
        iteration = 0

        for _ in range(self.max_iterations):
            iteration += 1

            try:
                reply = self.client.chat(
                    messages,
                    tools=schemas or None,
                    model=effective_model,
                    think=True,
                    timeout=min(self.client.timeout, 60),
                )
            except LLMError as exc:
                if "timed out" in str(exc).lower():
                    break
                try:
                    reply = self.client.chat(
                        messages,
                        tools=schemas or None,
                        model=effective_model,
                        think=False,
                        timeout=min(self.client.timeout, 60),
                    )
                except LLMError:
                    # Network / model error — treat as final with no answer
                    break

            thinking = reply.get("thinking") or ""
            if thinking:
                thinking_snippets.append(thinking[:600])

            raw_calls = reply.get("tool_calls") or []
            if not raw_calls and not (reply.get("content") or "").strip() and thinking:
                # Some thinking models exhaust tokens in thinking without emitting content; retry once with think=False
                try:
                    retry_reply = self.client.chat(
                        messages,
                        tools=schemas or None,
                        model=effective_model,
                        think=False,
                    )
                    raw_calls = retry_reply.get("tool_calls") or []
                    if retry_reply.get("content"):
                        reply = retry_reply
                except LLMError:
                    pass

            if not raw_calls:
                # Plain content → this is the final answer
                final_answer = (reply.get("content") or "").strip()
                break

            # Append assistant turn with tool_calls
            messages.append({
                "role": "assistant",
                "content": reply.get("content") or "",
                "tool_calls": raw_calls,
            })

            # Execute every tool call in this turn
            for call in raw_calls:
                name = call.get("name", "")
                arguments = call.get("arguments") or {}
                if not isinstance(arguments, dict):
                    arguments = {}

                started = time.perf_counter()
                outcome = self._execute_tool(name, arguments)
                latency_ms = (time.perf_counter() - started) * 1000
                error = outcome.get("error") if isinstance(outcome, dict) else None
                result = None if error is not None else outcome

                tool_calls.append(LlmToolCall(
                    tool_name=name,
                    arguments=arguments,
                    result=result,
                    error=error,
                    latency_ms=round(latency_ms, 2),
                ))

                import json as _json
                tool_content = _json.dumps(outcome, default=str)[:8000]
                messages.append({
                    "role": "tool",
                    "tool_name": name,
                    "content": tool_content,
                })
        else:
            # Exhausted iterations — use last assistant content if any
            for msg in reversed(messages):
                if msg.get("role") == "assistant" and msg.get("content"):
                    final_answer = msg["content"].strip()
                    break

        return LlmTrace(
            task_id=task_id,
            model=effective_model,
            iterations=iteration,
            tool_calls=tool_calls,
            final_answer=final_answer,
            thinking_snippets=thinking_snippets,
        )

    def _run_with_router(
        self,
        user_query: str,
        model: Optional[str] = None,
    ) -> LlmTrace:
        """Multi-provider loop using LLMRouter, shortlist_tools, and text-call rescue."""
        assert self.router is not None
        task_id = uuid.uuid4().hex
        effective_model = model or self.client.model

        if not self.router.has_cloud_provider() and not self.client.is_alive():
            return LlmTrace(
                task_id=task_id,
                model=effective_model,
                iterations=0,
                final_answer="Ollama not reachable — running deterministic fallback",
            )

        all_schemas = self._build_schemas()
        messages: List[Dict[str, Any]] = [{"role": "user", "content": user_query}]
        tool_calls: List[LlmToolCall] = []
        final_answer = ""
        used_provider = ""
        used_model = effective_model
        iteration = 0

        for _ in range(self.max_iterations):
            iteration += 1
            try:
                res = agent_step(self.router, messages, user_query, all_schemas, k=6)
            except (ProviderLLMError, LLMError):
                break

            used_provider = res.get("provider") or used_provider
            used_model = res.get("model") or used_model
            raw_calls = res.get("tool_calls") or []

            if not raw_calls:
                final_answer = (res.get("content") or "").strip()
                break

            messages.append({
                "role": "assistant",
                "content": res.get("content") or "",
            })
            for call in raw_calls:
                name = call.get("name", "")
                arguments = call.get("arguments") or {}
                if not isinstance(arguments, dict):
                    arguments = {}

                started = time.perf_counter()
                outcome = self._execute_tool(name, arguments)
                latency_ms = (time.perf_counter() - started) * 1000
                error = outcome.get("error") if isinstance(outcome, dict) else None
                result = None if error is not None else outcome

                tool_calls.append(LlmToolCall(
                    tool_name=name,
                    arguments=arguments,
                    result=result,
                    error=error,
                    latency_ms=round(latency_ms, 2),
                ))
                messages.append(tool_result_message(name, outcome))
        else:
            if tool_calls:
                last = tool_calls[-1]
                final_answer = str(last.result or last.error or "Task executed.")

        model_label = f"{used_provider}:{used_model}" if used_provider else used_model
        return LlmTrace(
            task_id=task_id,
            model=model_label,
            iterations=iteration,
            tool_calls=tool_calls,
            final_answer=final_answer,
            thinking_snippets=[],
        )

    # --- helpers ------------------------------------------------------------

    def _build_schemas(self) -> List[Dict[str, Any]]:
        """Return OpenAI function schemas for every enabled tool."""
        return self.registry.schemas(only_enabled=True)

    def _execute_tool(self, tool_name: str,
                      arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Call tool *tool_name* with *arguments*.

        Returns the tool's result dict on success, or ``{"error": ...}`` on
        failure.
        """
        tool = self.registry.get_tool(tool_name)
        if tool is None:
            return {"error": f"Unknown tool '{tool_name}'"}
        if not tool.is_enabled:
            return {"error": f"Tool '{tool_name}' is disabled"}

        started = time.perf_counter()
        try:
            payload = tool.validate_inputs(arguments)
            result = tool.execute(payload) or {}
            latency = (time.perf_counter() - started) * 1000
            record_tool_call(tool_name, True, latency)
            return result
        except ToolValidationError as exc:
            record_tool_call(tool_name, False)
            return {"error": str(exc)}
        except ToolExecutionError as exc:
            record_tool_call(tool_name, False)
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover - defensive
            record_tool_call(tool_name, False)
            return {"error": f"{type(exc).__name__}: {exc}"}
