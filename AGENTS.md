# Agent guide: secure-rag-platform

For an AI coding agent (or a new engineer) picking this repository up cold. The [README](README.md) is
the product overview; this is the working manual. Read it before changing anything.

## What this is

A permission-aware retrieval-augmented assistant over policy and contract documents (NIST SP 800-53 and
FAR excerpts plus a synthetic company corpus with classifications, departments and need-to-know groups).
The core promise: **a user never sees, directly or through an answer, a passage they are not cleared
for.** Access is enforced by Postgres row-level security under a signed per-transaction access context;
retrieval is hybrid (pgvector HNSW + full-text, RRF, local cross-encoder rerank); answers come from Claude
with native citations, streamed over SSE, with abstention decided before any model call.

## Repository map

```
backend/app/
  retrieval/search.py   vector, keyword, hybrid (RRF) and reranked search, all under RLS
  services/answer.py    abstention, prompt assembly, streaming answer with citations, grounding
  guard/                injection.py (flag + strip instruction-like text at ingest), pii.py (redaction), grounding.py
  ingest/               parsers (PDF, Word, HTML, Markdown, OSCAL), chunking (structure-aware), pipeline, worker (SKIP LOCKED queue), models (ONNX)
  llm/                  clients.py (Anthropic + replay/record/scripted), prompts.py
  core/security.py      demo personas and the HMAC-signed access context;  db/session.py sets it per transaction
  api/, main.py, seed.py, evals/run.py (golden set, ablation, leakage probes), bench.py
backend/alembic/        schema, RLS policies, roles' grants (read these before touching access)
data/corpus, data/generators   synthetic company corpus (deterministic, committed);  data/sample: NIST/FAR excerpts
data/golden             golden questions incl. leakage probes;  data/models: ONNX models (downloaded, git-ignored)
frontend/               Next.js 16 app (DESIGN.md = visual system; frontend/AGENTS.md = Next.js notes)
infra/db, helm, kind, terraform
docs/                   architecture, ADRs 0001-0006, benchmarks, eval, runbook, security
```

## Commands

`make help` lists everything. Ports: web 3103, API 8103, Postgres 5403.

| Goal | Command |
|---|---|
| Install (+ ONNX models, ~160 MB) | `make install models` |
| Full stack | `make up` / `make reset` / `make logs` |
| Local dev | `make db migrate seed`, then `make dev-api`, `make worker`, `make dev-web` |
| Checks | `make check` |
| Measurements | `make eval` (fails on any leak), then `make bench` (reads the latest eval) |
| Kubernetes | `make helm-lint`, `make kind-smoke` |

## Invariants: do not break these

1. **Leakage is zero, and the eval fails otherwise.** Any change to retrieval, answering, ingestion,
   schema or roles must keep `make eval` at 0 leaks across all probes and canary sweeps.
2. **Access is enforced in Postgres, not in Python** (ADR 0001). The API connects as a role that cannot
   bypass RLS; every query runs inside a transaction whose access context is set and HMAC-verified in the
   database (ADR 0002). Never add a query path outside that transaction helper, and never grant BYPASSRLS.
3. **Abstain before the model call, with one message** (ADR 0004): "missing" and "hidden" must look the
   same, or the assistant leaks that a hidden document exists.
4. **Uploaders cannot label a document above their own access.**
5. **Documents are data.** Injection screening and PII redaction happen at ingest (ADR 0006); the model
   has no tools. Keep the injection tests passing.
6. **Numbers come from commands** (`make eval`, `make bench` -> `docs/benchmarks.md`, `docs/eval`).
7. **Replay is the default LLM mode** (ADR 0005); CI makes no network calls. Recording costs money: the
   owner approves first (estimate ~$2) and signs in themselves. Never write keys to files.

## Conventions

Python 3.12, ruff + mypy strict; SQLAlchemy async + asyncpg; Postgres 17 + pgvector 0.8. Next.js 16 /
React 19 / Tailwind v4 / TanStack Query, Biome. Demo personas include `contractor`, `engineer`, `hr`,
`contracts` (see `backend/app/core/security.py`); the compare view shows the same question per persona.
Classification banners and portion marks appear throughout the UI; keep them on new screens.

## Current state (2026-12-20)

Built and verified locally (106 Python tests, 83% coverage; 7 web, 6 Playwright; Helm test on kind; trivy
clean). Hosted in the private GitHub repo nathaniel-t-stoddard/secure-rag-platform.

Open items:

- Model answers are not recorded; answer metrics cover the extractive replay path. Live cost is estimated
  (~$0.019/query), not measured.
- Fact recall is substring-based; a model-graded citation-support check is the next eval addition.
- Injection screening is pattern-based; a classifier would catch paraphrases.
- Two of six unanswerable questions get answered from related passages.
- Demo sign-in only; production needs OIDC claims mapped to clearance, departments and groups.
- CI passes on GitHub (every job); keep it green.

## How to verify a change

`make lint typecheck test-unit`, `make db test-integration` (RLS tests), `make test-web`, then
`make eval` (must report 0 leaks) and `make bench` if latency could change.
