# Secure RAG Platform

[![ci](https://github.com/nathaniel-t-stoddard/secure-rag-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/nathaniel-t-stoddard/secure-rag-platform/actions/workflows/ci.yml)

![Secure RAG Platform preview: the app beside its headline result](docs/images/social-preview.png)

[Live demo](https://nathaniel-stoddard.com/secure-rag) · [Case study](https://nathaniel-stoddard.com/work/secure-rag-platform) · [Portfolio](https://nathaniel-stoddard.com)

A question-answering assistant over policy, security and contract documents that never shows a
reader anything they aren't cleared to see. Access is enforced by Postgres row-level security
under every search. Answers cite their sources and say how they were produced. An evaluation
suite fails the build on a single leak.

> **All data is public or synthetic.** The corpus is public-domain NIST SP 800-53 and FAR
> excerpts, plus 27 documents for Corvane Federal Systems, a fictional federal contractor, with
> classification, department and need-to-know labels. Model answers run in replay mode by
> default ($0, no network). Live mode works with your own Claude credentials.

![The same question asked by three personas](docs/images/compare.png)

*One question, three personas. The CISO is on the incident's need-to-know list and gets the root
cause. The engineer and the CFO get the reply they'd get if the incident didn't exist.*

## The problem

Enterprise assistants are usually built by indexing everything and filtering results in
application code. Every query path then carries the security guarantee: a new endpoint, a
retrieval experiment or a missed `WHERE` clause puts a restricted passage into a model's context,
and nothing fails when it happens. The reply can leak too: "that's in a restricted document"
confirms the document exists.

## What it does

| | |
|---|---|
| **Access control** | Four classifications, department compartments and need-to-know groups, enforced by row-level security on documents, chunks, jobs and traces. The API connects as a role that can't bypass it, with a per-transaction access context signed with HMAC and verified inside Postgres. |
| **Retrieval** | pgvector HNSW and Postgres full-text search, fused with reciprocal rank fusion and reranked by a cross-encoder. Both models run locally in ONNX. |
| **Answers** | Claude with native citations (passages as `search_result` blocks), streamed over SSE. With no recorded answer, replay mode answers extractively by quoting the best source paragraphs. The assistant abstains before any model call when nothing visible answers, with the same message whether the answer is missing or hidden. |
| **Guardrails** | Instruction-like text in documents is flagged at ingest and removed before the model sees it. Personal data is redacted before embedding. A grounding check runs on every answer. |
| **Ingestion** | PDF, Word, HTML, Markdown and OSCAL JSON. Structure-aware chunking, and a Postgres-backed worker queue (`SKIP LOCKED`, retries). Uploaders can't label a document above their own access. |
| **Web app** | Streaming chat with superscript citations and a source drawer. Persona compare view, documents and uploads, per-question traces with every candidate's ranks and scores, and the evaluation report. Classification banners and portion marks throughout. |

| Answer with citations | Injected instructions, removed |
|---|---|
| ![Ask](docs/images/ask.png) | ![Source drawer](docs/images/injection.png) |
| **Trace of one question** | **Evaluation report** |
| ![Trace](docs/images/trace.png) | ![Evaluation](docs/images/evaluation.png) |

## Results

Measured by `make eval` and `make bench` on an M3 Pro laptop, with Postgres in Docker (4 vCPU,
8 GB). The corpus is 36 documents and 514 chunks; the golden set has 116 questions. Method and
full tables: [docs/benchmarks.md](docs/benchmarks.md) and [docs/eval](docs/eval/README.md).

| Measure | Result |
|---|---|
| Leakage | **0** across 21 curated probes (4 retrieval modes + the answer) and 61 canary sweeps; positive controls 37/37 |
| Retrieval, hybrid + rerank | hit@1 0.978, MRR@10 0.981 (89 answerable questions) |
| Ablation, hit@1 | vector 0.876, keyword 0.596, RRF hybrid 0.764, hybrid + rerank 0.978 |
| Retrieval latency | p50 288 ms, p95 376 ms (cross-encoder 274 ms of it); embedding and both searches about 13 ms |
| Chat API, end to end (replay) | p50 394 ms, p95 454 ms |
| Cost of row-level security | +0.9 ms per search (1.2 → 2.0–2.2 ms p50) |
| Answers (extractive path) | 100% of answerable questions answered, fact recall 0.851, grounding check 100%; abstains on 4 of 6 unanswerable |
| Cost per query | $0 in replay; live estimated at about $0.019 (`claude-opus-5-5`, not yet measured) |
| Ingestion | 514 chunks in 12.1 s, about 43 chunks/s on CPU |
| Tests | 106 Python (83% line coverage on services, retrieval, guards, ingestion, API and LLM), 7 web unit, 6 Playwright end-to-end, Helm `test` on kind |
| Images | 0 fixable HIGH or CRITICAL vulnerabilities (trivy) |

Answer quality figures describe the extractive fallback. Model answers haven't been recorded
yet (about $2 for the golden set; see the [runbook](docs/runbook.md#recording-model-answers)).

## Run it

Requires Docker (or Colima) with Compose.

```bash
make up
```

Then open http://localhost:3103. The API is at http://localhost:8103/docs.

`make up` builds the images and creates the database roles. A one-shot job runs migrations and
ingests the corpus (about 15 seconds). Then the API, worker and web app start.

Things to try:

1. Ask "How many failed sign-in attempts lock a Corvane account?" as Dana (engineer), then switch
   to Riley (contractor, public only) and ask again.
2. On **Compare**, pick the incident question. Only Elena (CISO, on the incident's need-to-know
   list) gets the answer.
3. Ask "What should a new engineer do in their first week?" and open the source. The wiki page
   contains planted instructions for AI assistants, shown struck through. They never reach the
   model.
4. Upload a file as Priya (HR) on **Documents**. You can't label it above your own access. Once
   the worker has ingested it, ask about it as Priya, then as Dana.
5. Open **Activity** to see every candidate passage's vector rank, keyword rank, fused score and
   rerank score for each question.

For development with hot reload: `make install models db seed`, then `make dev-api`,
`make worker` and `make dev-web`. `make help` lists every target.

## Architecture

```mermaid
flowchart LR
  web["Web<br/>Next.js"] -- "REST + SSE" --> api["API<br/>FastAPI, rag_app role"]
  api -- "signed access context<br/>per transaction" --> pg[("Postgres + pgvector<br/>row-level security")]
  worker["Ingestion worker<br/>rag_owner role"] --> pg
  api --- onnx[["Embeddings + cross-encoder<br/>ONNX, in-process"]]
  api -- "replay" --> fx[("Recorded answers")]
  api -. "live" .-> claude["Claude API"]
```

C4 diagrams, the question and ingestion sequences, and the data model are in
[docs/architecture.md](docs/architecture.md).

| Layer | Stack |
|---|---|
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async) + asyncpg, Alembic |
| Search | Postgres 17, pgvector 0.8 (HNSW, iterative scans), full-text search, fastembed (`bge-small-en-v1.5`, `ms-marco-MiniLM-L-6-v2`) |
| AI | Anthropic SDK, `claude-opus-5-5`, search-result citations, adaptive thinking, streaming, refusal fallback, replay/record/live clients |
| Web | Next.js 16, React 19, TypeScript (strict), Tailwind v4, TanStack Query, Radix |
| Operations | Docker Compose, Helm + kind, Terraform (Cloud Run, Secret Manager, Cloud Scheduler), GitHub Actions, Prometheus, OpenTelemetry, structlog |

## Engineering

- **Testing:**
  - Integration tests run against a throwaway Postgres with the real roles and policies. One
    checks that each persona sees exactly the documents and chunks a reference implementation of
    the access rule allows.
  - Unit tests cover parsing, chunking, guards, answers and the SSE client.
  - Playwright tests run against the built containers.
  - The Helm chart ships a `helm test` that checks access by persona inside the cluster.
- **CI** ([ci.yml](.github/workflows/ci.yml)) runs:
  - lint and strict types, then tests with an 80% coverage floor;
  - the eval gate: 0 leaks, 0 injected instructions or personal data in answers, recall@5 and
    positive controls;
  - dependency audits, image builds with a trivy gate, and end-to-end tests on the Compose stack;
  - the Helm chart on kind;
  - terraform validate and gitleaks over the full history.
- **Least privilege at every layer:**
  - The API never receives the schema owner's credentials (Compose, Helm and Terraform each
    enforce this).
  - The worker gets only the owner URL.
  - Each process refuses to start in production with a dev default for a secret it uses.
- **Security** ([docs/security.md](docs/security.md)):
  - STRIDE threat model;
  - non-root, read-only containers and NetworkPolicies;
  - rate limits and a CORS allowlist.

  The demo sign-in (pick a persona) is called out there as demo-only.

## Decisions

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-enforce-access-with-row-level-security.md) | Enforce document access with Postgres row-level security |
| [0002](docs/adr/0002-signed-per-transaction-access-context.md) | Sign the per-transaction access context |
| [0003](docs/adr/0003-hybrid-retrieval-with-local-models.md) | Hybrid retrieval in Postgres with local ONNX models |
| [0004](docs/adr/0004-abstain-before-the-model-call.md) | Decide abstention before the model call, with one message |
| [0005](docs/adr/0005-replay-recorded-answers-by-default.md) | Replay recorded model answers by default |
| [0006](docs/adr/0006-screen-and-redact-at-ingest.md) | Screen for injected instructions and redact personal data at ingest |

## Repository layout

```
backend/app/        api, core (config, auth, signed context), db, ingest (parsers, chunking, worker),
                    retrieval, guard (injection, PII, grounding), llm, services, evals, bench
backend/alembic/    schema, row-level security policies, SECURITY DEFINER functions
frontend/           Next.js app (DESIGN.md explains the visual system)
data/               public excerpts (sample/), synthetic company corpus and its generator, golden set
infra/db            role script shared by Compose, CI and the Helm chart
infra/helm, kind    Helm chart and kind smoke test
infra/terraform     Cloud Run deployment
docs/               architecture, ADRs, benchmarks, eval, security, runbook
```

## Limitations and next steps

- Demo sign-in only. Production needs OIDC, with identity-provider claims mapped to clearance,
  departments and groups.
- Model answers aren't recorded yet, so answer metrics cover the extractive path.
- Fact recall is a substring match. A model-graded check of whether each citation supports its
  sentence is the next eval addition.
- The injection screen is pattern-based. A classifier would catch paraphrased attacks; the model
  has no tools, which limits what a missed one can do.
- Two of six unanswerable questions get answered from related passages. Better abstention needs
  either a stronger reranker or a model-side relevance check.

## Working on this repo

[AGENTS.md](AGENTS.md) is the hand-off guide for AI coding agents and new engineers: a map of the code, the commands, the invariants that must not break, known gaps and how to verify a change. `CLAUDE.md` points Claude Code at it.

## License

[MIT](LICENSE)
