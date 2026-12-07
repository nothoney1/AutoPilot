"""Web authentication helpers for AutoPilot (offline-first, no external deps).

Uses PBKDF2-HMAC-SHA256 (stdlib) for password hashing and DB-backed session
tokens. Designed so the app keeps working on localhost even when no accounts
have been created yet; accounts become required only after an owner is
bootstrapped.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from typing import Any, Dict, Optional

from app.database_glass import (
    count_owners,
    count_users,
    create_session,
    create_user,
    get_session_user,
    get_user_by_username,
    list_users,
    revoke_session,
    update_user,
)

PBKDF2_ITERS = 200_000
SALT_BYTES = 16


def hash_password(password: str) -> tuple[str, str]:
    salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return salt.hex(), dk.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return hmac.compare_digest(dk.hex(), hash_hex)


def validate_credentials(username: str, password: str) -> Optional[str]:
    if not username or len(username.strip()) < 3:
        return "Username must be at least 3 characters"
    if len(username.strip()) > 64:
        return "Username too long"
    if not password or len(password) < 6:
        return "Password must be at least 6 characters"
    if len(password) > 256:
        return "Password too long"
    return None


def extract_session_token(request: Any) -> str:
    # Authorization: Bearer <token>
    auth = ""
    try:
        auth = request.headers.get("authorization") or request.headers.get("Authorization") or ""
    except Exception:
        auth = ""
    if isinstance(auth, str) and auth.lower().startswith("bearer "):
        return auth[7:].strip()
    # Cookie fallback
    try:
        cookie = request.cookies.get("autopilot_session") if hasattr(request, "cookies") else None
        if cookie:
            return str(cookie).strip()
    except Exception:
        pass
    # X-Session-Token header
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
        "role": user["role"],
        "display_name": user.get("display_name") or user["username"],
        "disabled": bool(user.get("disabled")),
        "created_at": user.get("created_at"),
        "last_login_at": user.get("last_login_at"),
    }


def bootstrap_owner(username: str, password: str, display_name: str = "", db_path: Optional[str] = None) -> tuple[Dict[str, Any], str]:
    if count_users(db_path=db_path) > 0:
        raise ValueError("An account already exists; use login instead.")
    err = validate_credentials(username, password)
    if err:
        raise ValueError(err)
    salt, h = hash_password(password)
    user = create_user(
        username=username.strip(),
        password_hash=h,
        salt=salt,
        role="owner",
        display_name=display_name or username.strip(),
        db_path=db_path,
    )
    token = create_session(user["id"], db_path=db_path)
    return user, token


def login(username: str, password: str, db_path: Optional[str] = None) -> tuple[Dict[str, Any], str]:
    user = get_user_by_username(username, db_path=db_path)
    if not user:
        raise ValueError("Invalid username or password")
    if user.get("disabled"):
        raise ValueError("Account is disabled")
    if not verify_password(password, user["_salt"], user["_password_hash"]):
        raise ValueError("Invalid username or password")
    token = create_session(user["id"], db_path=db_path)
    from app.database import now_iso
    update_user(user["id"], {"last_login_at": now_iso()}, db_path=db_path)
    return user, token
