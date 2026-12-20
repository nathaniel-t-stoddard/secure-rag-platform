# Architecture

## System context

```mermaid
flowchart TB
  reader(["Employee<br/>(one of 7 demo personas)"])
  admin(["Platform admin"])
  sys["Corvane Assistant<br/>permission-aware question answering"]
  claude["Claude API<br/>(live mode only)"]
  sources[("Source documents<br/>NIST SP 800-53, FAR,<br/>synthetic company files")]
  reader -- "asks questions, opens sources, uploads" --> sys
  admin -- "ingestion, traces, evaluation" --> sys
  sources -- "seed job" --> sys
  sys -. "passages the reader may see" .-> claude
```

## Containers

```mermaid
flowchart LR
  web["Web<br/>Next.js 16, React 19<br/>chat, compare, documents,<br/>activity, evaluation"]
  api["API<br/>FastAPI<br/>auth, retrieval, answers,<br/>guards, traces<br/>(rag_app)"]
  worker["Ingestion worker<br/>parse, chunk, redact,<br/>screen, embed<br/>(rag_owner)"]
  seed["Seed job<br/>migrations, context key,<br/>corpus<br/>(rag_owner)"]
  pg[("Postgres 17 + pgvector<br/>documents, chunks (HNSW + GIN),<br/>ingest_jobs, query_traces<br/>row-level security")]
  models[["ONNX models in-process<br/>bge-small-en-v1.5<br/>ms-marco-MiniLM-L-6-v2"]]
  fx[("Recorded answers<br/>backend/fixtures/llm")]
  claude["Claude API"]
  web -- "REST + SSE, JWT" --> api
  api -- "signed context per transaction" --> pg
  worker -- "FOR UPDATE SKIP LOCKED" --> pg
  seed --> pg
  api --- models
  worker --- models
  api -- "replay" --> fx
  api -. "live / record" .-> claude
```

Two database roles do all the work. `rag_owner` owns the schema and runs migrations, seeding and
ingestion. `rag_app` is the API's login: a member of the `NOBYPASSRLS` group `rag_reader` that
every policy targets. The API process never holds the owner's credentials.

## Answering a question

```mermaid
sequenceDiagram
  autonumber
  participant W as Web
  participant A as API
  participant P as Postgres (as rag_app)
  participant M as Models (ONNX)
  participant C as Claude / replay
  W->>A: POST /api/v1/chat {question}, Bearer JWT
  A->>A: rate limit, resolve persona
  A->>P: BEGIN; set_config('rag.ctx', payload.hmac, true)
  A->>M: embed question (bge-small, 384-d)
  par dense
    A->>P: HNSW top 30 (iterative scan; RLS filters rows)
  and keyword
    A->>P: full-text top 30 (OR-ed lexemes, ts_rank_cd)
  end
  A->>A: reciprocal rank fusion (k = 60), top 20
  A->>M: cross-encoder rerank
  A-->>W: SSE retrieval {sources, timings}
  alt best score < −7, or the question names an identifier no passage mentions
    A-->>W: SSE final {abstained, one fixed message}
  else
    A->>A: drop passages < −9, keep 6, remove flagged instruction text
    A->>C: system prompt + passages as search_result blocks
    C-->>A: text and citation deltas (or a recorded response; else extractive)
    A-->>W: SSE text / citation events
    A->>A: grounding check (cited claims, numbers in sources)
    A-->>W: SSE final {answer mode, blocks, grounding, usage}
  end
  A->>P: INSERT query_traces (policy: username = signed sub); COMMIT
```

The SSE stream carries five event types: `retrieval`, `text`, `citation`, `final` and `error`.
Errors after the stream starts arrive in-band as an `error` event. The client folds events into
a turn with a pure reducer (`frontend/lib/chat.ts`), which the unit tests exercise directly.

## Ingesting a document

```mermaid
flowchart LR
  up["POST /api/v1/documents<br/>file + labels"] -->|"INSERT policy:<br/>labels within uploader's access,<br/>uploader group, created_by = sub"| docs[("documents<br/>status queued")]
  docs --> job[("ingest_jobs")]
  job -->|"claim: FOR UPDATE SKIP LOCKED"| w["worker"]
  w --> parse["parse<br/>PDF (pypdf), DOCX, HTML,<br/>Markdown, text, OSCAL JSON"]
  parse --> chunk["structure-aware chunks<br/>headings and control parts kept,<br/>~180 words, max 260"]
  chunk --> pii["redact personal data"]
  pii --> inj["flag instruction-like sentences"]
  inj --> emb["embed"]
  emb --> chunks[("chunks<br/>labels copied from the document<br/>by trigger")]
```

- A failed job is retried up to 3 attempts. A job stuck in `running` for 10 minutes is requeued.
- Duplicate files (same SHA-256) are rejected with 409.
- Changing a document's labels relabels its chunks in the same transaction (trigger), so the
  index never disagrees with the source.

## Data model

| Table | Holds | Read policy (`rag_reader`) |
|---|---|---|
| `documents` | title, source, format, labels (classification, departments, need-to-know), original bytes, status | `rag_can_read_ctx(ctx, rank, departments, need_to_know)` |
| `chunks` | text, locator, heading, `vector(384)`, weighted `tsvector`, injection flags, copies of the document's labels | same function, no join |
| `ingest_jobs` | queue: status, attempts, worker, timings | visible if the document is |
| `query_traces` | question, mode, answer, every retrieved chunk id, timings, cost | author, or an admin who can read every chunk it used |
| `rag_secrets` | context-signing key | RLS on, no policies, no grants |

`rag_can_read_ctx` checks:

- the document's classification rank is at or below the reader's clearance;
- if the document has departments, the reader holds at least one of them;
- if the document has a need-to-know group, the reader holds that group.

A `NULL` context reads nothing.

## Frontend

The web app is a client-rendered Next.js App Router app. TanStack Query handles fetching, and
the chat uses a streaming reader with no extra SSE library. Every page carries classification
banners at the top and bottom, in the reader's clearance color. Every source carries a portion
mark (P, I, C or R, plus compartments), as on marked government documents.
[frontend/DESIGN.md](../frontend/DESIGN.md) explains the visual system.

| Page | Purpose |
|---|---|
| Ask | streaming chat with superscript citations, source list, source drawer with neighbors and struck-through injected text |
| Compare | one question asked as up to 4 personas side by side, each column under its own banner |
| Documents | the corpus as this persona sees it, uploads (labels limited to the uploader's own access) and the ingestion queue |
| Activity | this persona's traces, with every retrieved candidate's ranks and scores and which ones reached the answer |
| Evaluation | the latest eval report: leakage, ablation, answers, calibration, CI gates and per-question results |
| Admin | counts by marking and query volume, without document content |

## Observability

- **Logs:** structlog JSON.
- **Metrics:** Prometheus at `/metrics`: HTTP requests by route and status, answers by mode
  (abstentions included), end-to-end answer latency, live model tokens, uploads by classification.
- **Tracing:** OpenTelemetry tracing of FastAPI when `OTEL_EXPORTER_OTLP_ENDPOINT` is set.
- **Per-question trace:** the `query_traces` row is the record users and admins see in the app.
