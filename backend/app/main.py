from __future__ import annotations

import asyncio
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.api.routes import admin, api, auth
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.metrics import HTTP_REQUESTS
from app.db.session import anonymous_session, dispose_engines
from app.ingest import models
from app.llm.prompts import PROMPT_VERSION

log = structlog.get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=settings.environment != "local")
    await asyncio.to_thread(models.warm_up)  # load ONNX models before the first question
    log.info("startup", llm_mode=settings.llm_mode, prompt_version=PROMPT_VERSION, model=settings.llm_model)
    yield
    await dispose_engines()


def create_app() -> FastAPI:
    settings = get_settings()
    settings.require_private_secrets("jwt_secret", "context_signing_key")
    app = FastAPI(
        title="Secure RAG Platform API",
        version="1.0.0",
        description="Permission-aware question answering over policy and contract documents. Row-level security "
        "in Postgres decides what each user's searches can see; answers cite their sources.",
        lifespan=lifespan,
    )
    hits: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def observe(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        structlog.contextvars.bind_contextvars(request_id=request_id)
        if request.method != "OPTIONS" and request.url.path.startswith("/api/"):
            client = request.client.host if request.client else "unknown"
            now = time.monotonic()
            window = hits[client]
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= settings.rate_limit_per_minute:
                return JSONResponse({"detail": "Too many requests"}, status_code=429, headers={"retry-after": "60"})
            window.append(now)
            if len(hits) > 10_000:
                for key in [k for k, w in hits.items() if not w or now - w[-1] > 60]:
                    del hits[key]
        response = await call_next(request)
        route = request.scope.get("route")
        HTTP_REQUESTS.labels(request.method, getattr(route, "path", "unmatched"), response.status_code).inc()
        response.headers["x-request-id"] = request_id
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "no-referrer"
        structlog.contextvars.clear_contextvars()
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def request_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {
                "detail": "Request validation failed",
                "errors": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()],
            },
            status_code=422,
        )

    @app.get("/health", tags=["ops"])
    async def health() -> JSONResponse:
        """Readiness: Postgres is reachable and RLS fails closed for a request with no user context."""
        try:
            async with anonymous_session() as conn:
                leaked = (await conn.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
        except (DBAPIError, OSError) as exc:
            log.warning("health_db_unreachable", error=type(exc).__name__)
            return JSONResponse({"status": "unavailable", "database": "unreachable"}, status_code=503)
        if leaked:
            log.error("rls_not_enforced", rows=leaked)
            return JSONResponse({"status": "unsafe", "rls": "not enforced"}, status_code=503)
        return JSONResponse({"status": "ok", "llmMode": settings.llm_mode})

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    for router in (auth, api, admin):
        app.include_router(router)

    if settings.otel_exporter_otlp_endpoint:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "secure-rag-api"}))
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint.rstrip("/") + "/v1/traces")
            )
        )
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app)
    return app


app = create_app()
