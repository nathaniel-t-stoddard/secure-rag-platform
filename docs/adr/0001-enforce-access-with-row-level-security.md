# 0001. Enforce document access with Postgres row-level security

**Status:** accepted

## Context

The assistant answers from documents with four classifications (public, internal, confidential,
restricted), department compartments and need-to-know groups. A single document the reader isn't
cleared for, reaching the model's context, is a leak: the model can quote or paraphrase it, and
the citation list would show its title.

The usual approach is to filter in the application: add `WHERE classification <= :clearance AND ...`
to the retrieval query, or post-filter results from a vector store. That leaves the guarantee in
every code path that touches the data. A new endpoint, a debug query, a retrieval mode added for an
experiment, or a join that forgets the filter can each leak, and nothing fails when they do.

## Decision

Access is enforced by Postgres row-level security on `documents`, `chunks`, `ingest_jobs` and
`query_traces`.

- The API connects as `rag_app`, a member of the `rag_reader` group: neither owns the tables and
  both are `NOBYPASSRLS`. Every policy is written for `rag_reader`.
- Each request runs in a transaction that sets a signed access context
  ([ADR 0002](0002-signed-per-transaction-access-context.md)). Policies call
  `rag_can_read_ctx(ctx, rank, departments, need_to_know)`; a missing or invalid context reads
  nothing.
- Chunks carry copies of their document's labels, kept in step by triggers, so the policy on the
  hot table needs no join.
- Only migrations, the seed job and the ingestion worker connect as `rag_owner`. The API process
  is never given the owner's credentials (the Helm chart and Terraform each enforce this).
- `/health` checks that an unauthenticated session reads zero chunks and reports `unsafe` (503) if
  it ever reads one, so a misconfigured role takes the API out of rotation.

## Consequences

- Retrieval code contains no access filters. Dense search, keyword search, the document viewer,
  trace pages and anything added later get the same rules.
- Filtering happens after the HNSW index scan. With a selective policy, a plain `LIMIT 30` could
  return fewer rows than asked for, so retrieval sets `hnsw.iterative_scan = relaxed_order` and the
  index keeps scanning until it has enough visible rows.
- The policy costs about 0.9 ms per query over the owner baseline (1.2 → 2.0–2.2 ms p50 for dense
  search; see [benchmarks](../benchmarks.md)). `(SELECT rag_ctx())` is written as a subquery so
  Postgres evaluates the signature check once per statement rather than once per row.
- The eval runs every golden question through every retrieval mode as each persona and fails CI on
  a single leak ([eval README](../eval/README.md)).

## Alternatives considered

- **Application-side filter.** Simpler, and one bug away from a leak. Rejected as the primary
  control. The API still checks upload labels in Python for clear error messages, but the database
  re-checks them with an `INSERT` policy.
- **A vector database with metadata filters.** Same weakness as an application filter, plus a
  second store to keep in sync with the source of truth for labels.
- **One index per clearance level.** Doesn't model compartments or need-to-know groups without an
  index per combination.
