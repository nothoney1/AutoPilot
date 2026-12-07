"""Database-backed LLM provider management, live testing, health, and failover telemetry."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import httpx

from app.database_glass import (
    get_provider_config,
    list_provider_configs,
    record_provider_metric,
    upsert_provider_config,
)
from app.llm.client import OllamaClient
from app.llm.providers import LLMError, LLMRouter, _norm_calls
from app.services.events import event_bus


class ConfiguredOpenAIProvider:
    """OpenAI-compatible provider driven by persisted provider_configs rows."""

    def __init__(self, cfg: Dict[str, Any], timeout: int = 45, db_path: Optional[str] = None) -> None:
        self.name = cfg["name"]
        self.display_name = cfg.get("display_name") or cfg["name"].title()
        self.base_url = (cfg.get("base_url") or "").rstrip("/")
        self.model = cfg.get("model") or ""
        self.api_key = cfg.get("api_key") or ""
        self.enabled = bool(cfg.get("enabled", True))
        self.timeout = timeout
        self.db_path = db_path

    def available(self) -> bool:
        return bool(self.enabled and self.api_key and self.base_url)

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if not self.available():
            raise LLMError(f"{self.name}: provider disabled or missing API key/base_url")

        url = f"{self.base_url}/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            record_provider_metric(self.name, False, elapsed_ms, "offline", db_path=self.db_path)
            raise LLMError(f"{self.name} network error: {exc}") from exc

        if resp.status_code >= 400:
            record_provider_metric(
                self.name,
                False,
                elapsed_ms,
                "degraded" if resp.status_code == 429 else "offline",
                db_path=self.db_path,
            )
            raise LLMError(f"{self.name} HTTP {resp.status_code}: {resp.text[:200]}")

        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        tool_calls = _norm_calls(msg.get("tool_calls"))
        record_provider_metric(self.name, True, elapsed_ms, "online", db_path=self.db_path)
        return {
            "content": msg.get("content") or "",
            "thinking": msg.get("reasoning_content") or msg.get("reasoning") or "",
            "tool_calls": tool_calls,
            "provider": self.name,
            "model": self.model,
            "latency_ms": elapsed_ms,
            "raw": data,
        }


class ConfiguredOllamaProvider:
    """Local Ollama provider wrapper that records health/latency metrics."""

    def __init__(
        self,
        cfg: Dict[str, Any],
        client: Optional[OllamaClient] = None,
        db_path: Optional[str] = None,
    ) -> None:
        self.name = "ollama"
        self.display_name = cfg.get("display_name") or "Ollama (Local)"
        self.base_url = (cfg.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
        self.model = cfg.get("model") or "qwen2.5:3b"
        self.enabled = bool(cfg.get("enabled", True))
        self.db_path = db_path
        self.client = client or OllamaClient(base_url=self.base_url, model=self.model)

    def available(self) -> bool:
        return bool(self.enabled and self.client.is_available())

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if not self.enabled:
            raise LLMError("ollama: disabled in settings")
        t0 = time.perf_counter()
        try:
            res = self.client.chat(messages=messages, tools=tools, model=self.model)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            msg = res.get("message") or {}
            tool_calls = _norm_calls(msg.get("tool_calls") or res.get("tool_calls"))
            record_provider_metric("ollama", True, elapsed_ms, "online", db_path=self.db_path)
            return {
                "content": msg.get("content") if isinstance(msg, dict) else (res.get("content") or ""),
                "thinking": msg.get("thinking") if isinstance(msg, dict) else (res.get("thinking") or ""),
                "tool_calls": tool_calls,
                "provider": "ollama",
                "model": self.model,
                "latency_ms": elapsed_ms,
                "raw": res,
            }
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            record_provider_metric("ollama", False, elapsed_ms, "offline", db_path=self.db_path)
            raise LLMError(f"ollama error: {exc}") from exc


class MonitoredLLMRouter(LLMRouter):
    """LLMRouter that emits provider failover events to Activity / EventBus."""

    def __init__(
        self,
        providers: Optional[List[Any]] = None,
        cooldown: int = 45,
        ollama_client: Any = None,
        db_path: Optional[str] = None,
    ) -> None:
        super().__init__(providers=providers, cooldown=cooldown, ollama_client=ollama_client)
        self.db_path = db_path
        self.last_failover_chain: List[Dict[str, str]] = []

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        failures: List[Dict[str, str]] = []
        now = time.time()
        for idx, p in enumerate(self.providers):
            pname = getattr(p, "name", str(idx))
            if self._blocked_until.get(pname, 0) > now:
                continue
            try:
                if not p.available():
                    continue
            except Exception:
                continue
            try:
                res = p.chat(messages=messages, tools=tools)
                if failures:
                    chain_desc = "; ".join(f"{f['provider']} -> {f['reason']}" for f in failures)
                    event_bus.emit(
                        "provider.failover",
                        f"Failover to {pname}",
                        message=f"Switched from {', '.join(f['provider'] for f in failures)} ({chain_desc})",
                        severity="warning",
                        source=pname,
                        metadata={"failures": failures, "winner": pname},
                        db_path=self.db_path,
                    )
                    res["failovers"] = list(failures)
                self.last_failover_chain = list(failures)
                return res
            except Exception as exc:
                self._blocked_until[pname] = time.time() + self.cooldown
                failures.append({"provider": pname, "reason": str(exc)[:160]})
                continue

        self.last_failover_chain = list(failures)
        detail = "; ".join(f"{f['provider']}: {f['reason']}" for f in failures) or "No enabled providers configured"
        event_bus.emit(
            "provider.error",
            "All LLM providers unavailable",
            message=detail[:240],
            severity="error",
            source="router",
            metadata={"failures": failures},
            db_path=self.db_path,
        )
        raise LLMError(detail)


def build_router_from_db(
    ollama_client: Optional[OllamaClient] = None,
    db_path: Optional[str] = None,
) -> MonitoredLLMRouter:
    configs = list_provider_configs(include_secret=True, db_path=db_path)
    instances: List[Any] = []
    for cfg in configs:
        if not cfg.get("enabled"):
            continue
        if cfg["name"] == "ollama" or cfg.get("kind") == "ollama":
            instances.append(ConfiguredOllamaProvider(cfg, client=ollama_client, db_path=db_path))
        else:
            instances.append(ConfiguredOpenAIProvider(cfg, db_path=db_path))
    return MonitoredLLMRouter(providers=instances, ollama_client=ollama_client, db_path=db_path)


def test_provider_connection(
    name: str,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Run a live reachability and auth test for the named provider."""
    cfg = get_provider_config(name, include_secret=True, db_path=db_path)
    if not cfg:
        return {"name": name, "ok": False, "latency_ms": 0, "status": "not_found", "error": "Unknown provider"}

    t0 = time.perf_counter()
    if cfg.get("kind") == "ollama" or cfg["name"] == "ollama":
        base = (cfg.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
        try:
            with httpx.Client(timeout=5) as client:
                resp = client.get(f"{base}/api/tags")
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                models = [m.get("name") for m in resp.json().get("models", []) if m.get("name")]
                record_provider_metric("ollama", True, latency, "online", db_path=db_path)
                event_bus.emit(
                    "provider.tested",
                    f"{cfg['display_name']} connected ({latency} ms)",
                    message=f"Found {len(models)} local model(s)",
                    severity="success",
                    source="ollama",
                    db_path=db_path,
                )
                return {
                    "name": "ollama",
                    "ok": True,
                    "latency_ms": latency,
                    "status": "online",
                    "model": cfg.get("model"),
                    "models": models,
                }
            record_provider_metric("ollama", False, latency, "degraded", db_path=db_path)
            return {
                "name": "ollama",
                "ok": False,
                "latency_ms": latency,
                "status": "degraded",
                "error": f"HTTP {resp.status_code}",
            }
        except Exception as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            record_provider_metric("ollama", False, latency, "offline", db_path=db_path)
            return {
                "name": "ollama",
                "ok": False,
                "latency_ms": latency,
                "status": "offline",
                "error": f"Ollama unreachable at {base}: {exc}",
            }

    # OpenAI-compatible cloud endpoint
    if not cfg.get("api_key"):
        upsert_provider_config(name, {"last_status": "offline"}, db_path=db_path)
        return {
            "name": name,
            "ok": False,
            "latency_ms": 0,
            "status": "offline",
            "error": "API key is not configured",
        }

    base = (cfg.get("base_url") or "").rstrip("/")
    model = cfg.get("model") or ""
    if not base:
        return {"name": name, "ok": False, "latency_ms": 0, "status": "offline", "error": "Base URL is empty"}

    try:
        with httpx.Client(timeout=12) as client:
            resp = client.post(
                f"{base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {cfg['api_key']}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                    "max_tokens": 5,
                    "temperature": 0,
                },
            )
        latency = int((time.perf_counter() - t0) * 1000)
        if resp.status_code < 400:
            record_provider_metric(name, True, latency, "online", db_path=db_path)
            event_bus.emit(
                "provider.tested",
                f"{cfg['display_name']} healthy ({latency} ms)",
                message=f"Model {model} responded cleanly.",
                severity="success",
                source=name,
                db_path=db_path,
            )
            return {
                "name": name,
                "ok": True,
                "latency_ms": latency,
                "status": "online",
                "model": model,
            }
        status = "degraded" if resp.status_code == 429 else "offline"
        record_provider_metric(name, False, latency, status, db_path=db_path)
        err = f"HTTP {resp.status_code}: {resp.text[:160]}"
        return {"name": name, "ok": False, "latency_ms": latency, "status": status, "error": err}
    except Exception as exc:
        latency = int((time.perf_counter() - t0) * 1000)
        record_provider_metric(name, False, latency, "offline", db_path=db_path)
        return {
            "name": name,
            "ok": False,
            "latency_ms": latency,
            "status": "offline",
            "error": str(exc),
        }
