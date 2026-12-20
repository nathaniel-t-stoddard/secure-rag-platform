#!/bin/sh
# One-shot job: apply migrations, load the context key and corpus, ingest. Idempotent.
set -eu
cd /app/backend
alembic upgrade head
if [ "${SEED_RESET:-0}" = "1" ]; then
  rag-seed --reset
else
  rag-seed
fi
