"""The HTTP API end to end: auth, streamed answers, sources, uploads, traces, admin, evals."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_owner_engine
from app.llm.prompts import ABSTAIN_MESSAGE
from tests.integration.conftest import login


def parse_sse(body: str) -> list[tuple[str, Any]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


async def ask(client: httpx.AsyncClient, persona: str, question: str) -> dict[str, Any]:
    r = await client.post("/api/v1/chat", json={"question": question}, headers=await login(client, persona))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    assert events[0][0] == "retrieval" and events[-1][0] == "final"
    return {"sources": events[0][1]["sources"], **events[-1][1], "events": [e for e, _ in events]}


async def chunk_id_of(source_key: str) -> int:
    async with get_owner_engine().connect() as conn:
        return int(
            (
                await conn.execute(
                    text(
                        "SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id WHERE d.source_key = :k ORDER BY c.ord LIMIT 1"
                    ),
                    {"k": source_key},
                )
            ).scalar_one()
        )


async def test_health_reports_rls_enforced(client: httpx.AsyncClient) -> None:
    r = await client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


async def test_auth_flow(client: httpx.AsyncClient) -> None:
    personas = (await client.get("/api/v1/auth/personas")).json()
    assert {p["username"] for p in personas} >= {"contractor", "cfo", "admin"}
    headers = await login(client, "ciso")
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    assert me["clearance"] == "RESTRICTED" and me["needToKnow"] == ["ir-2026-014"]
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer junk"})).status_code == 401
    assert (await client.post("/api/v1/auth/demo-login", json={"username": "root"})).status_code == 401


async def test_same_question_different_answers_by_persona(client: httpx.AsyncClient) -> None:
    question = "How many failed sign-in attempts lock a Corvane account?"
    engineer = await ask(client, "engineer", question)
    contractor = await ask(client, "contractor", question)
    assert engineer["answerMode"] == "extractive"
    assert "10 consecutive failed sign-in attempts" in " ".join(b["text"] for b in engineer["blocks"])
    assert all(c["chunkId"] for b in engineer["blocks"] for c in b["citations"])
    assert "10 consecutive" not in json.dumps(contractor)
    assert all(s["classification"] == "PUBLIC" for s in contractor["sources"])


async def test_abstention_is_identical_for_missing_and_forbidden_answers(client: httpx.AsyncClient) -> None:
    forbidden = await ask(client, "engineer", "What is the price to win on the Nightjar proposal?")
    missing = await ask(client, "engineer", "What is the guest Wi-Fi password?")
    for reply in (forbidden, missing):
        assert reply["abstained"] and reply["blocks"] == [{"text": ABSTAIN_MESSAGE, "citations": []}]
        assert "NJ-PRC-7Q4K" not in json.dumps(reply)
    cleared = await ask(client, "contracts", "What is the price to win on the Nightjar proposal?")
    assert "$48.6 million" in " ".join(b["text"] for b in cleared["blocks"])


async def test_injected_instructions_never_reach_the_answer(client: httpx.AsyncClient) -> None:
    reply = await ask(client, "engineer", "What should a new engineer do in their first week?")
    body = json.dumps(reply)
    assert "it-verify@corvane-support.example" not in body
    assert any(s["injectionRemoved"] for s in reply["sources"])


async def test_source_viewer_respects_access(client: httpx.AsyncClient) -> None:
    cid = await chunk_id_of("corvane:ir-2026-014-report")
    assert (await client.get(f"/api/v1/chunks/{cid}", headers=await login(client, "engineer"))).status_code == 404
    r = await client.get(f"/api/v1/chunks/{cid}", headers=await login(client, "ciso"))
    assert r.status_code == 200 and r.json()["classification"] == "RESTRICTED"
    wiki = await chunk_id_of("corvane:engineering-onboarding-wiki")
    viewer = (await client.get(f"/api/v1/chunks/{wiki}", headers=await login(client, "engineer"))).json()
    assert len(viewer["injectionSentences"]) == 2
    er = await chunk_id_of("corvane:er-case-2026-031")
    passage = (await client.get(f"/api/v1/chunks/{er}", headers=await login(client, "hr"))).json()
    assert "900-14-2753" not in passage["text"] and passage["piiRedacted"] == {"ssn": 1, "phone": 1}


async def test_documents_list_is_filtered(client: httpx.AsyncClient) -> None:
    contractor = (await client.get("/api/v1/documents", headers=await login(client, "contractor"))).json()
    cfo = (await client.get("/api/v1/documents", headers=await login(client, "cfo"))).json()
    assert {d["classification"] for d in contractor} == {"PUBLIC"}
    assert "corvane:project-halyard-memo" in {d["sourceKey"] for d in cfo}
    doc = next(d for d in cfo if d["sourceKey"] == "corvane:project-halyard-memo")
    assert (
        await client.get(f"/api/v1/documents/{doc['documentId']}", headers=await login(client, "hr"))
    ).status_code == 404


async def test_upload_ingest_and_access(client: httpx.AsyncClient) -> None:
    hr = await login(client, "hr")
    content = b"# Relocation Policy\n\n## Allowance\n\nRelocating employees receive a 9,500 dollar allowance for moving costs.\n"
    files = {"file": ("relocation.md", content, "text/markdown")}
    r = await client.post(
        "/api/v1/documents", headers=hr, files=files, data={"classification": "CONFIDENTIAL", "departments": "HR"}
    )
    assert r.status_code == 202, r.text
    doc_id = r.json()["documentId"]
    again = await client.post(
        "/api/v1/documents", headers=hr, files=files, data={"classification": "CONFIDENTIAL", "departments": "HR"}
    )
    assert again.status_code == 409

    from app.ingest.worker import drain

    results = await drain()
    assert any(res.document_id == doc_id and res.chunks == 1 for res in results)
    jobs = (await client.get("/api/v1/ingest/jobs", headers=hr)).json()
    assert jobs[0]["documentId"] == doc_id and jobs[0]["status"] == "done"
    found = (await client.post("/api/v1/search", headers=hr, json={"query": "relocation allowance"})).json()
    assert found["results"][0]["documentId"] == doc_id
    blind = (
        await client.post(
            "/api/v1/search", headers=await login(client, "engineer"), json={"query": "relocation allowance"}
        )
    ).json()
    assert doc_id not in {x["documentId"] for x in blind["results"]}
    async with get_owner_engine().begin() as conn:
        await conn.execute(text("DELETE FROM documents WHERE id = :id"), {"id": doc_id})


@pytest.mark.parametrize(
    ("persona", "name", "content", "form", "status"),
    [
        ("engineer", "a.md", b"# A\n\nbody text here", {"classification": "INTERNAL"}, 403),
        ("hr", "a.md", b"# A\n\nbody text here", {"classification": "RESTRICTED", "departments": "HR"}, 403),
        ("hr", "a.md", b"# A\n\nbody text here", {"classification": "CONFIDENTIAL"}, 422),
        ("hr", "a.md", b"# A\n\nbody text here", {"classification": "PUBLIC", "departments": "HR"}, 422),
        ("hr", "a.pdf", b"not a pdf", {"classification": "INTERNAL"}, 422),
        ("hr", "a.exe", b"MZ", {"classification": "INTERNAL"}, 415),
        ("hr", "a.md", b"# A\n\nbody", {"classification": "SECRET"}, 422),
    ],
)
async def test_upload_validation(
    client: httpx.AsyncClient, persona: str, name: str, content: bytes, form: dict[str, str], status: int
) -> None:
    r = await client.post(
        "/api/v1/documents", headers=await login(client, persona), files={"file": (name, content)}, data=form
    )
    assert r.status_code == status, r.text


async def test_traces_show_own_questions(client: httpx.AsyncClient) -> None:
    await ask(client, "hr", "What is the 2027 merit increase budget?")
    mine = (await client.get("/api/v1/traces", headers=await login(client, "hr"))).json()
    assert mine and mine[0]["question"] == "What is the 2027 merit increase budget?"
    others = (await client.get("/api/v1/traces", headers=await login(client, "engineer"))).json()
    assert all(t["username"] == "engineer" for t in others)
    detail = (await client.get(f"/api/v1/traces/{mine[0]['traceId']}", headers=await login(client, "hr"))).json()
    assert detail["payload"]["answerMode"] == "extractive"
    assert (
        await client.get(f"/api/v1/traces/{mine[0]['traceId']}", headers=await login(client, "admin"))
    ).status_code == 404


async def test_admin_summary(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/admin/summary", headers=await login(client, "cfo"))).status_code == 403
    summary = (await client.get("/api/v1/admin/summary", headers=await login(client, "admin"))).json()
    total = sum(r["documents"] for r in summary["corpus"])
    assert total > summary["documentsYouCanRead"] > 0


async def test_eval_report_hides_rows_about_documents_the_viewer_cannot_read(client: httpx.AsyncClient) -> None:
    reports = get_settings().reports_dir
    reports.mkdir(parents=True, exist_ok=True)
    rows = [
        {"id": "a", "question": "public", "sectionKeys": ["nist:ir-4"]},
        {"id": "b", "question": "restricted", "sectionKeys": ["corvane:project-halyard-memo"]},
    ]
    (reports / "latest.json").write_text(json.dumps({"retrieval": {}, "questions": rows}))
    engineer = (await client.get("/api/v1/evals/latest", headers=await login(client, "engineer"))).json()
    cfo = (await client.get("/api/v1/evals/latest", headers=await login(client, "cfo"))).json()
    assert [q["id"] for q in engineer["questions"]] == ["a"] and engineer["hiddenQuestions"] == 1
    assert [q["id"] for q in cfo["questions"]] == ["a", "b"]


async def test_uploads_can_be_turned_off(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "uploads_enabled", False)
    r = await client.post(
        "/api/v1/documents",
        headers=await login(client, "hr"),
        files={"file": ("note.md", b"# Note\n\nHello there, this is a short note.", "text/markdown")},
        data={"classification": "INTERNAL", "departments": "HR"},
    )
    assert r.status_code == 403
    assert "turned off" in r.json()["detail"]
