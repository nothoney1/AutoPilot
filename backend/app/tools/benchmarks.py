"""Benchmarking tool — exercises every registered tool with a lightweight
dummy payload and reports latency, success rate and any errors.

Adapted from AutoAgentAI_Rebuilt's benchmark runner.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError


# ---------------------------------------------------------------------------
# Dummy payloads per tool name
# ---------------------------------------------------------------------------

_DUMMY_PAYLOADS: Dict[str, Dict[str, Any]] = {
    # system
    "current_datetime": {},
    "system_info": {},
    "list_directory": {},
    "uptime": {},
    # files — skip write tools in quick mode; read a known path
    "file_read": {},      # will fail gracefully (no path)
    "file_write": {},     # will fail gracefully
    "excel_read": {},
    "pdf_read": {},
    "docx_write": {},
    "docx_read": {},
    "json_write": {},
    "csv_write": {"path": "bench_test.csv", "rows": [["a", "b"], [1, 2]]},
    "excel_write": {},
    # web search — small query
    "web_search": {"query": "Python 3.14 features", "max_results": 2,
                   "include_wikipedia": False},
    "web_search_deep": {"query": "AutoPilot AI", "max_results": 4},
    "answer_question": {"question": "What is 2+2?", "max_results": 2},
    # browser — skip actual browser; just call with no session
    "browser_navigate": {"url": "about:blank", "headless": True},
    "browser_click": {},
    "browser_type": {"text": "hello"},
    "browser_extract": {},
    "browser_scrape": {"url": "about:blank"},
    "browser_screenshot": {},
    # desktop — just call, expect graceful errors on headless CI
    "desktop_open_app": {"app": "notepad", "wait_seconds": 0},
    "desktop_window_list": {},
    "desktop_click": {},
    "desktop_type": {"text": "hello"},
    "desktop_keypress": {"keys": "ctrl+c"},
    "desktop_screenshot": {},
    # content
    "youtube_topic_ideas": {"seed_topic": "AI automation", "count": 1},
    "youtube_competitor_topics": {"topic": "AI tools", "max_ideas": 3},
    "youtube_title_suggestions": {"topic": "Python tips", "style": "listicle"},
    # social — will return not_configured
    "youtube_upload_video": {"file_path": "noop.mp4", "title": "Test"},
    "youtube_create_post": {"text": "Hello"},
    "instagram_post_media": {"media_url": "https://example.com/img.jpg",
                             "caption": "Test"},
    "instagram_post_reel": {"video_url": "https://example.com/vid.mp4",
                            "caption": "Test"},
    "instagram_story": {"media_url": "https://example.com/img.jpg"},
    "x_post_tweet": {"text": "Hello from AutoPilot"},
    "x_post_thread": {"tweets": ["Tweet 1", "Tweet 2"]},
    "x_delete_tweet": {"tweet_id": "0"},
    # comms — will return not_configured
    "email_send": {"to": "test@example.com", "subject": "Test",
                   "body": "Hello"},
    "email_draft": {"to": "test@example.com", "subject": "Draft",
                    "body": "Hello"},
    "calendar_create_event": {
        "title": "Test Event",
        "start": "2024-12-01T10:00:00",
        "end": "2024-12-01T11:00:00",
    },
    # scheduler — relies on SchedulerManager; will error gracefully
    "schedule_create": {
        "name": "bench_job",
        "trigger_type": "interval",
        "trigger_config": {"minutes": 60},
        "action": "system_info",
    },
    "schedule_list": {},
    "schedule_delete": {"job_id": "0"},
    "youtube_schedule_upload": {
        "file_path": "noop.mp4",
        "title": "Test",
        "run_at": "2099-01-01T00:00:00",
    },
    "youtube_scheduled_list": {},
}


# ---------------------------------------------------------------------------
# BenchmarkRunnerTool
# ---------------------------------------------------------------------------

class BenchmarkRunnerTool(BaseTool):
    name = "run_benchmarks"
    description = (
        "Run lightweight smoke-test benchmarks against all registered tools. "
        "Returns per-tool latency and pass/fail status."
    )
    primary_intents = ["benchmark", "diagnostic", "test"]
    secondary_intents = ["health", "system"]
    required_inputs = []
    parameters = {
        "tools": {
            "type": "array",
            "description": (
                "List of tool names to benchmark. "
                "If omitted, all registered tools are benchmarked."
            ),
        },
        "timeout_seconds": {
            "type": "number",
            "description": "Per-tool timeout in seconds (default 10).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        wanted: List[str] | None = payload.get("tools")  # type: ignore[assignment]
        timeout = float(payload.get("timeout_seconds") or 10)

        try:
            from app.tools.registry import ToolRegistry
            registry = ToolRegistry()
            registry.register_defaults()
        except Exception as exc:
            raise ToolExecutionError(f"Cannot load ToolRegistry: {exc}")

        all_tools = registry.list_tools(only_enabled=True)
        if wanted:
            all_tools = [t for t in all_tools if t.name in set(wanted)]

        results: List[Dict[str, Any]] = []
        total_ok = 0
        total_fail = 0

        for tool in all_tools:
            dummy = dict(_DUMMY_PAYLOADS.get(tool.name) or {})
            t0 = time.perf_counter()
            status = "ok"
            error_msg = ""
            result_summary: Any = None
            try:
                result = tool.execute(dummy)
                result_summary = _summarise(result)
                total_ok += 1
            except Exception as exc:
                status = "error"
                error_msg = str(exc)[:200]
                total_fail += 1
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

            results.append({
                "tool": tool.name,
                "status": status,
                "latency_ms": elapsed_ms,
                "result": result_summary,
                "error": error_msg,
            })

        # Sort by latency descending so slow tools appear first
        results.sort(key=lambda x: x["latency_ms"], reverse=True)

        return {
            "total": len(results),
            "passed": total_ok,
            "failed": total_fail,
            "pass_rate": (
                round(total_ok / len(results) * 100, 1) if results else 0.0
            ),
            "results": results,
        }


def _summarise(result: Any) -> Any:
    """Return a lightweight summary of a tool result."""
    if isinstance(result, dict):
        # Return only the top-level keys and scalar values
        summary: Dict[str, Any] = {}
        for k, v in result.items():
            if isinstance(v, (str, int, float, bool)) or v is None:
                summary[k] = v
            elif isinstance(v, list):
                summary[k] = f"[{len(v)} items]"
            elif isinstance(v, dict):
                summary[k] = "{...}"
            else:
                summary[k] = str(v)[:80]
        return summary
    return str(result)[:200] if result is not None else None


TOOLS = [BenchmarkRunnerTool]
