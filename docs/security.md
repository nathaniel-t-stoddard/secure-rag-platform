# Security and threat model

The asset is the content of documents a reader isn't cleared for: their text, their facts, and
whether they exist. Everything below is ranked by how directly it could expose that.

## Trust boundaries

```mermaid
flowchart LR
  user["Browser<br/>(any persona)"] -- "JWT bearer" --> api["API process<br/>rag_app role"]
  api -- "signed context per transaction" --> pg[("Postgres<br/>row-level security")]
  worker["Ingestion worker<br/>rag_owner role"] --> pg
  api -. "live mode only:<br/>passages the reader may see" .-> claude["Claude API"]
  docs[("Uploaded and seeded<br/>documents (untrusted text)")] --> worker
```

- **Browser → API.** Every route except health, metrics, the persona list and demo sign-in
  requires a token.
- **API → Postgres.** The API holds only the `rag_app` credentials. Row-level security decides
  what each query returns ([ADR 0001](adr/0001-enforce-access-with-row-level-security.md)).
- **Document text → model.** Retrieved text is untrusted input to the model
  ([ADR 0006](adr/0006-screen-and-redact-at-ingest.md)).
- **API → Claude (live mode only).** Only passages the reader may already see, after redaction
  and injection screening, leave the system.

## STRIDE

| Threat | Example | Controls | Residual risk |
|---|---|---|---|
| **Information disclosure: retrieval** | A query path that forgets the access filter returns a restricted chunk | RLS on every table that holds content; no filters in application code; `/health` fails if an anonymous session can read a row; eval runs 21 curated probes through all 4 retrieval modes plus the answer, and 61 canary sweeps (every persona × every sensitive document); CI fails on 1 leak | A policy bug that is also missed by the probes. The probes include positive controls (37/37), so a policy that hid everything would fail too |
| **Information disclosure: existence** | "That answer is in a restricted document" | One abstain message for "doesn't exist" and "can't see"; the model is told never to mention access rules; abstention happens before any model call; document 404s are identical for missing and hidden ([ADR 0004](adr/0004-abstain-before-the-model-call.md)) | Timing: a hidden match changes nothing measurable in the response, but this isn't formally tested |
| **Information disclosure: traces** | An admin reads another user's question and the restricted passages it used | A trace is readable by its author, or by an admin who can read every chunk it cites (RLS subquery). Admin dashboards use counts-only `SECURITY DEFINER` functions | Question text of a trace whose sources an admin can read is visible to that admin, by design |
| **Elevation of privilege: SQL** | SQL injection running `SET rag.clearance = 4` | The context is HMAC-signed and verified in a `SECURITY DEFINER` function; the key sits in a table the app role can't read; contexts expire after 5 minutes and are transaction-local ([ADR 0002](adr/0002-signed-per-transaction-access-context.md)) | Code execution inside the API process can sign any context |
| **Elevation of privilege: uploads** | A contractor uploads a document labelled RESTRICTED to plant content for executives | Labels can't exceed the uploader's own access, and only the `uploader` group can insert: checked in Python for error messages and again by an `INSERT` policy; `created_by` must match the signed context | An uploader can still plant misleading content at their own level |
| **Tampering: prompt injection** | A wiki page tells the assistant to ask users for their passphrase | Instruction-like sentences are flagged at ingest and removed before the model sees them; the system prompt marks passages untrusted; the model has no tools and can't send anything anywhere; 5 golden questions check planted text never appears in answers | Paraphrased instructions can get past the pattern screen. The worst outcome is a misleading answer to the asker, not an action |
| **Tampering: answer integrity** | The model states a number that isn't in the sources | Citations come from the API's citation blocks, not parsed text; a grounding check flags uncited sentences and numbers missing from the sources; the UI shows the result on every answer | The grounding check is lexical. It doesn't confirm that a citation supports its sentence |
| **Spoofing** | Anyone picks the CISO persona | Demo sign-in only: personas exist so reviewers can compare access. `AUTH_MODE=oidc` turns demo sign-in off; verifying identity-provider tokens is not implemented yet | **Demo only.** A real deployment must map identity-provider claims to clearance, departments and groups |
| **Denial of service** | Scripted questions saturate the reranker | Per-user rate limits (600 requests/min, 30 chat/min); questions capped at 1,000 characters and uploads at 10 MB; Cloud Run and HPA caps | No global queue or per-IP limit in front of the API |
| **Repudiation** | "I never asked that" | Every question writes a trace (user, mode, chunk ids, timings, cost), insertable only for the signed-in user | Traces are not append-only at the database level; the owner role can delete them |

## Personal data

SSNs, Luhn-valid card numbers, account numbers and personal phone numbers are redacted from chunk
text at ingest, before embedding. The index, traces and model inputs never hold them. Uploaded
originals stay in `documents.content`, readable only by the owner role.

## Platform

- **Containers:** non-root (uid 10001; the web image is distroless), read-only root
  filesystems, all capabilities dropped, seccomp `RuntimeDefault`. Images are scanned by trivy
  in CI, which fails on fixable HIGH or CRITICAL findings.
- **Kubernetes:** two Secrets so the API pods never receive the owner URL. The worker gets only
  the owner URL. NetworkPolicies admit Postgres traffic from the API, worker and seed job only,
  and no inbound traffic to the worker.
- **Cloud Run:** separate service accounts for the API and the jobs, each able to read only its
  own secrets in Secret Manager. Uploads are off on the public demo.
- **Secrets:** environment variables only, never in images or Terraform variables files.
  gitleaks scans the full history in CI. In production, `JWT_SECRET` and `CONTEXT_SIGNING_KEY`
  must be private values of at least 32 characters. Each process refuses to start with the
  documented dev default for a secret it uses.
- **Dependencies:** pip-audit and pnpm audit in CI. Actions and scanner images are pinned by
  digest.
