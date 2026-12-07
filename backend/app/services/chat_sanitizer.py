"""Sanitizes LLM responses so chat shows clean Markdown rather than raw tool JSON."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

_THINK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)
_TOOL_CALL_TAG_RE = re.compile(r"<tool_call>.*?</tool_call>", re.DOTALL | re.IGNORECASE)
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_SECRET_RE = re.compile(
    r"(AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z]{16,}|sk-or-v1-[0-9A-Za-z]{16,}|Bearer\s+[0-9A-Za-z._\-]{16,})"
)


def mask_secrets(text: str) -> str:
    if not text:
        return ""
    return _SECRET_RE.sub(lambda m: f"{m.group(0)[:6]}••••", text)


def _looks_like_tool_json(raw: str) -> bool:
    stripped = raw.strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return False
    try:
        parsed = json.loads(stripped)
    except (ValueError, TypeError):
        return False
    if isinstance(parsed, list) and parsed:
        parsed = parsed[0]
    if not isinstance(parsed, dict):
        return False
    keys = set(parsed.keys())
    return bool(keys & {"tool", "arguments", "args", "function", "tool_calls"}) or (
        "name" in keys and ("params" in keys or "input" in keys or "arguments" in keys)
    )


def summarize_executed_tools(trace: Optional[Dict[str, Any]]) -> str:
    """Build a crisp Markdown summary from executed trace steps when no prose exists."""
    if not trace:
        return ""
    steps = trace.get("steps") or trace.get("events") or []
    lines: List[str] = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        name = step.get("tool") or step.get("node_id") or ""
        if not name:
            continue
        status = step.get("status") or ("failed" if step.get("error") else "completed")
        err = step.get("error")
        res = step.get("result") or step.get("detail")
        if err:
            lines.append(f"- **{name}** (`{status}`): {mask_secrets(str(err))[:180]}")
        elif isinstance(res, dict):
            summary = res.get("summary") or res.get("message") or res.get("answer") or res.get("title")
            if summary:
                lines.append(f"- **{name}**: {mask_secrets(str(summary))[:220]}")
            else:
                compact = ", ".join(f"`{k}`" for k in list(res.keys())[:4])
                lines.append(f"- **{name}** completed ({compact or 'ok'}).")
        else:
            lines.append(f"- **{name}** {status}.")
    if not lines:
        return ""
    return "Completed actions:\n\n" + "\n".join(lines[:6])


def sanitize_chat_answer(
    raw_text: str,
    trace: Optional[Dict[str, Any]] = None,
) -> Tuple[str, List[str]]:
    """Return (clean_markdown_answer, extracted_thinking_blocks).

    Never leaves raw tool-call JSON payloads or <think> tags as conversational prose.
    """
    text = raw_text or ""
    thinking_blocks: List[str] = []

    def _collect_think(match: re.Match[str]) -> str:
        inner = (match.group(1) or "").strip()
        if inner:
            thinking_blocks.append(inner)
        return ""

    text = _THINK_RE.sub(_collect_think, text)
    text = _TOOL_CALL_TAG_RE.sub("", text)

    def _strip_tool_fence(match: re.Match[str]) -> str:
        inner = match.group(1) or ""
        if _looks_like_tool_json(inner):
            return ""
        return match.group(0)

    text = _FENCED_JSON_RE.sub(_strip_tool_fence, text)
    cleaned = text.strip()

    # If the entire remaining text is a raw tool-call JSON object/array, hide it
    if _looks_like_tool_json(cleaned):
        cleaned = ""

    cleaned = mask_secrets(cleaned)
    if not cleaned:
        cleaned = summarize_executed_tools(trace) or "Done."

    return cleaned, thinking_blocks
