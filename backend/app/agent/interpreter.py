"""LLM-first task interpreter for AutoPilot.

Tries to extract a structured execution plan from an LLM trace's tool calls;
falls back to a comprehensive regex-based rule engine when Ollama is offline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass
class InterpretationResult:
    """Structured output of the interpreter."""

    intents: List[str] = field(default_factory=list)
    subtask_specs: List[Dict[str, Any]] = field(default_factory=list)
    raw_query: str = ""
    source: str = "rule"  # "llm" | "rule"

    @property
    def primary_intent(self) -> str:
        return self.intents[0] if self.intents else "ANSWER"


# ---------------------------------------------------------------------------
# Rule-based patterns
# ---------------------------------------------------------------------------

# (compiled_pattern, intent)
_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(search|google|find online|look up|web search|search the web|search for)\b", re.I), "SEARCH"),
    (re.compile(r"\b(browse|open browser|navigate|go to|visit|open url|web page)\b", re.I), "BROWSER_NAV"),
    (re.compile(r"\b(open app|launch|click on window|desktop|automate|control app|run application)\b", re.I), "DESKTOP_OP"),
    (re.compile(r"\b(read file|open file|load file|read the file|open the file|load the file)\b", re.I), "FILE_READ"),
    (re.compile(r"\b(write file|save file|create file|save to|write to file|output file)\b", re.I), "FILE_WRITE"),
    (re.compile(r"\b(read excel|open spreadsheet|read spreadsheet|open xlsx|read xlsx|load excel)\b", re.I), "EXCEL_READ"),
    (re.compile(r"\b(write excel|create spreadsheet|create xlsx|write xlsx|update spreadsheet|fill spreadsheet)\b", re.I), "EXCEL_WRITE"),
    (re.compile(r"\b(read pdf|open pdf|extract pdf|parse pdf|pdf text)\b", re.I), "PDF_READ"),
    (re.compile(r"\b(create doc|write doc|create docx|write docx|draft doc|create word|write word)\b", re.I), "DOCX_WRITE"),
    (re.compile(r"\b(email|send email|draft email|compose email|mail to|send mail)\b", re.I), "EMAIL_SEND"),
    (re.compile(r"\b(calendar|schedule event|create event|create meeting|add to calendar|book meeting)\b", re.I), "CALENDAR_EVENT"),
    (re.compile(r"\b(upload youtube|post youtube|upload video|youtube video|upload to youtube)\b", re.I), "YOUTUBE_UPLOAD"),
    (re.compile(r"\b(post instagram|instagram post|instagram story|post to instagram|share on instagram)\b", re.I), "INSTAGRAM_POST"),
    (re.compile(r"\b(tweet|post to x|post to twitter|post on twitter|post on x|x post|twitter post)\b", re.I), "X_POST"),
    (re.compile(r"\b(schedule|set a reminder|set reminder|set up cron|cron job|recurring task|automate task)\b", re.I), "SCHEDULE_CREATE"),
    (re.compile(r"\b(youtube ideas|video ideas|topic ideas|content ideas|youtube topics|idea for youtube)\b", re.I), "YOUTUBE_IDEAS"),
    (re.compile(r"\b(system info|system information|platform info|os info|system.*info|cpu|ram|disk space|memory usage|hardware info)\b", re.I), "SYSTEM_INFO"),
    (re.compile(r"\b(what time|current time|date today|today\'s date|current date|datetime|date,\s*time|date and time)\b", re.I), "DATETIME_OP"),
    (re.compile(r"\b(answer|explain|tell me about|describe|what is|how does|why is|summarise|summarize)\b", re.I), "ANSWER"),
    (re.compile(r"\b(qa|question answer|question and answer|ask and answer)\b", re.I), "QA"),
    (re.compile(r"\b(think|reason|analyse|analyze|infer|deduce|figure out|work out)\b", re.I), "LLM_REASON"),
]


def _apply_rules(query: str) -> List[str]:
    """Return all matching intents for *query* in priority order (no duplicates)."""
    seen: List[str] = []
    for pattern, intent in _RULES:
        if pattern.search(query) and intent not in seen:
            seen.append(intent)
    if not seen:
        seen.append("ANSWER")
    return seen


def _specs_from_intents(query: str, intents: List[str]) -> List[Dict[str, Any]]:
    """Build minimal SubtaskSpec dicts from intent list."""
    specs: List[Dict[str, Any]] = []
    for idx, intent in enumerate(intents):
        params: Dict[str, Any] = {}
        if intent in {"ANSWER", "QA"}:
            params = {"question": query, "query": query}
        elif intent in {"SEARCH", "WEB_SEARCH"}:
            params = {"query": query}
        elif idx == 0:
            params = {"query": query}
        specs.append({
            "intent": intent,
            "description": f"[rule-based] {intent.lower().replace('_', ' ')} for: {query[:60]}",
            "tool": None,
            "params": params,
            "depends_on_previous": idx > 0,
        })
    return specs


# ---------------------------------------------------------------------------
# LLM-trace extraction
# ---------------------------------------------------------------------------

def _specs_from_trace(tool_calls: List[Any]) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Extract intent list and subtask specs from LlmTrace tool_calls."""
    intents: List[str] = []
    specs: List[Dict[str, Any]] = []

    for call in tool_calls:
        # Support both LlmToolCall dataclass and plain dict
        if hasattr(call, "tool_name"):
            tool_name = call.tool_name
            arguments = call.arguments or {}
            result = call.result
            error = call.error
        else:
            tool_name = call.get("tool_name") or call.get("name", "")
            arguments = call.get("arguments") or {}
            result = call.get("result")
            error = call.get("error")

        # Map tool name to intent (best-effort heuristic)
        intent = _tool_to_intent(tool_name)
        if intent not in intents:
            intents.append(intent)

        specs.append({
            "intent": intent,
            "description": f"LLM called {tool_name}",
            "tool": tool_name,
            "params": dict(arguments),
            "depends_on_previous": bool(specs),  # first is independent
            "_llm_result": result,
            "_llm_error": error,
        })

    if not intents:
        intents.append("ANSWER")

    return intents, specs


def _tool_to_intent(tool_name: str) -> str:
    """Map a tool name to its primary intent."""
    _MAP: Dict[str, str] = {
        "web_search": "SEARCH",
        "duckduckgo_search": "SEARCH",
        "search": "SEARCH",
        "wikipedia_search": "SEARCH",
        "browser_navigate": "BROWSER_NAV",
        "browser_click": "BROWSER_NAV",
        "browser_screenshot": "BROWSER_NAV",
        "open_browser": "BROWSER_NAV",
        "desktop_click": "DESKTOP_OP",
        "desktop_type": "DESKTOP_OP",
        "desktop_screenshot": "DESKTOP_OP",
        "open_app": "DESKTOP_OP",
        "read_file": "FILE_READ",
        "write_file": "FILE_WRITE",
        "read_excel": "EXCEL_READ",
        "write_excel": "EXCEL_WRITE",
        "read_pdf": "PDF_READ",
        "write_docx": "DOCX_WRITE",
        "send_email": "EMAIL_SEND",
        "gmail_send": "EMAIL_SEND",
        "create_calendar_event": "CALENDAR_EVENT",
        "calendar_event": "CALENDAR_EVENT",
        "upload_youtube": "YOUTUBE_UPLOAD",
        "youtube_upload": "YOUTUBE_UPLOAD",
        "instagram_post": "INSTAGRAM_POST",
        "post_instagram": "INSTAGRAM_POST",
        "tweet": "X_POST",
        "x_post": "X_POST",
        "twitter_post": "X_POST",
        "create_schedule": "SCHEDULE_CREATE",
        "schedule_job": "SCHEDULE_CREATE",
        "youtube_ideas": "YOUTUBE_IDEAS",
        "content_ideas": "CONTENT_IDEAS",
        "system_info": "SYSTEM_INFO",
        "get_datetime": "DATETIME_OP",
        "get_time": "DATETIME_OP",
        "answer": "ANSWER",
        "llm_reason": "LLM_REASON",
    }
    lower = tool_name.lower()
    if lower in _MAP:
        return _MAP[lower]
    # Fuzzy fallback
    for key, intent in _MAP.items():
        if key in lower or lower in key:
            return intent
    return "ANSWER"


# ---------------------------------------------------------------------------
# Main interpreter class
# ---------------------------------------------------------------------------


class LLMInterpreter:
    """Interprets a user query into a structured :class:`InterpretationResult`.

    1. If an :class:`LlmTrace` with tool_calls is provided, extract the plan
       from the already-executed tool calls (LLM-first path).
    2. Otherwise, apply the regex rule engine (offline fallback).
    """

    def interpret(
        self,
        query: str,
        llm_trace: Optional[Any] = None,  # LlmTrace | None
    ) -> InterpretationResult:
        """Return an :class:`InterpretationResult` for *query*."""
        # --- LLM-first path ------------------------------------------------
        if llm_trace is not None:
            tool_calls = getattr(llm_trace, "tool_calls", None) or []
            if tool_calls:
                intents, specs = _specs_from_trace(tool_calls)
                return InterpretationResult(
                    intents=intents,
                    subtask_specs=specs,
                    raw_query=query,
                    source="llm",
                )

        # --- Rule-based fallback -------------------------------------------
        intents = _apply_rules(query)
        specs = _specs_from_intents(query, intents)
        return InterpretationResult(
            intents=intents,
            subtask_specs=specs,
            raw_query=query,
            source="rule",
        )
