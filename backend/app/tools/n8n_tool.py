"""n8n workflow webhook bridge tool for AutoPilot."""
from __future__ import annotations

import json
from typing import Any, Dict

from app.llm.providers import trigger_n8n
from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError


class N8nWebhookTool(BaseTool):
    name = "n8n_webhook"
    description = (
        "Trigger a local or remote n8n workflow via its Webhook node "
        "and return the workflow's JSON/text response."
    )
    primary_intents = ["n8n", "workflow", "webhook", "automation"]
    secondary_intents = ["schedule", "integration"]
    required_inputs = ["webhook_path"]
    parameters = {
        "webhook_path": {
            "type": "string",
            "description": "The webhook path after /webhook/, e.g. 'daily-summary'.",
        },
        "payload": {
            "type": "object",
            "description": "Optional JSON object payload to POST to the webhook.",
        },
    }

    def validate_inputs(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        data = dict(payload or {})
        if not data.get("webhook_path") and data.get("path"):
            data["webhook_path"] = data["path"]
        return super().validate_inputs(data)

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        webhook_path = str(payload.get("webhook_path") or "").strip()
        if not webhook_path:
            raise ToolValidationError("webhook_path is required.")
        body = payload.get("payload")
        if isinstance(body, str):
            try:
                body = json.loads(body)
            except ValueError:
                body = {"input": body}
        if body is not None and not isinstance(body, dict):
            body = {"value": body}

        try:
            return trigger_n8n(webhook_path=webhook_path, payload=body or {})
        except Exception as exc:
            raise ToolExecutionError(
                f"Failed to trigger n8n webhook '{webhook_path}': {exc}"
            ) from exc


TOOLS = [N8nWebhookTool]
