"""4-mode benchmark runner for AutoPilot (memory on/off x recovery on/off)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.agent.failure_handler import FailureHandler
from app.agent.interpreter import LLMInterpreter
from app.agent.planner import DagTaskPlanner
from app.agent.tool_selector import DynamicToolSelector
from app.database import insert_benchmark, latest_benchmark
from app.memory.memory_manager import MemoryManager
from app.models.schemas import SubtaskSpec
from app.tools.registry import ToolRegistry


@dataclass
class BenchmarkCase:
    name: str
    query: str
    expected_intent: str
    tool_name: str
    params: Dict[str, Any]
    category: str = "general"


DEFAULT_BENCHMARK_CASES: List[BenchmarkCase] = [
    BenchmarkCase(
        name="system_datetime",
        query="What is the current date and time?",
        expected_intent="DATETIME_OP",
        tool_name="current_datetime",
        params={},
        category="system",
    ),
    BenchmarkCase(
        name="system_info_check",
        query="Show system information and hardware stats",
        expected_intent="SYSTEM_INFO",
        tool_name="system_info",
        params={},
        category="system",
    ),
    BenchmarkCase(
        name="web_search_query",
        query="Search online for Python 3.14 release notes",
        expected_intent="SEARCH",
        tool_name="web_search",
        params={"query": "Python 3.14", "max_results": 2, "include_wikipedia": False},
        category="search",
    ),
    BenchmarkCase(
        name="browser_scrape_blank",
        query="Browse to about:blank",
        expected_intent="BROWSER_NAV",
        tool_name="browser_navigate",
        params={"url": "about:blank", "headless": True},
        category="browser",
    ),
    BenchmarkCase(
        name="file_list_dir",
        query="List files in workspace directory",
        expected_intent="FILE_READ",
        tool_name="list_directory",
        params={},
        category="files",
    ),
    BenchmarkCase(
        name="social_x_gated",
        query="Post a tweet to X about AutoPilot",
        expected_intent="X_POST",
        tool_name="x_post_tweet",
        params={"text": "Testing AutoPilot"},
        category="social",
    ),
    BenchmarkCase(
        name="social_youtube_gated",
        query="Upload youtube video test.mp4",
        expected_intent="YOUTUBE_UPLOAD",
        tool_name="youtube_upload_video",
        params={"file_path": "test.mp4", "title": "Test Video"},
        category="social",
    ),
    BenchmarkCase(
        name="youtube_content_ideas",
        query="Give me 3 YouTube video ideas about AI automation",
        expected_intent="YOUTUBE_IDEAS",
        tool_name="youtube_topic_ideas",
        params={"seed_topic": "AI automation", "count": 3},
        category="content",
    ),
]

MODES = [
    {"name": "baseline", "use_memory": False, "use_recovery": False},
    {"name": "memory_only", "use_memory": True, "use_recovery": False},
    {"name": "recovery_only", "use_memory": False, "use_recovery": True},
    {"name": "full_autopilot", "use_memory": True, "use_recovery": True},
]


class BenchmarkRunner:
    """Exercises AutoPilot across the 4 (memory x recovery) ablation modes."""

    def __init__(
        self,
        registry: Optional[ToolRegistry] = None,
        db_path: Optional[str] = None,
        cases: Optional[List[BenchmarkCase]] = None,
    ) -> None:
        self.registry = registry or ToolRegistry().register_defaults()
        self.memory = MemoryManager(db_path=db_path)
        self.interpreter = LLMInterpreter()
        self.planner = DagTaskPlanner()
        self.selector = DynamicToolSelector(self.registry)
        self.cases = cases or DEFAULT_BENCHMARK_CASES

    def run_all_modes(self) -> Dict[str, Any]:
        """Run all 4 modes, persist the report to SQLite, and return it."""
        started = time.perf_counter()
        mode_results: Dict[str, Any] = {}

        for mode in MODES:
            mode_results[mode["name"]] = self._run_mode(
                mode_name=mode["name"],
                use_memory=mode["use_memory"],
                use_recovery=mode["use_recovery"],
            )

        total_ms = round((time.perf_counter() - started) * 1000, 2)
        report = {
            "total_cases": len(self.cases),
            "total_elapsed_ms": total_ms,
            "modes": mode_results,
        }
        summary = ", ".join(
            f"{m}: {r['passed']}/{r['total']} ({r['avg_latency_ms']}ms)"
            for m, r in mode_results.items()
        )
        insert_benchmark(name="4_mode_ablation", results=report, summary=summary)
        return report

    def get_latest(self) -> Optional[Dict[str, Any]]:
        """Return the most recent persisted benchmark run."""
        return latest_benchmark()

    def _run_mode(
        self, mode_name: str, use_memory: bool, use_recovery: bool
    ) -> Dict[str, Any]:
        failure_handler = FailureHandler(max_retries=2 if use_recovery else 0)
        stats = self.memory.get_tool_stats()
        case_outputs: List[Dict[str, Any]] = []
        passed = 0
        total_latency = 0.0

        for case in self.cases:
            interp = self.interpreter.interpret(case.query)
            specs = [
                SubtaskSpec(
                    intent=s["intent"],
                    description=s.get("description", ""),
                    tool=case.tool_name,
                    params=case.params,
                )
                for s in interp.subtask_specs[:1]
            ]
            self.planner.build_plan(specs)
            priors = self.memory.compute_tool_priors(case.query) if use_memory else {}

            tool = self.registry.get_tool(case.tool_name)
            if tool is None:
                tool = self.selector.select(
                    case.expected_intent, stats_by_tool=stats, priors=priors
                )

            ok = False
            err_msg: Optional[str] = None
            t0 = time.perf_counter()

            if tool is not None and tool.is_enabled:
                attempt = 0
                tried: List[str] = []
                current_tool = tool
                while True:
                    tried.append(current_tool.name)
                    try:
                        validated = current_tool.validate_inputs(case.params)
                        current_tool.execute(validated)
                        ok = True
                        break
                    except Exception as exc:
                        err_msg = str(exc)
                        if not use_recovery:
                            break
                        decision = failure_handler.decide(
                            error=exc,
                            attempt=attempt,
                            fallback_tools=current_tool.fallback_tools,
                            tried_tools=tried,
                        )
                        if decision.action == "retry":
                            attempt += 1
                            continue
                        if decision.action == "fallback" and decision.fallback_tool:
                            fb = self.registry.get_tool(decision.fallback_tool)
                            if fb and fb.is_enabled:
                                current_tool = fb
                                attempt = 0
                                continue
                        break
            else:
                err_msg = f"Tool '{case.tool_name}' unavailable"

            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            total_latency += latency_ms
            if ok:
                passed += 1

            case_outputs.append(
                {
                    "case": case.name,
                    "category": case.category,
                    "tool": case.tool_name,
                    "ok": ok,
                    "latency_ms": latency_ms,
                    "error": err_msg,
                }
            )

        total = len(self.cases)
        return {
            "mode": mode_name,
            "use_memory": use_memory,
            "use_recovery": use_recovery,
            "total": total,
            "passed": passed,
            "success_rate": round(passed / total, 4) if total else 0.0,
            "avg_latency_ms": round(total_latency / total, 2) if total else 0.0,
            "cases": case_outputs,
        }
