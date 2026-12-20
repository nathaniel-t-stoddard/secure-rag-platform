# 0005. Replay recorded model answers by default

**Status:** accepted

## Context

The public demo runs on free tiers and must cost nothing per visit. CI must be deterministic and
offline. Live model calls need credentials that shouldn't be in either place.

## Decision

`LLM_MODE` selects one of three clients behind one interface:

- `replay` (the default): serves a recorded response keyed by
  `sha256(prompt version, normalized question, ordered chunk ids)`. If nothing matches, the answer
  step falls back to extractive answers ([ADR 0004](0004-abstain-before-the-model-call.md)).
- `live`: calls Claude (`claude-opus-5-5`, adaptive thinking, effort `low`) with the passages as
  `search_result` content blocks, so citations come back from the API rather than from parsing
  the text. Streams over server-sent events, with the server-side refusal fallback enabled.
- `record`: live, and saves each response as a fixture.

## Consequences

- The key includes the chunk ids, so a fixture replays only for the exact context it was recorded
  with. A retrieval change that alters the context misses the fixture and falls back to
  extractive. It never replays an answer built from different sources, and never serves an answer
  recorded for a more privileged reader's context to someone else.
- Changing the prompt means bumping `PROMPT_VERSION` and re-recording.
- Recording the golden set costs about $2 at list prices (about 1,700 input and 600 output tokens
  per question; see [benchmarks](../benchmarks.md)). Fixtures are not committed yet, so current
  answer metrics describe the extractive path.
