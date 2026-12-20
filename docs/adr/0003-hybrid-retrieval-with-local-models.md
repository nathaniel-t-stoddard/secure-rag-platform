# 0003. Hybrid retrieval in Postgres with local ONNX models

**Status:** accepted

## Context

Policy and contract questions mix two kinds of wording. Some name exact identifiers ("AC-7",
"52.204-21", "IR-2026-014"), where keyword search is strong and embeddings are weak. Others
paraphrase ("how long until a locked account unlocks?"), where embeddings are strong. Retrieval
also has to run through row-level security ([ADR 0001](0001-enforce-access-with-row-level-security.md)),
which rules out a separate search service.

## Decision

- **Dense:** `bge-small-en-v1.5` embeddings (384 dimensions) in pgvector with an HNSW index,
  cosine distance, top 30.
- **Keyword:** Postgres full-text search, top 30. Question terms are OR-ed and ranked by cover
  density (`ts_rank_cd`, length-normalized), because `websearch_to_tsquery` ANDs every word and
  misses most passages for natural-language questions.
- **Fusion:** reciprocal rank fusion, k = 60.
- **Rerank:** the top 20 fused candidates are rescored by the `ms-marco-MiniLM-L-6-v2`
  cross-encoder. The top 6 above a floor go to the answer step.
- Both models run in-process through fastembed (ONNX Runtime) and are baked into the image. No
  embedding API, no network at query time.

## Consequences

Measured on the 89 answerable golden questions ([eval](../eval/README.md)):

| Retrieval | hit@1 | MRR@10 |
|---|---|---|
| Vector only | 0.876 | 0.924 |
| Keyword only | 0.596 | 0.705 |
| Hybrid (RRF) | 0.764 | 0.846 |
| Hybrid + rerank | 0.978 | 0.981 |

- RRF on its own scores lower than vector search alone here, because the weaker keyword ranking
  pulls good dense results down. The cross-encoder is what makes hybrid worth it: it recovers the
  identifier matches keyword search finds without losing the paraphrase matches.
- The reranker dominates latency: about 274 ms p50 of the ~288 ms retrieval total on a laptop CPU.
  Embedding, both searches and the fetch together take about 13 ms.
- The API image is about 1 GB, mostly ONNX Runtime and the two models, and each API pod needs
  about 1 GB of memory.

## Alternatives considered

- **Hosted embeddings (Voyage, OpenAI).** Better recall on some benchmarks, but a per-query cost,
  a network dependency, and every question sent to a third party.
- **A dedicated search engine (OpenSearch, Vespa).** Strong hybrid search, but it would need its
  own copy of the access labels and its own enforcement.
- **A larger reranker.** `bge-reranker-base` would likely gain a little on NIST questions at about
  four times the latency. Not worth it at hit@1 0.978.
