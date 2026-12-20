"""Integration fixtures: a throwaway database with the real schema, roles and a small seeded corpus.

Requires Postgres with pgvector (``docker compose up -d db``); tests are skipped when it is
unreachable. ``TEST_DATABASE_ADMIN_URL`` is a superuser connection used only to create and drop
``rag_test`` (extensions need a superuser). The roles come from infra/db/init-roles.sh.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ADMIN_URL = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql+asyncpg://postgres:postgres@localhost:5403/postgres")
TEST_DB = "rag_test"
HOST = ADMIN_URL.split("@", 1)[1].rsplit("/", 1)[0]
OWNER_PW = os.environ.get("RAG_OWNER_PASSWORD", "rag_owner")
APP_PW = os.environ.get("RAG_APP_PASSWORD", "rag_app")
# Small corpus: all company documents, one FAR part, one NIST family (about 120 chunks).
CORPUS = {"company", "far:part-4", "nist:ir"}


async def _recreate_db() -> bool:
    engine = create_async_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            roles = {r[0] for r in await conn.execute(text("SELECT rolname FROM pg_roles WHERE rolname LIKE 'rag_%'"))}
            if not {"rag_owner", "rag_app", "rag_reader"} <= roles:
                pytest.fail("Database roles missing: run infra/db/init-roles.sh against this server")
            await conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
            await conn.execute(text(f"CREATE DATABASE {TEST_DB} OWNER rag_owner"))
        db = create_async_engine(ADMIN_URL.rsplit("/", 1)[0] + f"/{TEST_DB}", isolation_level="AUTOCOMMIT")
        async with db.connect() as conn:
            for stmt in (
                "CREATE EXTENSION IF NOT EXISTS vector",
                "CREATE EXTENSION IF NOT EXISTS pgcrypto",
                f"REVOKE ALL ON DATABASE {TEST_DB} FROM PUBLIC",
                f"GRANT CONNECT ON DATABASE {TEST_DB} TO rag_owner, rag_app",
                "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
                "ALTER SCHEMA public OWNER TO rag_owner",
            ):
                await conn.execute(text(stmt))
        await db.dispose()
        return True
    except OSError:
        return False
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not asyncio.run(_recreate_db()):
        pytest.skip("Postgres not reachable; run `docker compose up -d db`")
    tmp = tmp_path_factory.mktemp("rag")
    os.environ.update(
        DATABASE_URL=f"postgresql+asyncpg://rag_app:{APP_PW}@{HOST}/{TEST_DB}",
        DATABASE_OWNER_URL=f"postgresql+asyncpg://rag_owner:{OWNER_PW}@{HOST}/{TEST_DB}",
        LLM_MODE="replay",
        LLM_FIXTURES_DIR=str(tmp / "fixtures"),
        REPORTS_DIR=str(tmp / "reports"),
        RATE_LIMIT_PER_MINUTE="100000",
        CHAT_RATE_LIMIT_PER_MINUTE="100000",
        ENVIRONMENT="test",
    )
    from app.core.config import get_settings
    from app.db.session import get_engine, get_owner_engine

    for cached in (get_settings, get_engine, get_owner_engine):
        cached.cache_clear()
    backend = Path(__file__).resolve().parents[2]
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=backend, check=True, capture_output=True)

    from app.seed import seed

    async def go() -> dict[str, int]:
        try:
            return await seed(reset=True, process=True, only=CORPUS)
        finally:
            from app.db.session import dispose_engines

            await dispose_engines()

    counts = asyncio.run(go())
    assert counts["chunks"] > 50
    for cached in (get_engine, get_owner_engine):
        cached.cache_clear()
    return tmp


@pytest.fixture
async def engines(database: Path) -> AsyncIterator[None]:
    """Fresh engines per test: asyncpg connections can't cross the event loops pytest creates."""
    from app.db.session import dispose_engines, get_engine, get_owner_engine

    for cached in (get_engine, get_owner_engine):
        cached.cache_clear()
    yield
    await dispose_engines()
    for cached in (get_engine, get_owner_engine):
        cached.cache_clear()


@pytest.fixture
async def client(engines: None) -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def login(client: httpx.AsyncClient, username: str) -> dict[str, str]:
    r = await client.post("/api/v1/auth/demo-login", json={"username": username})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
