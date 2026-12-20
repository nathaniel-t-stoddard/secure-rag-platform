"""Local embedding and reranking models (ONNX via fastembed). Loaded once per process; no API calls."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

import numpy as np

from app.core.config import get_settings

# BGE v1.5 recommends this instruction for short queries against passages.
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "
_lock = threading.Lock()  # onnxruntime sessions are thread-safe, but first load is not


@lru_cache
def _embedder() -> Any:
    from fastembed import TextEmbedding

    s = get_settings()
    with _lock:
        return TextEmbedding(s.embedding_model, cache_dir=str(s.model_cache_dir), threads=s.model_threads or None)


@lru_cache
def _reranker() -> Any:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    s = get_settings()
    with _lock:
        return TextCrossEncoder(s.rerank_model, cache_dir=str(s.model_cache_dir), threads=s.model_threads or None)


def embed_passages(texts: Sequence[str], batch_size: int = 32) -> list[list[float]]:
    vectors = _embedder().passage_embed(list(texts), batch_size=batch_size)
    return [np.asarray(v, dtype=np.float32).tolist() for v in vectors]


def embed_query(text: str) -> list[float]:
    vector = next(iter(_embedder().query_embed(QUERY_INSTRUCTION + text)))
    values: list[float] = np.asarray(vector, dtype=np.float32).tolist()
    return values


def rerank(query: str, passages: Sequence[str]) -> list[float]:
    """Cross-encoder relevance logits, one per passage (higher is more relevant)."""
    if not passages:
        return []
    scores: list[float] = [float(x) for x in _reranker().rerank(query, list(passages), batch_size=32)]
    return scores


def warm_up() -> None:
    embed_query("warm up")
    rerank("warm up", ["warm up"])
