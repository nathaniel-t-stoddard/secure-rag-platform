"""Hybrid retrieval: pgvector HNSW + Postgres full-text, fused with reciprocal rank fusion, then a
cross-encoder rerank. Every query runs on the caller's connection, so row-level security has
already removed what the user may not see; nothing here filters by permission.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import get_settings
from app.ingest import models
from app.ingest.chunking import SOURCE_CONTEXT, context_header

Mode = Literal["dense", "keyword", "hybrid", "hybrid_rerank"]
MODES: tuple[Mode, ...] = ("dense", "keyword", "hybrid", "hybrid_rerank")
RRF_K = 60

# relaxed_order (set per transaction) can return HNSW results slightly out of order; re-sort outside.
DENSE = text(
    """
    WITH nn AS MATERIALIZED (
      SELECT c.id, c.embedding <=> :q AS distance FROM chunks c ORDER BY c.embedding <=> :q LIMIT :k
    )
    SELECT id, distance FROM nn ORDER BY distance
    """
).bindparams(bindparam("q", type_=Vector(384)))

# Questions are natural language, so terms are OR-ed (any match counts) and ranked by cover density,
# normalized by document length. websearch_to_tsquery would AND every word and miss most passages.
KEYWORD = text(
    """
    WITH q AS (
      SELECT to_tsquery('english', string_agg(quote_literal(lexeme), ' | ')) AS query
      FROM unnest(tsvector_to_array(to_tsvector('english', :q))) AS lexeme
    )
    SELECT c.id, ts_rank_cd(c.tsv, q.query, 1) AS score
    FROM chunks c, q
    WHERE q.query IS NOT NULL AND c.tsv @@ q.query
    ORDER BY score DESC, c.id
    LIMIT :k
    """
)

DETAILS = text(
    """
    SELECT c.id, c.document_id, d.title AS doc_title, d.source_key, d.source_type, c.section_key, c.locator,
           c.heading, c.text, c.classification, c.departments, c.need_to_know, c.flags
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE c.id = ANY(:ids)
    """
)


@dataclass
class Candidate:
    chunk_id: int
    document_id: str
    doc_title: str
    source_key: str
    source_type: str
    section_key: str
    locator: str
    heading: str
    text: str
    classification: str
    departments: list[str]
    need_to_know: str | None
    flags: dict[str, Any]
    dense_rank: int | None = None
    keyword_rank: int | None = None
    fused: float = 0.0
    rerank_score: float | None = None

    @property
    def injection_sentences(self) -> list[str]:
        return [f["sentence"] for f in self.flags.get("injection", [])]

    def rerank_text(self) -> str:
        header = context_header(SOURCE_CONTEXT.get(self.source_type, ""), self.doc_title, self.locator, self.heading)
        return f"{header.replace(chr(10), '. ')}. {self.text}"

    def public(self) -> dict[str, Any]:
        return {
            "chunkId": self.chunk_id,
            "documentId": str(self.document_id),
            "documentTitle": self.doc_title,
            "sourceType": self.source_type,
            "sectionKey": self.section_key,
            "locator": self.locator,
            "heading": self.heading,
            "classification": self.classification,
            "departments": self.departments,
            "needToKnow": self.need_to_know,
            "denseRank": self.dense_rank,
            "keywordRank": self.keyword_rank,
            "fused": round(self.fused, 5),
            "rerankScore": None if self.rerank_score is None else round(self.rerank_score, 3),
            "injectionRemoved": len(self.injection_sentences),
            "piiRedacted": self.flags.get("pii_redacted", {}),
        }


@dataclass
class RetrievalResult:
    query: str
    mode: Mode
    candidates: list[Candidate]
    timings_ms: dict[str, float] = field(default_factory=dict)

    @property
    def section_keys(self) -> list[str]:
        """Ranked, de-duplicated citation units (what the golden set labels)."""
        return list(dict.fromkeys(c.section_key for c in self.candidates))


async def _ranked_ids(conn: AsyncConnection, sql: Any, params: dict[str, Any]) -> list[int]:
    return [row.id for row in (await conn.execute(sql, params))]


async def retrieve(
    conn: AsyncConnection, query: str, mode: Mode = "hybrid_rerank", limit: int | None = None
) -> RetrievalResult:
    settings = get_settings()
    k = settings.candidates_per_retriever
    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    dense_ids: list[int] = []
    keyword_ids: list[int] = []
    if mode != "keyword":
        vector = await asyncio.to_thread(models.embed_query, query)
        timings["embed"] = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        dense_ids = await _ranked_ids(conn, DENSE, {"q": vector, "k": k})
        timings["dense"] = (time.perf_counter() - t1) * 1000
    if mode != "dense":
        t1 = time.perf_counter()
        keyword_ids = await _ranked_ids(conn, KEYWORD, {"q": query, "k": k})
        timings["keyword"] = (time.perf_counter() - t1) * 1000

    fused: dict[int, float] = {}
    for ranks in (dense_ids, keyword_ids):
        for rank, cid in enumerate(ranks, start=1):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank)
    order = sorted(fused, key=lambda cid: (-fused[cid], cid))
    if mode == "hybrid_rerank":
        # RRF favors passages both retrievers found, so a strong hit from only one of them can fall
        # below the cut. Each retriever's top half of the rerank budget always gets reranked.
        per_list = settings.rerank_candidates // 2
        pool = list(dict.fromkeys([*dense_ids[:per_list], *keyword_ids[:per_list]]))
        pool += [cid for cid in order if cid not in set(pool)][: max(0, settings.rerank_candidates - len(pool))]
        order = sorted(pool, key=lambda cid: (-fused[cid], cid))

    t1 = time.perf_counter()
    rows = {r.id: r for r in await conn.execute(DETAILS, {"ids": order})} if order else {}
    timings["fetch"] = (time.perf_counter() - t1) * 1000
    dense_rank = {cid: i for i, cid in enumerate(dense_ids, start=1)}
    keyword_rank = {cid: i for i, cid in enumerate(keyword_ids, start=1)}
    candidates = [
        Candidate(
            chunk_id=r.id,
            document_id=str(r.document_id),
            doc_title=r.doc_title,
            source_key=r.source_key,
            source_type=r.source_type,
            section_key=r.section_key,
            locator=r.locator,
            heading=r.heading,
            text=r.text,
            classification=r.classification,
            departments=list(r.departments),
            need_to_know=r.need_to_know,
            flags=r.flags or {},
            dense_rank=dense_rank.get(cid),
            keyword_rank=keyword_rank.get(cid),
            fused=fused[cid],
        )
        for cid in order
        if (r := rows.get(cid)) is not None
    ]
    if mode == "hybrid_rerank" and candidates:
        t1 = time.perf_counter()
        scores = await asyncio.to_thread(models.rerank, query, [c.rerank_text() for c in candidates])
        for c, s in zip(candidates, scores, strict=True):
            c.rerank_score = s
        candidates.sort(key=lambda c: -(c.rerank_score or 0.0))
        timings["rerank"] = (time.perf_counter() - t1) * 1000
    timings["total"] = (time.perf_counter() - t0) * 1000
    return RetrievalResult(query, mode, candidates[: limit or len(candidates)], timings)
