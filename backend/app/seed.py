"""Load the corpus and the context-signing key. Runs as the owner role; idempotent.

* NIST SP 800-53 excerpt: one PUBLIC document per control family
* FAR excerpts: one PUBLIC document per part
* Corvane Federal Systems (fictional): labeled internal documents from ``data/corpus``

Unchanged documents (same sha256) are skipped; changed ones are re-queued.
Usage: ``rag-seed [--reset] [--no-process]``
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
from dataclasses import dataclass, field

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import REPO_ROOT, get_settings
from app.core.logging import configure_logging
from app.core.security import context_key
from app.db.session import dispose_engines, get_owner_engine
from app.ingest.worker import drain

log = structlog.get_logger()
SAMPLE = REPO_ROOT / "data/sample"
CORPUS = REPO_ROOT / "data/corpus"
FORMATS = {"md": "markdown", "html": "html", "docx": "docx", "pdf": "pdf"}


@dataclass
class SeedDoc:
    source_key: str
    title: str
    source_type: str
    format: str
    file_name: str
    content: bytes
    classification: str = "PUBLIC"
    departments: list[str] = field(default_factory=list)
    need_to_know: str | None = None
    owner: str | None = None


def public_docs() -> list[SeedDoc]:
    docs = []
    catalog = json.loads((SAMPLE / "nist-sp800-53r5-excerpt.json").read_text())["catalog"]
    for group in catalog["groups"]:
        docs.append(
            SeedDoc(
                f"nist:{group['id']}",
                "",  # the parser names it from the family title
                "nist",
                "oscal-json",
                "nist-sp800-53r5-excerpt.json",
                json.dumps(group, sort_keys=True).encode(),
                owner="NIST (public domain)",
            )
        )
    for path in sorted(SAMPLE.glob("far-part-*-excerpt.html")):
        part = path.name.split("-")[2]
        docs.append(
            SeedDoc(
                f"far:part-{part}",
                "",
                "far",
                "far-html",
                path.name,
                path.read_bytes(),
                owner="FAR Council (public domain)",
            )
        )
    return docs


def company_docs() -> list[SeedDoc]:
    manifest = json.loads((CORPUS / "manifest.json").read_text())
    return [
        SeedDoc(
            f"corvane:{d['key']}",
            d["title"],
            "company",
            FORMATS[d["format"]],
            d["file"],
            (CORPUS / d["file"]).read_bytes(),
            d["classification"],
            d["departments"],
            d["needToKnow"],
            d["owner"],
        )
        for d in manifest["documents"]
    ]


async def upsert(conn: AsyncConnection, doc: SeedDoc) -> str:
    sha = hashlib.sha256(doc.content).hexdigest()
    existing = (
        await conn.execute(
            text("SELECT id, sha256, status FROM documents WHERE source_key = :k"), {"k": doc.source_key}
        )
    ).first()
    params = {
        "k": doc.source_key,
        "title": doc.title,
        "type": doc.source_type,
        "fmt": doc.format,
        "file": doc.file_name,
        "cls": doc.classification,
        "depts": doc.departments,
        "ntk": doc.need_to_know,
        "owner": doc.owner,
        "content": doc.content,
        "sha": sha,
    }
    if existing is not None and existing.sha256 == sha and existing.status == "ready":
        return "unchanged"
    if existing is None:
        doc_id = (
            await conn.execute(
                text(
                    "INSERT INTO documents (source_key, title, source_type, format, file_name, classification, "
                    "departments, need_to_know, owner, content, sha256, created_by) VALUES (:k, :title, :type, :fmt, "
                    ":file, :cls, :depts, :ntk, :owner, :content, :sha, 'seed') RETURNING id"
                ),
                params,
            )
        ).scalar_one()
        status = "added"
    else:
        doc_id = existing.id
        await conn.execute(
            text(
                "UPDATE documents SET title = :title, format = :fmt, file_name = :file, classification = :cls, "
                "departments = :depts, need_to_know = :ntk, owner = :owner, content = :content, sha256 = :sha, "
                "status = 'queued', updated_at = now() WHERE source_key = :k"
            ),
            params,
        )
        status = "updated"
    await conn.execute(text("INSERT INTO ingest_jobs (document_id) VALUES (:id)"), {"id": doc_id})
    return status


async def seed(reset: bool = False, process: bool = True, only: set[str] | None = None) -> dict[str, int]:
    """``only`` limits loading to these source keys (tests load a small corpus)."""
    started = time.perf_counter()
    engine = get_owner_engine()
    counts: dict[str, int] = {"added": 0, "updated": 0, "unchanged": 0}
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO rag_secrets (name, value) VALUES ('context_key', :v) "
                "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value"
            ),
            {"v": context_key(get_settings())},
        )
        if reset:
            await conn.execute(text("TRUNCATE documents, query_traces CASCADE"))
        for doc in [*public_docs(), *company_docs()]:
            if only is None or doc.source_key in only or doc.source_type in only:
                counts[await upsert(conn, doc)] += 1
    if process:
        results = await drain()
        counts["chunks"] = sum(r.chunks for r in results)
    log.info("seeded", seconds=round(time.perf_counter() - started, 1), **counts)
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--reset", action="store_true", help="delete all documents and traces first")
    ap.add_argument("--no-process", action="store_true", help="queue jobs without running the worker")
    args = ap.parse_args()
    settings = get_settings()
    settings.require_private_secrets("context_signing_key")
    configure_logging(settings.log_level, json_logs=settings.environment != "local")

    async def run() -> None:
        try:
            print(json.dumps(await seed(args.reset, not args.no_process)))
        finally:
            await dispose_engines()

    asyncio.run(run())


if __name__ == "__main__":
    main()
