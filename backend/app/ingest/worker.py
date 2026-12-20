"""Async ingestion worker: claims jobs with FOR UPDATE SKIP LOCKED, so any number can run at once.

Usage: ``rag-worker`` (poll forever) or ``rag-worker --once`` (drain the queue, then exit).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import socket

import structlog
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import dispose_engines, get_owner_engine
from app.ingest.parsers import ParseError
from app.ingest.pipeline import IngestResult, ingest_document

log = structlog.get_logger()
MAX_ATTEMPTS = 3
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"

CLAIM = text(
    """
    UPDATE ingest_jobs SET status = 'running', attempts = attempts + 1, started_at = now(), worker = :worker
    WHERE id = (
      SELECT id FROM ingest_jobs WHERE status = 'queued' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1
    )
    RETURNING id, document_id, attempts
    """
)
REQUEUE_STALE = text(  # a job running longer than 10 minutes lost its worker
    "UPDATE ingest_jobs SET status = 'queued', worker = NULL "
    "WHERE status = 'running' AND started_at < now() - interval '10 minutes'"
)


async def process_one() -> IngestResult | bool | None:
    """Returns the result, None for a failed job, or False when the queue is empty."""
    engine = get_owner_engine()
    async with engine.begin() as conn:
        await conn.execute(REQUEUE_STALE)
        job = (await conn.execute(CLAIM, {"worker": WORKER_ID})).first()
        if job is None:
            return False
        await conn.execute(
            text("UPDATE documents SET status = 'processing', updated_at = now() WHERE id = :id"),
            {"id": job.document_id},
        )
    try:
        async with engine.begin() as conn:
            result = await ingest_document(conn, job.document_id)
            await conn.execute(
                text("UPDATE ingest_jobs SET status = 'done', error = NULL, finished_at = now() WHERE id = :id"),
                {"id": job.id},
            )
        return result
    except Exception as exc:
        permanent = isinstance(exc, ParseError) or job.attempts >= MAX_ATTEMPTS
        message = f"{type(exc).__name__}: {exc}"[:500]
        log.warning("ingest_failed", job=job.id, attempts=job.attempts, permanent=permanent, error=message)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE ingest_jobs SET status = :status, error = :error, "
                    "finished_at = CASE WHEN :status = 'failed' THEN now() END WHERE id = :id"
                ),
                {"status": "failed" if permanent else "queued", "error": message, "id": job.id},
            )
            await conn.execute(
                text("UPDATE documents SET status = :status, error = :error, updated_at = now() WHERE id = :id"),
                {"status": "failed" if permanent else "queued", "error": message, "id": job.document_id},
            )
        return None


async def drain() -> list[IngestResult]:
    results: list[IngestResult] = []
    while True:
        outcome = await process_one()
        if outcome is False:
            return results
        if isinstance(outcome, IngestResult):
            results.append(outcome)


async def run_forever(poll_seconds: float) -> None:
    log.info("worker_started", worker=WORKER_ID)
    while True:
        outcome = await process_one()
        if outcome is False:
            await asyncio.sleep(poll_seconds)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--once", action="store_true", help="drain the queue and exit")
    ap.add_argument("--poll", type=float, default=1.0)
    args = ap.parse_args()
    configure_logging(get_settings().log_level, json_logs=get_settings().environment != "local")

    async def run() -> None:
        try:
            if args.once:
                results = await drain()
                log.info("drained", documents=len(results), chunks=sum(r.chunks for r in results))
            else:
                await run_forever(args.poll)
        finally:
            await dispose_engines()

    asyncio.run(run())


if __name__ == "__main__":
    main()
