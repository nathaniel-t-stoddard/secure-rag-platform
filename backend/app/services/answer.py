"""Question -> permission-filtered retrieval -> guarded context -> cited, streamed answer -> trace.

The answer comes from one of three places, and the UI always says which:
* ``model``      - Claude, live or replayed from a recorded fixture
* ``extractive`` - no model call: the most relevant source sentences, each cited (used in replay
  mode when no fixture matches, so the public demo answers any question at $0)
* ``abstained``  - nothing the user can read answers the question

Abstention is decided before any model call and uses the same message whether the answer doesn't
exist or exists in documents the user can't read, so the reply reveals nothing about the latter.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import text

from app.core import metrics
from app.core.config import Settings, get_settings
from app.core.security import User
from app.db.session import user_session
from app.guard import grounding, injection
from app.ingest import models
from app.llm.clients import LLMClient, ReplayClient, ReplayMissError, build_client, replay_key
from app.llm.prompts import ABSTAIN_MESSAGE, NO_ANSWER, PROMPT_VERSION, build_request
from app.retrieval.search import Candidate, Mode, RetrievalResult, retrieve

log = structlog.get_logger()
EXTRACTIVE_SENTENCES = 3
EXTRACTIVE_MIN_SCORE = -6.0
EXTRACTIVE_UNIT_WORDS = 80
LEAD_IN = (":", "-", "\u2014", "\u2013")
ENUMERATED = re.compile(r"^\(?[a-z0-9]{1,4}[.)]\s")
# Prefer what a control or regulation requires (its statement) over discussion of it.
NORMATIVE = re.compile(r"^(Control:|[a-z]\.\s|\([a-z0-9]{1,3}\)\s)")
NORMATIVE_BOOST = 1.5
IDENTIFIER = re.compile(r"\b(?:[A-Za-z]{1,4}-\d+(?:[-.(]\d+\)?)*|\d{1,2}\.\d{3}-\d+)(?!\w)")


@dataclass
class Passage:
    n: int  # citation number shown to the user
    candidate: Candidate
    text: str  # injection-neutralized

    def prompt_dict(self) -> dict[str, Any]:
        c = self.candidate
        return {
            "chunk_id": c.chunk_id,
            "document_title": c.doc_title,
            "locator": c.locator,
            "heading": c.heading,
            "text": self.text,
        }

    def public(self) -> dict[str, Any]:
        return {"n": self.n, **self.candidate.public(), "text": self.text}


def select_context(result: RetrievalResult, settings: Settings) -> list[Passage]:
    """Top passages above the context floor; an empty list means abstain."""
    ranked = result.candidates
    if not ranked:
        return []
    if result.mode == "hybrid_rerank":
        top = ranked[0].rerank_score or float("-inf")
        if top < settings.min_rerank_score:
            return []
        ranked = [c for c in ranked if (c.rerank_score or float("-inf")) >= settings.context_min_score]
    chosen = ranked[: settings.context_chunks]
    return [Passage(i + 1, c, injection.neutralize(c.text, c.injection_sentences)) for i, c in enumerate(chosen)]


def identifiers(question: str) -> set[str]:
    """Case numbers, control IDs and clause numbers a question names (IR-2026-014, AC-7, 52.203-8)."""
    return {m.upper() for m in IDENTIFIER.findall(question)}


def mentions(p: Passage, ids: set[str]) -> bool:
    c = p.candidate
    haystack = f"{c.doc_title} {c.locator} {c.heading} {p.text}".upper()
    return any(i in haystack for i in ids)


def extractive_message(question: str, passages: list[Passage]) -> dict[str, Any]:
    """Pick the source sentences that best answer the question (cross-encoder), each with a citation."""
    # A question about a specific case, control or clause can only be answered from text that names it.
    ids = identifiers(question)
    eligible = [(pi, p) for pi, p in enumerate(passages) if not ids or mentions(p, ids)][:3]
    pool: list[tuple[int, int, int, str, int]] = []  # (passage, first paragraph, end paragraph, text, order)
    seen: set[str] = set()
    for pi, p in eligible:
        paragraphs = p.text.split("\n\n")
        bi = 0
        while bi < len(paragraphs):
            para, start = paragraphs[bi], bi
            # "insert the clauses at-" followed by "(a) ...", "(b) ...": keep the list with its lead-in.
            while para.rstrip().endswith(LEAD_IN) and bi + 1 < len(paragraphs) and ENUMERATED.match(paragraphs[bi + 1]):
                bi += 1
                para = f"{para} {paragraphs[bi]}"
            bi += 1
            # Short paragraphs (a NIST statement item, a table row) stay whole; long ones split by sentence.
            units = [para] if len(para.split()) <= EXTRACTIVE_UNIT_WORDS else injection.split_sentences(para)
            for unit in units:
                unit = unit.strip()
                if len(unit.split()) >= 4 and injection.MARKER not in unit and unit not in seen:
                    seen.add(unit)
                    pool.append((pi, start, bi, unit, len(pool)))
    if not pool:
        return {"content": [{"type": "text", "text": NO_ANSWER}], "usage": {}}
    # Score each sentence with its document and heading, so "Total evaluated price is $48.6 million"
    # is recognizably about the Nightjar proposal's price to win.
    contexts = [f"{passages[pi].candidate.doc_title}. {passages[pi].candidate.heading}. {s}" for pi, _, _, s, _ in pool]
    scores = [
        s + (NORMATIVE_BOOST if NORMATIVE.match(unit) else 0.0)
        for s, (_, _, _, unit, _) in zip(models.rerank(question, contexts), pool, strict=True)
    ]
    ranked = sorted(range(len(pool)), key=lambda i: -scores[i])
    best = scores[ranked[0]]
    # The passage gate already passed, so the best sentence is always kept; others must be close to it.
    keep = [ranked[0], *(i for i in ranked[1:] if scores[i] >= max(EXTRACTIVE_MIN_SCORE, best - 3.0))]
    picked = [pool[i] for i in keep[:EXTRACTIVE_SENTENCES]]
    picked.sort(key=lambda item: item[4])  # keep document order so the answer reads naturally
    content = []
    for pi, bi, end, sentence, _ in picked:
        p = passages[pi]
        content.append(
            {
                "type": "text",
                "text": sentence + " ",
                "citations": [
                    {
                        "type": "search_result_location",
                        "cited_text": "\n\n".join(p.text.split("\n\n")[bi:end]),
                        "source": f"chunk:{p.candidate.chunk_id}",
                        "title": f"{p.candidate.doc_title} - {p.candidate.locator} {p.candidate.heading}",
                        "search_result_index": pi,
                        "start_block_index": bi,
                        "end_block_index": end,
                    }
                ],
            }
        )
    return {"content": content, "usage": {}, "model": "extractive", "best_unit_score": round(best, 3)}


def enrich_citation(citation: dict[str, Any], passages: list[Passage]) -> dict[str, Any]:
    idx = citation.get("search_result_index")
    p = passages[idx] if isinstance(idx, int) and 0 <= idx < len(passages) else None
    return {
        **citation,
        "n": p.n if p else None,
        "chunkId": p.candidate.chunk_id if p else None,
        "documentTitle": p.candidate.doc_title if p else citation.get("title"),
        "locator": p.candidate.locator if p else None,
    }


def cost_usd(usage: dict[str, Any], s: Settings) -> float:
    return (
        (usage.get("input_tokens") or 0) * s.price_input_per_mtok
        + (usage.get("output_tokens") or 0) * s.price_output_per_mtok
        + (usage.get("cache_read_input_tokens") or 0) * s.price_cache_read_per_mtok
        + (usage.get("cache_creation_input_tokens") or 0) * s.price_cache_write_per_mtok
    ) / 1_000_000


def default_client(settings: Settings) -> LLMClient:
    return build_client(
        settings.llm_mode,
        model=settings.llm_model,
        effort=settings.llm_effort,
        max_tokens=settings.llm_max_tokens,
        fixtures_dir=settings.llm_fixtures_dir,
    )


async def answer_stream(
    user: User,
    question: str,
    *,
    mode: Mode = "hybrid_rerank",
    client: LLMClient | None = None,
    record_trace: bool = True,
    prefer_extractive: bool = False,
) -> AsyncIterator[dict[str, Any]]:
    settings = get_settings()
    started = time.perf_counter()
    question = question.strip()
    async with user_session(user) as conn:
        result = await retrieve(conn, question, mode)
    passages = select_context(result, settings)
    yield {
        "event": "retrieval",
        "data": {"sources": [p.public() for p in passages], "timings": result.timings_ms, "mode": mode},
    }

    message: dict[str, Any] | None = None
    answer_mode = "abstained"
    key = replay_key(PROMPT_VERSION, question, [p.candidate.chunk_id for p in passages])
    first_token_ms: float | None = None
    replayed = False
    if passages:
        client = client or default_client(settings)
        use_model = not prefer_extractive and not (isinstance(client, ReplayClient) and not client.has(key))
        if use_model:
            replayed = isinstance(client, ReplayClient)
            try:
                async for event in client.stream(build_request(question, [p.prompt_dict() for p in passages]), key):
                    if event["type"] == "message":
                        message = event["message"]
                        continue
                    if first_token_ms is None:
                        first_token_ms = (time.perf_counter() - started) * 1000
                    if event["type"] == "citation":
                        yield {
                            "event": "citation",
                            "data": {"index": event["index"], "citation": enrich_citation(event["citation"], passages)},
                        }
                    else:
                        yield {"event": "text", "data": {"index": event["index"], "text": event["text"]}}
                answer_mode = "model"
            except ReplayMissError:
                message = None
        if message is None:
            message = await asyncio.to_thread(extractive_message, question, passages)
            answer_mode = "extractive"
        if message.get("stop_reason") == "refusal":
            log.warning("llm_refusal", stop_details=message.get("stop_details"))

    blocks = [
        {"text": b["text"], "citations": [enrich_citation(c, passages) for c in b.get("citations") or []]}
        for b in (message or {}).get("content", [])
        if b.get("type") == "text" and b.get("text")
    ]
    answer_text = "".join(b["text"] for b in blocks).strip()
    if not passages or answer_text == NO_ANSWER or not blocks:
        # The model or extractive step declined, or nothing was retrieved: one canonical message.
        answer_mode, blocks, answer_text = "abstained", [{"text": ABSTAIN_MESSAGE, "citations": []}], ABSTAIN_MESSAGE
    check = grounding.check(blocks, [p.text for p in passages]) if answer_mode != "abstained" else None
    usage = (message or {}).get("usage") or {}
    spend = 0.0 if replayed or answer_mode != "model" else cost_usd(usage, settings)
    total_ms = (time.perf_counter() - started) * 1000
    final = {
        "answerMode": answer_mode,
        "replayed": replayed,
        "abstained": answer_mode == "abstained",
        "blocks": blocks,
        "grounding": check.to_dict() if check else None,
        "model": (message or {}).get("model") if answer_mode == "model" else None,
        "usage": usage,
        "costUsd": round(spend, 6),
        "recordedCostUsd": round(cost_usd(usage, settings), 6) if answer_mode == "model" else 0.0,
        "timings": {**result.timings_ms, "firstTokenMs": first_token_ms, "totalMs": total_ms},
        "replayKey": key,
        "traceId": None,
    }
    metrics.QUERIES.labels(answer_mode=answer_mode).inc()
    metrics.LATENCY.observe(total_ms / 1000)
    if usage and answer_mode == "model" and not replayed:
        metrics.TOKENS.labels(kind="input").inc(usage.get("input_tokens") or 0)
        metrics.TOKENS.labels(kind="output").inc(usage.get("output_tokens") or 0)
    if record_trace:
        final["traceId"] = await record(user, question, mode, final, passages, result)
    yield {"event": "final", "data": final}


async def record(
    user: User, question: str, mode: str, final: dict[str, Any], passages: list[Passage], result: RetrievalResult
) -> str:
    payload = {
        "answerMode": final["answerMode"],
        "replayed": final["replayed"],
        "blocks": final["blocks"],
        "grounding": final["grounding"],
        "model": final["model"],
        "usage": final["usage"],
        "recordedCostUsd": final["recordedCostUsd"],
        "timings": final["timings"],
        "candidates": [c.public() for c in result.candidates],
        "context": [p.candidate.chunk_id for p in passages],
        "injectionRemoved": sum(len(p.candidate.injection_sentences) for p in passages),
    }
    async with user_session(user) as conn:
        trace_id = (
            await conn.execute(
                text(
                    "INSERT INTO query_traces (username, question, mode, abstained, answer, source_chunk_ids, "
                    "payload, total_ms, cost_usd) "
                    "VALUES (:u, :q, :m, :a, :ans, :ids, CAST(:p AS jsonb), :ms, :cost) RETURNING id"
                ),
                {
                    "u": user.username,
                    "q": question,
                    "m": mode,
                    "a": final["abstained"],
                    "ans": "".join(b["text"] for b in final["blocks"]),
                    "ids": [c.chunk_id for c in result.candidates],
                    "p": json.dumps(payload, default=str),
                    "ms": int(final["timings"]["totalMs"]),
                    "cost": final["costUsd"],
                },
            )
        ).scalar_one()
    return str(trace_id)


async def answer(user: User, question: str, **kwargs: Any) -> dict[str, Any]:
    """Non-streaming convenience for evals and tests: the final event plus the sources."""
    out: dict[str, Any] = {}
    async for event in answer_stream(user, question, **kwargs):
        if event["event"] == "retrieval":
            out["sources"] = event["data"]["sources"]
        elif event["event"] == "final":
            out.update(event["data"])
    return out
