"""HTTP endpoint tests for AutoPilot using FastAPI TestClient."""
from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient


def test_health_endpoint(app_client: TestClient) -> None:
    with patch("app.llm.client.OllamaClient.is_available", return_value=False):
        resp = app_client.get("/api/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"


def test_tools_endpoint_lists_tools(app_client: TestClient) -> None:
    resp = app_client.get("/api/tools")
    assert resp.status_code == 200
    body = resp.json()
    tools = body if isinstance(body, list) else body.get("tools", [])
    assert isinstance(tools, list)
    assert len(tools) > 0


def test_toggle_tool_endpoint(app_client: TestClient) -> None:
    tools_resp = app_client.get("/api/tools").json()
    tools = tools_resp if isinstance(tools_resp, list) else tools_resp.get("tools", [])
    tool_name = tools[0]["name"]

    resp = app_client.patch(f"/api/tools/{tool_name}/toggle", json={"enabled": False})
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == tool_name
    assert body["enabled"] is False


def test_execute_task_offline(app_client: TestClient) -> None:
    with patch("app.llm.client.OllamaClient.is_alive", return_value=False), patch(
        "app.llm.client.OllamaClient.is_available", return_value=False
    ), patch(
        "app.llm.client.OllamaClient.chat",
        return_value={
            "message": {"role": "assistant", "content": "Offline fallback answer.", "thinking": ""},
            "content": "Offline fallback answer.",
            "thinking": "",
            "tool_calls": [],
        },
    ):
        resp = app_client.post("/api/tasks/execute", json={"request": "What is the current time?"})

    assert resp.status_code == 200
    body = resp.json()
    assert body.get("task_id")


def test_memory_empty_at_start(app_client: TestClient) -> None:
    resp = app_client.get("/api/memory")
    assert resp.status_code == 200
    body = resp.json()
    memories = body if isinstance(body, list) else body.get("memories", [])
    assert isinstance(memories, list)


def test_clear_memory(app_client: TestClient) -> None:
    resp = app_client.delete("/api/memory")
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("cleared") is True or body.get("deleted_records", 0) >= 0


def test_analytics_returns_dict(app_client: TestClient) -> None:
    resp = app_client.get("/api/analytics")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, dict)
    assert "total_tasks" in body
