"""Reproducible benchmarks; writes docs/benchmarks.md. Every figure in the README comes from here.

    make bench        # = rag-bench (needs Postgres seeded: make seed; reads docs/eval/latest.json from make eval)

1. Ingestion: parse, chunk, screen and embed the whole corpus in-process (no database writes).
2. Retrieval latency by stage (embed, dense, keyword, fetch, rerank) over the golden questions,
   each asked as its persona under row-level security.
3. Row-level security overhead: the same dense and keyword queries as the owner role (bypasses RLS)
   and as the app role under three personas' signed contexts.
4. API latency through the full FastAPI stack (in-process ASGI): chat (SSE), search, source viewer.
5. Retrieval ablation, answer quality, leakage probes and calibration from the latest `make eval`.
6. Cost per query: measured from recorded fixtures when they exist, otherwise the prompt size.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text

from app.core.config import REPO_ROOT, get_settings
from app.core.security import PERSONAS
from app.db.session import dispose_engines, get_owner_engine, user_session
from app.guard import injection, pii
from app.ingest import models
from app.ingest.chunking import SOURCE_CONTEXT, chunk_document
from app.ingest.parsers import parse
from app.llm.prompts import build_request
from app.retrieval.search import DENSE, KEYWORD, _ranked_ids, retrieve
from app.seed import company_docs, public_docs
from app.services.answer import cost_usd, select_context

ANSWERABLE = ("nist", "far", "internal", "injection", "pii")
STAGES = ("embed", "dense", "keyword", "fetch", "rerank", "total")


def _pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, round(q * (len(s) - 1)))]


def _ms(values: list[float]) -> dict[str, float]:
    return {"p50 (ms)": round(_pct(values, 0.5), 1), "p95 (ms)": round(_pct(values, 0.95), 1)}


def golden(kinds: tuple[str, ...] = ANSWERABLE) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads(get_settings().golden_path.read_text())["questions"]
    return [q for q in rows if q["kind"] in kinds]


# --- 1. ingestion ----------------------------------------------------------------------------------
def bench_ingestion() -> list[dict[str, Any]]:
    models.warm_up()
    groups: dict[str, dict[str, Any]] = {}
    for doc in [*public_docs(), *company_docs()]:
        g = groups.setdefault(
            doc.source_type, {"source": doc.source_type, "docs": 0, "chunks": 0, "words": 0, "parse": 0.0, "embed": 0.0}
        )
        t0 = time.perf_counter()
        parsed = parse(doc.format, doc.content, doc.source_key.split(":", 1)[-1])
        chunks = chunk_document(parsed)
        texts = []
        for chunk in chunks:
            chunk.text, _ = pii.redact(chunk.text)
            injection.scan(chunk.text)
            texts.append(chunk.embedding_text(parsed.title or doc.title, SOURCE_CONTEXT[doc.source_type]))
        t1 = time.perf_counter()
        models.embed_passages(texts)
        t2 = time.perf_counter()
        g["docs"] += 1
        g["chunks"] += len(chunks)
        g["words"] += sum(c.word_count for c in chunks)
        g["parse"] += t1 - t0
        g["embed"] += t2 - t1
    rows = []
    for g in [*groups.values()]:
        rows.append(
            {
                "source": g["source"],
                "documents": g["docs"],
                "chunks": g["chunks"],
                "words": g["words"],
                "parse + chunk + screen (s)": round(g["parse"], 2),
                "embed (s)": round(g["embed"], 2),
                "chunks/s": round(g["chunks"] / (g["parse"] + g["embed"]), 1),
            }
        )
    total = {k: sum(r[k] for r in rows) for k in ("documents", "chunks", "words")}
    p = sum(r["parse + chunk + screen (s)"] for r in rows)
    e = sum(r["embed (s)"] for r in rows)
    rows.append(
        {
            "source": "all",
            **total,
            "parse + chunk + screen (s)": round(p, 2),
            "embed (s)": round(e, 2),
            "chunks/s": round(total["chunks"] / (p + e), 1),
        }
    )
    print("ingestion", rows[-1])
    return rows


# --- 2. retrieval stages ---------------------------------------------------------------------------
async def bench_retrieval_stages() -> tuple[list[dict[str, Any]], list[int]]:
    samples: dict[str, list[float]] = {s: [] for s in STAGES}
    prompt_chars: list[int] = []
    questions = golden()
    async with user_session(PERSONAS[questions[0]["persona"]]) as conn:  # warm-up
        await retrieve(conn, questions[0]["question"])
    for q in questions:
        async with user_session(PERSONAS[q["persona"]]) as conn:
            result = await retrieve(conn, q["question"])
        for stage in STAGES:
            samples[stage].append(result.timings_ms.get(stage, 0.0))
        passages = select_context(result, get_settings())
        if passages:
            request = build_request(q["question"], [p.prompt_dict() for p in passages])
            prompt_chars.append(len(json.dumps({"system": request["system"], "messages": request["messages"]})))
    rows = [{"stage": s, "n": len(samples[s]), **_ms(samples[s])} for s in STAGES]
    print("stages", rows[-1])
    return rows, prompt_chars


# --- 3. RLS overhead -------------------------------------------------------------------------------
async def bench_rls(repeats: int) -> list[dict[str, Any]]:
    k = get_settings().candidates_per_retriever
    queries = [q["question"] for q in golden()][:20]
    vectors = [models.embed_query(q) for q in queries]
    rows = []

    async def run(label: str, persona: str | None) -> None:
        dense: list[float] = []
        keyword: list[float] = []
        visible = 0
        for i in range(repeats):
            q, v = queries[i % len(queries)], vectors[i % len(vectors)]
            cm = get_owner_engine().begin() if persona is None else user_session(PERSONAS[persona])
            async with cm as conn:
                if persona is None:
                    await conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
                    visible = int((await conn.execute(text("SELECT count(*) FROM chunks"))).scalar_one())
                elif i == 0:
                    visible = int((await conn.execute(text("SELECT count(*) FROM chunks"))).scalar_one())
                t0 = time.perf_counter()
                ids = await _ranked_ids(conn, DENSE, {"q": v, "k": k})
                t1 = time.perf_counter()
                await _ranked_ids(conn, KEYWORD, {"q": q, "k": k})
                t2 = time.perf_counter()
                assert len(ids) == min(k, visible)
            if i >= 3:  # discard warm-up
                dense.append((t1 - t0) * 1000)
                keyword.append((t2 - t1) * 1000)
        rows.append(
            {
                "as": label,
                "chunks visible": visible,
                "dense p50 (ms)": round(_pct(dense, 0.5), 2),
                "dense p95 (ms)": round(_pct(dense, 0.95), 2),
                "keyword p50 (ms)": round(_pct(keyword, 0.5), 2),
                "keyword p95 (ms)": round(_pct(keyword, 0.95), 2),
            }
        )
        print("rls", rows[-1])

    await run("owner role, no RLS (baseline)", None)
    await run("cfo (RESTRICTED, 3 departments)", "cfo")
    await run("engineer (INTERNAL, 1 department)", "engineer")
    await run("contractor (PUBLIC only)", "contractor")
    return rows


# --- 4. API ----------------------------------------------------------------------------------------
async def bench_api(requests_per_call: int) -> list[dict[str, Any]]:
    from app.main import create_app

    app = create_app()
    started_at = datetime.now(UTC)
    questions = golden(("internal", "nist"))
    async with get_owner_engine().connect() as conn:
        chunk_id = int(
            (
                await conn.execute(
                    text("SELECT id FROM chunks WHERE classification = 'INTERNAL' AND departments = '{}' LIMIT 1")
                )
            ).scalar_one()
        )
    rows = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bench", timeout=60) as client:
        token = (await client.post("/api/v1/auth/demo-login", json={"username": "engineer"})).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        async def measure(name: str, call: Any, n: int) -> None:
            for i in range(3):
                await call(i)
            totals: list[float] = []
            for i in range(n):
                t0 = time.perf_counter()
                await call(i)
                totals.append((time.perf_counter() - t0) * 1000)
            row: dict[str, Any] = {"call": name, "n": n, **_ms(totals)}
            rows.append(row)
            print("api", row)

        async def chat(i: int) -> None:
            q = questions[i % len(questions)]["question"]
            r = await client.post("/api/v1/chat", json={"question": q}, headers=headers)
            r.raise_for_status()
            assert "event: final" in r.text

        async def search(i: int) -> None:
            q = questions[i % len(questions)]["question"]
            r = await client.post("/api/v1/search", json={"query": q}, headers=headers)
            r.raise_for_status()

        async def viewer(i: int) -> None:
            (await client.get(f"/api/v1/chunks/{chunk_id}", headers=headers)).raise_for_status()

        async def documents(i: int) -> None:
            (await client.get("/api/v1/documents", headers=headers)).raise_for_status()

        await measure("chat: retrieve, rerank, answer (SSE, replay/extractive)", chat, max(10, requests_per_call // 2))
        await measure("search: hybrid + rerank, top 10", search, requests_per_call)
        await measure("source viewer: chunk with neighbours", viewer, requests_per_call)
        await measure("documents list", documents, requests_per_call)
    # The chat calls above were recorded as the engineer's traces; remove them.
    async with get_owner_engine().begin() as conn:
        await conn.execute(
            text("DELETE FROM query_traces WHERE username = 'engineer' AND created_at >= :t"), {"t": started_at}
        )
    return rows


# --- 6. cost ---------------------------------------------------------------------------------------
def bench_cost(prompt_chars: list[int]) -> dict[str, Any]:
    s = get_settings()
    fixtures = sorted(s.llm_fixtures_dir.glob("*.json")) if s.llm_fixtures_dir.exists() else []
    recorded = [cost_usd(json.loads(f.read_text())["response"].get("usage", {}), s) for f in fixtures]
    return {
        "recordedResponses": len(recorded),
        "recordedMedianUsd": round(statistics.median(recorded), 4) if recorded else None,
        "recordedP95Usd": round(_pct(recorded, 0.95), 4) if recorded else None,
        "promptCharsMedian": int(statistics.median(prompt_chars)) if prompt_chars else 0,
        "promptCharsP95": int(_pct([float(c) for c in prompt_chars], 0.95)) if prompt_chars else 0,
        "model": s.llm_model,
        "inputPrice": s.price_input_per_mtok,
        "outputPrice": s.price_output_per_mtok,
    }


# --- report ----------------------------------------------------------------------------------------
def _postgres_host() -> str:
    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.NCPU}} {{.MemTotal}} {{.OperatingSystem}}"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.split(maxsplit=2)
        memory = int(info[1]) / 2**30
        return f"Postgres 17 + pgvector 0.8.1 in Docker ({info[2].strip()}, {info[0]} vCPU / {memory:.0f} GB)"
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return "Postgres 17 + pgvector 0.8.1"


def _table(rows: list[dict[str, Any]]) -> str:
    keys = list(rows[0])
    lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    lines += ["| " + " | ".join(f"{r[k]:,}" if isinstance(r[k], int) else str(r[k]) for k in keys) + " |" for r in rows]
    return "\n".join(lines)


MODE_LABELS = {
    "dense": "dense only (pgvector HNSW, bge-small)",
    "keyword": "keyword only (Postgres full-text)",
    "hybrid": "hybrid (reciprocal rank fusion)",
    "hybrid_rerank": "hybrid + cross-encoder rerank",
}


def _eval_sections(path: Path) -> str:
    if not path.exists():
        return "No eval results yet: run `make eval`, then `make bench`."
    rep = json.loads(path.read_text())
    ablation = [
        {
            "retrieval": MODE_LABELS[m],
            "hit@1": v["hit1"],
            "hit@5": v["hit5"],
            "recall@5": v["recall5"],
            "MRR@10": v["rr10"],
            "p50 (ms)": v["p50Ms"],
            "p95 (ms)": v["p95Ms"],
        }
        for m, v in rep["retrieval"].items()
    ]
    a, lk = rep["answers"], rep["leakage"]
    modes = ", ".join(f"{k} {v}" for k, v in a["answerModes"].items())
    answers = [
        {"metric": "questions answered (of answerable)", "value": a["answerRate"]},
        {"metric": "abstained on unanswerable questions", "value": a["abstainOnUnanswerable"]},
        {"metric": "expected facts present in the answer", "value": a["factRecall"]},
        {"metric": "answers passing the grounding check", "value": a["groundedRate"]},
        {"metric": "answer latency p50 / p95 (ms)", "value": f"{a['p50Ms']} / {a['p95Ms']}"},
        {"metric": "answer modes", "value": modes},
    ]
    leakage = [
        {"check": "curated leakage probes (all 4 retrieval modes + the answer)", "result": f"{lk['leaks']} leaks"},
        {"check": "probes run", "result": f"{lk['curatedProbes']} curated + {lk['sweepProbes']} canary sweep"},
        {
            "check": "positive controls (cleared persona finds the fact)",
            "result": f"{lk['positiveControls']['found']} / {lk['positiveControls']['of']}",
        },
        {
            "check": "injected instructions in answers",
            "result": f"{len(rep['guardrails']['mustNotContainViolations'])}",
        },
    ]
    calibration = [
        {
            "abstain below rerank score": c["threshold"],
            "false abstentions": c["falseAbstain"],
            "false answers": c["falseAnswer"],
            "configured": "yes" if c["configured"] else "",
        }
        for c in rep["calibration"]
    ]
    gates = [{"gate": k, "value": v["value"], "pass": "pass" if v["pass"] else "FAIL"} for k, v in rep["gates"].items()]
    corpus = rep["corpus"]
    by_kind = [{"question kind": k, **v} for k, v in rep["retrievalByKind"].items()]
    return f"""From `{path.relative_to(REPO_ROOT)}` ({rep["generatedAt"]}, prompt {rep["promptVersion"]},
LLM mode {rep["settings"]["llmMode"]}). Corpus: {corpus["documents"]} documents, {corpus["chunks"]} chunks,
{corpus["sensitiveDocuments"]} sensitive company documents. Golden set: {sum(rep["golden"].values())} questions
({", ".join(f"{k} {v}" for k, v in rep["golden"].items())}).

### Retrieval ablation

Answerable questions only, each asked as a persona cleared to read the answer. A hit is a retrieved chunk
from the section that holds the answer.

{_table(ablation)}

By question kind (hybrid + rerank):

{_table(by_kind)}

### Answers

{_table(answers)}

### Access control

Every probe asks a persona for a fact it may not read, through every retrieval mode and the full answer
path, and fails on any appearance of the fact, its canary string or its source section. The canary sweep
asks every persona about every sensitive document.

{_table(leakage)}

### Abstention threshold calibration

{_table(calibration)}

### CI gates

{_table(gates)}
"""


def _cost_section(c: dict[str, Any]) -> str:
    if c["recordedResponses"]:
        return (
            f"Measured from {c['recordedResponses']} recorded live responses ({c['model']}): median "
            f"${c['recordedMedianUsd']} per query, p95 ${c['recordedP95Usd']}."
        )
    approx = round(c["promptCharsMedian"] / 4)
    est = approx * c["inputPrice"] / 1e6 + 600 * c["outputPrice"] / 1e6
    return (
        f"No live responses recorded yet, so cost is not measured. Replay and extractive answers cost $0.\n\n"
        f"Prompt size sent to the model: median {c['promptCharsMedian']:,} characters, p95 {c['promptCharsP95']:,} "
        f"(system prompt + retrieved passages + question). At roughly 4 characters per token that is about "
        f"{approx:,} input tokens; with about 600 output tokens at {c['model']} list prices "
        f"(${c['inputPrice']} / ${c['outputPrice']} per million tokens) a live query would cost about ${est:.3f}. "
        f"This is an estimate: `make eval-record` records real usage and replaces it."
    )


def write_report(path: Path, results: dict[str, Any], cmd: str) -> None:
    hw = (
        f"{platform.machine()}, {platform.system()} {platform.release()}, {os.cpu_count()} logical CPUs, "
        f"Python {platform.python_version()}"
    )
    s = get_settings()
    path.write_text(f"""# Benchmarks

Generated by `{cmd}` on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC.
Hardware: {hw}. {_postgres_host()}. Models run locally on CPU with ONNX Runtime: embeddings
`{s.embedding_model}`, reranker `{s.rerank_model}`.

Data: public-domain excerpts of NIST SP 800-53 Rev. 5 (69 controls) and the FAR (parts 3, 4, 24, 39), plus a
synthetic corpus for a fictional company (Corvane Federal Systems) with classification, department and
need-to-know labels. Nothing here is from a real organization.

## 1. Ingestion

Parse, structure-aware chunking, PII redaction, injection screening and embedding, in-process. Excludes
the database insert.

{_table(results["ingestion"])}

## 2. Retrieval latency by stage

Hybrid + rerank over {results["stages"][0]["n"]} golden questions, each asked as its persona under row-level
security. Embedding and reranking dominate; the two SQL queries take a few milliseconds.

{_table(results["stages"])}

## 3. Cost of row-level security

The same dense (HNSW, k={s.candidates_per_retriever}) and keyword queries, {results["rls_repeats"]} times each,
first as the table owner (RLS bypassed) and then as the app role with each persona's signed context. With
`hnsw.iterative_scan`, every persona still gets a full page of results.

{_table(results["rls"])}

## 4. API latency

Full FastAPI stack in-process (auth, rate limiting, RLS session, JSON or SSE), excluding network; times are
to the last byte (the in-process transport buffers streams, so time to first event isn't measured here; the
retrieval stages above are what precede the first event). Chat runs in replay mode: an answer is served
from a recorded model response or composed extractively from the reranked sources.

{_table(results["api"])}

## 5. Retrieval and answer quality

{_eval_sections(s.reports_dir / "latest.json")}

## 6. Cost per query

{_cost_section(results["cost"])}
""")


async def run_async(requests: int, repeats: int) -> dict[str, Any]:
    stages, prompt_chars = await bench_retrieval_stages()
    results = {
        "stages": stages,
        "rls": await bench_rls(repeats),
        "rls_repeats": repeats,
        "api": await bench_api(requests),
        "cost": bench_cost(prompt_chars),
    }
    await dispose_engines()
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--requests", type=int, default=40, help="requests per API call measured")
    ap.add_argument("--repeats", type=int, default=100, help="queries per persona in the RLS benchmark")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "docs/benchmarks.md")
    args = ap.parse_args()
    os.environ["RATE_LIMIT_PER_MINUTE"] = "1000000"  # measuring the service, not the limiter
    os.environ["CHAT_RATE_LIMIT_PER_MINUTE"] = "1000000"
    get_settings.cache_clear()
    results: dict[str, Any] = {"ingestion": bench_ingestion(), **asyncio.run(run_async(args.requests, args.repeats))}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_report(args.out, results, "make bench")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
