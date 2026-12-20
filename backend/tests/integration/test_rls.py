"""Row-level security, tested at the database: what each role and context can and can't do."""

from __future__ import annotations

import base64
import json
import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.security import PERSONAS, context_key, signed_context
from app.db.session import anonymous_session, get_owner_engine, user_session

pytestmark = pytest.mark.usefixtures("engines")


async def all_documents() -> list[tuple[str, str, list[str], str | None]]:
    async with get_owner_engine().connect() as conn:
        rows = await conn.execute(text("SELECT source_key, classification, departments, need_to_know FROM documents"))
        return [(r.source_key, r.classification, list(r.departments), r.need_to_know) for r in rows]


async def count_as(ctx: str | None, table: str = "chunks") -> int:
    async with anonymous_session() as conn:
        if ctx is not None:
            await conn.execute(text("SELECT set_config('rag.ctx', :c, true)"), {"c": ctx})
        return int((await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())


async def test_no_context_sees_nothing() -> None:
    for table in ("documents", "chunks", "ingest_jobs", "query_traces"):
        assert await count_as(None, table) == 0


async def test_forged_expired_and_tampered_contexts_see_nothing() -> None:
    key = context_key(get_settings())
    cfo = PERSONAS["cfo"]
    assert await count_as(signed_context(cfo, key)) > 0  # the genuine context works
    assert await count_as(signed_context(cfo, b"wrong-key" * 4)) == 0
    assert await count_as(signed_context(cfo, key, now=time.time() - 3600)) == 0
    payload, sig = signed_context(PERSONAS["contractor"], key).split(".")
    body = json.loads(base64.b64decode(payload))
    body["clearance"] = 3  # escalate without re-signing
    forged = base64.b64encode(json.dumps(body, separators=(",", ":"), sort_keys=True).encode()).decode()
    assert await count_as(f"{forged}.{sig}") == 0
    assert await count_as("not-a-context") == 0


@pytest.mark.parametrize("persona", sorted(PERSONAS))
async def test_each_persona_sees_exactly_what_the_access_rule_allows(persona: str) -> None:
    user = PERSONAS[persona]
    expected = {k for k, cls, depts, ntk in await all_documents() if user.can_read(cls, depts, ntk)}
    async with user_session(user) as conn:
        seen = {r[0] for r in await conn.execute(text("SELECT source_key FROM documents"))}
        chunk_docs = {
            r[0]
            for r in await conn.execute(
                text("SELECT DISTINCT d.source_key FROM chunks c JOIN documents d ON d.id = c.document_id")
            )
        }
    assert seen == expected
    assert chunk_docs <= expected


async def test_app_role_cannot_read_secrets_write_content_or_change_role() -> None:
    statements = [
        "SELECT * FROM rag_secrets",
        "UPDATE documents SET classification = 'PUBLIC'",
        "DELETE FROM chunks",
        "SET ROLE rag_owner",
        "ALTER TABLE chunks DISABLE ROW LEVEL SECURITY",
        "CREATE OR REPLACE FUNCTION rag_ctx() RETURNS jsonb LANGUAGE sql AS $$ SELECT '{}'::jsonb $$",
    ]
    for stmt in statements:
        with pytest.raises(DBAPIError):
            async with user_session(PERSONAS["admin"]) as conn:
                await conn.execute(text(stmt))


async def _insert_doc(persona: str, classification: str, departments: list[str], created_by: str | None = None) -> None:
    async with user_session(PERSONAS[persona]) as conn:
        await conn.execute(
            text(
                "INSERT INTO documents (source_key, title, source_type, format, classification, departments, "
                "content, sha256, created_by) VALUES (:k, 'T', 'upload', 'text', :c, :d, 'x', 'x', :by)"
            ),
            {
                "k": f"upload:test-{persona}-{classification}",
                "c": classification,
                "d": departments,
                "by": created_by or persona,
            },
        )


async def test_upload_policy_blocks_over_labeling_and_impersonation() -> None:
    with pytest.raises(DBAPIError, match="row-level security"):
        await _insert_doc("hr", "RESTRICTED", ["HR"])  # above the uploader's clearance
    with pytest.raises(DBAPIError, match="row-level security"):
        await _insert_doc("hr", "CONFIDENTIAL", ["FINANCE"])  # a department the uploader isn't in
    with pytest.raises(DBAPIError, match="row-level security"):
        await _insert_doc("engineer", "INTERNAL", [])  # not an uploader
    with pytest.raises(DBAPIError, match="row-level security"):
        await _insert_doc("hr", "INTERNAL", [], created_by="cfo")  # impersonation
    with pytest.raises(DBAPIError, match="labeled_compartments"):
        await _insert_doc("hr", "CONFIDENTIAL", [])  # the classification standard, as a CHECK


async def test_chunk_labels_always_come_from_the_document() -> None:
    async with get_owner_engine().begin() as conn:
        doc = (
            await conn.execute(text("SELECT id FROM documents WHERE source_key = 'corvane:fy2027-forecast'"))
        ).scalar_one()
        cid = (
            await conn.execute(
                text(
                    "INSERT INTO chunks (document_id, ord, section_key, locator, heading, text, word_count, embedding, "
                    "classification, departments) VALUES (:d, 99, 'x', 'x', 'x', 'x', 1, array_fill(0.1, ARRAY[384])::vector, "
                    "'PUBLIC', '{}') RETURNING id"
                ),
                {"d": doc},
            )
        ).scalar_one()
        row = (
            await conn.execute(
                text("SELECT classification, departments, doc_title FROM chunks WHERE id = :id"), {"id": cid}
            )
        ).one()
        assert row.classification == "RESTRICTED" and list(row.departments) == ["FINANCE"]
        assert row.doc_title == "FY2027 Financial Forecast"
        await conn.execute(text("DELETE FROM chunks WHERE id = :id"), {"id": cid})


async def test_relabeling_a_document_relabels_its_chunks() -> None:
    async with get_owner_engine().begin() as conn:
        await conn.execute(
            text(
                "UPDATE documents SET classification = 'INTERNAL', departments = '{}', need_to_know = NULL WHERE source_key = 'corvane:teaming-agreement-quillmont'"
            )
        )
        labels = {
            r[0]
            for r in await conn.execute(
                text(
                    "SELECT DISTINCT c.classification FROM chunks c JOIN documents d ON d.id = c.document_id WHERE d.source_key = 'corvane:teaming-agreement-quillmont'"
                )
            )
        }
        assert labels == {"INTERNAL"}
        await conn.rollback()


async def test_admin_functions_return_nothing_without_the_admin_group() -> None:
    async with user_session(PERSONAS["cfo"]) as conn:
        assert (await conn.execute(text("SELECT count(*) FROM rag_corpus_summary()"))).scalar_one() == 0
    async with user_session(PERSONAS["admin"]) as conn:
        rows = {r.classification: r.documents for r in await conn.execute(text("SELECT * FROM rag_corpus_summary()"))}
        visible = (await conn.execute(text("SELECT count(*) FROM documents"))).scalar_one()
    assert set(rows) == {"PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"}
    assert sum(rows.values()) > visible  # counts everything, reads only what it may


async def test_filtered_vector_search_still_returns_a_full_page() -> None:
    """hnsw.iterative_scan keeps scanning until enough rows pass RLS (no top-k starvation)."""
    user = PERSONAS["contractor"]
    async with user_session(user) as conn:
        visible = (await conn.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
        rows = await conn.execute(
            text(
                "SELECT id FROM chunks ORDER BY embedding <=> (SELECT embedding FROM chunks ORDER BY id DESC LIMIT 1) LIMIT 40"
            )
        )
        assert len(list(rows)) == min(40, visible)


async def test_traces_are_private_to_their_author_and_cleared_admins() -> None:
    async with user_session(PERSONAS["cfo"]) as conn:
        restricted = [
            r[0] for r in await conn.execute(text("SELECT id FROM chunks WHERE classification = 'RESTRICTED' LIMIT 1"))
        ]
        public = [
            r[0] for r in await conn.execute(text("SELECT id FROM chunks WHERE classification = 'PUBLIC' LIMIT 1"))
        ]
        for ids in (restricted, public):
            await conn.execute(
                text(
                    "INSERT INTO query_traces (username, question, mode, abstained, source_chunk_ids, total_ms) VALUES ('cfo', 'q', 'x', false, :ids, 1)"
                ),
                {"ids": ids},
            )
    async with user_session(PERSONAS["hr"]) as conn:
        assert (await conn.execute(text("SELECT count(*) FROM query_traces WHERE username = 'cfo'"))).scalar_one() == 0
    async with user_session(PERSONAS["admin"]) as conn:
        assert (await conn.execute(text("SELECT count(*) FROM query_traces WHERE username = 'cfo'"))).scalar_one() == 1
    async with user_session(PERSONAS["cfo"]) as conn:
        assert (await conn.execute(text("SELECT count(*) FROM query_traces WHERE username = 'cfo'"))).scalar_one() == 2
    with pytest.raises(DBAPIError, match="row-level security"):
        async with user_session(PERSONAS["hr"]) as conn:
            await conn.execute(
                text(
                    "INSERT INTO query_traces (username, question, mode, abstained, total_ms) VALUES ('cfo', 'q', 'x', false, 1)"
                )
            )
    async with get_owner_engine().begin() as conn:
        await conn.execute(text("DELETE FROM query_traces WHERE username = 'cfo'"))
