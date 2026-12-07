"""Shared pytest fixtures for the AutoPilot backend test suite."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Generator

import pytest
from fastapi.testclient import TestClient

from app.config import SANDBOX_ROOT
from app.database import init_db
from app.main import create_app


@pytest.fixture
def tmp_db(tmp_path: Path) -> Generator[str, None, None]:
    """Create a temporary SQLite database, initialize schema, yield path, and clean up."""
    db_file = tmp_path / "autopilot_test.db"
    db_path = str(db_file)
    init_db(db_path)
    yield db_path
    if db_file.exists():
        try:
            db_file.unlink()
        except OSError:
            pass


@pytest.fixture
def app_client(tmp_db: str) -> Generator[TestClient, None, None]:
    """Create a FastAPI TestClient backed by the temporary SQLite database."""
    app = create_app(db_path=tmp_db)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def mock_ollama_response() -> Dict[str, Any]:
    """Sample Ollama /api/chat response containing a tool call and thinking."""
    return {
        "message": {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "function": {
                        "name": "web_search",
                        "arguments": {"query": "python automation 2024"},
                    }
                }
            ],
            "thinking": "Let me search for this...",
        },
        "done": True,
    }


@pytest.fixture
def mock_ollama_final() -> Dict[str, Any]:
    """Sample Ollama /api/chat plain-text final response (no tool calls)."""
    return {
        "message": {
            "role": "assistant",
            "content": "Here are 5 great python automation ideas...",
            "thinking": "",
        },
        "done": True,
    }


@pytest.fixture
def sample_csv() -> Generator[str, None, None]:
    """Create a temporary CSV file inside the allowed sandbox root and return its path."""
    os.makedirs(SANDBOX_ROOT, exist_ok=True)
    fd, path = tempfile.mkstemp(dir=str(SANDBOX_ROOT), suffix=".csv", prefix="test_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write("name,role,score\nAlice,Engineer,95\nBob,Analyst,88\n")
        yield path
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


@pytest.fixture
def sample_txt() -> Generator[str, None, None]:
    """Create a temporary text file inside the allowed sandbox root and return its path."""
    os.makedirs(SANDBOX_ROOT, exist_ok=True)
    fd, path = tempfile.mkstemp(dir=str(SANDBOX_ROOT), suffix=".txt", prefix="test_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("Hello AutoPilot!\nLine 2 of sample text.\n")
        yield path
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
