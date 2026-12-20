from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_JWT_SECRET = "dev-only-change-me-0123456789abcdef"  # noqa: S105 - documented local-only default
DEV_CONTEXT_KEY = "dev-only-context-key-0123456789abcdef"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["local", "test", "demo", "production"] = "local"

    # Two roles on purpose. The API connects as `rag_app`: not the table owner and NOBYPASSRLS, so
    # row-level security filters every query it runs. Migrations and the ingestion worker connect as
    # the owner, which writes documents of any classification.
    database_url: str = "postgresql+asyncpg://rag_app:rag_app@localhost:5403/rag"
    database_owner_url: str = "postgresql+asyncpg://rag_owner:rag_owner@localhost:5403/rag"

    auth_mode: Literal["demo", "oidc"] = "demo"
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_ttl_minutes: int = 240
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3103"])
    # Signs the access context the API sets on each database transaction. Postgres holds the same
    # key in a table the app role cannot read, and row-level security verifies the signature.
    context_signing_key: SecretStr = SecretStr(DEV_CONTEXT_KEY)

    corpus_dirs: list[Path] = Field(default_factory=lambda: [REPO_ROOT / "data/sample", REPO_ROOT / "data/corpus"])
    golden_path: Path = REPO_ROOT / "data/golden/questions.json"
    reports_dir: Path = REPO_ROOT / "docs/eval"

    # Retrieval (models run locally through fastembed; no API calls)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    model_cache_dir: Path = REPO_ROOT / "data/models"
    model_threads: int = 0  # onnxruntime intra-op threads; 0 = one per available core
    candidates_per_retriever: int = 30  # dense and keyword each return this many before fusion
    rerank_candidates: int = 20  # fused candidates the cross-encoder scores
    context_chunks: int = 6  # passages sent to the model
    min_rerank_score: float = -7.0  # below this the best passage doesn't answer the question: abstain
    context_min_score: float = -9.0  # passages below this are left out of the context

    # LLM: replay (default, no network, $0), live (real API calls), record (live + save fixtures)
    llm_mode: Literal["replay", "live", "record"] = "replay"
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    llm_max_tokens: int = 4000
    llm_fixtures_dir: Path = REPO_ROOT / "backend/fixtures/llm"
    # USD per million tokens for llm_model (claude-opus-5-5 list price); used for cost-per-query.
    price_input_per_mtok: float = 4.0
    price_output_per_mtok: float = 20.0
    price_cache_read_per_mtok: float = 0.20
    price_cache_write_per_mtok: float = 5.0

    # A public demo can turn uploads off: the corpus then stays exactly what the seed job loaded.
    uploads_enabled: bool = True
    rate_limit_per_minute: int = 600
    chat_rate_limit_per_minute: int = 30
    otel_exporter_otlp_endpoint: str | None = None
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _check_secrets(self) -> Settings:
        if len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        if len(self.context_signing_key.get_secret_value()) < 32:
            raise ValueError("CONTEXT_SIGNING_KEY must be at least 32 characters")
        return self

    def require_private_secrets(self, *names: Literal["jwt_secret", "context_signing_key"]) -> None:
        """Refuse to start in production with a documented dev default. Each process names only the secrets it
        uses (the API both, the seed job the context key, the worker none), so it can be given only those."""
        if self.environment != "production":
            return
        defaults = {"jwt_secret": DEV_JWT_SECRET, "context_signing_key": DEV_CONTEXT_KEY}
        for name in names:
            if getattr(self, name).get_secret_value() == defaults[name]:
                raise ValueError(f"{name.upper()} must be set to a private value in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
