"""Parse -> chunk -> redact -> screen -> embed -> store, for one document. Runs as the owner role."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

import structlog
from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.guard import injection, pii
from app.ingest import models
from app.ingest.chunking import SOURCE_CONTEXT, chunk_document
from app.ingest.parsers import parse

log = structlog.get_logger()


@dataclass
class IngestResult:
    document_id: str
    chunks: int
    words: int
    redactions: dict[str, int]
    injection_flags: int
    seconds: float


def doc_key(source_key: str) -> str:
    return source_key.split(":", 1)[-1]


async def ingest_document(conn: AsyncConnection, document_id: str) -> IngestResult:
    started = time.perf_counter()
    row = (
        await conn.execute(
            text("SELECT id, source_key, source_type, title, format, content FROM documents WHERE id = :id FOR UPDATE"),
            {"id": document_id},
        )
    ).one()
    parsed = parse(row.format, bytes(row.content), doc_key(row.source_key))
    title = parsed.title if row.title in ("", None) or row.format in ("oscal-json", "far-html") else row.title
    chunks = chunk_document(parsed)
    totals: dict[str, int] = {}
    records: list[dict[str, Any]] = []
    flagged = 0
    for chunk in chunks:
        redacted, counts = pii.redact(chunk.text)
        chunk.text = redacted
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
        findings = injection.scan(redacted)
        flags: dict[str, Any] = {}
        if counts:
            flags["pii_redacted"] = counts
        if findings:
            flagged += 1
            flags["injection"] = [{"sentence": f.sentence, "kinds": list(f.kinds)} for f in findings]
        records.append({"chunk": chunk, "flags": flags})
    prefix = SOURCE_CONTEXT.get(row.source_type, "")
    vectors = models.embed_passages([r["chunk"].embedding_text(title, prefix) for r in records])

    # Title first: the chunk trigger copies it into each chunk for full-text search.
    await conn.execute(text("UPDATE documents SET title = :title WHERE id = :id"), {"title": title, "id": document_id})
    await conn.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
    insert = text(
        "INSERT INTO chunks (document_id, ord, section_key, locator, heading, text, word_count, embedding, flags) "
        "VALUES (:document_id, :ord, :section_key, :locator, :heading, :text, :word_count, :embedding, "
        "CAST(:flags AS jsonb))"
    ).bindparams(bindparam("embedding", type_=Vector(len(vectors[0]) if vectors else 384)))
    if records:
        await conn.execute(
            insert,
            [
                {
                    "document_id": document_id,
                    "ord": r["chunk"].ord,
                    "section_key": r["chunk"].section_key,
                    "locator": r["chunk"].locator,
                    "heading": r["chunk"].heading,
                    "text": r["chunk"].text,
                    "word_count": r["chunk"].word_count,
                    "embedding": vec,
                    "flags": json.dumps(r["flags"]),
                }
                for r, vec in zip(records, vectors, strict=True)
            ],
        )
    await conn.execute(
        text(
            "UPDATE documents SET title = :title, status = 'ready', error = NULL, chunk_count = :n, "
            "updated_at = now() WHERE id = :id"
        ),
        {"title": title, "n": len(records), "id": document_id},
    )
    result = IngestResult(
        document_id=str(document_id),
        chunks=len(records),
        words=parsed.word_count,
        redactions=totals,
        injection_flags=flagged,
        seconds=time.perf_counter() - started,
    )
    log.info("ingested", source_key=row.source_key, chunks=result.chunks, redactions=totals, injection=flagged)
    return result
