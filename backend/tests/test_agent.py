"""Tests for AutoPilot agent core: planner, selector, failure handler, memory, orchestrator."""
from __future__ import annotations

from typing import Any, Dict
from unittest.mock import patch

import networkx as nx

from app.agent.failure_handler import FailureHandler, TransientToolError
from app.agent.orchestrator import AutoPilotOrchestrator
from app.agent.planner import DagTaskPlanner
from app.agent.tool_selector import DynamicToolSelector
from app.memory.memory_manager import MemoryManager
from app.models.schemas import SubtaskNode, SubtaskSpec
from app.tools.base import BaseTool
from app.tools.registry import ToolRegistry


class _PrimaryTool(BaseTool):
    name = "primary_custom_tool"
    description = "Primary tool for custom_intent."
    primary_intents = ["custom_intent"]
    secondary_intents = []
    required_inputs = []

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        return {"ok": True}


class _SecondaryTool(BaseTool):
    name = "secondary_custom_tool"
    description = "Secondary tool for custom_intent."
    primary_intents = []
    secondary_intents = ["custom_intent"]
    required_inputs = []

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        return {"ok": True}


def test_dag_planner_builds_valid_dag() -> None:
    planner = DagTaskPlanner()
    specs = [
        SubtaskSpec(intent="SEARCH", description="Search web"),
        SubtaskSpec(intent="SYSTEM_INFO", description="Get system info"),
        SubtaskSpec(intent="FILE_WRITE", description="Write output file"),
    ]
    dag = planner.build_plan(specs)

    assert len(dag.nodes) == 3
    g = nx.DiGraph()
    for node in dag.nodes:
        g.add_node(node.node_id)
    for edge in dag.edges:
        g.add_edge(edge.source, edge.target)
    assert nx.is_directed_acyclic_graph(g)


def test_dag_planner_detects_cycle() -> None:
    g = nx.DiGraph()
    g.add_edge("a", "b")
    g.add_edge("b", "a")

    assert not nx.is_directed_acyclic_graph(g)
    nodes = [
        SubtaskNode(node_id="a", intent="SEARCH"),
        SubtaskNode(node_id="b", intent="SEARCH"),
    ]
    # _compute_levels catches NetworkXError (NetworkXUnfeasible) and falls back safely
    levels = DagTaskPlanner._compute_levels(nodes, g)
    assert levels == [["a", "b"]]


def test_dag_parallel_levels_independent_nodes() -> None:
    planner = DagTaskPlanner()
    specs = [
        SubtaskSpec(intent="SEARCH", description="Task 1", depends_on_previous=False),
        SubtaskSpec(intent="SYSTEM_INFO", description="Task 2", depends_on_previous=False),
        SubtaskSpec(intent="DATETIME_OP", description="Task 3", depends_on_previous=False),
    ]
    dag = planner.build_plan(specs)

    assert len(dag.parallel_levels) == 1
    assert len(dag.parallel_levels[0]) == 3


def test_tool_selector_prefers_primary_intent() -> None:
    registry = ToolRegistry()
    primary = _PrimaryTool()
    secondary = _SecondaryTool()
    registry.register(primary)
    registry.register(secondary)

    selector = DynamicToolSelector(registry)
    chosen = selector.select("custom_intent")
    assert chosen is not None
    assert chosen.name == "primary_custom_tool"


def test_failure_handler_retry_on_transient() -> None:
    handler = FailureHandler(max_retries=2, base_backoff=0.1)
    decision = handler.decide(TransientToolError("Temporary timeout"), attempt=0)
    assert decision.action == "retry"
    assert decision.backoff_seconds >= 0.0


def test_failure_handler_abort_on_resource_not_found() -> None:
    handler = FailureHandler(max_retries=2, base_backoff=0.1)
    decision = handler.decide(FileNotFoundError("missing_file.txt"), attempt=0)
    assert decision.action == "abort"


def test_memory_manager_stores_and_retrieves(tmp_db: str) -> None:
    mm = MemoryManager(db_path=tmp_db)
    mm.record_execution(
        query="search python automation scripts",
        tool_name="web_search",
        success=True,
        result_summary="Found 5 automation scripts",
        intent="SEARCH",
    )
    mm.record_execution(
        query="check local disk space",
        tool_name="system_info",
        success=True,
        result_summary="100 GB free",
        intent="SYSTEM_INFO",
    )

    results = mm.retrieve_similar("python automation", top_k=2)
    assert len(results) == 2
    assert "web_search" in results[0]["content"]


def test_orchestrator_returns_response(tmp_db: str) -> None:
    orch = AutoPilotOrchestrator(db_path=tmp_db)
    with patch.object(orch.ollama_client, "is_alive", return_value=False):
        response = orch.execute_task("What is the current date and time?")

    assert response.task_id
    assert response.status != "running"
    assert response.status in ("completed", "failed")
