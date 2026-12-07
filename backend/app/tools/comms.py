"""Communication tools: Gmail send/draft and Google Calendar event creation.

All tools check for required OAuth environment variables before making any
API call. Missing credentials return a helpful configuration dict rather than
raising an exception.
"""
from __future__ import annotations

import base64
import email.mime.multipart
import email.mime.text
import os
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _env(*names: str) -> Dict[str, str | None]:
    return {n: os.getenv(n) for n in names}


def _missing(env_map: Dict[str, str | None]) -> List[str]:
    return [k for k, v in env_map.items() if not v]


def _not_configured(tool_name: str, required_vars: List[str]) -> Dict[str, Any]:
    return {
        "configured": False,
        "tool": tool_name,
        "message": (
            f"{tool_name} requires these environment variables to be set: "
            + ", ".join(required_vars)
        ),
        "required_env_vars": required_vars,
    }


def _google_creds(client_id: str, client_secret: str, refresh_token: str,
                  scopes: List[str]):
    """Return a refreshed google.oauth2.credentials.Credentials object."""
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
    except ImportError as exc:
        raise ToolExecutionError(
            f"google-auth is not installed: {exc}. "
            "Run: pip install google-auth google-api-python-client"
        )
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=scopes,
    )
    try:
        creds.refresh(Request())
    except Exception as exc:
        raise ToolExecutionError(f"Cannot refresh Google credentials: {exc}")
    return creds


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------

_GMAIL_VARS = ["GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN"]
_GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]


def _build_gmail_service(env: Dict[str, str | None]):
    creds = _google_creds(
        env["GMAIL_CLIENT_ID"],
        env["GMAIL_CLIENT_SECRET"],
        env["GMAIL_REFRESH_TOKEN"],
        _GMAIL_SCOPES,
    )
    try:
        from googleapiclient.discovery import build
        return build("gmail", "v1", credentials=creds)
    except Exception as exc:
        raise ToolExecutionError(f"Cannot build Gmail service: {exc}")


def _make_message(to: str, subject: str, body: str,
                  cc: str = "", bcc: str = "") -> Dict[str, str]:
    """Build a base64url-encoded RFC 2822 message dict."""
    mime_msg = email.mime.multipart.MIMEMultipart("alternative")
    mime_msg["To"] = to
    mime_msg["Subject"] = subject
    if cc:
        mime_msg["Cc"] = cc
    if bcc:
        mime_msg["Bcc"] = bcc
    mime_msg.attach(email.mime.text.MIMEText(body, "plain", "utf-8"))
    raw = base64.urlsafe_b64encode(mime_msg.as_bytes()).decode()
    return {"raw": raw}


class EmailSendTool(BaseTool):
    name = "email_send"
    description = (
        "Send an email via Gmail. "
        "Requires GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN."
    )
    primary_intents = ["email", "gmail", "send", "comms"]
    secondary_intents = ["communication", "notify"]
    required_inputs = ["to", "subject", "body"]
    parameters = {
        "to": {"type": "string", "description": "Recipient email address."},
        "subject": {"type": "string", "description": "Email subject line."},
        "body": {"type": "string", "description": "Email body (plain text)."},
        "cc": {"type": "string", "description": "CC recipients (comma-separated)."},
        "bcc": {
            "type": "string",
            "description": "BCC recipients (comma-separated).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_GMAIL_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        to = str(payload.get("to") or "").strip()
        subject = str(payload.get("subject") or "").strip()
        body = str(payload.get("body") or "").strip()
        if not to:
            raise ToolValidationError("to is required.")
        if not subject:
            raise ToolValidationError("subject is required.")
        if not body:
            raise ToolValidationError("body is required.")

        service = _build_gmail_service(env)
        message = _make_message(
            to=to,
            subject=subject,
            body=body,
            cc=str(payload.get("cc") or ""),
            bcc=str(payload.get("bcc") or ""),
        )
        try:
            sent = (
                service.users()
                .messages()
                .send(userId="me", body=message)
                .execute()
            )
        except Exception as exc:
            raise ToolExecutionError(f"Gmail send failed: {exc}")

        return {
            "success": True,
            "message_id": sent.get("id", ""),
            "thread_id": sent.get("threadId", ""),
            "to": to,
            "subject": subject,
        }


class EmailDraftTool(BaseTool):
    name = "email_draft"
    description = (
        "Save an email as a Gmail draft (does not send). "
        "Requires GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN."
    )
    primary_intents = ["email", "gmail", "draft", "comms"]
    secondary_intents = ["communication"]
    required_inputs = ["to", "subject", "body"]
    parameters = {
        "to": {"type": "string", "description": "Recipient email address."},
        "subject": {"type": "string", "description": "Email subject line."},
        "body": {"type": "string", "description": "Email body (plain text)."},
        "cc": {"type": "string", "description": "CC recipients (comma-separated)."},
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_GMAIL_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        to = str(payload.get("to") or "").strip()
        subject = str(payload.get("subject") or "").strip()
        body = str(payload.get("body") or "").strip()
        if not to:
            raise ToolValidationError("to is required.")
        if not subject:
            raise ToolValidationError("subject is required.")
        if not body:
            raise ToolValidationError("body is required.")

        service = _build_gmail_service(env)
        message = _make_message(
            to=to,
            subject=subject,
            body=body,
            cc=str(payload.get("cc") or ""),
        )
        try:
            draft = (
                service.users()
                .drafts()
                .create(userId="me", body={"message": message})
                .execute()
            )
        except Exception as exc:
            raise ToolExecutionError(f"Gmail draft failed: {exc}")

        return {
            "success": True,
            "draft_id": draft.get("id", ""),
            "to": to,
            "subject": subject,
        }


# ---------------------------------------------------------------------------
# Google Calendar
# ---------------------------------------------------------------------------

_CAL_VARS = [
    "GOOGLE_CALENDAR_CLIENT_ID",
    "GOOGLE_CALENDAR_CLIENT_SECRET",
    "GOOGLE_CALENDAR_REFRESH_TOKEN",
]
_CAL_SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def _build_calendar_service(env: Dict[str, str | None]):
    creds = _google_creds(
        env["GOOGLE_CALENDAR_CLIENT_ID"],
        env["GOOGLE_CALENDAR_CLIENT_SECRET"],
        env["GOOGLE_CALENDAR_REFRESH_TOKEN"],
        _CAL_SCOPES,
    )
    try:
        from googleapiclient.discovery import build
        return build("calendar", "v3", credentials=creds)
    except Exception as exc:
        raise ToolExecutionError(f"Cannot build Calendar service: {exc}")


class CalendarCreateEventTool(BaseTool):
    name = "calendar_create_event"
    description = (
        "Create a Google Calendar event. "
        "Requires GOOGLE_CALENDAR_CLIENT_ID, GOOGLE_CALENDAR_CLIENT_SECRET, "
        "GOOGLE_CALENDAR_REFRESH_TOKEN."
    )
    primary_intents = ["calendar", "event", "schedule", "comms"]
    secondary_intents = ["google", "meeting"]
    required_inputs = ["title", "start", "end"]
    parameters = {
        "title": {"type": "string", "description": "Event title / summary."},
        "start": {
            "type": "string",
            "description": "ISO 8601 start datetime (e.g. 2024-12-01T10:00:00).",
        },
        "end": {
            "type": "string",
            "description": "ISO 8601 end datetime.",
        },
        "description": {
            "type": "string",
            "description": "Event description (optional).",
        },
        "attendees": {
            "type": "array",
            "description": "List of attendee email addresses.",
        },
        "timezone": {
            "type": "string",
            "description": "IANA timezone (default UTC).",
        },
        "calendar_id": {
            "type": "string",
            "description": "Calendar ID (default 'primary').",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_CAL_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        title = str(payload.get("title") or "").strip()
        start = str(payload.get("start") or "").strip()
        end = str(payload.get("end") or "").strip()
        if not title:
            raise ToolValidationError("title is required.")
        if not start:
            raise ToolValidationError("start datetime is required.")
        if not end:
            raise ToolValidationError("end datetime is required.")

        tz = str(payload.get("timezone") or "UTC")
        calendar_id = str(payload.get("calendar_id") or "primary")
        raw_attendees = payload.get("attendees") or []
        if isinstance(raw_attendees, str):
            import json as _json
            try:
                raw_attendees = _json.loads(raw_attendees)
            except Exception:
                raw_attendees = [a.strip() for a in raw_attendees.split(",") if a.strip()]
        attendees = [{"email": str(a)} for a in raw_attendees if str(a).strip()]

        event_body: Dict[str, Any] = {
            "summary": title,
            "description": str(payload.get("description") or ""),
            "start": {"dateTime": start, "timeZone": tz},
            "end": {"dateTime": end, "timeZone": tz},
            "attendees": attendees,
        }

        service = _build_calendar_service(env)
        try:
            event = (
                service.events()
                .insert(calendarId=calendar_id, body=event_body,
                        sendUpdates="all" if attendees else "none")
                .execute()
            )
        except Exception as exc:
            raise ToolExecutionError(f"Calendar event creation failed: {exc}")

        return {
            "success": True,
            "event_id": event.get("id", ""),
            "html_link": event.get("htmlLink", ""),
            "title": title,
            "start": start,
            "end": end,
            "attendees": [a["email"] for a in attendees],
        }


TOOLS = [
    EmailSendTool,
    EmailDraftTool,
    CalendarCreateEventTool,
]
