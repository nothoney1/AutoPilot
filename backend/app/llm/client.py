"""Ollama HTTP client: the free, offline brain behind AutoPilot.

Everything AutoPilot knows about the model lives here: talking to
``POST {OLLAMA_URL}/api/chat``, passing tool schemas, and parsing the
``tool_calls`` that Ollama returns. No paid API is involved anywhere.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

import httpx

from app.config import OLLAMA_MAX_ITERATIONS, OLLAMA_MODEL, OLLAMA_TIMEOUT, OLLAMA_URL


class LLMError(RuntimeError):
    """Raised when the local model cannot be reached or returns garbage."""


class OllamaClient:
    """Thin, dependency-light wrapper over the Ollama REST API."""

    def __init__(self, url: Optional[str] = None, model: Optional[str] = None,
                 timeout: Optional[int] = None) -> None:
        self.url = (url or OLLAMA_URL).rstrip("/")
        self.model = model or OLLAMA_MODEL
        self.timeout = timeout or OLLAMA_TIMEOUT

    # --- health --------------------------------------------------------------

    def is_available(self) -> bool:
        candidates = [self.url]
        if "127.0.0.1" in self.url:
            candidates.append(self.url.replace("127.0.0.1", "localhost"))
        elif "localhost" in self.url:
            candidates.append(self.url.replace("localhost", "127.0.0.1"))
        for base in candidates:
            try:
                response = httpx.get(f"{base}/api/tags", timeout=3)
                if response.status_code == 200:
                    self.url = base
                    return True
            except Exception:
                continue
        return False

    # Alias required by ToolCallingLoop and the brief contract
    def is_alive(self) -> bool:
        return self.is_available()

    def list_models(self) -> List[str]:
        try:
            response = httpx.get(f"{self.url}/api/tags", timeout=5)
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:  # pragma: no cover - network dependent
            raise LLMError(f"Cannot reach Ollama at {self.url}: {exc}") from exc
        return [entry.get("name", "") for entry in payload.get("models", [])]

    def model_ready(self) -> bool:
        try:
            return any(name == self.model for name in self.list_models())
        except LLMError:
            return False

    # --- chat ----------------------------------------------------------------

    def chat(self, messages: List[Dict[str, Any]],
             tools: Optional[List[Dict[str, Any]]] = None,
             model: Optional[str] = None,
             think: bool = True,
             timeout: Optional[int] = None,
             temperature: float = 0.2,
             format_json: bool = False) -> Dict[str, Any]:
        """Send a chat turn and return the normalised reply.

        The reply dict always has ``message``, ``content``, ``tool_calls``,
        and ``thinking``.
        """
        target_model = model or self.model
        target_timeout = timeout if timeout is not None else self.timeout
        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "stream": False,
            "think": think,
            "keep_alive": "15m",
            "options": {"temperature": temperature},
        }
        if tools:
            payload["tools"] = tools
        if format_json:
            payload["format"] = "json"

        try:
            response = httpx.post(f"{self.url}/api/chat", json=payload, timeout=target_timeout)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise LLMError(
                f"Ollama returned HTTP {exc.response.status_code}. "
                "Is the model pulled (ollama pull "
                f"{target_model})?"
            ) from exc
        except Exception as exc:
            raise LLMError(f"Ollama call failed: {exc}") from exc

        message = data.get("message") or {}
        return {
            "message": message,
            "content": (message.get("content") or "").strip(),
            "thinking": message.get("thinking") or "",
            "tool_calls": self.parse_tool_calls(message.get("tool_calls")),
            "raw": data,
        }

    # --- parsing -------------------------------------------------------------

    @staticmethod
    def parse_tool_calls(raw_calls: Any) -> List[Dict[str, Any]]:
        """Normalise Ollama tool calls into ``{name, arguments}`` dicts."""
        if not raw_calls:
            return []
        parsed: List[Dict[str, Any]] = []
        for call in raw_calls:
            if not isinstance(call, dict):
                continue
            function = call.get("function") or {}
            name = function.get("name") or call.get("name") or ""
            arguments = function.get("arguments", call.get("arguments"))
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except (ValueError, TypeError):
                    arguments = {"_raw": arguments}
            if not isinstance(arguments, dict):
                arguments = {} if arguments is None else {"value": arguments}
            if name:
                parsed.append({"name": name, "arguments": arguments})
        return parsed

    # --- schema helpers -------------------------------------------------------

    @staticmethod
    def generate_schema(tool_name: str, description: str,
                        parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Return an OpenAI-style function schema for a tool.

        Parameters
        ----------
        tool_name:
            The callable name the LLM will use in ``tool_calls``.
        description:
            A one-sentence explanation of what the tool does.
        parameters:
            A JSON Schema ``object`` describing the tool's inputs.  It should
            follow the shape ``{"type": "object", "properties": {...},
            "required": [...]}``.  If a plain ``{key: spec}`` mapping is
            supplied instead, it is wrapped automatically.
        """
        if parameters.get("type") != "object":
            # Wrap a bare properties dict
            parameters = {
                "type": "object",
                "properties": {k: (v if isinstance(v, dict) else {"type": "string"})
                               for k, v in parameters.items()},
                "required": [],
            }
        return {
            "type": "function",
            "function": {
                "name": tool_name,
                "description": description,
                "parameters": parameters,
            },
        }

    # --- convenience ---------------------------------------------------------

    def complete(self, prompt: str, system: str = "",
                 temperature: float = 0.7) -> str:
        messages: List[Dict[str, Any]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return self.chat(messages, think=False, temperature=temperature)["content"]

    def complete_json(self, prompt: str, system: str = "",
                      temperature: float = 0.4) -> Dict[str, Any]:
        """Ask for a JSON object and parse it, tolerating markdown fences."""
        messages: List[Dict[str, Any]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        try:
            reply = self.chat(messages, think=False, temperature=temperature,
                              format_json=True)
            return json.loads(reply["content"] or "{}")
        except (LLMError, ValueError, TypeError):
            raw = self.chat(messages, think=False, temperature=temperature)["content"]
            return _extract_json(raw)


def _extract_json(text: str) -> Dict[str, Any]:
    """Pull the first JSON object out of a noisy model reply."""
    if not text:
        return {}
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return {}
    try:
        value = json.loads(cleaned[start:end + 1])
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


# --- module-level singleton -------------------------------------------------

_client: Optional[OllamaClient] = None


def get_client() -> OllamaClient:
    global _client
    current_url = (os.getenv("OLLAMA_URL") or OLLAMA_URL).rstrip("/")
    current_model = os.getenv("OLLAMA_MODEL") or OLLAMA_MODEL
    if _client is None or _client.model != current_model:
        _client = OllamaClient(url=current_url, model=current_model)
    return _client


def max_iterations() -> int:
    return OLLAMA_MAX_ITERATIONS
