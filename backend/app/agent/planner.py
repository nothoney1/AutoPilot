"""DAG-based task planner for AutoPilot.

Converts a list of SubtaskSpecs into an ExecutionDag with proper dependency
edges and topologically-sorted parallel execution levels.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional, Set

import networkx as nx

from app.models.schemas import DagEdge, ExecutionDag, SubtaskNode, SubtaskSpec

# ---------------------------------------------------------------------------
# Intent taxonomy
# ---------------------------------------------------------------------------

# Intents that produce data other steps can consume
DATA_PRODUCER_INTENTS: Set[str] = {
    "SEARCH",
    "WEB_SEARCH",
    "FILE_READ",
    "EXCEL_READ",
    "PDF_READ",
    "SYSTEM_INFO",
    "DATETIME_OP",
    "CONTENT_IDEAS",
    "YOUTUBE_IDEAS",
    "LLM_REASON",
    "BROWSER_NAV",
    "QA",
    "ANSWER",
}

# Intents that consume / act on data from producers
DATA_CONSUMER_INTENTS: Set[str] = {
    "FILE_WRITE",
    "EXCEL_WRITE",
    "DOCX_WRITE",
    "EMAIL_SEND",
    "CALENDAR_EVENT",
    "YOUTUBE_UPLOAD",
    "INSTAGRAM_POST",
    "X_POST",
    "SCHEDULE_CREATE",
    "DESKTOP_OP",
}

ALL_INTENTS: Set[str] = DATA_PRODUCER_INTENTS | DATA_CONSUMER_INTENTS


def _new_id() -> str:
    return uuid.uuid4().hex[:8]


class DagTaskPlanner:
    """Converts a flat list of SubtaskSpecs into a dependency DAG.

    Rules
    -----
    1. If a spec has ``depends_on_previous=True``, it gets an edge from the
       immediately preceding node.
    2. Any DATA_CONSUMER_INTENT node automatically depends on every
       DATA_PRODUCER_INTENT node that precedes it in the list (heuristic for
       "consume what was gathered").
    3. Nodes with no dependencies form the first parallel level; subsequent
       levels contain nodes whose all dependencies are in earlier levels.
    """

    def build_plan(self, specs: List[SubtaskSpec]) -> ExecutionDag:
        """Build and return an :class:`ExecutionDag` from *specs*."""
        if not specs:
            return ExecutionDag()

        nodes: List[SubtaskNode] = []
        for spec in specs:
            nodes.append(
                SubtaskNode(
                    node_id=_new_id(),
                    intent=spec.intent,
                    description=spec.description,
                    params=spec.params,
                    depends_on=[],
                    tool=spec.tool,
                )
            )

        # --- build dependency edges ---
        producer_ids: List[str] = []  # nodes identified as producers so far

        for idx, (node, spec) in enumerate(zip(nodes, specs)):
            # Rule 1: explicit sequential dependency
            if spec.depends_on_previous and idx > 0:
                prev_id = nodes[idx - 1].node_id
                if prev_id not in node.depends_on:
                    node.depends_on.append(prev_id)

            # Rule 2: consumers depend on all preceding producers
            if node.intent in DATA_CONSUMER_INTENTS:
                for prod_id in producer_ids:
                    if prod_id not in node.depends_on:
                        node.depends_on.append(prod_id)

            if node.intent in DATA_PRODUCER_INTENTS:
                producer_ids.append(node.node_id)

        # --- build networkx DAG for cycle detection & level computation ----
        g: nx.DiGraph = nx.DiGraph()
        for node in nodes:
            g.add_node(node.node_id)
        for node in nodes:
            for dep in node.depends_on:
                g.add_edge(dep, node.node_id)

        # Detect and break any cycles (should not happen in practice)
        while not nx.is_directed_acyclic_graph(g):  # pragma: no cover
            cycle = nx.find_cycle(g)
            u, v = cycle[0]
            g.remove_edge(u, v)
            # Also remove from the node
            for nd in nodes:
                if nd.node_id == v and u in nd.depends_on:
                    nd.depends_on.remove(u)

        # --- topological levels (BFS-style) --------------------------------
        levels = self._compute_levels(nodes, g)

        # --- assemble DAG --------------------------------------------------
        edges = [
            DagEdge(source=dep, target=node.node_id)
            for node in nodes
            for dep in node.depends_on
        ]

        return ExecutionDag(nodes=nodes, edges=edges, parallel_levels=levels)

    # --- helpers -----------------------------------------------------------

    @staticmethod
    def _compute_levels(nodes: List[SubtaskNode], g: nx.DiGraph) -> List[List[str]]:
        """Return nodes grouped into execution levels (topological generation)."""
        try:
            gen = list(nx.topological_generations(g))
            return [list(gen_set) for gen_set in gen]
        except nx.NetworkXException:  # pragma: no cover
            # Fallback: treat everything as one sequential level
            return [[node.node_id for node in nodes]]

    def summarise(self, dag: ExecutionDag) -> str:
        """Return a human-readable multi-line summary of the DAG."""
        lines: List[str] = [f"DAG: {len(dag.nodes)} nodes, {len(dag.edges)} edges"]
        for level_idx, level in enumerate(dag.parallel_levels):
            names = []
            for nid in level:
                match = next((n for n in dag.nodes if n.node_id == nid), None)
                names.append(match.intent if match else nid)
            lines.append(f"  Level {level_idx}: [{', '.join(names)}]")
        return "\n".join(lines)
