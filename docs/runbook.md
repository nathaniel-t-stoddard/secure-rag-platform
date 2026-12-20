# Runbook

## Local

| Task | Command |
|---|---|
| Start everything (Postgres, migrations + seed, API, worker, web) | `make up` |
| Stop | `make down` |
| Re-seed from scratch | `make reset` |
| Logs | `make logs` |
| Hot-reload development | `make install models db seed`, then `make dev-api`, `make worker` and `make dev-web` |
| All checks (lint, types, unit, integration, web) | `make check` |
| Eval (fails on any leak) | `make eval` |
| Benchmarks → `docs/benchmarks.md` | `make bench` (reads the latest eval) |
| Helm chart on a throwaway kind cluster | `make kind-smoke` |

Ports: web 3103, API 8103 (OpenAPI at `/docs`), Postgres 5403.

## Health

`GET /health` returns:

- `{"status": "ok"}` when Postgres is reachable and an unauthenticated session reads zero chunks.
- 503 `unavailable` when the database is unreachable. This is also the state before migrations
  have run, which keeps pods out of rotation until the seed job finishes.
- 503 `unsafe` when an unauthenticated session can read chunks. Row-level security isn't being
  enforced for the API's role. Check that `DATABASE_URL` uses `rag_app`, not the owner or a
  superuser, and that the role is `NOBYPASSRLS`: `SELECT rolbypassrls FROM pg_roles WHERE rolname = 'rag_app'`.

Liveness probes use TCP rather than `/health`, so a database outage doesn't restart every pod.

## Common problems

| Symptom | Cause | Fix |
|---|---|---|
| Every persona sees no documents | The context key in Postgres doesn't match the API's `CONTEXT_SIGNING_KEY` | Rerun the seed job with the API's key (`make seed`, or the seed Job/Cloud Run job) |
| Uploads stay `queued` | No worker running | `make worker` locally; check the worker Deployment or the scheduled job |
| Upload rejected with 403 | Uploads are off (`UPLOADS_ENABLED=false`), or the persona lacks the `uploader` group | Expected on the public demo |
| Answers are quotes instead of prose | Replay mode with no recorded answer for that question and context | Expected. Record answers (below) or run with `LLM_MODE=live` |
| A process refuses to start in production | `JWT_SECRET` or `CONTEXT_SIGNING_KEY` is unset or still the dev default | Set private values of 32+ characters |

## Rotating secrets

- **`CONTEXT_SIGNING_KEY`:** update the secret, rerun the seed job (it stores the new key in
  Postgres), then restart the API. Requests in between see no rows, which fails closed.
- **`JWT_SECRET`:** update and restart the API. Existing sessions end and users sign in again.
- **Database passwords:** `ALTER ROLE rag_app PASSWORD ...` as a superuser, then update
  `DATABASE_URL` and restart.

## Recording model answers

Live calls cost money: about $0.02 per question, roughly $2 for the golden set at list prices.

```bash
ant auth login        # or set ANTHROPIC_API_KEY
make eval-record      # asks for confirmation, then records backend/fixtures/llm/*.json
make eval bench       # answer metrics and cost now come from the recordings
```

Changing the system prompt means bumping `PROMPT_VERSION` in `backend/app/llm/prompts.py` and
recording again. Old fixtures stop matching and the answer step falls back to extractive answers.

## Deploying (free tiers)

1. **Database:** create a Neon project with pgvector. Run `infra/db/init-roles.sh` against it as
   the owner role Neon gives you. It creates `rag_owner`, `rag_reader` and `rag_app`.
2. **API:**
   - `cd infra/terraform && terraform init`;
   - `terraform apply -var-file=example.tfvars`, with `TF_VAR_database_url` (rag_app) and
     `TF_VAR_database_owner_url` (rag_owner) set in the environment;
   - push the image to the `image_repository` output;
   - run the `seed_job` output once with `gcloud run jobs execute ... --wait`.
3. **Web:** deploy `frontend/` to Vercel with `NEXT_PUBLIC_API_URL` set to the `api_url` output,
   then set `web_origin` to the Vercel URL and apply again.

Cloud Run scales to zero. The first request after idle loads the models, about 5–10 seconds.

## Kubernetes

```bash
helm upgrade --install rag infra/helm/secure-rag -n rag --create-namespace \
  --set api.image.repository=... --set web.image.repository=... --wait --wait-for-jobs
helm test rag -n rag --logs     # health, document access by persona, search and chat leakage checks
```

For a managed database, set `postgres.enabled=false`. Create two Secrets yourself:

- an API secret with `DATABASE_URL`, `JWT_SECRET`, `CONTEXT_SIGNING_KEY` and, optionally,
  `ANTHROPIC_API_KEY`;
- an owner secret with `DATABASE_OWNER_URL` and the same `CONTEXT_SIGNING_KEY`.

Pass their names as `secrets.existing.api` and `secrets.existing.owner`.
