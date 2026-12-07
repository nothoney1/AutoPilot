"""Tests for multi-provider LLMRouter, shortlist_tools, text tool-call rescue, and n8n bridge."""
from __future__ import annotations

from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import httpx

from app.llm.client import OllamaClient
from app.llm.loop import ToolCallingLoop
from app.llm.providers import (
    LLMError,
    LLMRouter,
    OpenAICompatProvider,
    agent_step,
    extract_tool_calls,
    is_task,
    shortlist_tools,
)
from app.tools.base import BaseTool
from app.tools.n8n_tool import N8nWebhookTool
from app.tools.registry import ToolRegistry


class _EchoTool(BaseTool):
    name = "echo_msg"
    description = "Echo a message back."
    primary_intents = ["echo"]
    required_inputs = ["text"]
    parameters = {"text": {"type": "string", "description": "Text to echo"}}

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        return {"echo": (payload or {}).get("text", "")}


def test_is_task_distinguishes_chat_vs_task() -> None:
    assert is_task("hi there, how are you?") is False
    assert is_task("hello AutoPilot") is False
    assert is_task("search for python automation tools") is True
    assert is_task("get current system date and time") is True
    assert is_task("trigger n8n workflow daily-digest") is True


def test_shortlist_tools_caps_and_prioritizes_matches() -> None:
    registry = ToolRegistry().register_defaults()
    all_schemas = registry.schemas(only_enabled=True)
    short = shortlist_tools("search the web for python tutorials", all_schemas, k=6)

    assert len(short) == 6
    names = [s["function"]["name"] for s in short]
    assert "web_search" in names


def test_extract_tool_calls_rescues_markdown_and_raw_json() -> None:
    known = {"web_search", "current_datetime"}

    md_text = 'Sure! ```json\n{"name": "web_search", "arguments": {"query": "FastAPI"}}\n```'
    calls = extract_tool_calls(md_text, known)
    assert len(calls) == 1
    assert calls[0]["name"] == "web_search"
    assert calls[0]["arguments"] == {"query": "FastAPI"}

    tag_text = '<tool_call>{"tool": "current_datetime", "args": {}}</tool_call>'
    calls2 = extract_tool_calls(tag_text, known)
    assert len(calls2) == 1
    assert calls2[0]["name"] == "current_datetime"


def test_llm_router_failover_and_cooldown() -> None:
    p1 = MagicMock()
    p1.name = "gemini"
    p1.available.return_value = True
    p1.chat.side_effect = LLMError("rate limited")

    p2 = MagicMock()
    p2.name = "groq"
    p2.available.return_value = True
    p2.chat.return_value = {"content": "Hello from Groq!", "tool_calls": [], "provider": "groq"}

    router = LLMRouter(providers=[p1, p2], cooldown=60)
    res1 = router.chat([{"role": "user", "content": "hi"}])
    assert res1["provider"] == "groq"
    assert p1.chat.call_count == 1

    # Second call should skip cooled-down p1 completely
    res2 = router.chat([{"role": "user", "content": "again"}])
    assert res2["provider"] == "groq"
    assert p1.chat.call_count == 1


def test_agent_step_chat_vs_task_routing() -> None:
    fake_router = MagicMock(spec=LLMRouter)
    fake_router.chat.return_value = {"content": "Hi! How can I help?", "tool_calls": [], "provider": "gemini"}

    registry = ToolRegistry().register_defaults()
    all_tools = registry.schemas(only_enabled=True)

    # Chat query passes tools=None (no 48 schemas!)
    chat_res = agent_step(fake_router, [{"role": "user", "content": "hi"}], "hi", all_tools)
    assert chat_res["mode"] == "chat"
    assert chat_res["tool_calls"] == []
    assert fake_router.chat.call_args.kwargs.get("tools") is None and len(fake_router.chat.call_args.args) == 1

    # Task query rescues text JSON tool calls
    fake_router.chat.return_value = {
        "content": '```json\n{"name": "current_datetime", "arguments": {}}\n```',
        "tool_calls": [],
        "provider": "ollama",
    }
    task_res = agent_step(
        fake_router,
        [{"role": "user", "content": "what time is it"}],
        "what time is it",
        all_tools,
    )
    assert task_res["mode"] == "task"
    assert len(task_res["tool_calls"]) == 1
    assert task_res["tool_calls"][0]["name"] == "current_datetime"


def test_loop_with_router_executes_rescued_tool(tmp_db: str) -> None:
    registry = ToolRegistry()
    registry.register(_EchoTool())

    p = MagicMock()
    p.name = "gemini"
    p.available.return_value = True
    p.chat.side_effect = [
        {"content": '{"name": "echo_msg", "arguments": {"text": "ping"}}', "tool_calls": [], "provider": "gemini", "model": "gemini-2.5-flash"},
        {"content": "Echoed ping successfully.", "tool_calls": [], "provider": "gemini", "model": "gemini-2.5-flash"},
    ]
    router = LLMRouter(providers=[p])
    loop = ToolCallingLoop(client=OllamaClient(), registry=registry, router=router)

    trace = loop.run("run echo_msg with ping")
    assert len(trace.tool_calls) == 1
    assert trace.tool_calls[0].tool_name == "echo_msg"
    assert trace.tool_calls[0].result == {"echo": "ping"}
    assert "Echoed ping" in trace.final_answer
    assert trace.model.startswith("gemini:")


def test_n8n_webhook_tool_posts_payload() -> None:
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "workflow": "daily-summary"}

    with patch("app.llm.providers.httpx.post", return_value=mock_resp) as mock_post:
        res = N8nWebhookTool().execute({"webhook_path": "daily-summary", "payload": {"topic": "ai"}})

    assert res["ok"] is True
    assert res["workflow"] == "daily-summary"
    assert "/webhook/daily-summary" in mock_post.call_args.args[0]
