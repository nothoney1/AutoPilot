"""Pydantic v2 schemas for the AutoPilot backend.

Covers all original models from AutoAgentAI_Rebuilt plus the new
LLM-trace, task-request, scheduler, social-media, search, and YouTube
idea models required by the AutoPilot spec.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------------------
# Tooling
# ---------------------------------------------------------------------------


class ToolMetadata(BaseModel):
    name: str
    description: str = ""
    supported_intents: List[str] = Field(default_factory=list)
    required_inputs: List[str] = Field(default_factory=list)
    fallback_tools: List[str] = Field(default_factory=list)
    is_enabled: bool = True
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    avg_latency_ms: float = 0.0
    parameters: Dict[str, Any] = Field(default_factory=dict)


class ToolSpec(BaseModel):
    """JSON-schema description of a tool, handed to the LLM."""

    name: str
    description: str = ""
    parameters: Dict[str, Any] = Field(default_factory=dict)

    def to_openai_schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or {"type": "object", "properties": {}},
            },
        }


class ToolToggleRequest(BaseModel):
    enabled: bool


# ---------------------------------------------------------------------------
# LLM Tracing
# ---------------------------------------------------------------------------


class LlmToolCall(BaseModel):
    """Record of a single tool invocation within an LLM reasoning loop."""

    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: Optional[str] = None
    latency_ms: float = 0.0


class LlmTrace(BaseModel):
    """Full trace of one LLM agent reasoning session."""

    task_id: str
    model: str = ""
    iterations: int = 0
    tool_calls: List[LlmToolCall] = Field(default_factory=list)
    final_answer: str = ""
    thinking_snippets: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Planning / execution DAG
# ---------------------------------------------------------------------------


class SubtaskSpec(BaseModel):
    """A single planned step."""

    intent: str
    description: str = ""
    tool: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    depends_on_previous: bool = False


class DagEdge(BaseModel):
    source: str
    target: str


class SubtaskNode(BaseModel):
    node_id: str
    intent: str
    description: str = ""
    params: Dict[str, Any] = Field(default_factory=dict)
    depends_on: List[str] = Field(default_factory=list)
    tool: Optional[str] = None


class ExecutionDag(BaseModel):
    nodes: List[SubtaskNode] = Field(default_factory=list)
    edges: List[DagEdge] = Field(default_factory=list)
    parallel_levels: List[List[str]] = Field(default_factory=list)


class TraceEvent(BaseModel):
    """One entry in the agent's execution trace."""

    step: int = 0
    kind: str = "info"  # llm | tool | error | result | plan
    message: str = ""
    tool: Optional[str] = None
    args: Dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    duration_ms: float = 0.0
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class TaskResult(BaseModel):
    task_id: str
    status: str = "pending"  # pending | running | completed | failed
    request: str = ""
    answer: str = ""
    dag: Optional[ExecutionDag] = None
    trace: List[TraceEvent] = Field(default_factory=list)
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    finished_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Task API request / response
# ---------------------------------------------------------------------------


class TaskRequest(BaseModel):
    """Request body for POST /api/tasks/execute."""

    request: str = Field(min_length=1)
    model: str = "qwen3.5:4b"
    max_iterations: int = 8
    context: Optional[Dict[str, Any]] = None

    @model_validator(mode="before")
    @classmethod
    def _accept_query_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data.get("request") and data.get("query"):
            data = dict(data)
            data["request"] = data["query"]
        return data


class ExecuteTaskRequest(BaseModel):
    """Alias kept for backward compatibility."""

    request: str = Field(min_length=1)
    model: str = "qwen3.5:4b"
    max_iterations: int = 8
    context: Optional[Dict[str, Any]] = None
    async_mode: bool = False

    @model_validator(mode="before")
    @classmethod
    def _accept_query_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data.get("request") and data.get("query"):
            data = dict(data)
            data["request"] = data["query"]
        return data


class TaskExecutionResponse(BaseModel):
    """Response body for POST /api/tasks/execute."""

    task_id: str
    status: str = "completed"
    answer: str = ""
    error: Optional[str] = None
    tool_calls_count: int = 0
    llm_trace: Optional[LlmTrace] = None
    trace: List[TraceEvent] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


class MemoryItem(BaseModel):
    id: int
    content: str
    kind: str = "fact"
    score: float = 0.0
    created_at: Optional[str] = None


# ---------------------------------------------------------------------------
# Scheduled jobs (APScheduler-backed)
# ---------------------------------------------------------------------------


class ScheduledJob(BaseModel):
    """Represents one APScheduler job as stored in the DB."""

    id: str
    name: str
    trigger_type: str
    trigger_config: Dict[str, Any] = Field(default_factory=dict)
    action: str
    action_params: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    next_run_time: Optional[str] = None
    created_at: Optional[str] = None


class ScheduleCreateRequest(BaseModel):
    name: str
    trigger_type: str = Field(
        default="interval",
        description="APScheduler trigger type: 'interval', 'cron', or 'date'.",
    )
    trigger_config: Dict[str, Any] = Field(
        default_factory=dict,
        description="Trigger-specific kwargs, e.g. {'minutes': 30} for interval.",
    )
    action: str = Field(default="", description="Tool name or callable to invoke.")
    action_params: Dict[str, Any] = Field(default_factory=dict)
    # Legacy fields accepted cleanly
    trigger: Optional[str] = None
    tool: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _normalize_schedule_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if out.get("trigger") and not out.get("trigger_type"):
            trig = str(out["trigger"]).strip()
            if ":" in trig:
                ttype, raw_cfg = trig.split(":", 1)
                cfg: Dict[str, Any] = {}
                for part in raw_cfg.split(","):
                    if "=" in part:
                        k, v = part.split("=", 1)
                        cfg[k.strip()] = int(v) if v.strip().isdigit() else v.strip()
                out["trigger_type"] = ttype.strip()
                out.setdefault("trigger_config", cfg)
            else:
                out["trigger_type"] = trig or "interval"
        if out.get("tool") and not out.get("action"):
            out["action"] = out["tool"]
        if out.get("payload") and not out.get("action_params"):
            out["action_params"] = out["payload"]
        return out


# Legacy alias used by earlier routers
class ScheduleItem(BaseModel):
    id: int
    name: str
    trigger: str
    tool: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[str] = None
    next_run: Optional[str] = None
    last_run: Optional[str] = None
    run_count: int = 0
    enabled: bool = True


# ---------------------------------------------------------------------------
# Social media posting
# ---------------------------------------------------------------------------


class SocialPostRequest(BaseModel):
    platform: Literal["youtube", "instagram", "x"]
    content: str = ""
    media_path: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    schedule_time: Optional[str] = None  # ISO 8601
    # Legacy alias
    publish_at: Optional[str] = None
    extra: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _accept_text_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data.get("content") and data.get("text"):
            data = dict(data)
            data["content"] = data["text"]
        return data


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


class SearchRequest(BaseModel):
    query: str
    deep: bool = False
    # Legacy fields
    mode: str = "quick"
    max_results: Optional[int] = None


class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str = ""
    relevance_score: float = 0.0
    # Legacy alias
    source: str = ""
    score: float = 0.0


class SearchResponse(BaseModel):
    query: str
    results: List[SearchResult] = Field(default_factory=list)
    synthesized_answer: str = ""
    search_time_ms: float = 0.0
    # Legacy fields kept for compatibility
    answer: str = ""
    expanded_queries: List[str] = Field(default_factory=list)
    engine: str = "duckduckgo+wikipedia"
    elapsed_ms: float = 0.0


# Alias for older routers
SearchResultItem = SearchResult


# ---------------------------------------------------------------------------
# YouTube idea generation
# ---------------------------------------------------------------------------


class YouTubeIdeaRequest(BaseModel):
    seed_topic: str
    count: int = 5
    audience: Optional[str] = None
    tone: Optional[str] = None


class YouTubeIdeaResponse(BaseModel):
    ideas: List[Dict[str, Any]] = Field(default_factory=list)
    suggested_first: Optional[Dict[str, Any]] = None


# Legacy alias
class IdeaRequest(BaseModel):
    topic: str
    count: int = 5
    audience: Optional[str] = None
    tone: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _accept_seed_topic(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data.get("topic") and data.get("seed_topic"):
            data = dict(data)
            data["topic"] = data["seed_topic"]
        return data


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: str = "ok"
    ollama: bool = False
    model: str = ""
    tools: int = 0
    version: str = "1.0.0"
