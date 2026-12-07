"""Web authentication helpers for AutoPilot.

Accounts sign in with Google (OAuth 2.0 / OpenID Connect) and are kept in the
local SQLite database. Sessions are opaque bearer tokens stored in the
`sessions` table, so no external auth service or paid plan is required.
"""
from __future__ import annotations

import os
import secrets
import urllib.parse
from typing import Any, Dict, Optional

import httpx

from app.database import now_iso
from app.database_glass import (
    count_users,
    create_oauth_state,
    create_oauth_user,
    create_session,
    consume_oauth_state,
    get_session_user,
    get_user_by_email,
    get_user_by_google_sub,
    link_google_identity,
    update_user,
)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

DEFAULT_REDIRECT_URI = "http://127.0.0.1:8000/api/auth/google/callback"
DEFAULT_FRONTEND_ORIGIN = "http://127.0.0.1:5173"


def google_config() -> Dict[str, Any]:
    client_id = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    redirect_uri = (os.getenv("GOOGLE_REDIRECT_URI") or "").strip() or DEFAULT_REDIRECT_URI
    frontend_origin = (os.getenv("FRONTEND_ORIGIN") or "").strip().rstrip("/") or DEFAULT_FRONTEND_ORIGIN
    owner_emails = [
        e.strip().lower()
        for e in (os.getenv("OWNER_EMAIL") or "").replace(";", ",").split(",")
        if e.strip()
    ]
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "frontend_origin": frontend_origin,
        "owner_emails": owner_emails,
        "enabled": bool(client_id and client_secret),
    }


def build_google_auth_url(state: str, config: Optional[Dict[str, Any]] = None) -> str:
    cfg = config or google_config()
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "online",
        "prompt": "select_account",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_google_code(code: str, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = config or google_config()
    resp = httpx.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": cfg["redirect_uri"],
            "grant_type": "authorization_code",
        },
        timeout=20.0,
        headers={"Accept": "application/json"},
    )
    if resp.status_code != 200:
        raise ValueError(f"Google token exchange failed ({resp.status_code})")
    payload = resp.json()
    if not payload.get("access_token"):
        raise ValueError("Google token exchange returned no access token")
    return payload


def fetch_google_profile(access_token: str) -> Dict[str, Any]:
    resp = httpx.get(
        GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20.0,
    )
    if resp.status_code != 200:
        raise ValueError(f"Google profile lookup failed ({resp.status_code})")
    profile = resp.json()
    if not profile.get("sub"):
        raise ValueError("Google profile is missing a subject identifier")
    return profile


def _unique_username(email: str, db_path: Optional[str] = None) -> str:
    from app.database_glass import get_user_by_username

    local = (email.split("@")[0] if "@" in email else email) or "user"
    base = "".join(ch for ch in local if ch.isalnum() or ch in "._-")[:40] or "user"
    candidate = base
    suffix = 1
    while get_user_by_username(candidate, db_path=db_path):
        suffix += 1
        candidate = f"{base}{suffix}"
    return candidate


def upsert_google_user(profile: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Find or create the local account for a verified Google profile."""
    cfg = google_config()
    sub = str(profile["sub"])
    email = (profile.get("email") or "").strip().lower()
    if not email:
        raise ValueError("Google account has no email address")
    if profile.get("email_verified") is False:
        raise ValueError("Google account email is not verified")

    user = get_user_by_google_sub(sub, db_path=db_path)
    if not user:
        user = get_user_by_email(email, db_path=db_path)
    if user:
        if user.get("disabled"):
            raise ValueError("This account has been disabled by the owner")
        if user.get("google_sub") != sub:
            link_google_identity(user["id"], sub, email, db_path=db_path)
        update_user(user["id"], {"last_login_at": now_iso()}, db_path=db_path)
        return get_user_by_google_sub(sub, db_path=db_path) or user

    is_first_account = count_users(db_path=db_path) == 0
    is_configured_owner = bool(cfg["owner_emails"]) and email in cfg["owner_emails"]
    role = "owner" if is_first_account or is_configured_owner else "user"
    username = _unique_username(email, db_path=db_path)
    display_name = (profile.get("name") or "").strip() or username
    return create_oauth_user(
        username=username,
        email=email,
        google_sub=sub,
        role=role,
        display_name=display_name,
        db_path=db_path,
    )


def extract_session_token(request: Any) -> str:
    try:
        auth = request.headers.get("authorization") or request.headers.get("Authorization") or ""
    except Exception:
        auth = ""
    if isinstance(auth, str) and auth.lower().startswith("bearer "):
        return auth[7:].strip()
    try:
        cookie = request.cookies.get("autopilot_session") if hasattr(request, "cookies") else None
        if cookie:
            return str(cookie).strip()
    except Exception:
        pass
    try:
        t = request.headers.get("x-session-token") or request.headers.get("X-Session-Token")
        if t:
            return str(t).strip()
    except Exception:
        pass
    return ""


def current_user(request: Any, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    token = extract_session_token(request)
    if not token:
        return None
    return get_session_user(token, db_path=db_path)


def require_user(request: Any, db_path: Optional[str] = None) -> Dict[str, Any]:
    user = current_user(request, db_path=db_path)
    if not user:
        raise PermissionError("Authentication required")
    return user


def require_owner(request: Any, db_path: Optional[str] = None) -> Dict[str, Any]:
    user = require_user(request, db_path=db_path)
    if user.get("role") != "owner":
        raise PermissionError("Owner role required")
    return user


def public_user(user: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": user["id"],
        "username": user["username"],
        "email": user.get("email"),
        "role": user["role"],
        "display_name": user.get("display_name") or user["username"],
        "disabled": bool(user.get("disabled")),
        "created_at": user.get("created_at"),
        "last_login_at": user.get("last_login_at"),
    }


def start_google_login(next_path: str = "/", db_path: Optional[str] = None) -> str:
    state = secrets.token_urlsafe(32)
    create_oauth_state(state, next_path=next_path or "/", db_path=db_path)
    return build_google_auth_url(state)


def finish_google_login(
    code: str, state: str, db_path: Optional[str] = None
) -> tuple[Dict[str, Any], str, str]:
    next_path = consume_oauth_state(state, db_path=db_path)
    if next_path is None:
        raise ValueError("Sign-in link expired. Please try again.")
    tokens = exchange_google_code(code)
    profile = fetch_google_profile(tokens["access_token"])
    user = upsert_google_user(profile, db_path=db_path)
    token = create_session(user["id"], db_path=db_path)
    return user, token, next_path


def google_redirect_target(token: str, next_path: str = "/") -> str:
    cfg = google_config()
    target = next_path if next_path.startswith("/") else "/"
    query = urllib.parse.urlencode({"token": token, "next": target})
    return f"{cfg['frontend_origin']}/login?{query}"
