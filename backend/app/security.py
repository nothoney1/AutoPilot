"""Request security, CORS allowlist, and optional bearer-token authentication."""
from __future__ import annotations

import hmac
import os
from typing import Any, List, Optional

from fastapi import Request
from fastapi.responses import JSONResponse

DEFAULT_ALLOWED_ORIGINS: List[str] = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]

LOCAL_CLIENT_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_PUBLIC_READ_PATHS = {"/api/health", "/api/auth/status"}


def get_allowed_origins() -> List[str]:
    """Return explicit CORS origins (never wildcard '*') from env or localhost defaults."""
    raw = os.getenv("AUTOPILOT_ALLOWED_ORIGINS", "").strip()
    if raw:
        parsed = [o.strip().rstrip("/") for o in raw.split(",") if o.strip() and o.strip() != "*"]
        if parsed:
            return parsed
    return list(DEFAULT_ALLOWED_ORIGINS)


def get_configured_api_token() -> str:
    return os.getenv("AUTOPILOT_API_TOKEN", "").strip()


def is_local_client(host: Optional[str]) -> bool:
    return (host or "").strip() in LOCAL_CLIENT_HOSTS


def extract_token(headers: Any) -> str:
    auth = (headers.get("authorization") or headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (headers.get("x-api-key") or headers.get("X-API-Key") or "").strip()


def check_api_request(request: Request) -> Optional[JSONResponse]:
    """Enforce opt-in bearer token for mutating/non-local API requests and block unauthed remote access."""
    path = request.url.path or ""
    if not path.startswith("/api/"):
        return None
    if request.method == "OPTIONS":
        return None
    if request.method == "GET" and path in _PUBLIC_READ_PATHS:
        return None

    client_host = request.client.host if request.client else ""
    local = is_local_client(client_host)
    configured = get_configured_api_token()

    if configured:
        # Enforce token on mutating methods and all non-localhost callers
        if request.method in _MUTATING_METHODS or not local:
            supplied = extract_token(request.headers)
            if not supplied or not hmac.compare_digest(supplied, configured):
                return JSONResponse(
                    {"detail": "Invalid or missing API token."},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return None

    # Without an API token configured, block non-localhost requests (especially mutating)
    if not local:
        return JSONResponse(
            {"detail": "Remote access blocked unless AUTOPILOT_API_TOKEN is configured."},
            status_code=403,
        )
    return None
