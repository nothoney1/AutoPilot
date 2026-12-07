"""Failure handling and retry/fallback decision logic for AutoPilot."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from app.tools.base import ToolExecutionError, ToolValidationError


class TransientToolError(ToolExecutionError):
    """Raised when a tool encounters a temporary error that may succeed on retry."""


@dataclass
class RecoveryDecision:
    """Outcome of evaluating a failed tool invocation."""

    action: str  # "retry" | "fallback" | "abort"
    reason: str = ""
    fallback_tool: Optional[str] = None
    backoff_seconds: float = 0.0


class FailureHandler:
    """Decides whether to retry, switch to a fallback tool, or abort."""

    def __init__(self, max_retries: int = 2, base_backoff: float = 0.2) -> None:
        self.max_retries = max(0, int(max_retries))
        self.base_backoff = max(0.0, float(base_backoff))

    def decide(
        self,
        error: Exception,
        attempt: int,
        fallback_tools: Optional[List[str]] = None,
        tried_tools: Optional[List[str]] = None,
    ) -> RecoveryDecision:
        """Evaluate *error* at *attempt* (0-indexed) and return a :class:`RecoveryDecision`."""
        tried = set(tried_tools or [])
        fallbacks = [t for t in (fallback_tools or []) if t not in tried]

        # Validation errors will not succeed on blind retry -> try fallback if any
        if isinstance(error, ToolValidationError):
            if fallbacks:
                return RecoveryDecision(
                    action="fallback",
                    reason=f"Validation failed ({error}); switching to fallback {fallbacks[0]}",
                    fallback_tool=fallbacks[0],
                )
            return RecoveryDecision(
                action="abort",
                reason=f"Validation failed with no remaining fallbacks: {error}",
            )

        # Transient or generic execution errors can be retried up to max_retries
        is_transient = isinstance(error, (TransientToolError, TimeoutError, ConnectionError))
        if attempt < self.max_retries and (is_transient or isinstance(error, ToolExecutionError)):
            backoff = self.base_backoff * (2 ** attempt)
            return RecoveryDecision(
                action="retry",
                reason=f"Attempt {attempt + 1} failed ({error}); retrying",
                backoff_seconds=backoff,
            )

        if fallbacks:
            return RecoveryDecision(
                action="fallback",
                reason=f"Exhausted retries ({error}); switching to fallback {fallbacks[0]}",
                fallback_tool=fallbacks[0],
            )

        return RecoveryDecision(
            action="abort",
            reason=f"Exhausted retries and fallbacks: {error}",
        )
