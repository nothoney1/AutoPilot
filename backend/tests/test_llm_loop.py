"""Tests for OllamaClient and ToolCallingLoop (no live Ollama required)."""
from __future__ import annotations

from typing import Any, Dict
from unittest.mock import MagicMock, patch

import httpx

from app.llm.client import OllamaClient
from app.llm.loop import ToolCallingLoop
from app.tools.base import BaseTool
from app.tools.registry import ToolRegistry


class _DummySearchTool(BaseTool):
    name = "web_search"
    description = "Dummy search tool for testing."
    primary_intents = ["search"]
    required_inputs = ["query"]
    parameters = {"query": {"type": "string", "description": "Query string"}}

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        return {"results": [{"title": "Example", "url": "https://example.com"}]}


class _FailingTool(BaseTool):
    name = "web_search"
    description = "Tool that raises an unexpected error."
    primary_intents = ["search"]
    required_inputs = ["query"]
    parameters = {"query": {"type": "string", "description": "Query string"}}

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        raise RuntimeError("Simulated tool crash")


def _make_registry(tool: BaseTool) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(tool)
    return reg


def test_client_alive_when_ollama_reachable() -> None:
    client = OllamaClient(url="http://localhost:11434")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    with patch("app.llm.client.httpx.get", return_value=mock_resp) as mock_get:
        assert client.is_alive() is True
        mock_get.assert_called_once()


def test_client_dead_when_ollama_down() -> None:
    client = OllamaClient(url="http://localhost:11434")
    with patch(
        "app.llm.client.httpx.get",
        side_effect=httpx.ConnectError("Connection refused"),
    ):
        assert client.is_alive() is False


def test_chat_returns_tool_calls(mock_ollama_response: Dict[str, Any]) -> None:
    client = OllamaClient(url="http://localhost:11434")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = mock_ollama_response

    with patch("app.llm.client.httpx.post", return_value=mock_resp):
        reply = client.chat([{"role": "user", "content": "Search python automation"}])

    assert len(reply["tool_calls"]) == 1
    assert reply["tool_calls"][0]["name"] == "web_search"
    assert reply["tool_calls"][0]["arguments"] == {"query": "python automation 2024"}


def test_chat_returns_final_answer(mock_ollama_final: Dict[str, Any]) -> None:
    client = OllamaClient(url="http://localhost:11434")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = mock_ollama_final

    with patch("app.llm.client.httpx.post", return_value=mock_resp):
        reply = client.chat([{"role": "user", "content": "Give me python ideas"}])

    assert reply["tool_calls"] == []
    assert "python automation ideas" in reply["content"]


def test_loop_executes_one_tool_call(tmp_db: str) -> None:
    client = OllamaClient()
    registry = _make_registry(_DummySearchTool())
    loop = ToolCallingLoop(client=client, registry=registry, max_iterations=5)

    first_reply = {
        "content": "",
        "thinking": "Calling web_search",
        "tool_calls": [{"name": "web_search", "arguments": {"query": "python 2024"}}],
    }
    second_reply = {
        "content": "Here are the search results.",
        "thinking": "",
        "tool_calls": [],
    }

    with patch.object(client, "is_alive", return_value=True), patch.object(
        client, "chat", side_effect=[first_reply, second_reply]
    ):
        trace = loop.run("Find python 2024 info")

    assert len(trace.tool_calls) == 1
    assert trace.tool_calls[0].tool_name == "web_search"
    assert trace.tool_calls[0].error is None
    assert trace.final_answer == "Here are the search results."


def test_loop_stops_at_max_iterations(tmp_db: str) -> None:
    client = OllamaClient()
    registry = _make_registry(_DummySearchTool())
    loop = ToolCallingLoop(client=client, registry=registry, max_iterations=3)

    always_tool = {
        "content": "Still searching...",
        "thinking": "Need more data",
        "tool_calls": [{"name": "web_search", "arguments": {"query": "loop"}}],
    }

    with patch.object(client, "is_alive", return_value=True), patch.object(
        client, "chat", return_value=always_tool
    ):
        trace = loop.run("Infinite loop test")

    assert trace.iterations == 3
    assert len(trace.tool_calls) == 3


def test_loop_fallback_when_offline(tmp_db: str) -> None:
    client = OllamaClient()
    registry = _make_registry(_DummySearchTool())
    loop = ToolCallingLoop(client=client, registry=registry, max_iterations=5)

    with patch.object(client, "is_alive", return_value=False):
        trace = loop.run("Hello?")

    assert trace.iterations == 0
    assert "Ollama not reachable" in trace.final_answer


def test_loop_captures_thinking_snippets(tmp_db: str) -> None:
    client = OllamaClient()
    registry = _make_registry(_DummySearchTool())
    loop = ToolCallingLoop(client=client, registry=registry, max_iterations=5)

    reply_with_thinking = {
        "content": "Final answer.",
        "thinking": "Let me think step by step about this query.",
        "tool_calls": [],
    }

    with patch.object(client, "is_alive", return_value=True), patch.object(
        client, "chat", return_value=reply_with_thinking
    ):
        trace = loop.run("Think about this")

    assert len(trace.thinking_snippets) == 1
    assert "step by step" in trace.thinking_snippets[0]


def test_loop_tool_execution_error_continues(tmp_db: str) -> None:
    client = OllamaClient()
    registry = _make_registry(_FailingTool())
    loop = ToolCallingLoop(client=client, registry=registry, max_iterations=5)

    first_reply = {
        "content": "",
        "thinking": "",
        "tool_calls": [{"name": "web_search", "arguments": {"query": "boom"}}],
    }
    second_reply = {
        "content": "Handled the error gracefully.",
        "thinking": "",
        "tool_calls": [],
    }

    with patch.object(client, "is_alive", return_value=True), patch.object(
        client, "chat", side_effect=[first_reply, second_reply]
    ):
        trace = loop.run("Trigger failing tool")

    assert len(trace.tool_calls) == 1
    assert trace.tool_calls[0].error is not None
    assert "Simulated tool crash" in trace.tool_calls[0].error
    assert trace.final_answer == "Handled the error gracefully."


def test_build_schemas_returns_valid_openai_format() -> None:
    client = OllamaClient()
    registry = ToolRegistry().register_defaults()
    loop = ToolCallingLoop(client=client, registry=registry)

    schemas = loop._build_schemas()

    assert len(schemas) > 0
    for schema in schemas:
        assert schema["type"] == "function"
        assert "function" in schema
        assert isinstance(schema["function"]["name"], str)
        assert len(schema["function"]["name"]) > 0
