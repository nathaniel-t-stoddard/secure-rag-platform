# Secure RAG platform: common tasks. `make help` lists them.
SHELL := /bin/bash
.DEFAULT_GOAL := help
UV := uv run --frozen
WEB := pnpm --dir frontend

.PHONY: help
help: ## List targets
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[1m%-17s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# --- setup -----------------------------------------------------------------------------------------
.PHONY: install models
install: ## Install Python (uv workspace) and Node dependencies
	uv sync --all-packages --frozen
	$(WEB) install --frozen-lockfile
models: ## Download the ONNX embedding and reranking models into data/models (about 160 MB)
	$(UV) python -c "from app.ingest.models import warm_up; warm_up()"

# --- run -------------------------------------------------------------------------------------------
.PHONY: up down reset logs
up: ## Build and start the whole stack (db, migrate+seed, api, worker, web) with Docker Compose
	docker compose up --build -d
	@echo "web http://localhost:3103   api http://localhost:8103/docs"
down: ## Stop the stack (keeps volumes)
	docker compose down
reset: ## Rebuild the demo from scratch: empty database, corpus re-ingested, traces and uploads gone
	docker compose down -v
	docker compose up --build -d
logs: ## Follow logs from the running stack
	docker compose logs -f api worker web

.PHONY: db migrate seed worker dev-api dev-web
db: ## Start only Postgres (for local development and integration tests)
	docker compose up -d db
migrate: ## Apply database migrations (as the owner role)
	cd backend && $(UV) alembic upgrade head
seed: migrate ## Load the context key and corpus, then ingest it (idempotent)
	$(UV) rag-seed
worker: ## Run the ingestion worker (processes uploads)
	$(UV) rag-worker
dev-api: ## Run the API with reload on :8103
	$(UV) uvicorn app.main:app --app-dir backend --reload --port 8103
dev-web: ## Run the web app with hot reload on :3103
	$(WEB) dev

.PHONY: corpus sample
corpus: ## Regenerate the synthetic company corpus (deterministic; output is committed)
	$(UV) python data/generators/company.py
	$(UV) python data/golden/build_questions.py
sample: ## Re-cut the committed NIST/FAR excerpts from full downloads (fetch with data/fetch_public.py first)
	$(UV) rag-sample

# --- quality ---------------------------------------------------------------------------------------
.PHONY: lint typecheck test test-unit test-integration test-web e2e check
lint: ## Ruff and Biome
	$(UV) ruff check .
	$(UV) ruff format --check .
	$(WEB) lint
typecheck: ## mypy (strict) and TypeScript
	$(UV) mypy
	$(WEB) typecheck
test-unit: ## Python unit tests (no database, no models)
	$(UV) pytest -q backend/tests/unit
test-integration: db ## RLS, API, upload and ingestion tests against a throwaway database
	$(UV) pytest -q backend/tests/integration
test-web: ## Frontend unit tests
	$(WEB) test
test: test-unit test-integration test-web ## All unit and integration tests
e2e: ## Playwright smoke tests against a running stack (make up first)
	$(WEB) e2e
check: lint typecheck test ## Everything CI runs before building images

# --- measurements ----------------------------------------------------------------------------------
.PHONY: eval eval-record bench secrets
eval: ## Golden-set eval in replay mode: retrieval ablation, answers, leakage probes (fails on any leak)
	LLM_MODE=replay $(UV) rag-eval
eval-record: ## Record model answers with the live API (costs money; needs `ant auth login` or a key)
	@read -p "This calls the Claude API once per answerable golden question (about 95 calls, roughly \$$2 at list prices) and is billed to your account. Continue? [y/N] " ok; \
	[ "$$ok" = "y" ] && LLM_MODE=record $(UV) rag-eval
bench: ## Benchmarks -> docs/benchmarks.md (needs make seed; reads the latest make eval)
	$(UV) rag-bench
secrets: ## Scan the working tree for committed secrets (gitleaks)
	gitleaks dir . --redact

# --- kubernetes ------------------------------------------------------------------------------------
.PHONY: screenshots helm-lint kind-smoke
screenshots: ## Capture README screenshots from a running stack (make up first)
	$(WEB) screenshots
helm-lint: ## Lint and render the Helm chart
	helm lint infra/helm/secure-rag
	helm template secure-rag infra/helm/secure-rag > /dev/null
kind-smoke: ## Build images, install the chart on a kind cluster and run the smoke test
	./infra/kind/smoke.sh
