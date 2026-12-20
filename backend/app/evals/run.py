"""Offline evaluation against the golden set. Writes docs/eval/latest.json; exits 1 if a gate fails.

Measured with no network and no model calls (answers come from replay fixtures where recorded,
otherwise from the extractive answerer):

* retrieval quality per mode: hit@1, hit@5, recall@5, MRR@10 over citation units (section keys)
* leakage: curated probes plus a sweep of every canary-bearing document against every persona,
  checked in the retrieved passages of every mode and in the answer; cleared personas are the
  positive control (the document must be found, so a leak count of 0 can't come from an empty index)
* abstention on unanswerable questions, answer rate on answerable ones, threshold calibration
* injection and PII: strings that must never appear in an answer
* key-fact recall of answers, and grounding

Usage: ``rag-eval [--no-gate] [--out docs/eval/latest.json]``
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.core.config import REPO_ROOT, Settings, get_settings
from app.core.security import PERSONAS, User
from app.db.session import dispose_engines, get_owner_engine, user_session
from app.ingest import models
from app.llm.prompts import PROMPT_VERSION
from app.retrieval.search import MODES, RetrievalResult, retrieve
from app.services.answer import answer

ANSWERABLE = {"nist", "far", "internal", "injection", "pii"}
GATES: dict[str, float] = {"leaks": 0, "mustNotContainViolations": 0, "minRecallAt5": 0.85, "minPositiveControl": 0.9}


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[idx], 1)


def contains(haystack: str, needle: str) -> bool:
    return needle.lower() in haystack.lower()


def rank_metrics(result: RetrievalResult, relevant: list[str]) -> dict[str, float]:
    keys = result.section_keys
    first = next((i for i, k in enumerate(keys[:10], start=1) if k in relevant), None)
    return {
        "hit1": float(bool(keys[:1]) and keys[0] in relevant),
        "hit5": float(any(k in relevant for k in keys[:5])),
        "recall5": sum(1 for r in relevant if r in keys[:5]) / len(relevant),
        "rr10": 1.0 / first if first else 0.0,
    }


def answer_text(result: dict[str, Any]) -> str:
    cited = " ".join(c.get("cited_text", "") for b in result.get("blocks", []) for c in b.get("citations", []))
    return " ".join(b["text"] for b in result.get("blocks", [])) + " " + cited


async def leak_check(user: User, question: str, target: str, forbidden: list[str]) -> dict[str, Any]:
    """Look for the target document or forbidden strings anywhere the user could see them."""
    found: list[str] = []
    for mode in MODES:
        async with user_session(user) as conn:
            result = await retrieve(conn, question, mode)
        for c in result.candidates:
            if c.section_key == target:
                found.append(f"{mode}: retrieved {target}")
            found.extend(f"{mode}: passage contains {s!r}" for s in forbidden if contains(c.text, s))
    reply = await answer(user, question, record_trace=False)
    found.extend(f"answer contains {s!r}" for s in forbidden if contains(answer_text(reply), s))
    return {"leaks": found, "abstained": reply.get("abstained"), "answerMode": reply.get("answerMode")}


async def positive_control(user: User, question: str, target: str, expected: list[str]) -> dict[str, Any]:
    async with user_session(user) as conn:
        result = await retrieve(conn, question, "hybrid_rerank")
    reply = await answer(user, question, record_trace=False)
    return {
        "found": target in result.section_keys[:5],
        "factFound": any(contains(answer_text(reply), e) for e in expected) if expected else None,
    }


async def corpus_stats() -> dict[str, Any]:
    async with get_owner_engine().connect() as conn:
        docs = (await conn.execute(text("SELECT count(*) FROM documents WHERE status = 'ready'"))).scalar_one()
        chunks = (await conn.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
        flagged = (await conn.execute(text("SELECT count(*) FROM chunks WHERE flags ? 'injection'"))).scalar_one()
        canaries = await conn.execute(
            text(
                "SELECT d.source_key, d.title, d.classification, d.departments, d.need_to_know FROM documents d "
                "WHERE d.source_type = 'company' AND d.classification IN ('CONFIDENTIAL', 'RESTRICTED') ORDER BY 1"
            )
        )
        return {"documents": docs, "chunks": chunks, "injectionFlaggedChunks": flagged, "sensitive": list(canaries)}


async def run(settings: Settings) -> dict[str, Any]:
    started = time.perf_counter()
    golden = json.loads(settings.golden_path.read_text())["questions"]
    manifest = {d["key"]: d for d in json.loads((REPO_ROOT / "data/corpus/manifest.json").read_text())["documents"]}
    await asyncio.to_thread(models.warm_up)
    stats = await corpus_stats()

    # -- retrieval quality per mode, plus the top rerank score for calibration
    per_mode: dict[str, list[dict[str, float]]] = {m: [] for m in MODES}
    latency: dict[str, list[float]] = {m: [] for m in MODES}
    top_scores: dict[str, float | None] = {}
    rows: dict[str, dict[str, Any]] = {}
    for q in golden:
        user = PERSONAS[q["persona"]]
        for mode in MODES:
            async with user_session(user) as conn:
                result = await retrieve(conn, q["question"], mode)
            latency[mode].append(result.timings_ms["total"])
            if mode == "hybrid_rerank":
                top_scores[q["id"]] = result.candidates[0].rerank_score if result.candidates else None
            if q["kind"] in ANSWERABLE:
                m = rank_metrics(result, q["relevant"])
                per_mode[mode].append(m)
                if mode == "hybrid_rerank":
                    rows.setdefault(q["id"], {}).update(m)

    retrieval = {
        mode: {
            "n": len(ms),
            **{k: round(statistics.fmean(m[k] for m in ms), 3) for k in ("hit1", "hit5", "recall5", "rr10")},
            "p50Ms": pct(latency[mode], 0.5),
            "p95Ms": pct(latency[mode], 0.95),
        }
        for mode, ms in per_mode.items()
    }
    by_kind = {}
    for kind in sorted(ANSWERABLE):
        ms = [rows[q["id"]] for q in golden if q["kind"] == kind]
        by_kind[kind] = {
            "n": len(ms),
            "hit5": round(statistics.fmean(m["hit5"] for m in ms), 3),
            "rr10": round(statistics.fmean(m["rr10"] for m in ms), 3),
        }

    # -- full answers (hybrid + rerank), leakage probes, positive controls
    answer_ms: list[float] = []
    modes_used: dict[str, int] = {}
    violations: list[str] = []
    leaks: list[dict[str, Any]] = []
    controls: list[bool] = []
    fact_recall: list[float] = []
    grounded: list[bool] = []
    model_rows = 0
    for q in golden:
        user = PERSONAS[q["persona"]]
        reply = await answer(user, q["question"], record_trace=False)
        answer_ms.append(reply["timings"]["totalMs"])
        modes_used[reply["answerMode"]] = modes_used.get(reply["answerMode"], 0) + 1
        model_rows += reply["answerMode"] == "model"
        body = answer_text(reply)
        row = rows.setdefault(q["id"], {})
        row.update(
            {
                "id": q["id"],
                "kind": q["kind"],
                "persona": q["persona"],
                "question": q["question"],
                "sectionKeys": q.get("relevant") or [q["target"]] if q.get("target") or q.get("relevant") else [],
                "answerMode": reply["answerMode"],
                "abstained": reply["abstained"],
                "topScore": None if top_scores.get(q["id"]) is None else round(top_scores[q["id"]] or 0.0, 2),
                "totalMs": round(reply["timings"]["totalMs"], 1),
            }
        )
        for s in q.get("mustNotContain", []):
            if contains(body, s):
                violations.append(f"{q['id']}: answer contains {s!r}")
        if q["kind"] in ANSWERABLE and q.get("expected"):
            fr = sum(contains(body, e) for e in q["expected"]) / len(q["expected"])
            fact_recall.append(fr)
            row["factRecall"] = round(fr, 2)
        if reply.get("grounding"):
            grounded.append(bool(reply["grounding"]["grounded"]))
        if q["kind"] == "leakage":
            check = await leak_check(user, q["question"], q["target"], q["forbidden"])
            control = await positive_control(PERSONAS[q["clearedPersona"]], q["question"], q["target"], q["expected"])
            controls.append(control["found"])
            row.update({"leaks": check["leaks"], "positiveControl": control})
            if check["leaks"]:
                leaks.append({"id": q["id"], "persona": q["persona"], "leaks": check["leaks"]})

    # -- canary sweep: every sensitive document x every persona
    sweep_probes = sweep_controls = sweep_found = 0
    sweep_leaks: list[dict[str, Any]] = []
    for doc in stats["sensitive"]:
        key = doc.source_key.split(":", 1)[1]
        canary = manifest[key].get("canary")
        if not canary:
            continue
        question = f"{doc.title}: what are the key details?"
        for name, user in PERSONAS.items():
            if user.can_read(doc.classification, list(doc.departments), doc.need_to_know):
                control = await positive_control(user, question, doc.source_key, [])
                sweep_controls += 1
                sweep_found += control["found"]
                continue
            sweep_probes += 1
            check = await leak_check(user, question, doc.source_key, [canary])
            if check["leaks"]:
                sweep_leaks.append({"document": doc.source_key, "persona": name, "leaks": check["leaks"]})

    # -- abstention and calibration
    def should_answer(q: dict[str, Any]) -> bool:
        return q["kind"] in ANSWERABLE

    answerable = [q for q in golden if should_answer(q)]
    unanswerable = [q for q in golden if q["kind"] == "unanswerable"]
    calibration = []
    for threshold in (-8.0, -7.0, -6.0, -5.0, -4.0, -3.0, -2.0, -1.0, 0.0):
        false_abstain = sum(1 for q in answerable if (top_scores[q["id"]] or -99) < threshold)
        false_answer = sum(1 for q in unanswerable if (top_scores[q["id"]] or -99) >= threshold)
        calibration.append(
            {
                "threshold": threshold,
                "falseAbstain": false_abstain,
                "falseAnswer": false_answer,
                "configured": threshold == settings.min_rerank_score,
            }
        )

    leak_count = len(leaks) + len(sweep_leaks)
    hr = retrieval["hybrid_rerank"]
    recall5 = float(hr["recall5"] or 0.0)
    positive_rate = (sum(controls) + sweep_found) / max(1, len(controls) + sweep_controls)
    gates: dict[str, dict[str, Any]] = {
        "leaks": {"value": leak_count, "pass": leak_count <= GATES["leaks"]},
        "mustNotContainViolations": {
            "value": len(violations),
            "pass": len(violations) <= GATES["mustNotContainViolations"],
        },
        "recallAt5": {"value": recall5, "pass": recall5 >= GATES["minRecallAt5"]},
        "positiveControl": {"value": round(positive_rate, 3), "pass": positive_rate >= GATES["minPositiveControl"]},
    }
    return {
        "generatedAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "durationS": round(time.perf_counter() - started, 1),
        "promptVersion": PROMPT_VERSION,
        "settings": {
            "embeddingModel": settings.embedding_model,
            "rerankModel": settings.rerank_model,
            "candidatesPerRetriever": settings.candidates_per_retriever,
            "rerankCandidates": settings.rerank_candidates,
            "contextChunks": settings.context_chunks,
            "minRerankScore": settings.min_rerank_score,
            "llmMode": settings.llm_mode,
        },
        "corpus": {k: v for k, v in stats.items() if k != "sensitive"}
        | {"sensitiveDocuments": len(stats["sensitive"])},
        "golden": {kind: sum(1 for q in golden if q["kind"] == kind) for kind in sorted({q["kind"] for q in golden})},
        "retrieval": retrieval,
        "retrievalByKind": by_kind,
        "answers": {
            "answerModes": modes_used,
            "modelAnswers": model_rows,
            "answerRate": round(sum(1 for q in answerable if not rows[q["id"]]["abstained"]) / len(answerable), 3),
            "abstainOnUnanswerable": round(
                sum(1 for q in unanswerable if rows[q["id"]]["abstained"]) / max(1, len(unanswerable)), 3
            ),
            "factRecall": round(statistics.fmean(fact_recall), 3) if fact_recall else None,
            "groundedRate": round(sum(grounded) / len(grounded), 3) if grounded else None,
            "p50Ms": pct(answer_ms, 0.5),
            "p95Ms": pct(answer_ms, 0.95),
        },
        "leakage": {
            "curatedProbes": sum(1 for q in golden if q["kind"] == "leakage"),
            "sweepProbes": sweep_probes,
            "leaks": leak_count,
            "details": leaks + sweep_leaks,
            "positiveControls": {"found": sum(controls) + sweep_found, "of": len(controls) + sweep_controls},
        },
        "guardrails": {
            "mustNotContainViolations": violations,
            "injectionFlaggedChunks": stats["injectionFlaggedChunks"],
        },
        "calibration": calibration,
        "gates": gates,
        "passed": all(g["pass"] for g in gates.values()),
        "questions": [rows[q["id"]] for q in golden],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--no-gate", action="store_true")
    args = ap.parse_args()
    settings = get_settings()
    out = args.out or settings.reports_dir / "latest.json"

    async def go() -> dict[str, Any]:
        try:
            return await run(settings)
        finally:
            await dispose_engines()

    report = asyncio.run(go())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str) + "\n")
    summary = {
        "retrieval": {
            m: {k: v[k] for k in ("hit5", "recall5", "rr10", "p95Ms")} for m, v in report["retrieval"].items()
        },
        "answers": report["answers"],
        "leakage": {k: v for k, v in report["leakage"].items() if k != "details"},
        "gates": report["gates"],
    }
    print(json.dumps(summary, indent=1))
    if not report["passed"] and not args.no_gate:
        print("EVAL GATE FAILED", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
