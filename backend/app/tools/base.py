"""Base contract every AutoPilot tool implements."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from app.models.schemas import ToolMetadata


class ToolValidationError(ValueError):
    """Raised when the payload handed to a tool is missing required inputs."""


class ToolExecutionError(RuntimeError):
    """Raised when a tool fails while running."""


class BaseTool(ABC):
    """Uniform interface for every capability AutoPilot exposes to the LLM.

    Subclasses declare their identity as class attributes so the registry can
    index them by intent before the LLM ever sees them.
    """

    name: str = ""
    description: str = ""
    primary_intents: List[str] = []
    secondary_intents: List[str] = []
    required_inputs: List[str] = []
    fallback_tools: List[str] = []
    parameters: Dict[str, Any] = {}

    def __init__(self) -> None:
        self.is_enabled: bool = True

    # --- capabilities -------------------------------------------------------

    @property
    def supported_intents(self) -> List[str]:
        seen: List[str] = []
        for intent in list(self.primary_intents) + list(self.secondary_intents):
            if intent not in seen:
                seen.append(intent)
        return seen

    @property
    def input_schema(self) -> Dict[str, Any]:
        """JSON-schema description of the payload this tool accepts."""
        properties: Dict[str, Any] = {}
        for key, spec in (self.parameters or {}).items():
            if isinstance(spec, dict):
                properties[key] = dict(spec)
            else:
                properties[key] = {"type": "string"}
        return {
            "type": "object",
            "properties": properties,
            "required": list(self.required_inputs),
        }

    def to_openai_schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }

    # --- execution ----------------------------------------------------------

    def validate_inputs(self, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Ensure required inputs are present. Returns the normalised payload."""
        data = dict(payload or {})
        missing = [key for key in self.required_inputs if not data.get(key)]
        if missing:
            raise ToolValidationError(
                f"{self.name} is missing required input(s): {', '.join(missing)}"
            )
        return data

    @abstractmethod
    def execute(self, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Run the tool and return a JSON-serialisable result."""

    # --- introspection ------------------------------------------------------

    def to_metadata(self, stats: Optional[Dict[str, Any]] = None) -> ToolMetadata:
        stats = stats or {}
        return ToolMetadata(
            name=self.name,
            description=self.description,
            supported_intents=self.supported_intents,
            required_inputs=list(self.required_inputs),
            fallback_tools=list(self.fallback_tools),
            is_enabled=self.is_enabled,
            total_calls=int(stats.get("total_calls", 0)),
            successful_calls=int(stats.get("successful_calls", 0)),
            failed_calls=int(stats.get("failed_calls", 0)),
            avg_latency_ms=float(stats.get("avg_latency_ms", 0.0)),
            parameters=dict(self.parameters or {}),
        )
