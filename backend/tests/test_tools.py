"""Tests for AutoPilot tool implementations (all external services mocked)."""
from __future__ import annotations

import builtins
import json
import os
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.config import SANDBOX_ROOT
from app.tools.base import ToolExecutionError, ToolValidationError
from app.tools.content import YouTubeTopicIdeasTool
from app.tools.desktop import DesktopWindowListTool
from app.tools.files import FileReadTool, FileWriteTool, resolve_safe_path
from app.tools.social import YouTubeUploadTool
from app.tools.system import CurrentDateTimeTool
from app.tools.web_search import WebSearchTool


def test_file_read_txt(sample_txt: str) -> None:
    tool = FileReadTool()
    result = tool.execute({"path": sample_txt})
    assert "Hello AutoPilot!" in result["content"]
    assert result["size"] > 0


def test_file_read_csv(sample_csv: str) -> None:
    tool = FileReadTool()
    result = tool.execute({"path": sample_csv})
    assert "Alice" in result["content"]
    assert "Bob" in result["content"]


def test_file_write_creates_file() -> None:
    os.makedirs(SANDBOX_ROOT, exist_ok=True)
    target = Path(SANDBOX_ROOT) / "pytest_write_test.txt"
    try:
        tool = FileWriteTool()
        result = tool.execute({"path": str(target), "content": "AutoPilot test content"})
        assert target.exists()
        assert target.read_text(encoding="utf-8") == "AutoPilot test content"
        assert result["bytes_written"] > 0
    finally:
        if target.exists():
            target.unlink()


def test_resolve_safe_path_no_traversal() -> None:
    with pytest.raises(ToolValidationError):
        resolve_safe_path("../../etc/passwd")


def test_web_search_returns_results() -> None:
    fake_hits = [
        {"title": "Result 1", "href": "https://example.com/1", "body": "Snippet 1"},
        {"title": "Result 2", "href": "https://example.com/2", "body": "Snippet 2"},
        {"title": "Result 3", "href": "https://example.com/3", "body": "Snippet 3"},
    ]
    mock_ddgs_instance = MagicMock()
    mock_ddgs_instance.__enter__.return_value = mock_ddgs_instance
    mock_ddgs_instance.__exit__.return_value = False
    mock_ddgs_instance.text.return_value = fake_hits

    fake_ddg_module = types.SimpleNamespace(DDGS=MagicMock(return_value=mock_ddgs_instance))
    with patch.dict(sys.modules, {"duckduckgo_search": fake_ddg_module}), patch(
        "app.tools.web_search._wiki_summary", return_value=None
    ):
        result = WebSearchTool().execute({"query": "python automation", "include_wikipedia": False})

    assert len(result["results"]) == 3
    assert result["results"][0]["title"] == "Result 1"


def test_web_search_handles_error() -> None:
    mock_ddgs_instance = MagicMock()
    mock_ddgs_instance.__enter__.return_value = mock_ddgs_instance
    mock_ddgs_instance.__exit__.return_value = False
    mock_ddgs_instance.text.side_effect = RuntimeError("Network timeout")

    fake_ddg_module = types.SimpleNamespace(DDGS=MagicMock(return_value=mock_ddgs_instance))
    with patch.dict(sys.modules, {"duckduckgo_search": fake_ddg_module}):
        with pytest.raises(ToolExecutionError, match="DuckDuckGo search failed"):
            WebSearchTool().execute({"query": "python automation", "include_wikipedia": False})


def test_youtube_topic_ideas_returns_structured() -> None:
    ideas_payload = [
        {
            "title": "Build an AI Agent in Python",
            "hook": "Stop paying for SaaS agents.",
            "description": "Learn how to build a local agent with Ollama.",
            "estimated_demand": "High",
            "keywords": ["python", "ai", "ollama", "agent", "automation"],
        },
        {
            "title": "5 Python Automation Scripts",
            "hook": "Save 10 hours a week.",
            "description": "Five practical scripts you can run today.",
            "estimated_demand": "Very High",
            "keywords": ["python", "scripts", "productivity", "automation", "cli"],
        },
    ]
    mock_chat_reply = {
        "message": {"content": json.dumps(ideas_payload)},
        "content": json.dumps(ideas_payload),
        "thinking": "",
        "tool_calls": [],
    }
    with patch("app.llm.client.OllamaClient.chat", return_value=mock_chat_reply):
        result = YouTubeTopicIdeasTool().execute({"seed_topic": "Python AI", "count": 2})

    assert result["count_returned"] == 2
    assert len(result["ideas"]) == 2
    assert result["ideas"][0]["title"] == "Build an AI Agent in Python"


def test_social_youtube_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.delenv(var, raising=False)

    result = YouTubeUploadTool().execute({"file_path": "demo.mp4", "title": "My Video"})
    assert result["configured"] is False
    assert "YOUTUBE_CLIENT_ID" in result["required_env_vars"]


def test_system_info_returns_datetime() -> None:
    result = CurrentDateTimeTool().execute({})
    assert "iso" in result
    assert "date" in result
    assert "time" in result
    assert "unix" in result


def test_desktop_window_list_graceful_error(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def _mock_import(name, *args, **kwargs):
        if name == "pywinauto":
            raise ImportError("pywinauto is not available on this OS")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _mock_import)
    result = DesktopWindowListTool().execute({})
    assert result["count"] == 0
    assert result["windows"] == []
