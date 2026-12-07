"""YouTube / social-media content ideation tools powered by Ollama."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError

# ---------------------------------------------------------------------------
# Prompt constants
# ---------------------------------------------------------------------------

SYSTEM_IDEA_GENERATOR = """\
You are a world-class YouTube content strategist.
Given a seed topic, return ONLY a valid JSON array (no markdown, no extra text)
with exactly the number of idea objects requested.
Each object has these keys:
  "title"            – compelling video title (string)
  "hook"             – opening hook sentence (string)
  "description"      – 2-3 sentence description (string)
  "estimated_demand" – one of "Very High" | "High" | "Medium" | "Low" (string)
  "keywords"         – list of 5 SEO keywords (array of strings)
Example of a single object (the array may contain several):
[{"title":"...","hook":"...","description":"...","estimated_demand":"High","keywords":["a","b","c","d","e"]}]
"""

SYSTEM_TITLE_GENERATOR = """\
You are a viral YouTube title copywriter.
Given a topic and a style (educational / entertaining / listicle), return ONLY
a valid JSON array of exactly 10 title strings — no markdown, no extra text.
Example: ["Title One","Title Two","Title Three"]
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ollama_chat(messages: List[Dict[str, str]], system: str) -> str:
    """Call OllamaClient.chat and return the assistant content string."""
    try:
        from app.llm.client import OllamaClient
    except ImportError as exc:
        raise ToolExecutionError(f"OllamaClient not available: {exc}")
    client = OllamaClient()
    full_messages = [{"role": "system", "content": system}] + messages
    try:
        response = client.chat(full_messages, tools=None, think=False, timeout=90)
    except Exception as exc:
        raise ToolExecutionError(f"Ollama request failed: {exc}")
    msg = response.get("message", {})
    return str(msg.get("content") or "").strip()


def _extract_json(text: str):
    """Extract the first JSON value (array or object) from raw text."""
    # strip markdown fences
    text = re.sub(r"```(?:json)?", "", text).strip()
    # find first [ or {
    for start_char, end_char in (("[", "]"), ("{", "}")):
        idx = text.find(start_char)
        if idx != -1:
            depth = 0
            in_str = False
            escape = False
            for i, ch in enumerate(text[idx:], start=idx):
                if escape:
                    escape = False
                    continue
                if ch == "\\":
                    escape = True
                    continue
                if ch == '"' and not escape:
                    in_str = not in_str
                if not in_str:
                    if ch == start_char:
                        depth += 1
                    elif ch == end_char:
                        depth -= 1
                        if depth == 0:
                            try:
                                return json.loads(text[idx: i + 1])
                            except json.JSONDecodeError:
                                break
    return None


def _run_web_search(query: str, max_results: int = 10) -> List[Dict[str, Any]]:
    """Run WebSearchTool internally and return results list."""
    try:
        from app.tools.web_search import WebSearchTool
        tool = WebSearchTool()
        result = tool.execute({"query": query, "max_results": max_results})
        return result.get("results", [])
    except Exception:
        return []


# ---------------------------------------------------------------------------
# YouTubeTopicIdeasTool
# ---------------------------------------------------------------------------

class YouTubeTopicIdeasTool(BaseTool):
    name = "youtube_topic_ideas"
    description = (
        "Generate YouTube video topic ideas for a seed topic using the "
        "local Ollama LLM. Returns structured idea objects with hooks, "
        "descriptions, demand estimates and keywords."
    )
    primary_intents = ["YOUTUBE_IDEAS", "CONTENT_IDEAS", "youtube", "content"]
    secondary_intents = ["ideas", "strategy"]
    required_inputs = ["seed_topic"]
    parameters = {
        "seed_topic": {
            "type": "string",
            "description": "The broad topic to generate ideas for.",
        },
        "count": {
            "type": "integer",
            "description": "Number of ideas to generate (default 5).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        seed_topic = str(payload.get("seed_topic") or "").strip()
        if not seed_topic:
            raise ToolValidationError("seed_topic is required.")
        count = max(1, min(int(payload.get("count") or 5), 20))

        user_msg = (
            f"Generate exactly {count} YouTube video idea(s) for the topic: "
            f'"{seed_topic}". Return ONLY the JSON array.'
        )
        raw = _ollama_chat([{"role": "user", "content": user_msg}], SYSTEM_IDEA_GENERATOR)
        ideas = _extract_json(raw)
        if not isinstance(ideas, list):
            ideas = []

        # Normalise & validate each idea
        normalised: List[Dict[str, Any]] = []
        for item in ideas[:count]:
            if not isinstance(item, dict):
                continue
            normalised.append({
                "title": str(item.get("title", "")),
                "hook": str(item.get("hook", "")),
                "description": str(item.get("description", "")),
                "estimated_demand": str(item.get("estimated_demand", "Medium")),
                "keywords": list(item.get("keywords") or []),
            })

        return {
            "seed_topic": seed_topic,
            "count_requested": count,
            "count_returned": len(normalised),
            "ideas": normalised,
        }


# ---------------------------------------------------------------------------
# YouTubeCompetitorTopicsTool
# ---------------------------------------------------------------------------

_VIDEO_TITLE_PATTERNS = [
    re.compile(r'"([^"]{10,120})"'),           # quoted titles in snippets
    re.compile(r'(?:^|\|)\s*([A-Z][^|]{15,100})\s*(?:\||$)'),  # pipe-separated
    re.compile(r'(?:How to|Why|What|Best|Top \d+)[^.\n]{10,100}', re.IGNORECASE),
]


def _extract_titles_from_snippets(snippets: List[str]) -> List[str]:
    titles: List[str] = []
    seen: set[str] = set()
    for snippet in snippets:
        for pat in _VIDEO_TITLE_PATTERNS:
            for match in pat.finditer(snippet):
                t = match.group(1).strip() if pat.groups else match.group(0).strip()
                t = t.strip('"\'')
                if len(t) > 10 and t not in seen:
                    seen.add(t)
                    titles.append(t)
    return titles


class YouTubeCompetitorTopicsTool(BaseTool):
    name = "youtube_competitor_topics"
    description = (
        "Find competitor YouTube video topic ideas by searching the web for "
        "trending videos on a topic and extracting title patterns from snippets."
    )
    primary_intents = ["youtube", "content", "competitor_research"]
    secondary_intents = ["CONTENT_IDEAS", "research"]
    required_inputs = ["topic"]
    parameters = {
        "topic": {"type": "string", "description": "Topic to research."},
        "max_ideas": {
            "type": "integer",
            "description": "Maximum competitor ideas to return (default 15).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        topic = str(payload.get("topic") or "").strip()
        if not topic:
            raise ToolValidationError("topic is required.")
        max_ideas = int(payload.get("max_ideas") or 15)

        queries = [
            f"youtube {topic} trending 2024",
            f"most popular {topic} videos youtube",
            f"best {topic} youtube channel videos",
        ]
        all_snippets: List[str] = []
        all_results: List[Dict[str, str]] = []
        for q in queries:
            results = _run_web_search(q, max_results=8)
            all_results.extend(results)
            all_snippets.extend(r.get("snippet", "") for r in results)

        titles = _extract_titles_from_snippets(all_snippets)[:max_ideas]
        # Also surface direct result titles that look like video titles
        for r in all_results:
            t = r.get("title", "").strip()
            if t and t not in titles and len(t) > 10:
                titles.append(t)
                if len(titles) >= max_ideas:
                    break

        return {
            "topic": topic,
            "competitor_ideas": titles[:max_ideas],
            "count": len(titles[:max_ideas]),
            "source_queries": queries,
        }


# ---------------------------------------------------------------------------
# YouTubeTitleSuggestionsTool
# ---------------------------------------------------------------------------

class YouTubeTitleSuggestionsTool(BaseTool):
    name = "youtube_title_suggestions"
    description = (
        "Generate 10 YouTube video title suggestions for a topic in a chosen "
        "style (educational / entertaining / listicle) using Ollama."
    )
    primary_intents = ["youtube", "content", "titles"]
    secondary_intents = ["CONTENT_IDEAS", "copywriting"]
    required_inputs = ["topic"]
    parameters = {
        "topic": {"type": "string", "description": "The video topic."},
        "style": {
            "type": "string",
            "description": "Title style: educational, entertaining, or listicle.",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        topic = str(payload.get("topic") or "").strip()
        if not topic:
            raise ToolValidationError("topic is required.")
        style = str(payload.get("style") or "educational").strip().lower()
        if style not in {"educational", "entertaining", "listicle"}:
            style = "educational"

        user_msg = (
            f'Generate exactly 10 YouTube title suggestions for the topic: "{topic}". '
            f"Style: {style}. Return ONLY a JSON array of 10 title strings."
        )
        raw = _ollama_chat([{"role": "user", "content": user_msg}], SYSTEM_TITLE_GENERATOR)
        titles = _extract_json(raw)
        if not isinstance(titles, list):
            # Fallback: split by newlines
            titles = [line.strip().strip('"') for line in raw.splitlines()
                      if line.strip() and not line.strip().startswith("[")]
        titles = [str(t) for t in titles if str(t).strip()][:10]

        return {
            "topic": topic,
            "style": style,
            "count": len(titles),
            "titles": titles,
        }


TOOLS = [
    YouTubeTopicIdeasTool,
    YouTubeCompetitorTopicsTool,
    YouTubeTitleSuggestionsTool,
]
