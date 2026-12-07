"""Phase 1 security hardening and confirmed bug-fix regression tests."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.tools.base import ToolValidationError
from app.tools.desktop import DesktopOpenAppTool, DesktopScreenshotTool
from app.tools.files import resolve_safe_path
from app.tools.system import ListDirectoryTool


def test_spa_route_blocks_path_traversal(app_client: TestClient) -> None:
    for bad_path in ["/%2e%2e/backend/.env", "/../autopilot.db", "/..%5cbackend", "/.env", "/autopilot.db"]:
        resp = app_client.get(bad_path)
        assert resp.status_code in (403, 404)
        assert "API_KEY" not in resp.text

    # Also verify direct handler call with raw traversal sequence cannot escape dist
    import types
    serve_fn = next(r.endpoint for r in app_client.app.routes if getattr(r, "name", "") == "serve_spa")
    res_direct = serve_fn("../backend/.env", types.SimpleNamespace(scope={"raw_path": b"/../backend/.env"}))
    assert res_direct.status_code == 403


def test_cors_disallows_arbitrary_external_origin(app_client: TestClient) -> None:
    resp = app_client.options(
        "/api/health",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert resp.headers.get("access-control-allow-origin") != "*"
    assert resp.headers.get("access-control-allow-origin") != "https://evil.example.com"

    ok = app_client.get("/api/health", headers={"Origin": "http://127.0.0.1:8000"})
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:8000"


def test_opt_in_api_token_enforces_mutating_requests(app_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOPILOT_API_TOKEN", "top-secret-token")
    status_resp = app_client.get("/api/auth/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["auth_required"] is True

    # Mutating without token -> 401
    denied = app_client.post("/api/tools/current_datetime/test", json={"params": {}})
    assert denied.status_code == 401

    # Mutating with valid bearer token -> 200
    allowed = app_client.post(
        "/api/tools/current_datetime/test",
        json={"params": {}},
        headers={"Authorization": "Bearer top-secret-token"},
    )
    assert allowed.status_code == 200
    assert allowed.json()["ok"] is True


def test_desktop_open_app_blocks_shell_injection() -> None:
    tool = DesktopOpenAppTool()
    for bad in ["calc && whoami", "notepad; dir", "cmd.exe /c echo pwn", "powershell -Command ls"]:
        with pytest.raises(ToolValidationError):
            tool.execute({"app": bad})


def test_desktop_screenshot_has_path_import_and_sandbox_check() -> None:
    tool = DesktopScreenshotTool()
    with pytest.raises(ToolValidationError):
        tool.execute({"path": "../../outside.png"})
    # Ensure Path is imported cleanly when Pillow runs or handles display errors without NameError
    with patch("PIL.ImageGrab.grab", side_effect=OSError("headless display")):
        with pytest.raises(Exception) as exc_info:
            tool.execute({})
        assert not isinstance(exc_info.value, NameError)


def test_file_sandbox_restricts_sensitive_and_parent_paths(tmp_db: str) -> None:
    for sensitive in ["../.env", "backend/.env", "autopilot.db", "~/Documents/secret.txt"]:
        with pytest.raises(ToolValidationError):
            resolve_safe_path(sensitive)
    with pytest.raises(ToolValidationError):
        ListDirectoryTool().execute({"path": os.path.expanduser("~")})


def test_search_offline_returns_structured_error_instead_of_500(app_client: TestClient) -> None:
    with patch("app.tools.web_search._ddg_search", side_effect=RuntimeError("offline rate limit")):
        resp = app_client.post("/api/search", json={"query": "python automation", "mode": "quick"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["results"] == []
    assert "error" in body


def test_social_post_accepts_text_and_content_aliases(app_client: TestClient) -> None:
    res = app_client.post("/api/social/post", json={"platform": "x", "text": "Hello from test"})
    assert res.status_code == 200
    body = res.json()
    assert body.get("configured") is False or body.get("ok") is not None
