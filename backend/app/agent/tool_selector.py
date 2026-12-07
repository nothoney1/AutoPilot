"""Dynamic tool selector for AutoPilot's deterministic fallback path.

Ranks candidate tools for an intent using historical reliability stats,
memory-derived priors, and latency, returning the best enabled tool(s).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.tools.base import BaseTool
from app.tools.registry import ToolRegistry


@dataclass
class ToolScore:
    tool_name: str
    score: float
    success_rate: float
    avg_latency_ms: float
    prior: float


class DynamicToolSelector:
    """Selects and ranks tools for a given intent."""

    def __init__(
        self,
        registry: ToolRegistry,
        reliability_weight: float = 0.55,
        prior_weight: float = 0.30,
        speed_weight: float = 0.15,
    ) -> None:
        self.registry = registry
        self.reliability_weight = reliability_weight
        self.prior_weight = prior_weight
        self.speed_weight = speed_weight

    def select(
        self,
        intent: str,
        stats_by_tool: Optional[Dict[str, Dict[str, Any]]] = None,
        priors: Optional[Dict[str, float]] = None,
        preferred_tool: Optional[str] = None,
        exclude: Optional[List[str]] = None,
    ) -> Optional[BaseTool]:
        """Return the highest-scoring enabled tool for *intent*, or None."""
        ranked = self.rank(
            intent=intent,
            stats_by_tool=stats_by_tool,
            priors=priors,
            preferred_tool=preferred_tool,
            exclude=exclude,
        )
        if not ranked:
            return None
        return self.registry.get_tool(ranked[0].tool_name)

    def rank(
        self,
        intent: str,
        stats_by_tool: Optional[Dict[str, Dict[str, Any]]] = None,
        priors: Optional[Dict[str, float]] = None,
        preferred_tool: Optional[str] = None,
        exclude: Optional[List[str]] = None,
    ) -> List[ToolScore]:
        """Return all enabled candidate tools for *intent* sorted best-first."""
        stats_by_tool = stats_by_tool or {}
        priors = priors or {}
        excluded = set(exclude or [])

        candidates = [
            t
            for t in self.registry.get_candidates_for_intent(intent, only_enabled=True)
            if t.name not in excluded
        ]

        # If a preferred tool is explicitly specified and enabled, include it even
        # if it wasn't indexed under the exact intent.
        if preferred_tool and preferred_tool not in excluded:
            pref = self.registry.get_tool(preferred_tool)
            if pref and pref.is_enabled and all(c.name != pref.name for c in candidates):
                candidates.insert(0, pref)

        scores: List[ToolScore] = []
        for tool in candidates:
            stat = stats_by_tool.get(tool.name) or {}
            total = int(stat.get("total_calls", 0) or 0)
            succ = int(stat.get("successful_calls", 0) or 0)
            avg_lat = float(stat.get("avg_latency_ms", 0.0) or 0.0)

            # Laplace-smoothed success rate so untested tools start at ~0.75
            success_rate = (succ + 1.5) / (total + 2.0)

            # Normalised speed score in [0, 1] (faster -> closer to 1)
            speed_score = 1.0 / (1.0 + max(0.0, avg_lat) / 1000.0)

            prior = float(priors.get(tool.name, 0.5))
            combined = (
                self.reliability_weight * success_rate
                + self.prior_weight * prior
                + self.speed_weight * speed_score
            )
            if preferred_tool and tool.name == preferred_tool:
                combined += 0.25

            scores.append(
                ToolScore(
                    tool_name=tool.name,
                    score=round(combined, 4),
                    success_rate=round(success_rate, 4),
                    avg_latency_ms=round(avg_lat, 2),
                    prior=round(prior, 4),
                )
            )

        scores.sort(key=lambda s: s.score, reverse=True)
        return scores
