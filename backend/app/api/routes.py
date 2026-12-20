"""HTTP API. Every content query runs inside ``user_session``: row-level security does the filtering."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from app.api.schemas import (
    ChatRequest,
    DemoLoginRequest,
    LoginResponse,
    PersonaOut,
    SearchRequest,
    UploadResponse,
    persona_out,
)
from app.core import metrics
from app.core.config import Settings, get_settings
from app.core.security import DEPARTMENTS, NEED_TO_KNOW, PERSONAS, RANK, CurrentUser, User, issue_token
from app.db.session import user_session
from app.retrieval.search import retrieve
from app.services.answer import answer_stream

auth = APIRouter(prefix="/api/v1/auth", tags=["auth"])
api = APIRouter(prefix="/api/v1", tags=["assistant"])
admin = APIRouter(prefix="/api/v1/admin", tags=["admin"])

SettingsDep = Annotated[Settings, Depends(get_settings)]
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
UPLOAD_FORMATS = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
    ".txt": "text",
}
_chat_hits: dict[str, deque[float]] = defaultdict(deque)


# ------------------------------------------------------------------ auth


@auth.get("/personas", response_model=list[PersonaOut])
async def personas(settings: SettingsDep) -> list[PersonaOut]:
    if settings.auth_mode != "demo":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Demo personas are disabled")
    return [persona_out(u) for u in PERSONAS.values()]


@auth.post("/demo-login", response_model=LoginResponse)
async def demo_login(body: DemoLoginRequest, settings: SettingsDep) -> LoginResponse:
    if settings.auth_mode != "demo":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Demo login is disabled")
    user = PERSONAS.get(body.username)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown persona")
    return LoginResponse(token=issue_token(user, settings), user=persona_out(user))


@auth.get("/me", response_model=PersonaOut)
async def me(user: CurrentUser) -> PersonaOut:
    return persona_out(user)


# ------------------------------------------------------------------ chat and search


def _check_chat_rate(user: User, settings: Settings) -> None:
    now = time.monotonic()
    window = _chat_hits[user.username]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= settings.chat_rate_limit_per_minute:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many questions; wait a minute")
    window.append(now)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str, separators=(',', ':'))}\n\n"


@api.post("/chat")
async def chat(body: ChatRequest, user: CurrentUser, settings: SettingsDep) -> StreamingResponse:
    """Server-sent events: ``retrieval`` (sources), ``text`` and ``citation`` deltas, then ``final``."""
    _check_chat_rate(user, settings)

    async def events() -> AsyncIterator[str]:
        try:
            async for event in answer_stream(user, body.question, mode=body.mode, prefer_extractive=body.extractive):
                yield _sse(event["event"], event["data"])
        except Exception as exc:  # the stream has started, so errors are reported in-band
            yield _sse("error", {"message": "The answer could not be completed.", "type": type(exc).__name__})
            raise

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@api.post("/search")
async def search(body: SearchRequest, user: CurrentUser) -> dict[str, Any]:
    async with user_session(user) as conn:
        result = await retrieve(conn, body.query, body.mode, limit=body.limit)
    return {
        "query": body.query,
        "mode": body.mode,
        "timings": result.timings_ms,
        "results": [{**c.public(), "text": c.text} for c in result.candidates],
    }


# ------------------------------------------------------------------ documents and sources


@api.get("/documents")
async def documents(user: CurrentUser) -> list[dict[str, Any]]:
    async with user_session(user) as conn:
        rows = await conn.execute(
            text(
                "SELECT id, source_key, title, source_type, format, file_name, classification, departments, "
                "need_to_know, owner, status, error, chunk_count, created_by, created_at, updated_at "
                "FROM documents ORDER BY classification_rank DESC, source_type, title"
            )
        )
        return [_doc_out(r) for r in rows]


@api.get("/documents/{document_id}")
async def document(document_id: str, user: CurrentUser) -> dict[str, Any]:
    _uuid(document_id)
    async with user_session(user) as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT id, source_key, title, source_type, format, file_name, classification, departments, "
                    "need_to_know, owner, status, error, chunk_count, created_by, created_at, updated_at "
                    "FROM documents WHERE id = :id"
                ),
                {"id": document_id},
            )
        ).first()
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
        chunks = await conn.execute(
            text(
                "SELECT id, ord, section_key, locator, heading, word_count, flags FROM chunks "
                "WHERE document_id = :id ORDER BY ord"
            ),
            {"id": document_id},
        )
        return {
            **_doc_out(row),
            "chunks": [
                {
                    "chunkId": c.id,
                    "ord": c.ord,
                    "sectionKey": c.section_key,
                    "locator": c.locator,
                    "heading": c.heading,
                    "wordCount": c.word_count,
                    "flags": c.flags,
                }
                for c in chunks
            ],
        }


@api.get("/chunks/{chunk_id}")
async def chunk(chunk_id: int, user: CurrentUser) -> dict[str, Any]:
    """A cited passage with its neighbors, for the source viewer. 404 if the user can't read it."""
    async with user_session(user) as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT c.id, c.document_id, c.ord, c.section_key, c.locator, c.heading, c.text, c.flags, "
                    "d.title, d.source_type, d.format, d.classification, d.departments, d.need_to_know, d.owner, "
                    "d.chunk_count FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.id = :id"
                ),
                {"id": chunk_id},
            )
        ).first()
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Passage not found")
        neighbors = await conn.execute(
            text(
                "SELECT id, ord, locator, heading, text FROM chunks WHERE document_id = :d AND ord BETWEEN :lo AND :hi "
                "AND id <> :id ORDER BY ord"
            ),
            {"d": row.document_id, "lo": row.ord - 1, "hi": row.ord + 1, "id": chunk_id},
        )
        return {
            "chunkId": row.id,
            "documentId": str(row.document_id),
            "documentTitle": row.title,
            "sourceType": row.source_type,
            "format": row.format,
            "classification": row.classification,
            "departments": row.departments,
            "needToKnow": row.need_to_know,
            "owner": row.owner,
            "ord": row.ord,
            "chunkCount": row.chunk_count,
            "sectionKey": row.section_key,
            "locator": row.locator,
            "heading": row.heading,
            "text": row.text,
            "injectionSentences": [f["sentence"] for f in (row.flags or {}).get("injection", [])],
            "piiRedacted": (row.flags or {}).get("pii_redacted", {}),
            "neighbors": [
                {"chunkId": n.id, "ord": n.ord, "locator": n.locator, "heading": n.heading, "text": n.text}
                for n in neighbors
            ],
        }


@api.post("/documents", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload(
    user: CurrentUser,
    settings: SettingsDep,
    file: Annotated[UploadFile, File()],
    classification: Annotated[str, Form()],
    departments: Annotated[str, Form()] = "",
    need_to_know: Annotated[str, Form(alias="needToKnow")] = "",
    title: Annotated[str, Form()] = "",
) -> UploadResponse:
    """Queue a document for ingestion. Labels can't exceed the uploader's own access (enforced in SQL too)."""
    if not settings.uploads_enabled:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Uploads are turned off on this deployment. Run it locally with docker compose to try ingestion.",
        )
    if not user.can_upload:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role can't upload documents")
    name = (file.filename or "").strip()
    ext = name[name.rfind(".") :].lower() if "." in name else ""
    fmt = UPLOAD_FORMATS.get(ext)
    if fmt is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF, DOCX, Markdown, HTML or text file")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Files are limited to 10 MB")
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is empty")
    if (fmt == "pdf" and not data.startswith(b"%PDF")) or (fmt == "docx" and not data.startswith(b"PK")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"The file isn't a valid {ext} file")
    if classification not in RANK:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown classification")
    depts = sorted({d.strip().upper() for d in departments.split(",") if d.strip()})
    ntk = need_to_know.strip() or None
    if any(d not in DEPARTMENTS for d in depts) or (ntk is not None and ntk not in NEED_TO_KNOW):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown department or need-to-know group")
    if classification in ("CONFIDENTIAL", "RESTRICTED") and not depts:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{classification} documents must name at least one department"
        )
    if classification == "PUBLIC" and (depts or ntk):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "PUBLIC documents can't be limited to departments")
    if not user.can_read(classification, depts, ntk):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only label a document with access you hold yourself")
    clean_name = re.sub(r"[^\w.\- ]+", "_", name)[:120]
    key = f"upload:{hashlib.sha256(data).hexdigest()[:16]}"
    async with user_session(user) as conn:
        exists = (await conn.execute(text("SELECT id FROM documents WHERE source_key = :k"), {"k": key})).first()
        if exists is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "This file has already been uploaded")
        doc_id = (
            await conn.execute(
                text(
                    "INSERT INTO documents (source_key, title, source_type, format, file_name, classification, "
                    "departments, need_to_know, owner, content, sha256, created_by) VALUES (:k, :title, 'upload', "
                    ":fmt, :file, :cls, :depts, :ntk, :owner, :content, :sha, :by) RETURNING id"
                ),
                {
                    "k": key,
                    "title": title.strip()[:200] or clean_name.rsplit(".", 1)[0],
                    "fmt": fmt,
                    "file": clean_name,
                    "cls": classification,
                    "depts": depts,
                    "ntk": ntk,
                    "owner": user.display_name,
                    "content": data,
                    "sha": hashlib.sha256(data).hexdigest(),
                    "by": user.username,
                },
            )
        ).scalar_one()
        job_id = (
            await conn.execute(text("INSERT INTO ingest_jobs (document_id) VALUES (:id) RETURNING id"), {"id": doc_id})
        ).scalar_one()
    metrics.UPLOADS.labels(classification=classification).inc()
    return UploadResponse(documentId=str(doc_id), jobId=int(job_id), status="queued")


@api.get("/ingest/jobs")
async def jobs(user: CurrentUser, limit: int = 50) -> list[dict[str, Any]]:
    async with user_session(user) as conn:
        rows = await conn.execute(
            text(
                "SELECT j.id, j.document_id, d.title, d.file_name, d.classification, j.status, j.attempts, j.error, "
                "j.enqueued_at, j.started_at, j.finished_at, d.chunk_count FROM ingest_jobs j "
                "JOIN documents d ON d.id = j.document_id ORDER BY j.id DESC LIMIT :n"
            ),
            {"n": max(1, min(limit, 200))},
        )
        return [
            {
                "jobId": r.id,
                "documentId": str(r.document_id),
                "title": r.title,
                "fileName": r.file_name,
                "classification": r.classification,
                "status": r.status,
                "attempts": r.attempts,
                "error": r.error,
                "enqueuedAt": r.enqueued_at,
                "startedAt": r.started_at,
                "finishedAt": r.finished_at,
                "chunks": r.chunk_count,
            }
            for r in rows
        ]


# ------------------------------------------------------------------ traces


@api.get("/traces")
async def traces(user: CurrentUser, limit: int = 50) -> list[dict[str, Any]]:
    """The caller's own questions, plus (for administrators) others' whose every source they can read."""
    async with user_session(user) as conn:
        rows = await conn.execute(
            text(
                "SELECT id, username, question, mode, abstained, total_ms, cost_usd, created_at, "
                "payload->>'answerMode' AS answer_mode, payload->'grounding'->>'grounded' AS grounded, "
                "cardinality(source_chunk_ids) AS sources FROM query_traces ORDER BY created_at DESC LIMIT :n"
            ),
            {"n": max(1, min(limit, 200))},
        )
        return [
            {
                "traceId": str(r.id),
                "username": r.username,
                "question": r.question,
                "mode": r.mode,
                "answerMode": r.answer_mode,
                "abstained": r.abstained,
                "grounded": None if r.grounded is None else r.grounded == "true",
                "sources": r.sources,
                "totalMs": r.total_ms,
                "costUsd": float(r.cost_usd),
                "createdAt": r.created_at,
            }
            for r in rows
        ]


@api.get("/traces/{trace_id}")
async def trace(trace_id: str, user: CurrentUser) -> dict[str, Any]:
    _uuid(trace_id)
    async with user_session(user) as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT id, username, question, mode, abstained, answer, source_chunk_ids, payload, total_ms, "
                    "cost_usd, created_at FROM query_traces WHERE id = :id"
                ),
                {"id": trace_id},
            )
        ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trace not found")
    return {
        "traceId": str(row.id),
        "username": row.username,
        "question": row.question,
        "mode": row.mode,
        "abstained": row.abstained,
        "answer": row.answer,
        "chunkIds": row.source_chunk_ids,
        "payload": row.payload,
        "totalMs": row.total_ms,
        "costUsd": float(row.cost_usd),
        "createdAt": row.created_at,
    }


# ------------------------------------------------------------------ evals and admin


@api.get("/evals/latest")
async def eval_report(user: CurrentUser, settings: SettingsDep) -> dict[str, Any]:
    """The last ``make eval`` report. Rows about documents the viewer can't read are withheld."""
    path = settings.reports_dir / "latest.json"
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No eval report yet: run `make eval`")
    report: dict[str, Any] = json.loads(path.read_text())
    keys = sorted({k for row in report.get("questions", []) for k in row.get("sectionKeys", [])})
    async with user_session(user) as conn:
        readable = {
            r.section_key
            for r in await conn.execute(
                text("SELECT DISTINCT section_key FROM chunks WHERE section_key = ANY(:k)"), {"k": keys}
            )
        }
    shown, hidden = [], 0
    for row in report.get("questions", []):
        if all(k in readable for k in row.get("sectionKeys", [])):
            shown.append(row)
        else:
            hidden += 1
    return {**report, "questions": shown, "hiddenQuestions": hidden}


def _require_admin(user: User) -> None:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrators only")


@admin.get("/summary")
async def summary(user: CurrentUser) -> dict[str, Any]:
    """Corpus and usage counts without content (SECURITY DEFINER functions that check the admin group)."""
    _require_admin(user)
    since = datetime.now(UTC) - timedelta(days=7)
    async with user_session(user) as conn:
        corpus = await conn.execute(text("SELECT * FROM rag_corpus_summary()"))
        usage = (await conn.execute(text("SELECT * FROM rag_trace_summary(:since)"), {"since": since})).one()
        visible = (await conn.execute(text("SELECT count(*) FROM documents"))).scalar_one()
        return {
            "corpus": [
                {
                    "classification": r.classification,
                    "documents": r.documents,
                    "chunks": r.chunks,
                    "ready": r.ready,
                    "failed": r.failed,
                }
                for r in corpus
            ],
            "documentsYouCanRead": visible,
            "last7Days": {
                "queries": usage.queries,
                "abstained": usage.abstained,
                "p50Ms": usage.p50_ms,
                "p95Ms": usage.p95_ms,
                "costUsd": float(usage.cost_usd or 0),
            },
        }


def _doc_out(r: Any) -> dict[str, Any]:
    return {
        "documentId": str(r.id),
        "sourceKey": r.source_key,
        "title": r.title,
        "sourceType": r.source_type,
        "format": r.format,
        "fileName": r.file_name,
        "classification": r.classification,
        "departments": r.departments,
        "needToKnow": r.need_to_know,
        "owner": r.owner,
        "status": r.status,
        "error": r.error,
        "chunkCount": r.chunk_count,
        "createdBy": r.created_by,
        "createdAt": r.created_at,
        "updatedAt": r.updated_at,
    }


def _uuid(value: str) -> None:
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", value):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
