"""providers.py - multi-provider LLM layer for AutoPilot.

Supports automatic failover across Gemini, Groq, OpenRouter, and local Ollama,
plus intent-based chat vs. task routing, 6-tool shortlisting (so 4B models
never choke on 48+ schemas), JSON text tool-call rescue, and an n8n bridge.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, List, Optional

import httpx


class LLMError(Exception):
    """Raised when an LLM provider fails or none are available."""


# ----------------------------------------------------------------- providers

def _norm_calls(raw_calls: Any) -> List[Dict[str, Any]]:
    """Normalise OpenAI/Ollama tool_calls into [{'name':..., 'arguments':{...}}]."""
    out: List[Dict[str, Any]] = []
    for c in raw_calls or []:
        if not isinstance(c, dict):
            continue
        fn = c.get("function", c)
        if not isinstance(fn, dict):
            continue
        args = fn.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except json.JSONDecodeError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        name = fn.get("name", "")
        if name:
            out.append({"name": name, "arguments": args})
    return out


class OpenAICompatProvider:
    """Works for Gemini, Groq, and OpenRouter (all expose /chat/completions)."""

    def __init__(
        self,
        name: str,
        base_url: str,
        key_env: str,
        model_env: str,
        default_model: str,
        timeout: int = 45,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.key_env = key_env
        self.model_env = model_env
        self.default_model = default_model
        self.timeout = timeout

    @property
    def model(self) -> str:
        return (os.getenv(self.model_env) or "").strip() or self.default_model

    def available(self) -> bool:
        return bool((os.getenv(self.key_env) or "").strip())

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        api_key = (os.getenv(self.key_env) or "").strip()
        if not api_key:
            raise LLMError(f"{self.name}: {self.key_env} not set")

        body: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            body["tools"] = tools

        try:
            r = httpx.post(
                f"{self.base_url}/chat/completions",
                json=body,
                timeout=self.timeout,
                headers={"Authorization": f"Bearer {api_key}"},
            )
        except httpx.HTTPError as e:
            raise LLMError(f"{self.name} unreachable: {e}") from e

        if r.status_code != 200:
            raise LLMError(f"{self.name} HTTP {r.status_code}: {r.text[:200]}")

        data = r.json()
        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"{self.name}: empty choices in response")
        msg = choices[0].get("message") or {}
        return {
            "content": msg.get("content") or "",
            "tool_calls": _norm_calls(msg.get("tool_calls")),
            "provider": self.name,
            "model": self.model,
        }


class OllamaProvider:
    name = "ollama"

    def __init__(self, timeout: int = 60, client: Any = None) -> None:
        self.timeout = timeout
        self._client = client

    @property
    def url(self) -> str:
        if self._client is not None:
            return self._client.url
        return (os.getenv("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")

    @property
    def model(self) -> str:
        if self._client is not None:
            return self._client.model
        return (os.getenv("OLLAMA_MODEL") or "qwen3.5:4b").strip()

    def available(self) -> bool:
        if self._client is not None:
            return bool(self._client.is_alive())
        return True  # router cools it down if the server is unreachable

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,  # thinking mode is the biggest slowdown on a 4B model
            "keep_alive": "15m",
            "options": {"num_ctx": 4096, "temperature": 0.2},
        }
        if tools:
            body["tools"] = tools

        last_err: Optional[Exception] = None
        candidates = [self.url]
        if "127.0.0.1" in self.url:
            candidates.append(self.url.replace("127.0.0.1", "localhost"))
        elif "localhost" in self.url:
            candidates.append(self.url.replace("localhost", "127.0.0.1"))

        for base in candidates:
            try:
                r = httpx.post(f"{base}/api/chat", json=body, timeout=self.timeout)
                if r.status_code != 200:
                    raise LLMError(f"ollama HTTP {r.status_code}: {r.text[:200]}")
                msg = r.json().get("message", {})
                return {
                    "content": msg.get("content") or "",
                    "tool_calls": _norm_calls(msg.get("tool_calls")),
                    "provider": "ollama",
                    "model": self.model,
                }
            except httpx.HTTPError as e:
                last_err = e
                continue
        raise LLMError(f"ollama unreachable: {last_err}")


def build_providers(ollama_client: Any = None) -> List[Any]:
    catalog = {
        "gemini": lambda: OpenAICompatProvider(
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "GEMINI_API_KEY",
            "GEMINI_MODEL",
            "gemini-2.5-flash",
        ),
        "groq": lambda: OpenAICompatProvider(
            "groq",
            "https://api.groq.com/openai/v1",
            "GROQ_API_KEY",
            "GROQ_MODEL",
            "llama-3.3-70b-versatile",
        ),
        "openrouter": lambda: OpenAICompatProvider(
            "openrouter",
            "https://openrouter.ai/api/v1",
            "OPENROUTER_API_KEY",
            "OPENROUTER_MODEL",
            "openai/gpt-oss-20b:free",
        ),
        "ollama": lambda: OllamaProvider(client=ollama_client),
    }
    order_raw = os.getenv("LLM_PROVIDER_ORDER", "gemini,groq,openrouter,ollama")
    order = order_raw.split(",")
    return [catalog[n.strip()]() for n in order if n.strip() in catalog]


class LLMRouter:
    """Tries providers in order. A failing provider is skipped for `cooldown` seconds
    (handles rate limits and Ollama being offline without slowing every request)."""

    def __init__(
        self,
        providers: Optional[List[Any]] = None,
        cooldown: int = 60,
        ollama_client: Any = None,
    ) -> None:
        self._explicit_providers = providers
        self._ollama_client = ollama_client
        self.cooldown = cooldown
        self._blocked_until: Dict[str, float] = {}

    @property
    def providers(self) -> List[Any]:
        if self._explicit_providers is not None:
            return self._explicit_providers
        return build_providers(ollama_client=self._ollama_client)

    def has_cloud_provider(self) -> bool:
        return any(
            p.name != "ollama" and p.available() and self._blocked_until.get(p.name, 0) <= time.time()
            for p in self.providers
        )

    def active_provider_names(self) -> List[str]:
        return [
            p.name
            for p in self.providers
            if p.available() and self._blocked_until.get(p.name, 0) <= time.time()
        ]

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        errors: List[str] = []
        now = time.time()
        for p in self.providers:
            if not p.available() or self._blocked_until.get(p.name, 0) > now:
                continue
            try:
                return p.chat(messages, tools)
            except Exception as e:  # noqa: BLE001
                self._blocked_until[p.name] = time.time() + self.cooldown
                errors.append(f"{p.name}: {e}")
        raise LLMError("All providers failed -> " + " | ".join(errors or ["none configured"]))


# ------------------------------------------------- routing: chat vs task

CHAT_SYSTEM = (
    "You are AutoPilot, a friendly assistant. Reply in short, plain, conversational "
    "language. Do NOT output code, JSON or tool syntax unless the user explicitly asks for code."
)

TASK_SYSTEM = (
    "You are AutoPilot, an automation agent. Use the provided tools to complete the task. "
    "Call tools with valid arguments. When finished, answer in plain language "
    "(no code, no JSON) summarising what was done."
)

_TASK_RE = re.compile(
    r"\b(open|launch|search|google|find|look up|browse|visit|scrape|screenshot|read|write|"
    r"save|create|delete|list|summari[sz]e|schedule|remind|send|email|post|tweet|upload|"
    r"download|run|execute|convert|extract|click|type|press|calendar|file|folder|excel|"
    r"csv|pdf|docx|uptime|system info|platform info|time|date|n8n|workflow|youtube|instagram|"
    r"ideas|benchmark)\b",
    re.I,
)


def is_task(query: str) -> bool:
    return bool(_TASK_RE.search(query or ""))


_STOP = set("the a an and or to of in on for with from is are be this that it as at by".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", (text or "").lower()) if w not in _STOP}


def shortlist_tools(
    query: str,
    tools: List[Dict[str, Any]],
    k: int = 6,
) -> List[Dict[str, Any]]:
    """Keep only the k tools most relevant to the query (small models choke on 48 schemas)."""
    if len(tools) <= k:
        return list(tools)
    q = _words(query)

    def score(t: Dict[str, Any]) -> int:
        f = t["function"]
        name_hits = len(q & _words(f["name"].replace("_", " "))) * 3
        desc_hits = len(q & _words(f.get("description", "")))
        return name_hits + desc_hits

    ranked = sorted(tools, key=score, reverse=True)
    top = [t for t in ranked if score(t) > 0][:k]
    return top or ranked[:k]


# ------------------------------------------- rescue tool calls written as text

def extract_tool_calls(text: str, known_tools: set[str]) -> List[Dict[str, Any]]:
    """If the model printed a tool call as JSON/code instead of calling it, recover it."""
    if not text:
        return []
    candidates: List[str] = []
    for m in re.finditer(r"```(?:json)?\s*(.*?)```|<tool_call>(.*?)</tool_call>", text, re.S):
        candidates.append((m.group(1) or m.group(2) or "").strip())
    candidates.append(text.strip())
    for c in candidates:
        if not c:
            continue
        try:
            data = json.loads(c)
        except (json.JSONDecodeError, ValueError):
            continue
        calls: List[Dict[str, Any]] = []
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("tool")
            args = item.get("arguments") or item.get("parameters") or item.get("args") or {}
            if name in known_tools:
                calls.append({"name": name, "arguments": args if isinstance(args, dict) else {}})
        if calls:
            return calls
    return []


# ----------------------------------------------------------- one agent step

def agent_step(
    router: LLMRouter,
    messages: List[Dict[str, Any]],
    query: str,
    all_tools: List[Dict[str, Any]],
    k: int = 6,
) -> Dict[str, Any]:
    """Call this inside ToolCallingLoop instead of client.chat(...)."""
    if not is_task(query):
        res = router.chat([{"role": "system", "content": CHAT_SYSTEM}] + messages)
        res["mode"], res["tool_calls"] = "chat", []
        return res

    tools = shortlist_tools(query, all_tools, k=k)
    res = router.chat([{"role": "system", "content": TASK_SYSTEM}] + messages, tools)
    if not res["tool_calls"] and res["content"]:
        known = {t["function"]["name"] for t in all_tools}
        rescued = extract_tool_calls(res["content"], known)
        if rescued:
            res["tool_calls"], res["content"] = rescued, ""
    res["mode"] = "task"
    return res


def tool_result_message(name: str, result: Any) -> Dict[str, Any]:
    """Provider-agnostic way to feed a tool result back to any model."""
    return {"role": "user", "content": f"[tool result: {name}]\n{str(result)[:4000]}"}


# ------------------------------------------------------------ n8n bridge

def trigger_n8n(
    webhook_path: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    """Run an n8n workflow that starts with a Webhook node."""
    base = (os.getenv("N8N_URL") or "http://127.0.0.1:5678").rstrip("/")
    r = httpx.post(
        f"{base}/webhook/{webhook_path.lstrip('/')}",
        json=payload or {},
        timeout=timeout,
    )
    try:
        data = r.json()
        return data if isinstance(data, dict) else {"status": r.status_code, "data": data}
    except ValueError:
        return {"status": r.status_code, "text": r.text[:1000]}
