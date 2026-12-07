"""TF-IDF cosine similarity memory manager for AutoPilot (pure Python, no LLM)."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional

from app.database import (
    add_memory,
    all_memory,
    all_tool_stats,
    clear_memory as db_clear_memory,
    init_db,
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall((text or "").lower())


def _tf(tokens: List[str]) -> Dict[str, float]:
    if not tokens:
        return {}
    counts = Counter(tokens)
    total = float(len(tokens))
    return {tok: cnt / total for tok, cnt in counts.items()}


def _cosine(vec_a: Dict[str, float], vec_b: Dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    common = set(vec_a.keys()) & set(vec_b.keys())
    if not common:
        return 0.0
    dot = sum(vec_a[k] * vec_b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class MemoryManager:
    """Stores past tool executions and retrieves relevant memories via TF-IDF."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path
        if db_path:
            init_db(db_path)

    def record_execution(
        self,
        query: str,
        tool_name: str,
        success: bool,
        result_summary: str = "",
        intent: str = "",
        latency_ms: float = 0.0,
        meta: Optional[Dict[str, Any]] = None,
    ) -> int:
        """Persist an execution memory record."""
        status = "succeeded" if success else "failed"
        snippet = (result_summary or "")[:300]
        content = f"Query: {query} | Tool: {tool_name} ({status})"
        if snippet:
            content += f" | Output: {snippet}"

        payload_meta: Dict[str, Any] = {
            "query": query,
            "tool_name": tool_name,
            "success": bool(success),
            "intent": intent,
            "latency_ms": round(float(latency_ms), 2),
        }
        if meta:
            payload_meta.update(meta)

        return add_memory(content=content, kind="execution", meta=payload_meta)

    def list_memories(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Return recent memory records."""
        items = all_memory()
        if limit and limit > 0:
            return items[:limit]
        return items

    def retrieve_similar(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        """Return up to *top_k* memories ranked by TF-IDF cosine similarity to *query*."""
        memories = all_memory()
        if not memories:
            return []

        q_tokens = _tokenize(query)
        if not q_tokens:
            return [
                {**m, "score": 0.0}
                for m in memories[:top_k]
            ]

        docs_tokens = [_tokenize(m.get("content", "")) for m in memories]
        n_docs = len(docs_tokens)

        # Document frequency across corpus (+ query treated as 1)
        df: Counter[str] = Counter()
        for toks in docs_tokens:
            for tok in set(toks):
                df[tok] += 1

        def _tfidf(toks: List[str]) -> Dict[str, float]:
            tf = _tf(toks)
            return {
                tok: val * (math.log((n_docs + 1.0) / (df.get(tok, 0) + 1.0)) + 1.0)
                for tok, val in tf.items()
            }

        q_vec = _tfidf(q_tokens)
        scored: List[Dict[str, Any]] = []
        for mem, toks in zip(memories, docs_tokens):
            score = _cosine(q_vec, _tfidf(toks))
            scored.append({**mem, "score": round(score, 4)})

        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:top_k]

    def compute_tool_priors(self, query: str, top_k: int = 10) -> Dict[str, float]:
        """Derive per-tool prior scores in [0, 1] from similar past executions."""
        similar = self.retrieve_similar(query, top_k=top_k)
        if not similar:
            return {}

        weighted_sum: Dict[str, float] = {}
        weight_total: Dict[str, float] = {}

        for item in similar:
            meta = item.get("meta") or {}
            tool_name = meta.get("tool_name")
            if not tool_name:
                continue
            sim = float(item.get("score", 0.0) or 0.0)
            weight = max(0.05, sim)
            outcome = 1.0 if meta.get("success", True) else 0.0
            weighted_sum[tool_name] = weighted_sum.get(tool_name, 0.0) + weight * outcome
            weight_total[tool_name] = weight_total.get(tool_name, 0.0) + weight

        return {
            name: round(weighted_sum[name] / weight_total[name], 4)
            for name in weighted_sum
            if weight_total.get(name, 0.0) > 0.0
        }

    def get_tool_stats(self) -> Dict[str, Dict[str, Any]]:
        """Return historical tool call statistics from SQLite."""
        return all_tool_stats()

    def clear_memory(self) -> None:
        """Delete all stored memories."""
        db_clear_memory()
