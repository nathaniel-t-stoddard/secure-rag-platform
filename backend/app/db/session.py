"""Database engines and the per-request session that carries the user's signed access context.

``user_session`` is the only way API code reaches content tables. It opens a transaction on the
app role's engine and sets ``rag.ctx`` (transaction-local) before any query runs. Row-level security
reads nothing else, so a session without a valid context sees no documents at all.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.core.config import get_settings
from app.core.security import User, context_key, signed_context


@lru_cache
def get_engine() -> AsyncEngine:
    """The app role (rag_app): row-level security applies to every query."""
    return create_async_engine(get_settings().database_url, pool_pre_ping=True, pool_size=10, max_overflow=10)


@lru_cache
def get_owner_engine() -> AsyncEngine:
    """The owner role: migrations, bootstrap and the ingestion worker. Never used for user queries."""
    return create_async_engine(get_settings().database_owner_url, pool_pre_ping=True, pool_size=4, max_overflow=4)


@asynccontextmanager
async def user_session(user: User) -> AsyncIterator[AsyncConnection]:
    ctx = signed_context(user, context_key(get_settings()))
    async with get_engine().begin() as conn:
        await conn.execute(text("SELECT set_config('rag.ctx', :ctx, true)"), {"ctx": ctx})
        # pgvector >= 0.8: keep scanning the HNSW graph until enough rows pass the RLS filter, so a
        # user with narrow access still gets a full result list (no top-k starvation).
        await conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        yield conn


@asynccontextmanager
async def anonymous_session() -> AsyncIterator[AsyncConnection]:
    """App role with no context: for health checks and tests that prove RLS fails closed."""
    async with get_engine().begin() as conn:
        yield conn


async def dispose_engines() -> None:
    for factory in (get_engine, get_owner_engine):
        if factory.cache_info().currsize:
            await factory().dispose()
