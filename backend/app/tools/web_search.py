"""Web search tools: DuckDuckGo, Wikipedia, deep search and Q&A."""
from __future__ import annotations

import time
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ddg_search(query: str, max_results: int = 10) -> List[Dict[str, str]]:
    """Run a DuckDuckGo text search and return normalised result dicts."""
    try:
        from duckduckgo_search import DDGS
    except ImportError as exc:
        raise ToolExecutionError(f"duckduckgo_search is not installed: {exc}")
    results: List[Dict[str, str]] = []
    try:
        with DDGS() as ddgs:
            for item in ddgs.text(query, max_results=max_results):
                results.append({
                    "title": item.get("title", ""),
                    "url": item.get("href", item.get("url", "")),
                    "snippet": item.get("body", item.get("snippet", "")),
                    "source": "duckduckgo",
                })
    except Exception as exc:
        raise ToolExecutionError(f"DuckDuckGo search failed: {exc}")
    return results


def _wiki_summary(query: str) -> Dict[str, str] | None:
    """Return a Wikipedia page summary dict or None if not found."""
    try:
        import wikipediaapi
    except ImportError:
        return None
    try:
        wiki = wikipediaapi.Wikipedia("AutoPilot/1.0 (autopilot@example.com)", "en")
        page = wiki.page(query)
        if page.exists():
            return {
                "title": page.title,
                "url": page.fullurl,
                "snippet": page.summary[:800],
                "source": "wikipedia",
            }
    except Exception:
        pass
    return None


def _deduplicate(results: List[Dict[str, str]]) -> List[Dict[str, str]]:
    seen_urls: set[str] = set()
    out: List[Dict[str, str]] = []
    for item in results:
        url = item.get("url", "")
        if url not in seen_urls:
            seen_urls.add(url)
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# WebSearchTool
# ---------------------------------------------------------------------------

class WebSearchTool(BaseTool):
    name = "web_search"
    description = (
        "Search the web using DuckDuckGo and optionally fetch a Wikipedia "
        "summary. Returns up to 10 results with title, URL and snippet."
    )
    primary_intents = ["SEARCH", "WEB_SEARCH", "search", "web_search", "research"]
    secondary_intents = ["QA", "information", "lookup"]
    required_inputs = ["query"]
    fallback_tools = ["web_search_deep"]
    parameters = {
        "query": {"type": "string", "description": "Search query."},
        "max_results": {
            "type": "integer",
            "description": "Maximum results to return (default 10).",
        },
        "include_wikipedia": {
            "type": "boolean",
            "description": "Prepend a Wikipedia summary when available (default true).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        query = str(payload.get("query") or "").strip()
        if not query:
            raise ToolValidationError("query is required.")
        max_results = int(payload.get("max_results") or 10)
        include_wiki = payload.get("include_wikipedia", True)

        t0 = time.perf_counter()
        results = _ddg_search(query, max_results=max_results)

        if include_wiki:
            wiki = _wiki_summary(query)
            if wiki:
                results = [wiki] + [r for r in results if r.get("url") != wiki.get("url")]

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "query": query,
            "result_count": len(results),
            "results": results,
            "search_time_ms": elapsed_ms,
        }


# ---------------------------------------------------------------------------
# WebSearchDeepTool
# ---------------------------------------------------------------------------

_EXPANSION_PATTERNS = [
    "{query} explained",
    "{query} guide tutorial how to",
    "{query} examples best practices 2024",
]


class WebSearchDeepTool(BaseTool):
    name = "web_search_deep"
    description = (
        "Run three query variants to get broader coverage, then de-duplicate "
        "and return up to 15 unique results."
    )
    primary_intents = ["search", "web_search", "deep_search"]
    secondary_intents = ["research", "information"]
    required_inputs = ["query"]
    parameters = {
        "query": {"type": "string", "description": "Base search query."},
        "max_results": {
            "type": "integer",
            "description": "Maximum results after deduplication (default 15).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        query = str(payload.get("query") or "").strip()
        if not query:
            raise ToolValidationError("query is required.")
        max_results = int(payload.get("max_results") or 15)

        t0 = time.perf_counter()
        all_results: List[Dict[str, str]] = []
        for pattern in _EXPANSION_PATTERNS:
            expanded = pattern.format(query=query)
            try:
                all_results.extend(_ddg_search(expanded, max_results=7))
            except ToolExecutionError:
                pass

        deduped = _deduplicate(all_results)[:max_results]
        wiki = _wiki_summary(query)
        if wiki:
            urls = {r.get("url") for r in deduped}
            if wiki["url"] not in urls:
                deduped = [wiki] + deduped[: max_results - 1]

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "query": query,
            "expanded_queries": [p.format(query=query) for p in _EXPANSION_PATTERNS],
            "result_count": len(deduped),
            "results": deduped,
            "search_time_ms": elapsed_ms,
        }


# ---------------------------------------------------------------------------
# AnswerQuestionTool
# ---------------------------------------------------------------------------

class AnswerQuestionTool(BaseTool):
    name = "answer_question"
    description = (
        "Answer a question by searching the web and returning structured "
        "results with citations. The LLM synthesises the final answer; "
        "this tool returns the raw evidence."
    )
    primary_intents = ["ANSWER", "QA", "question", "answer"]
    secondary_intents = ["search", "research"]
    required_inputs = ["question"]
    parameters = {
        "question": {"type": "string", "description": "The question to answer."},
        "max_results": {
            "type": "integer",
            "description": "Maximum search results (default 8).",
        },
    }

    def validate_inputs(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        data = dict(payload or {})
        if not data.get("question") and data.get("query"):
            data["question"] = data["query"]
        return super().validate_inputs(data)

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        question = str(payload.get("question") or payload.get("query") or "").strip()
        if not question:
            raise ToolValidationError("question is required.")
        max_results = int(payload.get("max_results") or 8)

        t0 = time.perf_counter()
        results = _ddg_search(question, max_results=max_results)
        wiki = _wiki_summary(question)
        if wiki:
            urls = {r.get("url") for r in results}
            if wiki["url"] not in urls:
                results = [wiki] + results[: max_results - 1]

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        citations = [
            f"[{i + 1}] {r['title']} — {r['url']}" for i, r in enumerate(results)
        ]
        return {
            "question": question,
            "search_results": results,
            "citations": citations,
            "result_count": len(results),
            "search_time_ms": elapsed_ms,
            "note": (
                "Use these results to synthesise your answer. "
                "Cite sources by their [n] index."
            ),
        }


TOOLS = [
    WebSearchTool,
    WebSearchDeepTool,
    AnswerQuestionTool,
]
