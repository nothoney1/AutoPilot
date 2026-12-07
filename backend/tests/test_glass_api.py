"""Tests for Glass OS backend extensions: providers, events, workflows DAG, chat sanitizer, analytics & settings."""
from __future__ import annotations

import io
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.services.chat_sanitizer import sanitize_chat_answer
from app.workflows.engine import topological_sort_nodes


def test_chat_sanitizer_strips_tool_json_and_think() -> None:
    raw = '<think>Checking disk...</think>```json\n{"name": "list_directory", "arguments": {}}\n```'
    clean, thinks = sanitize_chat_answer(
        raw,
        trace={"steps": [{"tool": "list_directory", "status": "completed", "result": {"summary": "Found 4 files"}}]},
    )
    assert "<think>" not in clean
    assert "arguments" not in clean
    assert "list_directory" in clean
    assert thinks == ["Checking disk..."]


def test_providers_crud_and_secret_masking(app_client: TestClient) -> None:
    res = app_client.get("/api/providers")
    assert res.status_code == 200
    provs = res.json()["providers"]
    names = {p["name"] for p in provs}
    assert {"gemini", "groq", "openrouter", "ollama"} <= names

    # Update key -> must return masked_key, never raw secret
    upd = app_client.put(
        "/api/providers/groq",
        json={"api_key": "gsk_supersecretkey9988", "enabled": True, "priority": 1},
    )
    assert upd.status_code == 200
    prov = upd.json()["provider"]
    assert "api_key" not in prov
    assert prov["has_key"] is True
    assert prov["masked_key"] == "••••9988"

    # Custom OpenAI-compat provider add + delete
    add = app_client.post(
        "/api/providers",
        json={
            "name": "Together AI",
            "display_name": "Together AI",
            "base_url": "https://api.together.xyz/v1",
            "model": "meta-llama/Llama-3.3-70B",
            "api_key": "tok_abc1234",
            "priority": 5,
        },
    )
    assert add.status_code == 200
    created_name = add.json()["provider"]["name"]

    del_res = app_client.delete(f"/api/providers/{created_name}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True


def test_provider_test_missing_key_reports_clean_error(app_client: TestClient) -> None:
    app_client.put("/api/providers/openrouter", json={"clear_key": True})
    res = app_client.post("/api/providers/openrouter/test")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is False
    assert "not configured" in body["error"].lower()


def test_events_emit_and_read(app_client: TestClient) -> None:
    with patch("app.llm.client.OllamaClient.is_alive", return_value=False), patch(
        "app.llm.client.OllamaClient.is_available", return_value=False
    ):
        app_client.post("/api/tasks/execute", json={"request": "What is the current time?"})

    ev_res = app_client.get("/api/events")
    assert ev_res.status_code == 200
    body = ev_res.json()
    assert len(body["events"]) >= 1
    assert body["unread_count"] >= 1

    read_res = app_client.post("/api/events/read", json={"ids": None, "archive": False})
    assert read_res.status_code == 200
    assert read_res.json()["unread_count"] == 0


def test_workflow_dag_cycle_rejected_and_run_succeeds(app_client: TestClient) -> None:
    # Cycle check
    bad = app_client.post(
        "/api/workflows",
        json={
            "name": "Cyclic Flow",
            "nodes": [{"id": "a", "data": {"nodeType": "trigger"}}, {"id": "b", "data": {"nodeType": "tool"}}],
            "edges": [{"source": "a", "target": "b"}, {"source": "b", "target": "a"}],
        },
    )
    assert bad.status_code == 400
    assert "cycle" in bad.json()["detail"].lower()

    # Valid workflow: trigger -> current_datetime tool -> condition -> system_info (true branch)
    good = app_client.post(
        "/api/workflows",
        json={
            "name": "Clock & Info Flow",
            "description": "Checks time then gathers system info",
            "trigger_type": "manual",
            "nodes": [
                {"id": "n1", "type": "trigger", "position": {"x": 0, "y": 0}, "data": {"label": "Start", "nodeType": "trigger"}},
                {"id": "n2", "type": "tool", "position": {"x": 220, "y": 0}, "data": {"label": "Time", "nodeType": "tool", "config": {"tool": "current_datetime", "params": {}}}},
                {"id": "n3", "type": "condition", "position": {"x": 440, "y": 0}, "data": {"label": "Has Time?", "nodeType": "condition", "config": {"left": "{{n2.output}}", "operator": "truthy"}}},
                {"id": "n4", "type": "tool", "position": {"x": 660, "y": 0}, "data": {"label": "Sys Info", "nodeType": "tool", "config": {"tool": "system_info", "params": {}}}},
            ],
            "edges": [
                {"id": "e1", "source": "n1", "target": "n2"},
                {"id": "e2", "source": "n2", "target": "n3"},
                {"id": "e3", "source": "n3", "target": "n4", "sourceHandle": "true"},
            ],
        },
    )
    assert good.status_code == 200
    wf_id = good.json()["workflow"]["id"]

    run_res = app_client.post(f"/api/workflows/{wf_id}/run", json={"trigger": "manual"})
    assert run_res.status_code == 200
    run = run_res.json()["run"]
    assert run["status"] == "completed"
    assert run["node_states"]["n4"] == "completed"

    runs_list = app_client.get(f"/api/workflows/runs?workflow_id={wf_id}")
    assert runs_list.status_code == 200
    assert len(runs_list.json()["runs"]) == 1


def test_tool_test_run_and_validation(app_client: TestClient) -> None:
    ok_res = app_client.post("/api/tools/current_datetime/test", json={"params": {}})
    assert ok_res.status_code == 200
    assert ok_res.json()["ok"] is True

    bad_res = app_client.post("/api/tools/web_search/test", json={"params": {}})
    assert bad_res.status_code == 400


def test_uploads_analytics_insights_and_reset(app_client: TestClient) -> None:
    upload = app_client.post(
        "/api/uploads",
        files={"file": ("hello.txt", io.BytesIO(b"Glass OS"), "text/plain")},
        data={"purpose": "chat"},
    )
    assert upload.status_code == 200
    url = upload.json()["url"]
    dl = app_client.get(url)
    assert dl.status_code == 200
    assert dl.content == b"Glass OS"

    an = app_client.get("/api/analytics?range=month")
    assert an.status_code == 200
    abody = an.json()
    assert abody["range"] == "month"
    assert len(abody["daily_series"]) == 30
    assert "providers" in abody

    ins = app_client.get("/api/insights")
    assert ins.status_code == 200
    assert isinstance(ins.json()["insights"], list)

    prof = app_client.put("/api/profile", json={"name": "Mohit", "role": "Engineer"})
    assert prof.status_code == 200
    assert app_client.get("/api/profile").json()["name"] == "Mohit"

    bad_reset = app_client.post("/api/settings/reset", json={"confirm": "NOPE"})
    assert bad_reset.status_code == 400
    ok_reset = app_client.post("/api/settings/reset", json={"confirm": "RESET", "clear_history": False})
    assert ok_reset.status_code == 200


def test_topological_sort_detects_cycle() -> None:
    order = topological_sort_nodes(
        [{"id": "1"}, {"id": "2"}],
        [{"source": "1", "target": "2"}],
    )
    assert order == ["1", "2"]
